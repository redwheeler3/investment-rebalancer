# Architecture & Data Flow

A deep dive into how the investment rebalancer works — following the code from startup to final output, module by module.

---

## High-Level Pipeline

```
┌─────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│  Config &   │───▶│  Connect &   │───▶│   Build      │───▶│  Calculate   │───▶│   Render &   │
│  Startup    │    │  Auth        │    │  Portfolio   │    │  Trades      │    │   Persist    │
└─────────────┘    └──────────────┘    └──────────────┘    └──────────────┘    └──────────────┘
```

Each stage produces data that feeds into the next. Questrade is the native
brokerage integration; its API and account rules are deliberately not pluggable.
External institutions have the adapter boundary described below.

---

## It Starts in `main.py`

The `run_rebalancer()` function is the spine of the app. Every other module is called from here in sequence:

```python
def run_rebalancer():
    (accounts, targets, transient_symbols, norberts_gambit_fee_cad,
     fx_target_rules, drift_trade_threshold_pct, redemption_rules,
     gic_account_types, gic_min_buy_cad, tactical_config,
     external_accounts) = load_config()

    balances = load_external_balances(external_accounts, Path.home() / "Downloads")
    clients = _connect_clients(accounts)
    dlr_quotes = _fetch_dlr_quotes(clients[0])
    usd_to_cad_rate = dlr_quotes.exchange_rate  # required for valuation
    resolved_targets = resolve_targets(targets, fx_target_rules, usd_to_cad_rate)
    portfolio = _build_priced_portfolio(clients, usd_to_cad_rate, redemption_rules)
    attach_external_balances(portfolio, balances, external_accounts)
    transfer_accounts = resolve_external_transfer_accounts(portfolio, external_accounts)
    transfer_ledger = reconcile_transfer_activity(portfolio, balances, clients, transfer_accounts)

    # Tactical posture (if configured) shifts the resolved targets before sizing.
    tactical_posture = evaluate_tactical_posture(...) if tactical_config else None
    if tactical_posture:
        resolved_targets = resolve_tactical_targets(resolved_targets, tactical_posture, ...)
    _validate_resolved_targets(resolved_targets)  # fail fast if not ~100%

    fixed_composition = tactical_config.fixed_composition if tactical_config else {}
    fixed_budget = fixed_income_budget(portfolio, resolved_targets, fixed_composition, usd_to_cad_rate)
    trades = calculate_trades(portfolio, resolved_targets, ..., fixed_budget=fixed_budget,
                             tactical_config=tactical_config, gic_account_types=gic_account_types,
                             gic_min_buy_cad=gic_min_buy_cad, external_transfer_accounts=transfer_accounts)
    currency_conversions = calculate_currency_needs(trades, portfolio.accounts, ...)
    report = build_report_data(portfolio, resolved_targets, ..., trades, ...)
    record_value(portfolio.total_value_cad)
    _render_report(portfolio, resolved_targets, ..., report)
    if transfer_ledger:
        transfer_ledger.remember_recommendations(trades, transfer_accounts)
        transfer_ledger.save()
```

The local command fast-forwards the private state repository, validates the configured inputs and checks that replacements can be encrypted and decrypted before authentication. Every OAuth rotation saves and publishes the validated token before the next request. At the end, `sync_state()` publishes remaining encrypted changes and preserves unrelated staged files.

---

## Stage 1: Configuration (`main.py` → `paths.py` → `fx_targets.py`)

### Where is everything?

`paths.py` resolves the private state repo location from the `REBALANCER_STATE_DIR` environment variable:

```python
def get_state_root() -> Path:
    raw = os.environ.get(ENV_VAR_NAME)
    if not raw:
        raise RuntimeError(f"{ENV_VAR_NAME} is not set...")
    return Path(raw).expanduser().resolve()
```

All mutable files live in that separate repo, so the code repo stays clean and
public. Human-authored `config/settings.yaml` remains plaintext; Questrade tokens
and every app-managed file under `data/` are SOPS/age ciphertext at rest.

### Loading config

`load_config()` reads `config/settings.yaml` and extracts:
- **accounts** — who you are, where your tokens live
- **targets** — desired allocation percentages (e.g., `VSP.TO: 53.0`)
- **fx_target_rules** — dynamic allocation splits based on exchange rate
- **transient_symbols** — holdings to exclude from trade recommendations
- **drift_trade_threshold_pct** — minimum drift before a trade is recommended
- **norberts_gambit_fee_cad** — per-conversion fee
- **gic_account_types** and **gic_min_buy_cad** govern account eligibility and the minimum per certificate purchase.
- **tactical_config** — drawdown-based regime state machine that dynamically shifts the fixed/equity split (parsed via `parse_tactical_config()`)
- **external_accounts** — enabled provider IDs with configured display names/types and linked Questrade endpoints

Local runs select each configured provider's adapter and refresh its normalized
exports into encrypted caches. Scheduled runs consume cached external balances.
Both read posted Questrade activity and linked-account executions and reconcile transit before history, tactical
evaluation, or allocation math. Shared import persistence updates statement
evidence and balances together. Source failures do not become zero balances.

