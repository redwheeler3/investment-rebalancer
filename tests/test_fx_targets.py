"""Tests for the FX target resolution module."""

from unittest.mock import patch

import pytest

from src.fx_targets import (
    _clamp,
    _load_fx_state,
    _save_fx_state,
    _sticky_round,
    resolve_targets,
)


class TestStatePersistence:
    def test_load_missing_file_returns_empty_state(self, tmp_path):
        state_file = tmp_path / "data" / "fx_targets_state.json"
        with patch("src.fx_targets.get_fx_targets_state_file", return_value=state_file):
            assert _load_fx_state() == {}

    def test_load_uses_encrypted_json(self, tmp_path):
        state_file = tmp_path / "data" / "fx_targets_state.json"
        state_file.parent.mkdir()
        state_file.write_bytes(b"ciphertext")
        expected = {"split": {"cad_target_pct": 56.0}}
        with (
            patch("src.fx_targets.get_fx_targets_state_file", return_value=state_file),
            patch("src.fx_targets.read_encrypted_json", return_value=expected) as read,
        ):
            assert _load_fx_state() == expected
        read.assert_called_once_with(state_file)

    def test_save_uses_encrypted_json(self, tmp_path):
        state_file = tmp_path / "data" / "fx_targets_state.json"
        state = {"split": {"cad_target_pct": 56.0}}
        with (
            patch("src.fx_targets.get_fx_targets_state_file", return_value=state_file),
            patch("src.fx_targets.write_encrypted_json") as write,
        ):
            _save_fx_state(state)
        write.assert_called_once_with(state_file, state)


class TestClamp:
    def test_value_within_range(self):
        assert _clamp(1.35, 1.20, 1.50) == 1.35

    def test_value_below_minimum(self):
        assert _clamp(1.10, 1.20, 1.50) == 1.20

    def test_value_above_maximum(self):
        assert _clamp(1.60, 1.20, 1.50) == 1.50

    def test_value_at_minimum(self):
        assert _clamp(1.20, 1.20, 1.50) == 1.20

    def test_value_at_maximum(self):
        assert _clamp(1.50, 1.20, 1.50) == 1.50


class TestStickyRound:
    def test_no_prior_rounds_to_nearest(self):
        assert _sticky_round(37.3, 2.0, None) == 38.0
        assert _sticky_round(36.9, 2.0, None) == 36.0

    def test_stays_sticky_within_one_step(self):
        # Current is 56, raw is 57.5 — hasn't reached 58 — stays at 56
        assert _sticky_round(57.5, 2.0, 56.0) == 56.0
        # Current is 56, raw is 54.5 — hasn't reached 54 — stays at 56
        assert _sticky_round(54.5, 2.0, 56.0) == 56.0

    def test_moves_up_at_boundary(self):
        # Current is 56, raw reaches 58 — moves to 58
        assert _sticky_round(58.0, 2.0, 56.0) == 58.0
        # Current is 56, raw exceeds 58 — still moves to 58 (not 60)
        assert _sticky_round(59.5, 2.0, 56.0) == 58.0

    def test_moves_down_at_boundary(self):
        # Current is 56, raw reaches 54 — moves to 54
        assert _sticky_round(54.0, 2.0, 56.0) == 54.0
        # Current is 56, raw below 54 but above 52 — still moves to 54
        assert _sticky_round(52.5, 2.0, 56.0) == 54.0

    def test_jumps_multiple_steps(self):
        # Current is 56, raw drops to 50 — jumps to 52 (3 steps down)
        assert _sticky_round(50.0, 2.0, 56.0) == 50.0
        # Current is 56, raw rises to 62 — jumps to 62
        assert _sticky_round(62.0, 2.0, 56.0) == 62.0

    def test_fractional_step(self):
        # Step = 2.5, current = 10.0
        assert _sticky_round(11.0, 2.5, 10.0) == 10.0  # Within one step
        assert _sticky_round(12.5, 2.5, 10.0) == 12.5  # Reached next step


@pytest.fixture
def fx_state():
    with (
        patch("src.fx_targets._load_fx_state", return_value={}) as load,
        patch("src.fx_targets._save_fx_state") as save,
    ):
        yield load, save


def split(**overrides):
    return {
        "split": {
            "usd_symbol": "IVV",
            "cad_symbol": "VSP.TO",
            "total_target_pct": 74,
            "min_usd_to_cad_rate": 1,
            "max_usd_to_cad_rate": 1.5,
            **overrides,
        }
    }


def test_static_targets_need_no_state(fx_state):
    base = {"VCN.TO": 100}
    assert resolve_targets(base, {}, 1.36) == base
    for operation in fx_state:
        operation.assert_not_called()


@pytest.mark.parametrize(
    "rate,expected", [(0.9, 0), (1, 0), (1.25, 37), (1.36, 53), (1.5, 74), (2, 74)]
)
def test_default_split_and_clamping(fx_state, rate, expected):
    assert resolve_targets({"VCN.TO": 26}, split(), rate) == {
        "VCN.TO": 26,
        "VSP.TO": expected,
        "IVV": 74 - expected,
    }


@pytest.mark.parametrize(
    "step,expected", [(1, 53), (2, 54), (2.5, 52.5), (0.01, 53.28)]
)
def test_rounding_steps(fx_state, step, expected):
    result = resolve_targets({}, split(target_rounding_step=step), 1.36)
    assert result == pytest.approx({"VSP.TO": expected, "IVV": 74 - expected})


@pytest.mark.parametrize(
    "budget,prior,rate",
    [
        (78, 63, 1.36),
        (78, None, 1.25),
        (78, 78, 1.25),
        (20, 30, 1.25),
        (20, None, 1.25),
        (20, 30, 1),
        (20, 30, 1.5),
    ],
)
def test_split_conserves_budget_even_when_step_does_not_divide_it(
    fx_state, budget, prior, rate
):
    load, _ = fx_state
    if prior is not None:
        load.return_value = {"split": {"cad_target_pct": prior}}
    result = resolve_targets(
        {"OTHER": 2}, split(total_target_pct=budget, target_rounding_step=3), rate
    )
    assert result["IVV"] + result["VSP.TO"] == budget
    assert min(result.values()) >= 0
    assert sum(result.values()) == budget + 2
    if rate in (1, 1.5):
        assert result["VSP.TO"] == (budget if rate == 1.5 else 0)


@pytest.mark.parametrize(
    "overrides,error",
    [
        ({"min_usd_to_cad_rate": 1.6}, "greater than"),
        ({"usd_symbol": "VSP.TO"}, "different symbols"),
        ({"target_rounding_step": 0}, "target_rounding_step must be > 0"),
        ({"target_rounding_step": -1}, "target_rounding_step must be > 0"),
    ],
)
def test_invalid_split(fx_state, overrides, error):
    with pytest.raises(ValueError, match=error):
        resolve_targets({}, split(**overrides), 1.36)


def test_duplicate_symbol_in_targets_raises(fx_state):
    with pytest.raises(ValueError, match="must not also appear in targets"):
        resolve_targets({"VSP.TO": 50}, split(), 1.36)


def test_only_a_full_step_changes_the_saved_target(fx_state):
    load, save = fx_state
    load.return_value = {"split": {"cad_target_pct": 56}}
    rules = split(target_rounding_step=2)
    assert resolve_targets({}, rules, 1.378)["VSP.TO"] == 56
    save.assert_not_called()
    assert resolve_targets({}, rules, 1.393)["VSP.TO"] == 58
    save.assert_called_once_with({"split": {"cad_target_pct": 58}})
