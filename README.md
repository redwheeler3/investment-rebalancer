# Investment Rebalancer

A Questrade portfolio rebalancer that combines accounts across multiple
Questrade logins and supported external CAD cash/savings accounts into one household portfolio.

Questrade data comes from its API. External accounts without a suitable API can
be included through dated balance exports; the current integration is **Saven
HISA via CSV**. External balances and cash in transit count toward household
valuation, history, and tactical calculations while brokerage cash stays separate.

Built as an alternative to [Passiv](https://passiv.com/), this project combines portfolio rebalancing
with a public-code/private-state model that keeps expiring Questrade tokens
refreshed for free via GitHub Actions.

For Questrade specifically, local-only usage is not enough if you want this to be
hands-off. If the app does not run often enough, the refresh tokens eventually
expire. At that point you have to go back to the Questrade website, generate new
tokens manually, and copy them back into your setup. This architecture avoids
that recurring manual recovery step.

This project uses a simple pattern that works well for Questrade and can be
adapted to other token-based API workflows:

- keep the **code public**
- keep the **live state private and encrypted**
- let **GitHub Actions refresh and persist the state for free**

In practice, that means the public repo contains the app, docs, and templates,
while a separate private repo holds the mutable state: encrypted tokens,
plaintext editable target config, and encrypted app-managed data. The app reads
that private state through one explicit environment variable,
`REBALANCER_STATE_DIR`, so local runs and GitHub Actions both operate against the
same source of truth.

> TL;DR: Keep code public and reusable while SOPS/age protects broker
> credentials and app-managed financial state in the automated private state repo.

---

## Why use this?

Rebalancing keeps your portfolio aligned with the plan you chose on purpose. As
markets move, some assets grow faster than others, new cash accumulates, and your
actual allocation drifts. Left alone, that drift can quietly change your risk
level — for example, leaving you with more equity exposure, sector concentration,
or currency exposure than you intended.

Rebalancing also adds discipline. Instead of chasing whatever has recently done
well, you systematically trim assets that have become overweight and add to
assets that are underweight. In other words, it nudges you toward the classic
"sell high, buy low" behaviour while keeping the focus on your target allocation.

This project is for DIY investors who want to keep control of their own trades
without rebuilding a spreadsheet every time the portfolio drifts. It turns the
mechanical work into a repeatable report: measure the whole household portfolio,
compare it to your targets, identify what is overweight or underweight, and show
specific whole-share trades you can review before placing orders.

You still define the target allocation, drift threshold, account setup, and
tactical rules. The app handles the allocation math, account constraints,
CAD/USD planning, and Questrade-specific workflow details.

---

## Features

- **Unified Portfolio View** — Aggregates all accounts into one portfolio view
- **External Account Tracking** — Uses registered statement adapters and dated encrypted balance caches for supported institutions
- **Cash in Transit** — Reconciles recommended transfers between the broker and external account while keeping actual buying power separate
- **Long positions only** — A broker position with negative open quantity stops the run before history, tactical evaluation, or trade recommendations. Household history uses the Vancouver calendar date in both local and scheduled runs.
- **Fail-Closed Account Loading** — Stops before portfolio evaluation if any configured Questrade account is unavailable
- **Target Allocation Tracking** — Compares holdings against configurable targets
- **Accuracy Score** — Single percentage showing how close the portfolio is to target
- **Trade placement** — Share buys use accounts that hold the security. Manual GIC buys use eligible account types, including when a term has no current holdings.
- **Currency Handling** — Detects USD/CAD conversion needs and flags Norbert's Gambit status
- **Transient symbols** — List temporary holdings in `transient_symbols` to exclude them from recommended trades.
- **Untargeted holdings** — Tradable holdings outside the resolved targets have a 0% target. Locked certificates retain their broker value and cannot fund sales.
- **Projected Accuracy** — Shows expected accuracy after recommended trades
- **Whole-Share Trading** — Sizes share orders at the bid for sells and the ask for buys. GIC instructions specify a CAD amount.
- **Iterative Algorithm** — Runs up to ten sell, buy, and cash-deployment rounds per planning attempt, stopping when a round produces no changes
- **Configurable Drift Trade Threshold** — Suppresses small starter share trades
- **Tolerance-Aware Status Display** — Marks symbols as `OK`, `OVER`, or `UNDER`
- **Conservative FX Funding** — Uses conservative DLR bid/ask math for Norbert's Gambit sizing
- **Tactical Defensive Deployment** — Drawdown-based regime system that deploys fixed-income assets into equities during market drops and rebuilds on recovery
- **Drift & Token Alerting** — GitHub Issues created automatically when displayed accuracy is ≤95% or sync fails for more than 48 hours, auto-closed on recovery (the app emits the accuracy score; the thresholds and issue logic live in the `portfolio_sync.yml` workflow template, where you can tune them)
- **Automatic Portfolio Sync** — Designed to run with GitHub Actions from a private state repo

---

## Rebalancing rules

The rebalancer is intentionally opinionated. The current planner is built around
these portfolio rules:

1. **Treat all accounts as one household portfolio**
   - Drift is measured at the total-portfolio level, not per account.

2. **Sell overweight positions and buy underweight positions**
   - The planner starts with symbols whose drift is materially away from target.

3. **Use a drift threshold to avoid tiny starter trades**
   - The configured `drift_trade_threshold_pct` is used to decide whether a
     symbol is overweight or underweight enough to begin trading.
   - This threshold is mainly a trade-suppression rule, not a hard law of the
     portfolio.

4. **Minimize free cash whenever practical**
   - The planner deploys useful account-level cash even when no symbol is far
     enough from target to start a normal rebalance.
   - This can include buying a symbol that is merely the best eligible holding
     in an account, even if it is no longer globally underweight.

5. **Place buys in eligible accounts**
   - Buy shares in accounts that already hold the symbol.
   - For a GIC term, use the household deficit and the funding available in each configured account type.

6. **Prefer same-currency deployment before cross-currency deployment**
   - If an account has useful same-currency buys available, those come before a
     CAD/USD conversion.
   - Cross-currency funding is still used when needed, with conservative
     Norbert's Gambit math.

7. **Allow account-constrained cash deployment, then clean up globally (cascade routing)**
   - If cash lands in an account that can only productively buy a limited set of
     existing holdings, the planner may fully deploy that cash there first.
   - If that creates excess exposure at the household level, the planner can
     later sell that excess from another account where the proceeds can be used
     for more useful underweight buys.
   - To make this deliberate rather than accidental, the "best available" fallback
     ranks candidates by a **cascade score** — how much underweight drift the buy
     could unlock in *other* accounts that hold the same symbol. Buying a
     high-cascade symbol intentionally overshoots so a later round can sell it from
     a needier account, routing the cash to where it actually closes a gap. The
     mirror image applies to sells: an account is only sold from if it can
     productively use the proceeds (a "productive account" — one with an underweight
     alternative, or a better cascade conduit than the symbol being sold).

8. **Avoid obviously wasteful churn**
   - The planner tries to avoid creating trade patterns that simply undo each
     other without improving drift or reducing idle cash.

9. **Use whole-share, real-side pricing**
   - Sells use bid pricing.
   - Buys use ask pricing.
   - Share trades are sized in whole units.

10. **Treat unknown symbols as implicit 0% targets**
    - Ordinary holdings outside the resolved targets can be sold when the proceeds are useful. Redemption restrictions still apply.

11. **Respect transient/excluded symbols**
    - Holdings listed in `transient_symbols` remain in household value and are excluded from trade recommendations.

This rule set is meant to reflect the practical objective of the project:

- improve household drift toward target,
- keep idle cash low,
- respect account-level holding constraints,
- and make the trade plan realistic for manual execution.

---

## Sample output

This fictional household converts existing TFSA cash before buying VTI.
The Margin account sale funds a transfer to Saven after trading.

```
╔═══════════════════════════════════════════╗
                               ║ PORTFOLIO REBALANCER  —  2026-05-01 15:30 ║
                               ╚═══════════════════════════════════════════╝

                      Accuracy Score:   81.0%  →  100.0%
                      Portfolio Value:  $100,010.00  ▲ +$75.00 (+0.1%)
                      All-Time High:    $101,000.00  ▼ -$990.00 (-1.0%)  (2026-04-21)

                                        Year-to-Date Portfolio Value
 ╭────────────────────────────────────────────────────────────────────────────────────────────────────────╮
 │ $101.0K |                                                                                   ░░░░░░     │
 │         |                                                                               ░░░░░░░░░░░░░░ │
 │         |                                                                         ░░░░░░░░░░░░░░░░░░░░ │
 │         |                                                                    ░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │  $97.5K |                                             ░░░░░░░░░░░░░     ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │         |                       ░░░░                ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │         |      ░░░░          ░░░░░░░░░░░░░░░     ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │         |   ░░░░░░░░░       ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │         |░░░░░░░░░░░░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │  $94.0K |░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
 │         +------------------------+--------------------+-----------------------+----------------------+ │
 │          Jan 01               Feb 01               Mar 01                  Apr 01               May 01 │
 │                                                                                                        │
 │ Latest $100,010.00                                                                                     │
 │ Low $94,000.00                                                                                         │
 │ High $101,000.00                                                                                       │
 ╰────────────────────────────────────────────────────────────────────────────────────────────────────────╯

                                             Portfolio Holdings
         ╭────────────────────┬────────┬────────────────┬─────────────┬───────────────────────────╮
         │ Symbol             │ Shares │          Price │ Value (CAD) │ Priced holdings P&L (CAD) │
         ├────────────────────┼────────┼────────────────┼─────────────┼───────────────────────────┤
         │ VCN.TO             │    500 │         $50.00 │  $25,000.00 │         ▲ +$75.00 (+0.3%) │
         │ VTI                │    100 │      US$250.00 │  $35,000.00 │         ▲ +$70.00 (+0.2%) │
         │ ZAG.TO             │  1,400 │         $15.00 │  $21,000.00 │         ▼ -$70.00 (-0.3%) │
         ├────────────────────┼────────┼────────────────┼─────────────┼───────────────────────────┤
         │ Cash CAD           │        │                │  $14,010.00 │                           │
         ├────────────────────┼────────┼────────────────┼─────────────┼───────────────────────────┤
         │ Saven HISA (…2223) │        │                │   $5,000.00 │                           │
         ├────────────────────┼────────┼────────────────┼─────────────┼───────────────────────────┤
         │ Total              │        │ USD/CAD 1.4000 │ $100,010.00 │         ▲ +$75.00 (+0.1%) │
         ╰────────────────────┴────────┴────────────────┴─────────────┴───────────────────────────╯

                                              Account Summary
      ╭─────────┬────────┬──────────┬───────────────────┬────────────┬──────────┬────────────────────╮
      │ Account │ Type   │ Number   │ Total Value (CAD) │   Cash CAD │ Cash USD │     Positions      │
      ├─────────┼────────┼──────────┼───────────────────┼────────────┼──────────┼────────────────────┤
      │ Alice   │ TFSA   │ 12345678 │        $49,010.00 │ $14,010.00 │  US$0.00 │      1 (VTI)       │
      │ Bob     │ Margin │ 34567890 │        $46,000.00 │      $0.00 │  US$0.00 │ 2 (VCN.TO, ZAG.TO) │
      ├─────────┼────────┼──────────┼───────────────────┼────────────┼──────────┼────────────────────┤
      │ Saven   │ HISA   │ …2223    │         $5,000.00 │            │          │                    │
      ├─────────┼────────┼──────────┼───────────────────┼────────────┼──────────┼────────────────────┤
      │ Total   │        │          │       $100,010.00 │ $14,010.00 │  US$0.00 │     $81,000.00     │
      ╰─────────┴────────┴──────────┴───────────────────┴────────────┴──────────┴────────────────────╯

                                        Current vs Target Allocation
                         ╭───────────────┬──────────┬───────────┬────────┬────────╮
                         │ Symbol        │ Target % │ Current % │  Drift │ Status │
                         ├───────────────┼──────────┼───────────┼────────┼────────┤
                         │ ZAG.TO        │    16.0% │     21.0% │  +5.0% │  OVER  │
                         │ VCN.TO        │    25.0% │     25.0% │  -0.0% │   OK   │
                         │ SAVEN:...2223 │    10.0% │      5.0% │  -5.0% │ UNDER  │
                         │ VTI           │    49.0% │     35.0% │ -14.0% │ UNDER  │
                         ├───────────────┼──────────┼───────────┼────────┼────────┤
                         │ CAD           │     0.0% │     14.0% │ +14.0% │  OVER  │
                         │ USD           │     0.0% │      0.0% │  +0.0% │   OK   │
                         ╰───────────────┴──────────┴───────────┴────────┴────────╯

                                               Before Trading
                                  Currency Conversions (Norbert's Gambit)
 ╭───────────────────────┬────────────┬────────┬────────┬───────────┬────────────────────────────────────╮
 │ Account               │ Direction  │ Buy    │ Shares │ DLR Price │                   Amount incl. fee │
 ├───────────────────────┼────────────┼────────┼────────┼───────────┼────────────────────────────────────┤
 │ Alice TFSA (12345678) │ CAD -> USD │ DLR.TO │   1000 │    $14.00 │ $14,010.00 CAD -> US$10,000.00 USD │
 ╰───────────────────────┴────────────┴────────┴────────┴───────────┴────────────────────────────────────╯

                                             Recommended Trades
       ╭────────┬────────┬─────┬───────────┬──────────────┬───────────────────────┬─────────────────╮
       │ Symbol │ Action │ Qty │     Price │   Est. Value │ Account               │ Note            │
       ├────────┼────────┼─────┼───────────┼──────────────┼───────────────────────┼─────────────────┤
       │ VTI    │  BUY   │  40 │ US$250.00 │ US$10,000.00 │ Alice TFSA (12345678) │ Underweight buy │
       │        │        │     │           │              │                       │ After FX        │
       ├────────┼────────┼─────┼───────────┼──────────────┼───────────────────────┼─────────────────┤
       │ ZAG.TO │  SELL  │ 333 │    $15.00 │    $4,995.00 │ Bob Margin (34567890) │ Funding sell    │
       ╰────────┴────────┴─────┴───────────┴──────────────┴───────────────────────┴─────────────────╯

                                               After Trading
                                              Saven Transfers
                   ╭─────────────────────────────────────────────┬────────────┬─────────╮
                   │ Direction                                   │ Amount CAD │ Status  │
                   ├─────────────────────────────────────────────┼────────────┼─────────┤
                   │ Bob Margin (34567890) -> Saven HISA (…2223) │  $4,995.00 │ Planned │
                   ╰─────────────────────────────────────────────┴────────────┴─────────╯

                                    Projected Allocation (After Trades)
                        ╭───────────────┬──────────┬─────────────┬───────┬────────╮
                        │ Symbol        │ Target % │ Projected % │ Drift │ Status │
                        ├───────────────┼──────────┼─────────────┼───────┼────────┤
                        │ ZAG.TO        │    16.0% │       16.0% │ +0.0% │   OK   │
                        │ VTI           │    49.0% │       49.0% │ +0.0% │   OK   │
                        │ VCN.TO        │    25.0% │       25.0% │ +0.0% │   OK   │
                        │ SAVEN:...2223 │    10.0% │       10.0% │ -0.0% │   OK   │
                        ├───────────────┼──────────┼─────────────┼───────┼────────┤
                        │ CAD           │     0.0% │        0.0% │ +0.0% │   OK   │
                        │ USD           │     0.0% │        0.0% │ +0.0% │   OK   │
                        ╰───────────────┴──────────┴─────────────┴───────┴────────╯

  ✓ Pushed updated private state to remote
```

The report shows your current drift, recommends specific trades to bring the
portfolio back toward target, and sizes any required Norbert's Gambit currency
conversions with DLR share counts.

---

## Why Norbert's Gambit is part of this workflow

Norbert's Gambit is a common Canadian DIY investing technique for converting
CAD to USD, or USD to CAD, by buying an interlisted security in one currency,
journaling it to the other currency side of the account, and selling it there.
For Questrade users, the usual instrument is `DLR.TO` / `DLR.U.TO`.

The reason to use it is cost. Standard broker FX conversions often hide the cost
inside the exchange-rate spread; at roughly 1.5%, converting $10,000 costs about
$150 before you have invested a dollar. On Questrade, Norbert's Gambit is slower
and more manual, but with current zero-commission stock/ETF trading its visible
cost may be closer to the flat journaling fee plus the DLR bid/ask spread — often
roughly $10-$20 on a $10,000 conversion, depending on taxes, fees, and execution.

This project does not execute the gambit for you, but it does model the planning
around it:

- detecting when cross-currency funding is needed
- sizing the conversion conservatively with DLR bid/ask pricing
- accounting for the configured gambit fee in the recommendation
- letting you list the conversion instruments in `transient_symbols` while the gambit is in flight

That keeps the rebalance plan realistic without pretending that the conversion is
instant or free.

---

## Architecture

The model is easiest to understand when you look at both repos together:

```text
Public repo: investment-rebalancer/
├── config/
│   └── settings.example.yaml
├── data/
│   ├── portfolio_history.example.jsonl
│   ├── tactical_state.example.json
│   └── fx_targets_state.example.json
├── tokens/
│   └── token.example.json
├── templates/
│   └── private-state-repo/
│       ├── cleanup-runs.yml
│       ├── portfolio_sync.yml
│       └── sops.example.yaml
├── src/
├── main.py
└── requirements.txt

Private repo: investment-rebalancer-state/
├── .sops.yaml
├── .github/
│   └── workflows/
│       ├── cleanup-runs.yml
│       └── portfolio_sync.yml
├── config/
│   └── settings.yaml
├── data/
│   ├── portfolio_history.jsonl  (SOPS-encrypted)
│   ├── tactical_state.json       (SOPS-encrypted; created on first regime change)
│   ├── fx_targets_state.json     (SOPS-encrypted; created on first FX target resolution)
│   ├── <adapter-cache>.json      (SOPS-encrypted; filename selected by the adapter)
│   └── transfer_tracking.json    (SOPS-encrypted; created when Saven tracking starts)
└── tokens/
    ├── primary_token.json       (SOPS-encrypted)
    └── secondary_token.json     (SOPS-encrypted)
```

The public repo contains code, docs, examples, and workflow templates.
The private repo contains the live state the app reads through
`REBALANCER_STATE_DIR`.

### Source modules

| File | Purpose |
|------|---------|
| `main.py` | CLI entry point — loads config, connects clients, orchestrates the run |
| `src/portfolio.py` | Data model (positions, accounts, holdings), allocation math, and trade projection |
| `src/rebalancer.py` | Core decision engine — decides what to trade and which accounts to use |
| `src/fixed_income.py` | Reserves locked principal and funded GIC buys within the tactical fixed-income budget |
| `src/redemption.py` | Determines eligible redemption units from verified broker activity |
| `src/cash_deploy.py` | Residual cash deployment — builds buy trades from leftover cash |
| `src/models.py` | Shared trade, transfer, transfer-progress, and alert data types |
| `src/saven_export.py` | Saven-specific CSV parser returning common external balances and ledger rows |
| `src/external_accounts.py` | External settings, shared loading/cache persistence, labels, and Questrade endpoint selection |
| `src/external_providers.py` | External statement-adapter registration and provider-ID selection |
| `src/transfer_tracking.py` | Provider-independent transfer evidence, recommendation caps, and transit valuation |
| `src/fx_math.py` | Currency conversion math (Norbert's Gambit sizing, cross-currency capacity) |
| `src/fx_rate.py` | Live USD/CAD rate fetching and DLR quote retrieval |
| `src/fx_conversions.py` | Post-rebalance DLR trade planning (Norbert's Gambit execution) |
| `src/fx_targets.py` | Resolves FX-based target allocation rules from config |
| `src/report_builder.py` | Assembles all report data (trades, projections, history) for display |
| `src/display.py` | Terminal rendering with Rich (tables, charts, formatting) |
| `src/history.py` | Portfolio value history — ATH tracking and YTD chart data (day P&L is computed in `display.py` from previous-close prices) |
| `src/activity_history.py` | Posted activities, coverage and account valuations for the dashboard handoff |
| `src/encrypted_state.py` | In-memory SOPS/age decryption and atomic ciphertext persistence |
| `src/tactical.py` | Tactical defensive deployment — drawdown-based dynamic target adjustment |
| `src/questrade_client.py` | Questrade API client (OAuth token rotation, positions, quotes) |
| `src/paths.py` | Resolves private state repo paths from `REBALANCER_STATE_DIR` |

---

## Quick start

### 1. Clone the public code repo

```bash
git clone https://github.com/<you>/investment-rebalancer.git
cd investment-rebalancer
```

### 2. Install dependencies and encryption tools

```bash
python -m pip install -r requirements.txt
```

On Windows, install the maintained SOPS and age packages with WinGet:

```powershell
winget install --id SecretsOPerationS.SOPS --exact
winget install --id FiloSottile.age --exact
```

On macOS, or Linux with Homebrew installed:

```bash
brew install sops age
```

For other platforms, use the official [SOPS](https://github.com/getsops/sops/releases)
and [age](https://github.com/FiloSottile/age/releases) release packages. Make
sure `sops` and `age-keygen` are available on `PATH`:

```bash
sops --version
age-keygen --version
```

Do not use `pip install sops`: that package is the obsolete, unmaintained Python
implementation rather than the current SOPS CLI. SOPS encrypts the tokens and
every app-managed file under `data/`; age provides the local identity used to
decrypt them.

### 3. Create a private state repo

Create a separate private repository anywhere on your machine, for example:

```text
C:\Users\you\Documents\investment-rebalancer-state
```

or on macOS:

```text
/Users/you/Documents/investment-rebalancer-state
```

Create this structure inside it:

```text
investment-rebalancer-state/
├── .sops.yaml
├── config/
├── data/
└── tokens/
```

If you plan to use the GitHub Actions automation described below, you will also
add this later in the private repo:

```text
.github/
└── workflows/
```

### 4. Configure SOPS/age

Generate one age identity outside both repositories. SOPS uses its standard age
key location by default:

- Windows: `%AppData%\sops\age\keys.txt`
- macOS/Linux: the `sops/age/keys.txt` file under your user configuration directory

For example:

```bash
age-keygen -o /path/outside/both/repos/keys.txt
age-keygen -y /path/outside/both/repos/keys.txt
```

The second command prints the public recipient, which begins with `age1`. Copy
`templates/private-state-repo/sops.example.yaml` to `.sops.yaml` in the private
state repo and replace `REPLACE_WITH_YOUR_AGE_RECIPIENT` with that recipient.
Back up the private identity in a password manager; losing it makes the encrypted
state unrecoverable. If the key is not in SOPS's standard location, set
`SOPS_AGE_KEY_FILE` to its path.

### 5. Add your private settings

Copy the public example file:

- `config/settings.example.yaml` from this repo
- into `config/settings.yaml` in your private state repo

Replace the sample accounts and weights with your own. The example enables Saven tracking. To use it, configure the matching statement account and broker route, then import your first export locally. To omit it, remove the sample Saven target and account entry and redistribute its fixed-income weight.

The same file also defines which Questrade logins to connect to. Instead of
hardcoding household-specific names or corporate labels in the public code,
the app now reads account definitions from private config.

Example shape:

```yaml
accounts:
  - owner_name: Primary
    token_file: primary_token.json
  - owner_name: Secondary
    token_file: secondary_token.json
    account_type_display_overrides:
      Corporation: HoldingCo
```

- `owner_name` is the label shown in reports
- `token_file` is the filename under `tokens/`
- `account_type_display_overrides` is optional and lets you relabel specific
  Questrade `clientAccountType` values for display purposes

If Questrade reports `clientAccountType: Corporation` for one of those logins,
you can map it to any display label you want, such as `HoldingCo`.

### 6. Add your encrypted Questrade token files

Create token files in the private repo:

```text
tokens/primary_token.json
tokens/secondary_token.json
```

The decrypted content of each file has this shape:

```json
{
  "refresh_token": "YOUR_QUESTRADE_REFRESH_TOKEN"
}
```

You can use `tokens/token.example.json` in this repo as a template, but encrypt
each populated file before committing it:

```bash
sops --config .sops.yaml encrypt --in-place tokens/primary_token.json
```

After encryption, the refresh-token value must appear as an `ENC[...]` value and
the file must contain a `sops` metadata object. Never commit the plaintext form.

### 7. Optional: import existing app-managed state

If you want all-time high / daily change / YTD reporting immediately, create:

```text
data/portfolio_history.jsonl
```

If the file doesn't exist yet, the app creates it as SOPS ciphertext when it
first records a value. Because JSONL is a sequence of JSON objects rather than
one JSON document, encrypt existing plaintext JSONL as a byte-for-byte binary
payload before committing it:

```bash
sops --config .sops.yaml encrypt --input-type binary --output-type binary \
  --in-place data/portfolio_history.jsonl
```

The app also creates `data/tactical_state.json` and
`data/fx_targets_state.json` as SOPS ciphertext when those features first need
them. If either file already exists as plaintext, encrypt it before cutover:

```bash
sops --config .sops.yaml encrypt --in-place data/tactical_state.json
sops --config .sops.yaml encrypt --in-place data/fx_targets_state.json
```

### 8. Set `REBALANCER_STATE_DIR`

Point the environment variable at the root of your private state repo.

#### Windows

In **Command Prompt**:

```cmd
setx REBALANCER_STATE_DIR "C:\Users\you\Documents\investment-rebalancer-state"
```

Then close and reopen your terminal or VS Code.

#### macOS / Linux

Add this to your shell profile such as `~/.zshrc` or `~/.bashrc`:

```bash
export REBALANCER_STATE_DIR="/Users/you/Documents/investment-rebalancer-state"
```

Then close and reopen your terminal.

### 9. Run the rebalancer

Once the environment variable is set, your normal command stays simple:

```bash
python main.py
```

---

## Private repo GitHub Actions setup

For automation, the app supports a `--sync` mode that refreshes all token files,
publishes each replacement token immediately, and snapshots portfolio value. The workflow publishes remaining encrypted state at the end.

This repo includes **workflow template files** you can copy into your private
state repo:

```text
templates/private-state-repo/portfolio_sync.yml
templates/private-state-repo/cleanup-runs.yml
templates/private-state-repo/sops.example.yaml
```

Copy them into your private repo at:

```text
investment-rebalancer-state/
└── .github/
    └── workflows/
        ├── portfolio_sync.yml
        └── cleanup-runs.yml
```

Copy `sops.example.yaml` to `.sops.yaml`, replace its placeholder with your age
recipient, and add the complete age private identity as a private-repository
Actions secret named `SOPS_AGE_KEY`. Only the steps that read and publish encrypted state receive this secret.

Before using `portfolio_sync.yml`, open the copied file and replace:

```text
<PUBLIC_REPO_OWNER>/<PUBLIC_REPO_NAME>
```

with the actual GitHub owner/name of this public code repository, for example:

```text
redwheeler3/investment-rebalancer
```

What each workflow is for:

- `portfolio_sync.yml` — a template for the private repo's main sync workflow;
  after you replace the public repo owner/name, it can run on a schedule or
  manually, refresh tokens, snapshot portfolio value/history, and commit any
  updated private-state files back to the private repo
- `cleanup-runs.yml` — a template for a small maintenance workflow that runs
  monthly to delete old GitHub Actions workflow runs so the private repo's
  Actions history stays tidy

### How the private workflow works

1. Checks out the private state repo
2. Checks out this public code repo into a sibling folder
3. Installs a checksum-verified, pinned SOPS binary
4. Configures Git identity and sets `REBALANCER_STATE_DIR` for the sync.
5. Validates managed paths and SOPS ciphertext and tests each token's encryption recipient before rotation.
6. After each exchange (including a 401 refresh), saves, commits and pushes just that encrypted token before continuing.
7. Runs a final encrypted-state sync even after a processing failure. Each outgoing commit is checked before a fast-forward push. Unrelated staged settings stay staged.

The job still reports failure after preserving any valid rotated token, allowing
the existing alerting to run. The workflow also serializes overlapping scheduled or manually dispatched runs so
two jobs cannot race to consume the same single-use Questrade refresh token.

This gives you automated token refresh without storing live credentials in the
public repo or plaintext credentials and financial state in the private repo.

### Optional dashboard history collection

To collect before the [dashboard handoff](docs/dashboard-spec.md#retiring-the-private-state-repository),
add `--collect-since YYYY-MM-DD` to the **existing private workflow's** `python main.py --sync`
command. Use the first Toronto date that needs coverage. Keep the same date on
subsequent runs. The collector always rereads the most recent 30 calendar days
for late postings, even when the requested start is more recent.

This option makes live account requests using the scheduled job's authenticated
clients. Keep one scheduler. Local dashboard development uses offline snapshots.
Without the option the job continues its normal portfolio sync.

The job writes `data/dashboard_history.jsonl` as SOPS binary ciphertext in the
private state repository. Keep the final publication step enabled on successful
and failed runs. Confirm both collection and publication before relying on
coverage. See [collection behaviour](docs/architecture.md#dashboard-history-capture).

### Dashboard development

The dashboard uses SQLite, SQLAlchemy and Alembic. The scheduled collector
uses the console dependencies only. To set up the complete test environment
from the repo root on Windows, run these commands.

~~~powershell
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements-dashboard.txt
./test.ps1
~~~

The tests use synthetic data. The optional SOPS integration tests require
`RUN_SOPS_INTEGRATION=1`, `SOPS_EXECUTABLE` and `AGE_KEYGEN_EXECUTABLE`.
They generate disposable keys. On other platforms use the same requirements
with your virtual environment and run `python -m pytest tests`.

**Run the browser demo** with `./dev.ps1 -Demo` or
`python -m src.dashboard.web --demo`. Open [localhost:8010](http://localhost:8010).
The demo seeds a fresh in-memory database with fictional records. It cannot
load a private snapshot. Stop the server with Ctrl+C before switching modes.

Overview shows the latest saved positions, cash, day changes and portfolio
value. Inspect the chart, switch to YTD or select an account. Daily ranges
depend on recorded values for that scope. A current-year comparison is
provisional and can be unavailable while cash flows need reconciliation.
Performance and Transactions cover verified closed years. Switch between
XIRR and TWR, and select an annual bar to **See flows**. The Performance CSV uses the selected
method and account. Transactions opens with **All activity**, combining verified
Tracker flows with other Questrade records. Open **All activity** to choose
one or more activity types, then apply them together. For example, combine
dividends and reinvestments and select a security to see its history.
**Export CSV** follows the activity types, account, security and year filters.
The database retains original broker postings for reconciliation. Trades use the execution
date and retain settlement separately. Broker amounts stay in their original
currency until verified historical CAD rates are available.
**Settings → System health** shows broker export dates and counts separately
from recorded collection attempts and gaps. Transactions flags only gaps
within the selected account and period.
Household accounts always exports the full household at the displayed valuation date. The demo includes
fictional benchmarks. See the [differences from the mockup](docs/dashboard-spec.md#differences-between-the-snapshot-build-and-the-mockup)
for the limits of the private snapshot and features still in development.

**Private local view (Windows).** Create a Google OAuth web client for
this dashboard. Register `http://localhost:8010/auth/google/callback`
as an authorized redirect URI. The same client can also have the exact
HTTPS callback for your production host. Keep the downloaded JSON outside
the repository and stop the demo before setup.

Run `./dev.ps1 -SetupGoogle <path-to-client-json>` once. Open
[localhost:8010](http://localhost:8010), choose your Google account and
verify the identity shown in PowerShell before typing `yes`. Setup has
no access to reports. It refuses to replace an existing sign-in configuration.
After setup, run `./dev.ps1` and sign in at the same address. The local
server binds to loopback and requires the verified snapshot.

Keep these two files in `%LOCALAPPDATA%\investment-rebalancer`, outside Git.

- `performance.sqlite.dpapi` contains the verified history and saved valuations protected
  for the current Windows user. The private converter produces it after
  checking the approved source and replaying the conversion. It opens in
  memory. The dashboard never reads broker tokens or runs scheduled jobs.
- `google.json` is a private JSON object with three string fields,
  `client_id`, `client_secret` and `subject`. Setup saves the dashboard client's
  credentials and the authorized user's verified Google OpenID Connect
  [subject ID](https://developers.google.com/identity/openid-connect/openid-connect#obtainuserinfo).
  Restrict access to your Windows account. Never commit this file.

Sign-in grants access only to that subject. The local server keeps revocable
sessions in memory. Restarting it signs out the local browser. The hosted
dashboard and live reporting cutover are separate milestones.

**Private handoff rehearsal.** With a current private checkout, SOPS access
and `REBALANCER_STATE_DIR` configured, run the following command.

~~~powershell
./.venv/Scripts/python.exe -B -m src.dashboard.import_history
~~~

This reads the encrypted journal, migrates a fresh in-memory database, imports
and verifies each accepted activity, then repeats the import. Only aggregate
counts are printed. It leaves no database file and never requests a broker
token, updates the journal or changes the scheduler. The rehearsal verifies
the supplied journal. An uncovered interval or dispute still needs resolution.

---

## Tactical defensive deployment

The optional tactical system pairs a static baseline fixed/equity split with a
drawdown-based deployment plan. You choose the baseline split yourself (a common
starting point is a "120-minus-age" heuristic, but the app doesn't compute it from
your age — `baseline_fixed_pct` is just a number you set). The reason to use it is
to make defensive assets part of a predefined bear-market plan instead of an ad hoc
decision made while markets are falling.

With the example configuration below, the baseline portfolio holds 80% equities
and 20% fixed income. When the market drops, fixed-income assets are deployed into
equities at predefined thresholds. On recovery, the fixed position is rebuilt.

### How it works

The system maintains a **Reference High** — the peak portfolio value used as
the anchor for all drawdown calculations. At baseline, this tracks the ATH
naturally. When deployment first triggers, the Reference High freezes and stays
fixed until the portfolio recovers back to baseline.

**Deployment thresholds** (going down from Reference High):

| Drawdown | Fixed | Equity | Regime |
|----------|-------|--------|--------|
| 0% (baseline) | 20% | 80% | Baseline |
| -10% | 15% | 85% | Level 1 |
| -20% | 10% | 90% | Level 2 |
| -30% | 5% | 95% | Level 3 |

**Recovery thresholds** (on the way back up):

| Recovery to | Fixed | Equity | Returns to |
|-------------|-------|--------|------------|
| -15% from reference | 10% | 90% | Level 2 |
| -5% from reference | 15% | 85% | Level 1 |
| +5% above reference | 20% | 80% | Baseline |

The different thresholds on the way down vs. up (hysteresis) prevent whipsawing
near boundaries.

The fixed allocation is split by `fixed_composition`, and when fixed income is
reduced, equity targets scale up proportionally. Regime state is stored in
`data/tactical_state.json` in the private state repo, and `--sync` mode evaluates
transitions so scheduled runs can catch threshold crossings.

### Configuration

Add a `tactical_deployment` section to `config/settings.yaml`:

```yaml
tactical_deployment:
  baseline_fixed_pct: 20.0
  fixed_composition:
    ZMMK.TO: 50.0
    XSH.TO: 25.0
    XIGS.TO: 25.0
  deploy_thresholds:
    - { drawdown_pct: -10.0, fixed_pct: 15.0 }
    - { drawdown_pct: -20.0, fixed_pct: 10.0 }
    - { drawdown_pct: -30.0, fixed_pct: 5.0 }
  recovery_thresholds:
    - { drawdown_pct: -15.0, fixed_pct: 10.0 }
    - { drawdown_pct: -5.0, fixed_pct: 15.0 }
    - { drawdown_pct: 5.0, fixed_pct: 20.0 }
```

Symbols listed in `fixed_composition` should **not** also appear in the static
`targets` — they are managed exclusively by the tactical system.

---

## FX-derived target allocations

Rather than hardcoding a fixed split between a USD-listed ETF and its CAD-hedged
twin (say `IVV` and `XSP.TO`), you can configure a **total** allocation for that
exposure and let the current USD/CAD exchange rate decide the split:

- When USD is expensive (rate near the top of the band), more of the allocation
  goes to the CAD-hedged fund — no conversion needed.
- When USD is cheap (rate near the bottom), more goes to the USD fund — you're
  buying US exposure at a relative discount.
- In between, the split blends linearly across the band.

### Configuration

Add an `fx_target_rules` section to `config/settings.yaml`:

```yaml
fx_target_rules:
  usd_equity_split:
    total_target_pct: 20.0      # combined allocation across both funds
    usd_symbol: IVV             # the USD-listed fund
    cad_symbol: XSP.TO          # the CAD-hedged fund
    min_usd_to_cad_rate: 1.0    # bottom of the rate band (all USD below this)
    max_usd_to_cad_rate: 1.5    # top of the rate band (all CAD above this)
    target_rounding_step: 1     # resolved targets snap to whole percentage points
```

The CAD fraction is `(clamped_rate − min) / (max − min)`, applied to
`total_target_pct`; the remainder goes to the USD symbol. The rate is clamped to
the band, so outside `[min, max]` the split pins to one extreme.

The two managed symbols must **not** also appear in the static `targets` (the
resolver raises if they do), since `fx_target_rules` owns them.

### Sticky rounding

To avoid the split oscillating by a percentage point every run as the rate
wobbles near a rounding boundary, resolved targets are **sticky**: the value only
moves once the raw (unrounded) calculation has traveled a full `target_rounding_step`
away from the last resolved value. The last resolved CAD target per rule is
persisted to `data/fx_targets_state.json` so stickiness carries across runs.

---

## GIC purchases

For guaranteed investment certificates (GICs), set original-term targets such as `GIC:2Y` and `GIC:5Y` in `tactical_deployment.fixed_composition`. Their weights are percentages of fixed income. Two top-level settings govern purchases:

```yaml
gic_account_types: [RRSP, SRRSP]
gic_min_buy_cad: 5000
```

For example, a funded CAD $7,250 two-year purchase appears in **Recommended Trades** as `BUY GIC:2Y`, with the amount and destination account. The minimum applies to each order. Select the issuer and verify the available rate and settled cash before ordering. Existing certificates keep their broker symbols in Portfolio Holdings and count toward their original terms for allocation. [Locked certificates](docs/rebalancer.md#locked-certificates)

## External accounts without API access

A target such as `SAVEN:<account-number>` selects a registered statement adapter.
The adapter owns the institution's format and returns common CAD balances and
ledger evidence. Loading, transit, valuation, planning, and rendering use that
common data. Questrade remains the native broker; this is not a brokerage-plugin
interface.

Account names/types and the linked Questrade account are explicit settings:

```yaml
external_accounts:
  "SAVEN:0001112223":
    display_name: Saven
    account_type: HISA
    questrade_account:
      owner_name: Secondary
      account_type: Margin
```

Target membership enables tracking. Names/types control console nomenclature;
the identifier prefix chooses the parser. Saven CSV is the current production
adapter. Adding another institution means an adapter/registration and settings,
with no institution-specific changes to the planner.

Displayed recommendations supply intent for new posted transfers. Transit is
capped at the original recommendation; actual balances remain uncapped, including
bank top-ups. Actual broker cash stays separate from transit/projected funding.
There is no manual start/pause flag.

**Run locally and let private state sync before initiating the first transfer.**
The first observation baselines old activity. Keep the external target and route
configured until its balance is zero and its transfers are settled.

See the [external account guide](docs/external-accounts.md) for setup, imports,
transit rules, saved state, and transfer statuses. The
[Saven adapter section](docs/external-accounts.md#saven-statement-adapter) describes its specific export format. Keep real
identifiers and financial state in the private repo.

## Configuration

Your real configuration lives in `config/settings.yaml` in the private state
repo. Use `config/settings.example.yaml` in this public repo as the starting
point.

Key fields:

- Brokerage CAD and USD cash always target zero. Omit both keys from settings. External savings accounts have their own targets.
- `targets` — static target allocations (should sum to ~100% with FX and tactical rules)
- `accounts` — token filenames, display labels, and optional account-type overrides
- `fx_target_rules` — exchange-rate-driven target logic (see [FX-derived target allocations](#fx-derived-target-allocations))
- `tactical_deployment` — drawdown-based regime system for fixed/equity split (optional)
- `transient_symbols` — symbols to exclude temporarily from trading
- `norberts_gambit_fee_cad` — estimated fee used in conversion suggestions
- `drift_trade_threshold_pct` — minimum drift for ordinary starter share trades
- `gic_account_types` and `gic_min_buy_cad` — eligible account types and minimum CAD amount per GIC purchase
- `redemption_holding_months` — minimum holding period or `never` for restricted broker symbols

The planner checks holdings against the combined static, FX-derived, and tactical targets. Recognized GICs are automatically locked, including terms with a zero target.

---

## Security notes

- Never commit live Questrade tokens to the public repo
- Commit token files and every app-managed file under `data/` only as SOPS ciphertext
- Keep the age private identity outside both repositories and back it up securely
- Store the CI identity only in the private repo's `SOPS_AGE_KEY` Actions secret
- Keep your editable `settings.yaml` plaintext in the private state repo
- Validate all `tokens/` and `data/` files before any automated commit
- Workflow Actions are pinned to immutable commit SHAs

---

## Troubleshooting

### `REBALANCER_STATE_DIR is not set`

Set the environment variable and restart your terminal.

### `Private state repo is missing required directory 'tokens/'`

Create the expected folder structure in your private state repo:

```text
config/
data/
tokens/
```

### `Missing config file .../config/settings.yaml`

Copy `config/settings.example.yaml` from this repo into your private state repo as `config/settings.yaml`.

### A workflow rotated a token but could not push it

Open the failed Portfolio Sync run in the **private state repository**. If the run provides an `encrypted-token-recovery-<run>-<attempt>` artifact, download it within three days. It contains the SOPS-encrypted replacement for the affected login. Check the final publication step, remote token history, and any later successful rotations first. If the final retry succeeded or a later run published a newer token, keep the remote copy.

If the remote token is still the predecessor, start from current private `main`, restore the recovered file under its original name in `tokens/`, and run `python -m src.encrypted_state` from the code checkout with the private state directory configured. Commit only that ciphertext file and fast-forward push it before another broker run. If the copies conflict and their order is unclear, regenerate the broker credential. An artifact upload failure requires manual recovery.

### Questrade rejects the saved refresh token (HTTP 400)

Check private `main` and the failed Portfolio Sync run for a more recent encrypted
token. If no usable replacement was saved, sign in to Questrade and choose **New
manual authorization** under **API Centre → Personal applications** for each
affected login. Update its configured encrypted token file, publish the change to
private `main`, and run `python main.py` to verify both connections.

### Local run worked but push failed

Your tokens may have rotated locally without being pushed upstream. Push the private state repo manually before running from another machine or waiting for GitHub Actions. Every configured encrypted token must already be tracked and published on the private repository’s main branch.

---

## Accuracy score

The accuracy score is calculated as:

```text
Accuracy = 100% - (sum of absolute drifts / 2)
```

Holdings listed in `transient_symbols` count as unallocated value in the accuracy
score. Moving cash into one of those holdings at the same market value leaves
the score unchanged.

- **100%** = perfectly balanced
- **>95%** = green, very close to target
- **90-95%** = yellow, rebalance recommended
- **<90%** = red, rebalance is urgent

---

## License

This project is licensed under the **Apache License 2.0**. See [LICENSE](LICENSE).