### External account boundary

`src/external_providers.py` is the extension point. A provider key such as `SAVEN`
selects ID validation, export discovery/reading, and a cache filename. The adapter
returns the common `ExternalExport` / `ExternalTransaction` types in `models.py`,
including an `is_transfer` flag. Institution-specific parsing and fee/interest
classification stay in the adapter. `external_accounts.py` owns common settings,
loading, validation, cache persistence, and native Questrade endpoint matching.

`external_accounts` settings supply `display_name`, `account_type`, and
`questrade_account`. `PortfolioSummary.external_balances` carries those runtime
labels; they are not repeated in the four-field balance cache. Display code gets
its account names, types, and transfer-table titles from that data, without
institution-name branches. Raw ID abbreviation uses the configured external keys.

`transfer_tracking.py` consumes normalized balances/rows, not provider formats.
Its existing encrypted record shape, integer-cent counters, original caps, and
multiset observation cursors are common across adapters. A cycle's dated cash
baseline lets the next run compare like-for-like cash across broker days.
`broker_cash.py` groups CAD fills and posted trades by trade day, security and
side. Posted net amounts take over once the activity covers the executed
quantity. Questrade queries cover polling gaps and active cycles in bounded windows.

`PortfolioSummary.transfer_progress` carries valuation adjustments. Summaries show
raw reported balances with separate transit/offset rows; allocation math groups
external-bound transit with its destination. In-progress actions use the shared
projection/FX funding pipeline while remaining distinct from new instructions.
Only displayed local recommendations arm new intent. See the
[external account guide](external-accounts.md) for the contract and workflow,
[planner reconciliation](rebalancer.md#automatic-transit-reconciliation) for math,
and the [Saven adapter section](external-accounts.md#saven-statement-adapter) for the current format.

Optional fields gracefully default:
```python
transient_symbols = data.get("transient_symbols", [])
norberts_gambit_fee_cad = data.get("norberts_gambit_fee_cad", 0.0)
fx_target_rules = data.get("fx_target_rules", {})
tactical_config = parse_tactical_config(data.get("tactical_deployment", {}))
```

### Tactical deployment

The `tactical_deployment` section is parsed by `parse_tactical_config()` in `tactical.py`. When the section is present and populated, it returns a `TacticalConfig` dataclass; otherwise `None` (feature is off). The full mechanism is described in the deep dive below.

### Deep Dive: Tactical Deployment

The tactical deployment system is a regime-based state machine that dynamically shifts the portfolio's fixed-income / equity split in response to drawdowns. Instead of a simple "sell bonds, buy stocks" rule, it implements a multi-level deployment with hysteresis to avoid whipsawing.

#### The Problem It Solves

During a market crash, you want to deploy your fixed-income holdings into equities while they're cheap. But you don't want to:
- Deploy too early (what if the crash deepens?)
- Deploy too late (you miss the recovery)
- Whipsaw back and forth near thresholds (expensive and stressful)

The solution: a **tiered deployment** with **separate deploy/recovery thresholds** (hysteresis), triggered by drawdown from a frozen Reference High.

#### Regime State Machine

Each configured deployment threshold adds a level. For example:

```
baseline (20% fixed) → level_1 (15%) → level_2 (10%) → level_3 (5%)
```

Transitions jump directly to the deepest qualifying level. If the portfolio drops 30% in one day, it moves `baseline → level_3` in a single evaluation. This ensures a flash crash triggers immediate full deployment — you don't want to wait multiple evaluation cycles while the market is cratering.

#### Reference High & Drawdown

The **Reference High** determines the baseline from which drawdown is measured:

- **At baseline:** Reference High = the all-time high (ATH). It tracks new highs as the portfolio grows.
- **When deployed:** Reference High **freezes** at the ATH value when deployment first triggered. This prevents the reference from rising while deployed, which would trap you in a deployed state.

```python
# At baseline, reference tracks ATH
if state.regime == "baseline":
    reference_high = ath_value       # Moves up with new highs

# When deployed, reference is frozen
else:
    reference_high = state.reference_high  # Fixed at deployment moment
```

Drawdown is then:
```python
drawdown_pct = ((current_value - reference_high) / reference_high) * 100.0
```

#### Hysteresis (Why Two Sets of Thresholds)

Deploy thresholds trigger going **down** (into drawdown). Recovery thresholds trigger going **up** (out of drawdown). They're deliberately offset:

```
Deploy:    -10% → level_1,   -20% → level_2,   -30% → level_3
Recovery:  -15% → level_2,    -5% → level_1,    +5% → baseline
```

This means:
- You deploy to level_1 at -10% drawdown
- You don't recover back to baseline until +5% **above** the reference high
- Between -10% and +5%, you stay deployed — no thrashing

The gap between deploy and recovery thresholds is the **dead zone** where no transitions happen.

#### Example Walkthrough (With Numbers)

Portfolio ATH: $1,000,000 on Jan 15, 2026. This scenario shows a crash, partial recovery that doesn't reach baseline, a second leg down, and then full recovery — demonstrating how the reference stays frozen and hysteresis prevents whipsawing.

| Date | Value | Drawdown | Regime | Fixed % | What Happened |
|------|-------|----------|--------|---------|---------------|
| Jan 15 | $1,000,000 | 0% | baseline | 20% | ATH day |
| Mar 1 | $900,000 | -10% | level_1 | 15% | Deploy trigger! Reference freezes at $1M |
| Mar 15 | $800,000 | -20% | level_2 | 10% | Deeper deploy |
| Apr 1 | $700,000 | -30% | level_3 | 5% | Max deployment |
| Apr 15 | $750,000 | -25% | level_3 | 5% | Still deep, no recovery |
| May 1 | $850,000 | -15% | level_2 | 10% | Recovery trigger (-15% threshold) |
| May 15 | $950,000 | -5% | level_1 | 15% | Recovery trigger (-5% threshold) |
| Jun 1 | $980,000 | -2% | level_1 | 15% | Rising but not at +5% → stays level_1 |
| Jun 15 | $920,000 | -8% | level_1 | 15% | Dips again but NOT past -10% → no redeploy |
| Jul 1 | $800,000 | -20% | level_2 | 10% | Second leg down, deploy trigger again |
| Jul 15 | $700,000 | -30% | level_3 | 5% | Max deployment again |
| Aug 15 | $850,000 | -15% | level_2 | 10% | Recovery begins |
| Sep 15 | $950,000 | -5% | level_1 | 15% | Continuing recovery |
| Oct 15 | $1,050,000 | +5% | baseline | 20% | Full recovery! Reference unfreezes |

Key observations:
- Reference stayed frozen at $1M for the **entire period** (Mar 1 → Oct 15) — it never updated to a new ATH during deployment
- On Jun 15 the portfolio dipped to -8%, but since level_1's deploy threshold is -10%, it stayed at level_1 — hysteresis prevented re-deployment
- On Jun 1 the portfolio was only -2% from reference, but the recovery threshold to baseline is +5%, so it stayed at level_1 — hysteresis prevented premature recovery
- The second leg down (Jul 1) re-triggered deployment because the drawdown exceeded thresholds again
- The system jumps directly to the deepest qualifying level — a flash crash can go from baseline straight to level_3

#### State Persistence

The regime state is persisted as SOPS ciphertext in
`data/tactical_state.json`. Its decrypted shape is:

```json
{
  "regime": "level_1",
  "reference_high": 1000000.0,
  "reference_high_date": "2026-01-15",
  "last_transition_date": "2026-03-01"
}
```

At baseline, the file is minimal:
```json
{
  "regime": "baseline"
}
```

The reference high and date are only stored when deployed (they're derived from ATH at baseline).

#### Target Resolution (`resolve_tactical_targets()`)

Once the posture is known, targets are adjusted:

1. **Fixed-income targets** are set absolutely from `fixed_composition × fixed_pct`:
   ```python
   # At level_1 (15% fixed):
   ZMMK.TO → 15% × 50% = 7.5%
   XSH.TO  → 15% × 25% = 3.75%
   XIGS.TO → 15% × 25% = 3.75%
   ```

2. **Equity targets** are scaled proportionally to fill the remaining space:
   ```python
   # Original equity sum = 80%, new equity target = 85%
   scale_factor = 85.0 / 80.0 = 1.0625
   VSP.TO: 53.0% × 1.0625 = 56.31%
   IVV:    21.0% × 1.0625 = 22.31%
   XEF.TO:  6.0% × 1.0625 = 6.38%
   ```

3. Brokerage CAD and USD cash have an implicit target of zero.

The result always sums to 100%.

#### The `--sync` Mode Connection

Daily `--sync` runs evaluate tactical transitions even when you don't run the full rebalancer. This ensures drawdown triggers are caught promptly:

```python
# In sync mode:
if tactical_config:
    ath = get_all_time_high(current_value=portfolio.total_value_cad)
    posture = evaluate_tactical_posture(
        current_value=portfolio.total_value_cad,
        ath_value=ath.value, ath_date=ath.date, config=tactical_config,
    )
    if posture.transition_occurred:
        print(f"  ⚡ Tactical regime changed: {posture.previous_regime} → {posture.regime}")
```

The next full rebalancer run will see the updated regime and calculate trades accordingly.

#### Display Integration

The terminal report shows:
- Current regime and fixed/equity split
- Drawdown from Reference High
- Next deploy trigger (dollar value where the next level activates)
- Recovery triggers (what needs to happen to step back)

This gives you full visibility into where the system stands without needing to manually check thresholds.

### FX target resolution

This is one of the coolest parts. Instead of hardcoding "21% IVV, 53% VSP.TO", you configure a **total S&P 500 allocation** and let the exchange rate determine the split:

```python
# fx_targets.py
clamped_rate = _clamp(usd_to_cad_rate, min_rate, max_rate)
cad_fraction = (clamped_rate - min_rate) / (max_rate - min_rate)
raw_cad_pct = total_target_pct * cad_fraction
cad_target_pct = _sticky_round(raw_cad_pct, rounding_step, prior_cad_target)
cad_target_pct = min(total_target_pct, max(0, cad_target_pct))
usd_target_pct = total_target_pct - cad_target_pct
```

The `_sticky_round` function keeps the current target unless the raw value has moved a full step away, preventing oscillation when the rate hovers near a rounding boundary. To make stickiness work across runs, the resolver persists the last resolved CAD target per rule as SOPS ciphertext in `data/fx_targets_state.json` (`_load_fx_state` / `_save_fx_state`) and reads it back as the `prior_cad_target` on the next run.

When USD is expensive (rate near max), more allocation goes to the CAD fund. When USD is cheap, more goes to the USD fund. The targets dynamically adapt to make currency conversion worthwhile.

### Deep Dive: FX Target Resolution

The worked numbers below show how the resolver behaves across the rate band.

#### The Problem It Solves

Say you want 74% of your portfolio in "S&P 500 exposure" — split between a Canadian-listed ETF (VSP.TO) and a US-listed one (IVV). The optimal split depends on the exchange rate:

- When USD is expensive (1.45 CAD/USD), you'd prefer to hold more VSP.TO (no conversion needed)
- When USD is cheap (1.20 CAD/USD), you'd prefer more IVV (get US exposure at a discount)
- In between, blend proportionally

#### How It Works (With Numbers)

```yaml
# In settings.yaml:
fx_target_rules:
  sp500_split:
    total_target_pct: 74.0
    usd_symbol: IVV
    cad_symbol: VSP.TO
    min_usd_to_cad_rate: 1.20
    max_usd_to_cad_rate: 1.50
    target_rounding_step: 0.01
```

At runtime with USD/CAD = 1.36:

```python
clamped_rate = clamp(1.36, 1.20, 1.50) = 1.36
cad_fraction = (1.36 - 1.20) / (1.50 - 1.20) = 0.16 / 0.30 = 0.5333
cad_target_pct = round(74.0 * 0.5333, 2) = 39.47%  → VSP.TO
usd_target_pct = round(74.0 - 39.47, 2) = 34.53%   → IVV
```

At USD/CAD = 1.45 (near max):
```
cad_fraction = (1.45 - 1.20) / (1.50 - 1.20) = 0.8333
VSP.TO → 61.67%, IVV → 12.33%
```

At USD/CAD = 1.22 (near min):
```
cad_fraction = (1.22 - 1.20) / (1.50 - 1.20) = 0.0667
VSP.TO → 4.93%, IVV → 69.07%
```

#### Why Clamping Matters

Without clamping, a rate of 1.10 would produce negative CAD fractions. The `_clamp` ensures the rate stays within the configured range — outside that range, the allocation pins to one extreme.

#### Validation Rules

The resolver enforces several safety rules:
- `usd_symbol` and `cad_symbol` must not also appear in the static `targets` (prevents double-counting)
- `max_rate > min_rate` (prevents division by zero)
- `total_target_pct >= 0` (no negative allocations)
- Both symbols must be defined (no partial rules)

---

## Stage 2: Authentication (`questrade_client.py`)

Questrade uses **single-use refresh tokens**. A successful exchange invalidates
the submitted token and returns its replacement, an access token, and a dynamic
API server URL. The client encrypts and publishes the replacement before any
account reads or further login attempts.

The token exchange allows one retry after a 2–3 second delay for a connection
timeout or HTTP 500, 502, 503, or 504. A server error can occur after Questrade
consumes the submitted token. The retry can succeed if Questrade left it valid.
HTTP 400 ends the exchange with reauthorization instructions. A rate limit or
`Retry-After` response defers the exchange, and an ambiguous transport failure
such as a read timeout ends it. If the service remains unavailable or the
exchange outcome is uncertain, the run stops before submitting other logins'
tokens. When Questrade consumed a token without delivering its replacement,
recovery requires a newer saved credential or a fresh manual authorization.

The refresh credential is sent in the POST body rather than the URL query string,
so HTTP exceptions and proxy request URLs cannot disclose it. SOPS receives
plaintext only through stdin/stdout pipes; the app writes only ciphertext to a
same-directory temporary file and atomically replaces the prior file.

A Questrade GET that receives a 401 refreshes authentication once, publishes
the encrypted replacement, and immediately retries the read. If the read still
gets a 401, it uses the same retry policy as activity and execution reads with
the new access token. The policy allows up to five retries with jittered delays
of roughly 1, 2, 4, 8, and 16 seconds within 90 seconds of the start of the read.
The same retry count and deadline apply if subsequent failures change status.
If a read still fails after retrying, the terminal reports the request path
with account numbers masked and the final error status.

---

## Stage 3: Portfolio Construction (`portfolio.py` → `fx_rate.py`)

### Exchange rate first

Before building the portfolio, we need the USD/CAD rate to value everything in CAD. It's derived from DLR quotes:

```python
# fx_rate.py
cad_bid, cad_ask = _get_dlr_quote(client, "DLR.TO")
usd_bid, usd_ask = _get_dlr_quote(client, "DLR.U.TO")

cad_mid = (cad_bid + cad_ask) / 2   # ~$13.825
usd_mid = (usd_bid + usd_ask) / 2   # ~$10.155
rate = cad_mid / usd_mid             # ~1.3614
```

The derived rate is only accepted if it lands in a plausible band (`0.5 < rate < 2.0`); otherwise `get_usd_to_cad_rate()` raises rather than valuing the portfolio with a garbage rate from a bad/empty quote. The floor is 0.5 rather than 1.0 because CAD has historically traded above parity with USD (USD/CAD fell to ~0.91 in 2007), so a strong-CAD reading is legitimate, not garbage.

Using DLR instead of a generic forex feed means the exchange rate is **achievable** — it's the rate you'd actually get doing Norbert's Gambit.

### Building the portfolio

`build_portfolio()` makes API calls for every account across every login, then aggregates:

```python
# For each client (login):
accounts = client.get_accounts()                    # List all accounts under this login
symbols = client.get_symbols(all_symbol_ids)        # Get currency metadata
positions = client.get_positions(account_number)    # Get what's held
balances = client.get_balances(account_number)      # Get cash

# Then for each position:
currency = _resolve_position_currency(pos, symbol_id, symbol, symbol_currency_map)
value_cad = market_value * usd_to_cad_rate if currency == "USD" else market_value
```

The result is a `PortfolioSummary` with two views:
- **Per-account:** Each `AccountInfo` has its own positions and cash (used for trade placement)
- **Aggregated:** `holdings["VSP.TO"]` shows total across all accounts (used for drift calculation)

### Quote enrichment

After the portfolio is built with position-reported prices, we fetch fresh bid/ask quotes:

```python
# portfolio.py
quotes = client.get_quote(symbol_ids)
for quote in quotes:
    holding.bid_price = float(quote.get("bidPrice") or 0)
    holding.ask_price = float(quote.get("askPrice") or 0)
```

This matters because sells use the **bid** (lower) and buys use the **ask** (higher) — gives conservative trade sizing.

### Transient symbol handling

`models.py` checks which configured transient symbols are actually held:

```python
# models.py
def get_transient_status(portfolio, transient_symbols):
    for symbol in transient_symbols:
        if symbol not in portfolio.holdings:
            continue  # Not held — nothing to do
        held.add(symbol)
        # Build alert for display
```

Holdings listed in `transient_symbols` count toward household value and contribute unallocated value to accuracy. The planner skips them when generating trades.

---

## Stage 4: Trade Calculation (`rebalancer.py` → `cash_deploy.py` → `fx_math.py`)

See [docs/rebalancer.md](rebalancer.md) for the full algorithm. The key entry point:

```python
trades = calculate_trades(
    portfolio,
    resolved_targets,
    usd_to_cad_rate,
    norberts_gambit_fee_cad,
    drift_trade_threshold_pct,
    transient_symbols=hidden_symbols,
    dlr_quotes=dlr_quotes,
    external_transfer_accounts=transfer_accounts,
    fixed_budget=fixed_budget,
    tactical_config=tactical_config,
    gic_account_types=gic_account_types,
    gic_min_buy_cad=gic_min_buy_cad,
)
```

The rebalancer creates a `RebalancePlanner` which maintains:
- A **TradePlan** — tracks all planned trades and projects the resulting drift
- A **CashLedger** — tracks per-account cash as trades are added

Cool pattern — the `TradePlan` caches the projected allocation snapshot and invalidates it whenever a trade is added:

```python
# rebalancer.py
def add_trade(self, trade):
    self.trades.append(trade)
    self._invalidate()  # Force recalculation of projected drifts

def _invalidate(self):
    self._netted_cache = None
    self._snapshot_cache = None
```

### Currency conversion planning (`fx_conversions.py`)

After trades are finalized, this module figures out the actual DLR share counts needed:

```python
# For each account with a USD shortfall funded by CAD surplus:
shares_needed = ceil(usd_shortfall / usd_sell_price)
shares_affordable = floor((cad_available - fee) / cad_buy_price)
dlr_shares = min(shares_needed, shares_affordable)
```

It also handles **sweep logic** — after trades, cash sitting in a currency the rebalancer can't deploy is structurally stranded, so the sweep converts it into the account's *home* currency. An account's home currencies are those in which it holds a post-trade position with a positive target; the sweep fires only when there is **exactly one** home, and converts the other currency's cash into it. This runs in both directions (leftover CAD swept into a USD home, and leftover USD swept into a CAD home). Accounts with **two** homes (genuinely mixed, positive targets on both sides) are skipped — their foreign cash is deployable same-currency by the planner, so converting here would force an unnecessary round-trip. Accounts with **zero** homes (only cash and/or target-0 wind-down positions) are also skipped, since the cash would just strand in the other currency. The sweep handles foreign cash left after same-currency and eligible cross-currency buys.

### The math layer (`fx_math.py`)

Pure functions with no side effects — conversion sizing, buying power calculations:

```python
# How much USD can you get from $60,000 CAD?
def max_usd_from_cad(cad_available, usd_to_cad_rate, fee_cad, dlr_quotes):
    usable_cad = max(0.0, cad_available - fee_cad)
    shares = floor(usable_cad / dlr_quotes.cad_buy_price)
    return shares * dlr_quotes.usd_sell_price
```

All conversions are **conservative** (worst-case pricing) so recommendations are always achievable.

### Deep Dive: The Norbert's Gambit Pipeline

Currency conversion appears in three separate stages, each with a distinct responsibility:

#### Stage 1: During Rebalancing (Conservative Estimation)

The `CashLedger.fund_buy()` and `cross_currency_buying_power()` functions estimate how much target currency you can get from source currency. This uses **conservative** DLR pricing — the ask (buy) price for the source leg and the bid (sell) price for the target leg:

```python
# "How much USD can I get from $60,000 CAD?"
usable_cad = $60,000 - $10.49 fee = $59,989.51
shares = floor($59,989.51 / $13.79)  = 4,350 DLR.TO shares  (pay ask)
usd_received = 4,350 × $10.15        = US$44,152.50          (receive bid)
```

This is intentionally pessimistic so that recommended trades are always achievable at current market prices.

#### Stage 2: Post-Rebalance Conversion Planning (`fx_conversions.py`)

After all trades are finalized, this module calculates the *exact* DLR share counts needed for each account:

```python
# Per-account logic:
net_cash = account.cash - trade_costs + trade_proceeds
if net_cash.usd < 0 and net_cash.cad > 0:
    # Need to convert CAD → USD
    shares_needed = ceil(usd_shortfall / usd_sell_price)    # Minimum shares to cover
    shares_affordable = floor((cad_surplus - fee) / cad_buy_price)  # Max we can buy
    dlr_shares = min(shares_needed, shares_affordable)
```

#### Stage 3: Sweep Logic (Same Module)

After required conversions are planned, the sweep detects leftover cash in a currency the account can't deploy and moves it into the account's home currency. Eligibility is keyed on having exactly one home currency, computed from *post-trade* positions with a positive target:

```python
# A currency is a "home" if the account holds a post-trade position in it
# with a positive target — i.e. somewhere the planner could deploy cash.
# Target-0 wind-down positions never count, and a position fully sold in the
# plan stops counting (post-trade quantity, not pre-trade).
homes = _positive_target_currency_homes(acct, trades, targets)
if len(homes) != 1:
    continue  # two homes → deployable same-currency; zero homes → nowhere to go

# home == USD, leftover CAD → sweep CAD into USD
if homes == {"USD"} and remaining_cad > fee:
    sweep_shares = floor((remaining_cad - fee) / cad_buy_price)
# home == CAD, leftover USD → sweep USD into CAD (symmetric)
```

The sweep runs in both directions and augments an existing conversion if one was already planned (same journal, no extra fee), or creates a standalone conversion if needed. Using post-trade positions is what lets it rescue the proceeds of a fully-liquidated target-0 position: once that position is sold, its currency is no longer a home, so the proceeds sweep into the real home currency instead of stranding.

#### Why Three Stages?

1. **Stage 1** needs to be fast and pessimistic — it's called inside tight loops during planning
2. **Stage 2** runs once, after trades are final — it can be exact
3. **Stage 3** is an optimization — it catches edge cases the planner couldn't handle (because the planner works with projected cash, not actual post-trade cash flows)

---

## Stage 5: Report & Display (`report_builder.py` → `history.py` → `display.py`)

### Report assembly

`build_report_data()` gathers everything the display needs:

```python
# report_builder.py
current_snapshot = build_allocation_snapshot(portfolio, targets, ...)
projected_snapshot = simulate_rebalance(portfolio, trades, targets, ...)
all_time_high = get_all_time_high(current_value=portfolio.total_value_cad)
ytd_history = get_year_to_date_history(current_value=portfolio.total_value_cad)
```

Both history functions take the **live portfolio value** directly — they don't depend on what's been written to disk yet. This was a deliberate design choice to avoid ordering bugs.

For the interactive report, `build_execution_plan()` in `report_builder.py`
groups final orders, transfers and conversions by [funding sequence](rebalancer.md#reading-the-execution-plan).
The renderer uses this grouping for section headings and order notes.
Projection and transfer tracking use the original recommendations.

The day-change percentage uses only holdings with a usable previous close. A transient candle-read failure marks that holding's change unavailable while the trade plan continues from current prices. Daily history and tactical transitions share the Vancouver date captured for the run; statement dates and regulatory holding periods retain their source calendars.

Day P&L is **not** a history function — there's no `get_daily_change`. It's computed in `display.py` (`_compute_portfolio_day_pnl`) from each holding's `prev_close_price`, which is fetched from daily candles during quote enrichment (see Stage 3). The previous close is selected as the latest candle strictly *before* the quote's own last-trade date, so weekend/holiday runs compare against the right trading session rather than the calendar day. Questrade returns candle-specific HTTP 404s for valid private-price products with no historical series (such as RBS private-credit funds); for those, the current price is used as the prior close, producing a legitimate zero Day P&L.

### History tracking (`history.py`)

Simple JSONL file, one entry per day. `value` is the latest recorded value for
that day, while `high` preserves the highest intraday value seen that day:
```json
{"date":"2026-01-15","value":1050000.00,"high":1060000.00}
```

ATH detection compares live value against the historical max daily `high`:
```python
def get_all_time_high(current_value: float) -> AllTimeHigh:
    if current_value >= historical_max:
        return AllTimeHigh(value=current_value, date=today, is_new_ath=True, ...)
    return AllTimeHigh(value=historical_max, date=historical_date, is_new_ath=False, ...)
```

The YTD chart plots daily `value` points so the latest line reflects the current
portfolio value, but its vertical scale and footer `High` use daily `high` so an
intraday peak remains visible after a later lower run.

### Planned performance history import

The [dashboard specification](dashboard-spec.md#migration-and-data-ownership)
describes the proposed import of dated account cash flows without free-text
notes, scheduled activity collection and transition to a hosted dashboard.

### Display (`display.py`)

Center the title, panels, tables and empty-state messages. Use plain centered
headings without horizontal rules. Center the summary as one block so labels
and values line up across rows.

Uses the Rich library for terminal rendering. The YTD chart is built entirely in-memory from text characters:

```python
# Build a grid of characters
grid = [[" " for _ in range(chart_width)] for _ in range(chart_height)]

# Plot each data point and fill below it
for x, point in enumerate(series):
    y = value_to_row(point.value)
    grid[y][x] = "░"

# Fill from each point down to the bottom
for y in range(first_drawn_row + 1, chart_height):
    grid[y][x] = "░"
```

The chart auto-sizes to fill the terminal and picks month-start labels that don't overlap.

---

## The `--sync` Mode

GitHub Actions runs `python main.py --sync` on a schedule. This mode:
1. Refreshes all tokens (keeps them alive even when you don't run locally)
2. Reconciles existing transfer intent using broker activities and saved external
   data, then snapshots household value including transit/source adjustments
3. Evaluates tactical regime transitions (so drawdown triggers are caught daily)
4. Resolves the final targets (FX rules + tactical adjustment) and computes the
   current **accuracy** score, which it writes to `GITHUB_OUTPUT` as `accuracy=...`
   for the workflow's **drift alerting** (the workflow opens/closes a GitHub Issue
   based on this number — the 95% threshold lives in the workflow template, not here)

Scheduled sync publishes each replacement token immediately. After sync, the workflow invokes `python -m src.state_sync` to validate and publish remaining encrypted state, including recovery after a failed run. The concurrency group serializes scheduled and manually dispatched jobs. The drift alert uses the displayed one-decimal accuracy. A separate workflow failure alert measures elapsed time since the first consecutive failure.

### Dashboard history capture

With [collection enabled](../README.md#optional-dashboard-history-collection), the
scheduled writer discovers accounts on each authenticated login before pricing
or loading external balances. It uses the existing activity client and retry
budget. Missing or duplicate account numbers prevent a household valuation.
An activity gap still permits independent valuation and drift checks and fails
the run so the workflow can signal the problem. Credential and storage failures
stop further work.

The encrypted journal records attempted intervals, including quiet accounts.
It stores changed Toronto days as complete lists, preserving repeated identical
rows and the original order. Replay accepts a day's replacement list only when
all previous occurrences remain accounted for. A disappearing or replaced row
leaves the accepted list intact and records a dispute. The next run retries
disputed and missing days, oldest first. A partial day never closes a full day.
Questrade can return trades by execution date. A trade outside the requested
posting window belongs to its own posting day. If previously recorded fills
would disappear when their execution date falls before the window, recheck
that execution date. Count overlapping occurrences once and keep unresolved
differences disputed. The supplementary read does not advance coverage.

Valuations use the planner's account totals. Each observation keeps native
positions, cash and observation times, the exchange rate, external balances,
transfer adjustments and strategy inputs. The collector saves the resolved
targets and the planner's accuracy alongside the observation. A best-effort
quote pass uses the same authenticated clients and previous-close calculation
as the console. It preserves native market values when a quote is unavailable.
Account values plus savings plus
transit less temporary source offsets must agree with the household value.
A scheduled observation alone cannot establish an intraday cash-flow valuation.

The journal is a temporary migration source for the encrypted writer. The
writer re-encrypts the complete file on save. Monitor its size during the
transition. Retire this storage path once the hosted database has imported
and verified the records and owns collection.

### SQLite handoff

The [rehearsal](../README.md#dashboard-development) uses the same Alembic
migration and importer as the persistent database path. Each broker account
has a stable internal ID and a textual account number. Reads, day revisions
and their ordered activity rows are separate so even a disputed empty day
retains the prior accepted entries. The `current_activity` view exposes
the latest accepted rows and indicates a pending dispute. Monetary fields
use decimal text. Valuations preserve the input positions, currencies,
transfer adjustments and strategy at observation time.

Each import checks that the earlier journal prefix still matches the saved
checkpoint. New observations, account mappings and the checkpoint commit in
one transaction after verification. A shorter or changed prefix, invalid
valuation or discrepancy in accepted activity aborts the transaction. The
checkpoint belongs to the scheduled journal only. Other data sources need
their own evidence and overlap checks.

### Historical performance

The private conversion supplies dated, signed CAD flows and annual balances
to `src/dashboard/closed_years.py`. Keep the original source row so two
payments on the same day can coexist. Use decimal text for amounts, including
fractions of a cent. Validate that consecutive openings and closings agree.
Compare the saved records with the input and the calculated results with the
private reference before committing. A matching replay adds nothing. A changed
source or a mismatch requires reconciliation before replacement.

Reporting accounts retain their identity across broker changes. Confirm current
broker and savings links separately. Preserve independently dated broker closing
evidence alongside the historical observations. Overlapping broker rows supply
trade evidence without generating a second contribution. Insurance has its own
flows and cash values and is excluded from the household calculation.

`src/dashboard/performance.py` aggregates money in decimal, then solves the
dated cash-flow equation numerically. Annual reports use the invested span.
Lifetime uses a 365-day annualized rate and includes dated flows before the
first available annual balance. Missing opening evidence or multiple solutions
leave the corresponding return unavailable.

---

## File Responsibilities

### Source Code (`src/`)

| File | Role |
|------|------|
| `main.py` | Orchestration — wires stages together, handles git sync |
| `questrade_client.py` | API client — auth, positions, quotes |
| `portfolio.py` | Data model + aggregation — builds unified portfolio view |
| `fx_rate.py` | Exchange rate — derives USD/CAD from DLR quotes |
| `fx_targets.py` | Dynamic targets — splits allocations by exchange rate |
| `fx_math.py` | Pure math — conversion sizing, buying power calculations |
| `fx_conversions.py` | Post-trade planning — Norbert's Gambit share counts |
| `rebalancer.py` | Trade decisions — the core algorithm |
| `fixed_income.py` | Reserves locked principal and funded certificate purchases, then budgets the remaining fixed holdings |
| `redemption.py` | Verifies acquisition lots and account-level redemption limits |
| `cash_deploy.py` | Residual cash — spends leftover cash optimally |
| `report_builder.py` | Report assembly — bundles display data |
| `display.py` | Terminal rendering — Rich tables and charts |
| `history.py` | Persistence — ATH tracking, YTD chart data |
| `activity_history.py` | Broker activity intervals, day revisions and account-level valuations |
| `models.py` | Shared types — TradeRecommendation, TransientAlert |
| `external_providers.py` | External adapter registry — parser selection by provider prefix |
| `external_accounts.py` | External settings, export/cache loading, and reported balance attachment |
| `saven_export.py` | Saven adapter — CSV normalization and transfer-row classification |
| `transfer_tracking.py` | Observations and recommendation cycles — transit/source valuation adjustments |
| `tactical.py` | Tactical deployment — drawdown-based dynamic target adjustment |
| `state_sync.py` | Scoped commits, verification of outgoing ciphertext and fast-forward publication |
| `paths.py` | File locations — private state repo discovery |
| `encrypted_state.py` | SOPS/age stream encryption and atomic ciphertext writes |

---

## Data Flow Diagram

```
settings.yaml
    │
    ▼
load_config() ─────────────────────────────────────────┐
    │                                                    │
    ├─ accounts ──▶ _connect_clients() ──▶ clients      │
    │                                         │          │
    ├─ targets ───┐                           │          │
    │             │                           ▼          │
    ├─ fx_rules ──┼──▶ resolve_targets() ──▶ resolved_targets
    │             │                                      │
    │             │          clients ──▶ get_usd_to_cad_rate()
    │             │                           │          │
    │             │                           ▼          │
    │             │    clients + rate ──▶ build_portfolio()
    │             │                           │          │
    │             │                           ▼          │
    │             │    clients ──▶ fetch_quotes_for_holdings()
    │             │                           │          │
    │             │                           ▼          │
    │             │                      portfolio       │
    │             │                           │          │
    │             └───────────────────────────┼──────────┘
    │                                         │
    ▼                                         ▼
calculate_trades(portfolio, targets, rate, ...) ──▶ trades
    │                                                  │
    ▼                                                  ▼
calculate_currency_needs(trades, accounts, ...) ──▶ conversions
    │                                                  │
    ▼                                                  ▼
build_report_data(portfolio, trades, ...) ──▶ report
    │
    ├──▶ record_value(portfolio.total_value_cad)  [write to disk]
    │
    └──▶ display_full_report(...)  [render to terminal]
```
