# Household investment dashboard

**Draft for review** · [Open the interactive mockup locally](dashboard-mockup.html) · [Current architecture](architecture.md)

A household should be able to close the year, check returns and review a rebalance without maintaining a second ledger in Excel. Opening the app should answer three questions. How much do we have, how much did our investments earn, and what needs attention?

## Decisions so far

- The browser becomes the only user interface. Retire the interactive console completely after verifying parity. Keep unattended sync and operational logs.
- Preserve the figures, actionable alerts and conditional sections of the [rebalancer report](../src/display.py). Keep the complete plan together and order actions by what funds them.
- Host the dashboard on Fly.io for access from home, work and mobile. Collection must continue with the home computer off and nobody signed in.
- Use Google sign-in exclusively with a private allowlist. No email links, codes, passwords or public registration.
- Require Google sign-in for local development too. Use isolated copies of production financial data for private testing and synthetic fixtures for public tests and demos. Only production connects to live Questrade after cutover.
- Use Overview, Performance, Rebalance, Transactions and Capital gains. Keep Settings separate in the same navigation. Overview doubles as the daily market view. Automatic updates need no refresh buttons.
- Migrate the household's existing records once, retaining dated cash flows and valuations without deposit or withdrawal notes. Support repeatable imports of standard Questrade Excel exports for any household.
- Keep one compact life insurance card under Overview, separate from household investments. A cash-only update is sufficient. No insurance page or checklist.
- These are design requirements. The current system still uses the console. Defaults below are proposals until reviewed.

## A normal visit

Open the dashboard over HTTPS and sign in with Google. Show the last successful snapshot immediately, with a quiet updating indicator while new data arrives. Display separate timestamps for positions, quotes, account activity, savings and insurance. Distinguish when a request succeeded from when the underlying data was effective. An annual policy statement can be months old without a warning. A failed refresh leaves the last good view dated and disables stale trade instructions.

Upload a savings CSV through the authenticated browser when available. Validate its account and continuity before replacing cached evidence, then discard the upload. Recompute affected views automatically.

| View | Main question | What the user can do |
| --- | --- | --- |
| Overview | What do we own and how are we doing? | See portfolio value, daily change, YTD and lifetime performance, growth and drawdown. Sort holdings, inspect intraday charts, balances and accounts, or open a plan or outstanding task. |
| Performance | What did we earn? | Switch between personal and portfolio returns for the household or an account. Compare household portfolio returns with the baseline and the market. Inspect annual return bars and the dated flows behind a result. Keep Annual reconciliation visible at the bottom. |
| Rebalance | What should I do next? | Compare weights with targets, review restrictions and pending activity, then follow the plan from initial funding through trades and any remaining transfers. Inspect the projected result. |
| Transactions | Is the record complete? | Select activity types, account, security and year. Flag relevant gaps, trace posted amounts and upload savings statements. Transaction rows are read-only. |
| Capital gains | What did this taxpayer realize? | Review non-registered dispositions, inspect the cost calculation for each sale and export the supporting records. |
| Settings | How is this household managed? | All approved users can configure connections, import history, manage portfolio rules and Google users and monitor service health. |

Use CAD for reported totals. Show native currency, rate and effective date on drill-down. Pair charts with accessible numbers, visible dates and keyboard controls. Keep account and period context when drilling down and returning. Use individual annual points before daily history begins. Never invent daily observations, missing year-end balances, or zero returns. Show balance drawdown separately from investment return. A withdrawal can reduce the balance.

Use a shared 44 px minimum height for buttons, file pickers, selectors and text, date and number fields on desktop and mobile. Centre labels vertically. Align form actions with the fields beside them, keeping related actions together when they wrap. Allow extra height for larger text and multiline controls. Interactive chart bars retain their chart height.

Keep the account selectors at the same height on Overview, Performance and Capital gains. Align them with the page heading on wide screens and directly below it on narrow screens. Place supporting text below the controls.

Show the focus outline while choosing a dropdown option. Clear it when the value changes, keeping keyboard focus in place so Tab continues to the next control. Restore the outline when the user reopens or returns to the dropdown.

Use the same type scale across screens. Set body text at 15 px (14 px on phones), controls and table values at 14 px, and supporting notes, chart labels and compact controls at 13 px. Reserve 12 px for short tags and space-constrained hints. Use 16 px subheadings and 19 px section headings. Give the main chart title and rebalance headline 22 px. Page titles and headline metrics scale with the screen.

### Automatic refresh and Questrade limits

Use these starting intervals. They are application choices and can be tuned from observed response headers, latency and quote entitlements.

| Trigger | Work |
| --- | --- |
| Authenticated open, reload or return to a visible tab | Serve saved data immediately. Automatically request a portfolio refresh if the last complete snapshot is at least 60 seconds old or missing. Check quote freshness separately. Revisiting saved history within the app reads local data. |
| Overview visible during market hours | Check prices every 30 seconds for markets with confirmed real-time access. Default to five minutes for unconfirmed or delayed markets. Batch symbol IDs, cache previous closes by trading session, and reuse intraday observations for mini charts. Recheck positions and cash every five minutes. |
| Hidden tab or closed market | Stop periodic browser checks. On return, check elapsed time once. Allow a final close update and on-open account checks. Never replay missed quote ticks. |
| Enter Rebalance | Join any running portfolio update. Check balances and positions against the 60-second window, obtain fresh pricing and required funding evidence, then compute one plan from a consistent snapshot. Show timestamps and delayed or missing quotes. Do not silently replace instructions during review. If inputs change, mark the old plan stale and present the new plan separately. |
| Scheduled sync | Keep both daily runs independent of browser use. Always perform due activity coverage checks, recovery, history, tactical evaluation and alerts. A recent price or positions update cannot satisfy a scheduled collection. |

Coordinate requests on the server across accounts, tabs and devices. For each login and kind of work, join a compatible in-flight request. After it finishes, recheck freshness under the same lock. Start only the work still missing. Use completion times for successful checks, with separate retry deadlines on failure. A flurry of reloads must not keep restarting a failed call. Do not refresh OAuth on every page visit. Retain the existing single-use credential safeguards.

Opening Overview can update displayed quotes and portfolio data. Keep indicative values separate from the planner's valuation. Price polling, scrolling, opening a tab and downloading exports cannot record tactical highs, change regimes or create transfer intent. Scheduled valuation and deliberate plan review retain their existing responsibilities. Background updates preserve selections and unsaved edits.

[Questrade's published rate limits](https://www.questrade.com/api/documentation/rate-limiting) are **30 requests per second and 30,000 per hour** for account calls, and **20 per second and 15,000 per hour** for market data. Enforce both windows centrally across interactive and scheduled traffic, including retries and per-symbol candle reads. Pace bursts below the caps and prioritize account collection over chart fills. The published table does not explicitly list activities. Budget those conservatively with account calls and monitor the actual response headers. Do not assume separate allowances per tab, device or login.

Read `X-RateLimit-Remaining` and `X-RateLimit-Reset` (Unix time) on limited responses. On exhaustion or HTTP 429 pause the affected requests until reset, respect a longer `Retry-After` and schedule one retry. Use bounded backoff if headers are absent. Defer work beyond the existing retry budget and show the last successful timestamp. An exhausted quota never warrants token rotation.

The [quote endpoint](https://www.questrade.com/api/documentation/rest-operations/market-calls/markets-quotes-id) accepts multiple symbol IDs. One batch every 30 seconds is 120 requests per hour before any other calls. This is a request estimate, not a guarantee of real-time prices. A separate per-market snap quote allowance can run out. Check each quote's `delay` flag, label delayed prices, and slow affected markets. Do not infer real-time entitlement from one timely quote. The published endpoint does not specify a numerical snap allowance.

### Navigation and data access

Overview and Rebalance are separate destinations using the same portfolio snapshot. Overview shows holdings and [Household accounts](dashboard-mockup.html#accounts), followed by a separate life insurance card in household view. Its allocation summary gives a brief reason to open Rebalance, including pending work when no trade is available. Keep routine activity status beside the snapshot date and direct coverage issues to Settings → System health.

Rebalance opens at the plan summary. Keep current vs target allocation, every applicable follow-up, recommended trades and projected allocation together on that page. Keep the holdings and account tables on Overview. Returning to Overview preserves the selected chart range. Opening the overview summary alone never records transfer intent.

Offer CSV exports for transactions, annual performance, account valuations and capital gains. Match the scope of the table being exported. Household accounts always exports all included accounts and any separate transfer adjustments. Include currency, effective dates, provenance and coverage status where applicable. Keep numeric amounts machine-readable and preserve identifiers and signs. Treat imported text as untrusted when generating spreadsheet-compatible exports.

The offline mockup uses fictional data. Open [Overview](dashboard-mockup.html), [Capital gains](dashboard-mockup.html#tax), [Settings](dashboard-mockup.html#settings) or [a missed collection](dashboard-mockup.html?example=gap#transactions). Compare [sending money to Saven](dashboard-mockup.html#rebalance) with [withdrawing from Saven and converting sale proceeds](dashboard-mockup.html?example=incoming#rebalance). Other examples show [pending settlement](dashboard-mockup.html?example=waiting#rebalance) and [within tolerance](dashboard-mockup.html?example=quiet#rebalance). Use the sample token and fictional Saven CSV. Only [Import history](dashboard-mockup.html#imports) can also inspect original Questrade exports locally. The mockup makes no broker calls, has no authentication and resets on reload.

For review, try [first-time setup](dashboard-mockup.html#setup), [portfolio rules](dashboard-mockup.html#rules), [Google users](dashboard-mockup.html#users) and [monitoring](dashboard-mockup.html#health). In [Transactions](dashboard-mockup.html#transactions), choose **Buys** and **Sells** together and select **All years**. Open a taxable sale to see its calculation. In [Capital gains](dashboard-mockup.html#tax), the 2025 corporate example has ten sales across seven securities. Expand ALDR to see a purchase between two sales, MAPL for a reinvestment and return of capital, or BAY.U for a full disposal in USD. Select 2026 for a realized loss.

### Accounts and first use

The unit of deployment is one private household. Keep this a self-hostable Questrade application. The public repository contains code, schema migrations, a sample configuration, an offline demo, deployment and recovery instructions, and synthetic tests. No personal account IDs, addresses, provider credentials, owner names, lot history or statement contents belong there. Collaborators who clone the repo supply their own infrastructure, identity registration and financial data. A shared multi-tenant service and support for arbitrary brokers are outside the first release.

**Setup for a new household**

1. Deploy a blank instance with a persistent database. Configure the host, timezone, Google client, pre-authorized administrator identity, encryption key and separate backup destination using private deployment settings. Provide a documented example for Fly and an isolated demo path without credentials. Deny access until the first administrator is configured.
2. Connect one or more broker logins. Discover accounts using [Questrade account listing](../src/questrade_client.py). Confirm an account directory with owner, display label, provider, account number, registration, tax owner, currency support and household inclusion. A corporate account under a personal login can have a different tax owner.
3. Choose optional savings and insurance features. For each savings adapter confirm its account and linked broker endpoint. Use the existing validation rules for distinct routes. Name the insurance card and store dated values and payments only when enabled. Omit absent features completely.
4. Collect posted activity even before trading rules are configured. Import optional historical records and verify opening balances, units and tax costs. No sample target or strategy is active by default. Enable recommendations after validation and an initial complete valuation. Unresolved tax history blocks the affected tax results independently.
5. Verify scheduled collection, alert delivery and a restore from an encrypted backup. Show the first-run steps only until the household is ready. Existing users can revisit individual settings.

**Account selection.** Default to Household, covering all included investment accounts, external savings and transit adjustments exactly once. Exclude the separate insurance policy. The only other choices on Overview, Performance and Transactions are individual accounts. Group options by owner. Show owner, type and full number on Overview and Performance. Use the account display name throughout Transactions, including filters and any gap notice. Type-ahead and direct links from Household accounts keep a dozen accounts manageable on mobile and desktop. Preserve the selection between these views and their drill-downs. Keep identifiers out of logs, links and alerts. Always key reports by a stable internal account ID. Never merge two accounts because their display names match.

**One Overview layout.** Selecting an account updates the summary metrics, growth chart, flow markers, returns, high and drawdown, account mix and sortable holdings in place. Changing the account dropdown keeps it at the same position in the viewport on Overview, Performance and Transactions. Use that account’s own units, prices, currency balances, dated flows and observed history. Preserve the chart period and custom dates. Keep the same scope on Performance and Transactions, including their exports. A savings account shows statement dates and cash.

**Household accounts** stays household-wide. Keep every account, household total, cash and positions totals and any separate transfer adjustments visible in the same order. Highlight the selected row and expose the selection to assistive technology. Selecting an account row switches the filter. Selecting **Household total** clears it. Both actions scroll the Portfolio overview title and account selector into view just below the top of the viewport, leaving the site header above the visible area. Update the selector without focusing it. For keyboard activation, move focus to the heading so Tab reaches the selector next. Keep the Saven upload link independent and leave adjustment rows unselectable. On phones keep each account's owner, type, full number and value visible together.

Targets apply to the household. In a single account, replace the household accuracy card with that account’s mix of positions and cash plus links to Performance and Transactions. Keep insurance and separate in-transit adjustments on Household. Switching back restores the household rollup. Changing the selector must never recalculate the trade plan against just one account.

Show the scope beside each report. Rebalance remains household-wide and identifies the account on each action. Capital gains uses the eligible subset described below. A discovered account stays pending until mapped. If a known account disappears or appears under two logins, flag it without duplicating or silently zeroing balances. Preserve closed accounts and their transactions in historical periods.

### Entering financial records

Keep data entry next to its financial context. **Transactions** owns [Saven statement imports](dashboard-mockup.html#savenImport) with shortcuts from the savings balance, its freshness date and any transfer awaiting an export. **Overview** owns the separate insurance values and payments. **Settings** manages provider connections and account mappings. It links to these forms without creating duplicate editors.

1. An administrator selects a Saven transaction CSV. Display the cached balance and last transaction date before upload. For multiple configured accounts, match and display the destination explicitly. A PDF, incorrect account or malformed file leaves existing records untouched.
2. Validate the upload server-side with the [Saven parser](../src/saven_export.py), [external balance checks](../src/external_accounts.py) and [transfer ledger](../src/transfer_tracking.py). Enforce format, encoding, file-size and row-count bounds. Treat names, timestamps, CSV text and MIME types as untrusted. Keep uploads out of public storage and logs. Discard input bytes after parsing. Follow the [OWASP upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html).
3. Match the statement account, newest-first dates, adjacent balance changes and overlap with the prior snapshot. Derive direction from balances. Treat the oldest transaction as an opening anchor if its direction cannot be proven. Reject older or discontinuous history and report the missing date range. Duplicate files and overlapping rows must not create a second entry, new observation date or duplicate interest.
4. Show a preview with last activity, old and new balance, new entries, interest, remaining transit and any outside top-up. Commit once on import, rechecking the snapshot revision. Save the normalized records, source hash, balance and transfer evidence atomically. A statement proving receipt completes the matched transfer automatically. No separate receipt confirmation.
5. Recalculate affected accounts, performance and plan freshness. A matched receipt replaces transit dollar for dollar. Interest changes investment gain, and outside money changes net contributions. Never show recommendations from the previous snapshot as current. Keep a dated import history and source revisions.

### Correcting mistakes

Keep corrections beside the original action. Before a destructive change, identify the record, show the effect and offer Cancel. Undo creates a new revision linked to the original, with the actor, time and affected records. Preserve prior versions privately. Check for concurrent changes, apply the correction and dependent calculations atomically, and leave the current version intact on failure. Never restore a whole database to undo one entry.

| Action | Recovery |
| --- | --- |
| Insurance payment or value | Offer **Undo** after adding, editing or deleting. Keep payment and valuation history separate. Restore the affected entry without disturbing later unrelated changes. |
| Saven statement | Offer **Undo import** beside the latest import. Preview the prior balance, interest, outside contributions, transit and any receipt adjustment. Rebuild from the previous verified statement and subsequent independent broker evidence. Keep actual transfers intact. Recheck the plan before showing further instructions. |
| Questrade history | Remove files freely before committing. From a saved verification report, preview reversing a batch. Withdraw only its evidence. Keep independently supported events, including later API postings. Recalculate observations, coverage, returns and affected tax years. Flag reopened reports and preserve earlier exports as historical revisions. |
| Portfolio rules | Review and restore a previous version through the existing rule history. |
| Broker activity, access and credentials | Keep transactions read-only. Reconcile later source revisions. Restore access through explicit approval and replace credentials through authorization. Undo must never reactivate a session or reuse an old token. |

If a later statement, mapping or conflicting correction depends on the entry, show the dependency and require a verified replacement or a preview of the full affected change. Preserve unrelated imports and do not recreate completed transfer instructions. The offline mockup supports insurance undo and one simulated Saven import at a time. Questrade inspection is read-only, so clearing a batch discards only the preview.

### Settings and access

[Settings](dashboard-mockup.html#settings) is available to every approved user. Check active membership on every protected server endpoint. Keep Google dashboard users, brokerage logins and legal taxpayers distinct.

| Area | Controls |
| --- | --- |
| Connections | Connect or reauthorize each Questrade login, confirm discovered accounts, edit mappings, enable optional providers and select the linked savings account. Show connection health and last successful read. |
| [Import history](#questrade-history) | Inspect Questrade exports, verify dates and mappings, compare with existing records and retain verification reports. Link here from setup and Transactions. |
| [Portfolio rules](#portfolio-rules) | Edit one household strategy, inspect the resulting weights and review changes before saving. |
| Users | Add a Google identity, approve full household access, inspect pending or active access, revoke sessions and remove access. |
| System health | Inspect last attempt and last success separately for sync, statement import, account coverage, credential persistence, monitoring, backup and restore tests. Show notification delivery history and allow a private test alert. |

**Broker credentials.** Follow [Questrade manual authorization](https://www.questrade.com/api/documentation/getting-started). Provide a masked, write-only paste field per login. Keep file-based credential imports out of the initial design. Require recent administrator authentication, TLS, origin and CSRF checks. Never send an existing broker token back to the page. Clear the field immediately after submission or cancellation. Exclude secrets from URLs to the dashboard, analytics, error payloads, logs and audit entries.

Serialize replacement against live and scheduled reads. Persist the rotated candidate securely before verifying the returned account list. Keep it isolated until identity and mappings match. A mismatch, expired token, interrupted exchange or failed persistence must be visible to administrators and block affected reads. Never silently attach another person's accounts, assume the old token remains valid, or retry an ambiguous exchange. Keep recovery instructions available even when all broker connections fail.

**Configuration.** Stage a versioned draft with a before/after comparison, resulting target total, projected current drift and effect on recommendations. Validate the whole configuration, including resolved FX/tactical targets and referenced accounts. A preview cannot move cash, create transfer intent or advance tactical state. Require explicit Apply, reject concurrent edits, retain the prior version and actor, and invalidate any affected plan. Reverting creates a new revision. Keep keys and scheduler credentials outside the browser.

**Google users.** Every approved household member is a full administrator. No role selector. Before adding someone, state that access includes all personal and corporate data, exports, configuration, broker connections and managing other users. A dashboard login does not grant brokerage order execution.

An administrator enters a pending Google email. After verified sign-in, an existing administrator confirms the identity and approves access bound to the Google subject ID. Pending identities cannot see the household. Revocation invalidates active sessions immediately. Prevent removal of the last active administrator. Require recent authentication for sensitive changes. Never export operational secrets.

### Portfolio growth

Make the chart the focal point of Overview. On wide screens give it about three quarters of the row. Keep allocation accuracy or the selected account's mix in the narrower column with the all-time high and drawdown beneath. Use the supporting text size for the allocation description. Stack these details below a full-width chart on smaller screens. Keep the period controls alongside the chart title when they fit, and wrap them as a group otherwise.

Fit the vertical scale to **both lines in the selected account and period**, including Lifetime. Round the bounds out to readable ticks. Include the intermediate values at cash-flow steps and any high reported for the period. Allow space around a flat series. Zero appears when the range calls for it. Leave the area under the lines unfilled so the lower axis limit carries no implication of zero.

Lifetime compares portfolio value with cumulative net contributions since inception. The gap shows lifetime investment gain or loss. Label each year-end point with its year and the latest point in the current year **YTD**. Keep YTD visible on narrow screens.

Offer 1M, 3M, YTD, 1Y, 3Y, 5Y, 10Y, Lifetime and Custom. For each bounded period, use the opening valuation and subsequent net external flows as in YTD. Show the dates and resolution actually available. Leave unsupported periods unavailable and explain missing boundary values. Keep Overview on personal return (XIRR) regardless of the method selected on [Performance](#performance-and-benchmarks).

YTD starts both lines at the January 1 opening balance before any transactions that day. Plot actual portfolio value against **Jan 1 balance + deposits − withdrawals** on one CAD scale fitted to the year. Step the second line on each dated external flow. Exclude reconciled Saven principal from household net flows. For Questrade accounts, sum signed flows on their recorded dates. The signed difference at each observation is the investment gain or loss so far this year. If the opening valuation is missing, flag it and withhold the comparison.

For example, both lines start at $350,000. A $5,000 deposit lifts both to $355,000 with zero investment gain. If the portfolio then reaches $360,000, the gap shows a $5,000 YTD gain. A subsequent $2,000 withdrawal lowers the lines to $358,000 and $353,000 respectively and leaves the gain unchanged.

In every range, inspecting any point by pointer, touch or keyboard shows its full valuation date (month, day and year) and both exact values. Keep axis labels compact. Distinguish the January 1 opening balance from that day's closing value. In YTD, retain the latest value, the low of recorded daily values and the highest recorded intraday value. Show YTD net flows and gain separately. Retain the dated all-time high and drawdown in dollars and percent in either view.

### Report content and order

Show all applicable rows on their respective pages. Reuse the planner's results, including its configured tolerance and cash restrictions. Compare each section against the same console input before retiring the renderer.

| Section | Required detail |
| --- | --- |
| Overview summary | Selected CAD value, day P&L and percentage, peak and drawdown. Show accuracy for Household and position weights for an individual account. Link to the plan when tactical deployment is active. |
| Portfolio holdings | Symbol, quantity, native price, CAD value and day P&L in CAD and percent. Distinguish unavailable prices from zero change. Include CAD and USD cash, exchange rate, external balances, transit, offsets and totals. |
| Household accounts | Owner, type, full account number, total CAD value, native CAD and USD cash, position count and symbols. Show savings evidence dates and adjustments separately. Reconcile to household holdings without treating savings as available brokerage cash. |
| Rebalance summary | Plan status, current accuracy and projected accuracy when available. During active tactical deployment show the regime, equity/fixed split, reference high and date, drawdown and next recovery/deployment thresholds. |
| Current vs target allocation | Per-symbol weights, target, signed drift in percentage points, status and comparison bar. Preserve cash rows, GIC grouping, zero targets and the treatment of excluded holdings. |
| Temporary holdings | Show excluded symbol, quantity, account and reason even when there is no new conversion. |
| Currency conversions | For each Norbert's Gambit show account, direction, DLR symbol, quantity, price, source and destination amounts including the fee. |
| Saven transfers | Show route, CAD amount and status including planned, in transit, sent awaiting activity, received or awaiting export. Never repeat principal already in motion. |
| Redemption eligibility | Follow the [console report](../src/display.py). Identify each holding by account and symbol. Show eligible versus held units, next eligibility date and suggested mature units or the reason a sale is blocked. Use the configured symbol and holding period without assuming a fund name. Exclude unposted proceeds from buying power automatically. |
| Recommended trades | Group by account within each step, sells before buys. Include symbol, action, quantity, native price, estimate and funding dependency. Preserve manual GIC amounts. Say explicitly when there are no orders. |
| Projected allocation | Follow the final planned action with projected weights, targets, drift, status and accuracy when a projection exists. Include transfers and conversion fees once. State which actions the projection assumes. |

Hide empty follow-up sections. A blocked redemption or transfer in progress can appear even with no executable trades. Show the reason in the affected row. Reserve warnings for specific conditions that change what the user needs to do. Omit routine reminders and explanations of rules the planner already enforces. A collection alert must never hide a separate funding or redemption issue.

### When to act

Use the final plan to determine timing per account and currency. A section heading groups related work. Only the named dependent operation has to wait. For example, a pending Margin deposit does not hold up an RRSP sale.

| Stage | What belongs here |
| --- | --- |
| Status and reviews | Separate redemption reviews, restrictions and movements already in progress from new instructions. Show remaining dependencies without asking the user to repeat a transfer or conversion. |
| Before trading | Withdraw from Saven to Questrade. Convert available cash needed for a purchase. Identify which purchase awaits the deposit or converted funds. |
| Recommended trades | Show sales and buys. When a sale funds a conversion needed for a buy, insert the conversion between the sale and the dependent buy. Keep a single orders table when no intermediate step is needed. |
| After trading | Convert leftover cash or proceeds destined for savings, then send CAD from Questrade to Saven when available for withdrawal. Put outbound deposits here even if cash is already on hand. |
| Projected allocation | Show the result of the entire plan. When there is no after-trading step, this immediately follows the orders. |

If there are transfers or conversions but no share or GIC orders, use **Funding and transfers** for new instructions and keep the no-trades message. Omit empty timing sections.

The [FX calculation](../src/fx_conversions.py) sizes one net conversion per account from [projected cash movements](../src/fx_math.py). Direction alone cannot establish timing. Reserve cash for planned purchases and fees, then check whether the source currency is available now or depends on a receipt or sale. If a conversion funds both a buy and a final sweep, show it once after its sources are available and before the first dependent use. Label downstream actions with the dependency. If timing cannot be established, flag the affected amount for review. Never infer available funds from a projection.

### Following a plan across days

**Question answered on return:** What actually changed, what is still pending and which actions are now funded? Keep this on Rebalance. The [conversion and savings walkthrough](dashboard-mockup.html?example=waiting#rebalance) uses five fictional snapshots. **Next snapshot** advances the demonstration only. The hosted dashboard advances on evidence, without completion checkboxes or a refresh button. Also try [broker receipt before a savings export](dashboard-mockup.html?example=received#rebalance).

#### Evidence and refresh

- Keep a versioned record of the last displayed plan, its source snapshot, intended account, instrument, currency direction, principal or quantity, and the balances and holdings already present. Preserve existing transfer intent across days and revised plans. Showing an instruction supplies context, never proof of execution. Repeated views cannot start a second cycle.
- On the next due sync or authenticated visit, reconcile observed positions, cash by currency, recent executions, posted activities and savings statements. Check open orders before suggesting a repeat. Fetch recent evidence for **all accounts with outstanding work**, even if they have no linked savings account. Refresh positions and balances again when reads straddle an execution. A successful activity request does not establish that every recent transaction has posted.
- [Questrade executions](https://www.questrade.com/api/documentation/rest-operations/account-calls/accounts-id-executions) and [posted activities](https://www.questrade.com/api/documentation/rest-operations/account-calls/accounts-id-activities) are separate evidence. Use execution IDs to suppress duplicate fills. Match postings by account, broker trade day, security, side and cumulative quantity, accounting for fees. One posting may cover multiple executions. Replace provisional evidence with the confirmed row, retaining its audit link. Never add an execution and the corresponding activity as two trades. There is no assumed posting deadline.
- Compare the last plan with the refreshed portfolio. Recalculate the remaining orders from current holdings, prices, available cash and rules. Preserve the earlier plan for comparison. Show the specific dependency beside a blocked buy. Keep unrelated accounts usable when the portfolio snapshot is complete. Uncertain settlement, missing evidence or a conflicting open order prevents repeating an affected instruction. Do not infer a completed trade from a cash delta alone.
- Use the actual broker balance once. Record unposted movements as provisional and expose their source. Keep ambiguous activity out of final performance and tax reporting until resolved. Corrections to historical reporting never trigger a strategic action. Explicit partial-fill tracking and per-order progress bars are deferred. An open or partially filled order still blocks a duplicate order. Reassess after cancellation or completion.

#### Saven, in either direction

Reuse [the existing ledger](../src/transfer_tracking.py) and [CAD cash reconciliation](../src/broker_cash.py). Subtract trade executions, fees and other known activity before attributing residual CAD movement. Preserve the opening discrepancy, overlapping reads, transfer cap, evidence across midnight and late postings from prior cycles. Only infer a movement in the direction of an existing recommendation on its linked account. The attribution is provisional because an unrelated payment in that direction can look identical.

| Observed evidence | What the user sees | Effect on the household |
| --- | --- | --- |
| Debit inferred before the withdrawal posts | Sent · awaiting activity | Add only the capped unreceived amount in transit. Keep it outside buying power. |
| Posting confirms the debit | In transit | Confirm the same principal. Never request it again. |
| Savings statement proves receipt | Clear the matched amount automatically | Replace transit with the actual balance. A bank top-up is an external contribution. |
| Savings export shows a withdrawal first | In transit to broker | Preserve value until broker receipt. Delay purchases that depend on it. |
| Broker cash arrives before the withdrawal export | Received · awaiting export, with an upload link | Use the real cash and deduct the stale savings amount once. Remove that deduction when the export catches up. |

Follow the existing [partial transfer and top-up rules](external-accounts.md#recognizing-transfers). For a $10,000 recommendation with $6,000 sent and $4,000 received, show $2,000 in transit and at most $4,000 still to send. If cash is already spent when first observed, account for the executions before inferring the receipt. Do not require a manual acknowledgement when the evidence reconciles.

#### Norbert’s Gambit

Track a single conversion per account and direction using the intended pair and changes relative to the pre-plan position. Preserve the generic temporary-holdings rules for other symbols. Never assume that every DLR holding is part of this plan. Mirror the steps for USD to CAD.

| Evidence | Remaining work |
| --- | --- |
| A new source holding matches the planned conversion | Show the purchase once, even while activity is pending. Assume the user submitted the journal immediately upon purchase. Show **Journal requested (assumed)** and suppress duplicate buys and journal prompts. This is a household workflow assumption, never a broker confirmation or an instruction to submit a request automatically. |
| Only the source listing is visible | Keep waiting for the destination listing. A later purchase posting confirms the same purchase. Reserve [Questrade Request History](https://www.questrade.com/learning/stocks-etfs/journaling-shares) for investigating exceptions. |
| Corresponding units switch listings | Show destination units. Confirm availability and check outstanding orders before identifying the sale as actionable. Count principal once during the switch. No new contribution or share purchase is inferred from the journal. |
| Sell execution appears | Show sale detected. Do not add estimated proceeds to brokerage cash. Wait for actual availability in the destination currency. |
| Destination cash is available | Reprice and resize the dependent purchase. A withdrawal to savings requires withdrawable CAD, which can differ from trading buying power. |
| Dependent purchase is observed | Remove the completed order and show the reason. The subsequent activity posting finalizes the same transaction. |

A different quantity, unrelated holding, disappearance without matching evidence or uncertain currency adjustment stays unresolved. Never assume a journal completed after a fixed number of days. Distinguish an unavailable valuation from a real loss. Do not overwrite history or evaluate a new tactical level from a known incomplete snapshot.


## Portfolio rules

Open [Settings → Portfolio rules](dashboard-mockup.html#rules). Use one household draft. Keep the baseline allocation and its total visible above the editor. Each section has an editable body and a short summary when collapsed. The target preview sits alongside the form on desktop, with jump links between the form and preview on narrow screens. Use full account labels wherever a configured account appears.

SQLite holds the versioned portfolio configuration. New households set up their rules directly in Settings. The hosted dashboard has no YAML viewer, editor, import, export or runtime dependency for configuration. Only the [one-time private conversion](#one-time-private-conversion) reads the console settings file.

### What each section owns

| Section | Editable configuration | Expected behaviour |
| --- | --- | --- |
| Household targets | `targets`, each pair's `total_target_pct`, and `tactical_deployment.baseline_fixed_pct` | Show each direct holding, each FX pair once, and one fixed-income group. Together they allocate 100% of the household. Allow additions, edits, zero targets and removal. Keep cash CAD and USD at zero. |
| Exchange-rate splits | `fx_target_rules` keyed by rule name, with `usd_symbol`, `cad_symbol`, `min_usd_to_cad_rate`, `max_usd_to_cad_rate` and `target_rounding_step` | Show the raw CAD weight and both rounded fund targets before tactical scaling. Each pair has **Edit total** and **Remove pair**. Removing a pair here or in Household targets removes only that pair from the draft, even if incomplete. |
| Fixed income | `tactical_deployment.fixed_composition` | Choose a security, linked savings account or GIC original term in years. Show the percentage of fixed income beside its resulting percentage of the entire household. Term groups serialize as `GIC:<years>Y`. Savings use the configured provider and account key. |
| Tactical deployment | `deploy_thresholds` and `recovery_thresholds` within `tactical_deployment`, each using `drawdown_pct` and `fixed_pct` | One row per deployed level. Edit the entry drawdown, resulting fixed-income share and threshold for returning to the preceding level. Display the dollar trigger, complementary equity percentage and recovery destination. Allow adding and removing levels. |
| Trading rules | `drift_trade_threshold_pct`, `norberts_gambit_fee_cad`, `transient_symbols` | Use percentage points for starter trades and CAD for the conversion fee. Neither may be negative. Show temporary symbols individually. They count in value and remain excluded from trading. |
| GIC purchases | `gic_account_types`, `gic_min_buy_cad` | Select eligible broker account types, including spousal RRSP where configured. Preserve unheld configured types. Allow an empty list to disable new purchases. Require a positive per-order CAD minimum in whole cents. Show term targets from Fixed income without a duplicate editor. |
| Redemption restrictions | `redemption_holding_months` | Add, edit or remove rules by symbol. Choose a positive whole number of calendar months or `never`. A holding period runs from the later of trade and settlement. Keep verified lots, eligibility dates and blocked-sale logic in the planner. |

**Connections** owns login credentials, owner and account display overrides, provider identifiers and transfer routes. The rules reference those mappings. Show the linked account and route beside savings. Keep a funded account or one with outstanding transfers enabled, including at zero target. With tactical deployment enabled, savings belong in fixed income. With no fixed-income group, use a direct savings target. Never make the user type the same account identifier in two places.

### Preview calculations

1. Validate the baseline before scaling. Show the total and highlight fields requiring attention. Present fixed composition as normalized percentages even if an imported configuration uses ratios. Require 100% in each editable percentage group. Offer **Scale to 100%** explicitly for nonnegative fixed weights with a positive total. Keep unrounded values through calculations. Report any difference between imported and normalized values. The [current loader](../main.py) tolerates a half-point deviation for baseline and resolved totals. The editor targets exactly 100% for new drafts.
2. Use the [FX resolver](../src/fx_targets.py). Below the band the pair is all USD, above it all CAD. Inside the band the raw CAD share is the pair total times the fraction of the band traversed. An existing target stays put until the raw share moves a full step. Advance by all whole steps crossed. With no previous target, round to the nearest step with ties to even. Clamp to the pair total and assign the remainder to USD. Require distinct symbols, an increasing rate band and a positive step. Prevent duplicate assignments across direct, FX, fixed and temporary holdings.
3. Use total household portfolio value in CAD, including reconciled savings and transit, for tactical drawdown. Preserve the existing balance-based trigger, with no adjustment for contributions or withdrawals. A filtered account view never changes the household signal. Use the [tactical rules](../src/tactical.py). The baseline reference tracks the high and freezes on deployment. A decline can skip directly to the deepest qualifying level. A recovery can skip back across several levels. Returning to baseline releases the frozen reference. Require distinct, progressively deeper negative drawdowns and strictly lower fixed shares down to a minimum of zero. Each optional recovery must sit above the corresponding deployment trigger and lead to a configured higher fixed share. Positive recovery thresholds are valid. A blank recovery omits that trigger. Map the paired rows back to separate deploy and recovery arrays in the planner's order.
4. Multiply each normalized fixed weight by the selected level's fixed percentage. Scale direct holdings and resolved FX funds proportionally to the remaining equity share. Show per-symbol household targets and their total. Include zero weights. For example, 30% of a 20% fixed allocation gives a 6% household target. At 10% fixed, the same instrument targets 3%. These are strategic targets. Locked certificates and restricted holdings can constrain the [spendable fixed-income budget](../src/fixed_income.py) even when a target falls to zero.
5. Keep rule edits distinct from simulation controls. Test a USD/CAD rate or change from the reference high with the sliders, exact numeric inputs or deployment shortcuts. Keep track of the previous simulated FX split and level as the user moves back and forth. Preserve the simulated drawdown path and each unchanged pair’s rounding history across unrelated edits, incomplete rows, validation errors and tab changes. Replay the path against edited thresholds. Only Reset simulation deliberately restarts the path. Reset restores the sample starting point without discarding draft edits. Simulation never changes real FX rounding state, tactical state, portfolio history, trade recommendations or transfer intent.

### Review and save

- Keep edits as a draft across sections. Show errors at the field and link to affected sections. Withhold invalid results and prevent saving. **Discard changes** returns to the last saved version. Keep credentials and deployment settings outside the rule editor and its history.
- **Review changes** compares saved and draft inputs and resulting weights under the same reference snapshot. A fee, restriction or threshold can change without changing the current allocation. Identify consequential removals, including targets whose removal can lead to a sale. Require a separate explicit save and record the change. History lets an administrator review restoring an older revision as a new version.
- For the hosted app, use a read-only copy of the actual strategy state and shared Python validators. Revalidate on save against the latest revision. Highlight any changed FX pair or tactical level that needs its prior state reset or mapped. Never silently reinterpret an active level index after levels change. Disabling tactical transitions retains the fixed composition. Removing the whole fixed group is a different edit. Preserve linked savings and show any terms losing targets in the diff.
- **Mockup boundary.** The editor uses a fictional configuration shaped like the current planner settings. It has an independent baseline, FX state and reference high. Saving and restoring change only the editor for the life of the tab. Rebalance keeps its separate sample orders, weights and fees. Reloading resets the demonstration.

**Acceptance checks.** Verify setup, save, reload and restore on a blank deployment without a settings file. Compare the draft and displayed weights against the shared Python validators and resolver on both band edges, sub-step changes, a multi-level fall, partial recovery and return above the reference high. Exercise multiple pairs, no FX rules, static targets only, zero fixed income, both GIC terms, disabled purchases, temporary holdings and both redemption modes. Verify invalid totals, duplicates, missing mappings and out-of-order levels are actionable. Test discard, review, restore and navigation with unsaved edits. Confirm that scenario testing and mock saves leave the plan unchanged.

## Collect activity first

The [workflow template](../templates/private-state-repo/portfolio_sync.yml) runs at 10:00 and 22:00 UTC. Preserve both runs through the transition. The default [scheduled sync](../main.py) records household values and selectively consults activities for transfers and redemption eligibility. The [opt-in collector](architecture.md#dashboard-history-capture) adds all-account activity and reconciled valuations to the same writer. Import its encrypted journal and compare accepted rows, unresolved revisions and interval coverage before the [hosted handoff](#retiring-the-private-state-repository). A code deployment alone does not establish live coverage.

Use the [SQLite handoff rehearsal](architecture.md#sqlite-handoff) to verify the encrypted journal before cutover. Keep the private workflow authoritative throughout rehearsals. Verify a second import adds zero records and a failed import leaves the last verified database intact.

[Questrade's activities reference](https://www.questrade.com/api/documentation/rest-operations/account-calls/accounts-id-activities) limits one request to **31 days**. Its [REST overview](https://www.questrade.com/api) describes 16 months of account data generally. The endpoint does not guarantee that lookback for every activity. Do not use either number as an expiry deadline. Establish actual retrievable coverage against known statement rows during rollout.

### Every scheduled run

1. Validate storage and credentials before refresh. Serialize token rotation and save each replacement immediately. Reuse authenticated clients. Discover and check all expected accounts, including dormant accounts and accounts with no holdings. Flag new or missing accounts for mapping. Absence is never evidence of closure.
2. Collect posted activity independently of quotes and valuation. A failed FX lookup must not skip collection. A missing external valuation blocks household valuation and tactical changes. Where state and authentication are safe, continue collecting broker evidence. Never bypass a failed encryption or token check.
3. Fetch the latest **30 broker calendar days** per account on each run using [the existing client and bounded retries](../src/questrade_client.py). Re-read this overlap for late postings. Catch up older gaps oldest first in adjoining windows of at most 30 days. Use Toronto day boundaries with explicit offsets, including DST. Clip today at the request time. Reuse identical reads within a run where safe. Preserve the planner's existing evidence and retry rules.
4. Track successful request intervals per account, independent of the last transaction date. Record the attempted range, observed-through instant and last contiguous completed day. A successful empty interval is an observation. A timeout, missing account, malformed response or suspected truncation leaves a gap. A successful later interval cannot erase an earlier gap. An empty historical response cannot disprove a known statement entry.
5. Commit observations and coverage together per account, even for quiet accounts. Persist good accounts when another fails. A failed write cannot advance coverage. The current workflow requires verified private-state publication. After cutover the hosted database transaction is the durable checkpoint. Track backup health independently.
6. Report gaps immediately. Send one private alert if any account's oldest uncovered interval reaches 24 hours, even if more recent reads succeeded. Alert immediately on evidence of inaccessible history. Include dates and a dashboard link only. Clear after verified catch-up or reconciled statement repair. Keep token, prolonged failure and drift alerts independent. Use an external monitor for missed runs so silence is detectable even if the scheduler stops.

For example, if Tuesday's read fails and Wednesday's overlapping read covers both days, the gap clears once the data is durably saved. If a month-long outage leaves Tuesday outside the overlap, Wednesday's successful recent read cannot clear Tuesday. Keep retrying the missing dates explicitly. A current balance can coexist with an incomplete return.

### Replays and repairs

The documented activity fields do not include a stable row ID. Compare **counts** of normalized rows within an account and source day. Use available source identifiers, dates, type, action, security, currency, quantity and amounts. Two identical deposits in one response must survive as two. Repeating that response adds none. Keep enough structured evidence to distinguish corrections from additions. Flag unexplained removals or replacements for review. Preserve the original source and the history of revisions.

Keep a distinction between observed activity and its interpretation. A new activity type can be safely captured before it is classified. Show unresolved items against the affected account and period. Label dependent returns provisional or unavailable. Recheck the previous year during January and compare with statements at close. If history is unavailable, backfill from a verified source when possible and record its coverage. Leave any remaining gaps visible. Preserve a visible record of the repair.

## Transaction history

**Read-only for all users.** No manual transaction creation, edits, deletion, reclassification, transfer linking or adjustment entries in the first release. Explain an unrecognized posting or discrepancy on the affected row and link to the source. Resolve it through later broker postings or a verified source import. Keep affected results provisional until resolved. Saven CSV uploads and the separate insurance card remain available.

Transactions is the complete posted activity ledger for every included account, including registered accounts. Default to all activity for the current reporting year, newest first. Offer **All years** for the full history. Selecting **Buys** and **Sells** together includes every posted buy and sell, regardless of whether it appears on a tax report. Keep reinvestments, income, fees, adjustments and transfers visible under All activity. Preserve distinct fills where supported and link provisional execution evidence to its posting without duplicating it. A proposed order never appears as an executed trade.

**Activity filters.** Show activity types, account, security and year in that order. Start with **All activity**. Allow multiple types in a checkbox dialog. A row matches any checked type and must also match the selected account, security and year. Account, security and year changes apply immediately. List exact recorded symbols available to those types in the account and year. Preserve a selected symbol even if the new combination has no matches. Never infer a ticker from free text or use a current holding to identify historical activity.

- Group contributions, withdrawals, buys and sells together. Income includes dividends and distributions, dividend reinvestments, securities lending income and interest as separate choices. Also offer transfers, journals, currency conversions, fees and rebates, and Other. Each row belongs to exactly one type. Use journal and lending labels only with corroborating broker codes and descriptions.
- Keep uncategorized broker records visible under **Other**, even when they have no cash or units. For an RESP record marked Other with action CBR and a description starting with BENE:, show **Other · RESP beneficiary** without displaying personal details. Preserve the original broker fields in the CSV. A display label never removes a record or changes its financial treatment.
- List types present anywhere in the current source history. Count each type within the selected account, security and year independently of the other checkboxes. Keep zero counts visible and disable unchecked zero-count types. Keep active selections removable even at zero. A draft selection updates the matching count. Apply it once with **Show entries**. Cancel or Escape discards the draft. Empty selection means all types.
- Show removable selections above the table. Keep filters and CSV synchronized. Provide a way to clear filters from empty results. Performance opens both flow types with no security selected.

Keep transaction rows flat, with one line per entry on desktop and a compact layout on phones. Show the transaction date, account name, action, symbol, units, native price and fee, signed CAD amount and source. Omit settlement dates and account numbers throughout the Transactions screen. Keep both in the filtered broker CSV alongside descriptions, gross amounts, broker action codes, source rows, native amounts and applied FX rates. The contributions filter and net contribution total exclude trading activity. Performance drill-down opens the corresponding account and period with that filter selected.

Show **Export CSV** and the filtered entry count in the activity footer. Show net contributions only for the combined ledger with all types or both flow types and no security filter. Use the main navigation to return to Performance.

**Historical source rule.** Through the verified migration close (December 31, 2026 for the initial household), use the Tracker's signed CAD contributions and withdrawals for both Performance and All activity. This preserves manual conversions, split payments and the portion of history before the broker exports. Include Questrade trades and other activity without adding its deposit, withdrawal or education grant rows again. A referral reward already recorded as a contribution appears once, matching at most one broker credit per identical account, day and CAD amount. Do not merge unrelated entries by date proximity. Show the source on each row. Keep every original broker posting, including reversals, in the database for reconciliation. Use the combined ledger for browsing and filtered CSV exports. After cutover use verified broker and savings records for new flows.

Use the **trade date** for buys and sells throughout the dashboard, including transaction order, year filters and activity exports. In Capital gains, group ordinary listed sales by **settlement date** for comparison with [T5008 box 14](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4091/t5008-guide-return-securities-transactions.html). Preserve both dates. The posting date still controls API coverage. An execution alone does not establish withdrawable cash.

A taxable sale links to that exact calculation in Capital gains, including across years. In the mockup, the corporate MAPL sale traded on December 31, 2025 appears in Transactions for 2025 and settles on January 2 in the 2026 worksheet. Follow the same event back to the trade year. A registered sale has no capital-gain link. Keep the Annual reconciliation table on Performance independent of the tax report.

Keep the selected year and account when switching activity types. Changing any Activity filter keeps the controls at the same position in the viewport even for an empty result. Show a notice only for a known collection gap within the selected account and year. Household includes any affected account and All years includes any affected reporting year. Link directly to Settings → System health. Keep routine coverage details there. Keep pending transfers on Rebalance and missing savings statements next to the upload form. No separate transaction queue or navigation badge.

## From activity to performance

| Event | Account treatment | Household treatment |
| --- | --- | --- |
| Outside deposit or withdrawal | Signed flow on its effective date | Same signed flow |
| Movement between Questrade accounts | Preserve each signed leg as reported | Sum by effective date. Equal and opposite same-day flows cancel naturally. Do not infer pairs or create transit from separate broker entries. |
| Saven transfer | Preserve the movement in each account | Automatically reconcile principal and count transit once using the existing transfer ledger. |
| Bank top-up to a Saven transfer | Record the full destination receipt | Count only outside money as a contribution |
| Trade, currency exchange, dividend, interest or investment fee | Reflected in value and investment result | No external contribution |
| In-kind transfer | Use supported transfer-date CAD value on each side | Sum the recorded CAD flows. Flag missing valuations. |
| Education savings grant | Contribution, following the workbook | Include once |
| Premium funded from an included account | Record the actual brokerage withdrawal once | One external withdrawal, with no additional flow when entering a policy value |

Use [existing savings reconciliation](external-accounts.md) for actual transit and bank top-ups. A recommendation, an order or an estimated payment is never a posted flow. Executions can explain current cash before posting. They must not duplicate posted activity. Do not assume matching amounts prove two unrelated transfers are linked. Preserve existing automatic completion when statement evidence suffices.

For performance, preserve the original Finance Tracker CAD amounts for migrated history. For new USD flows, use the broker's documented CAD equivalent when available. Otherwise multiply the signed USD amount by the [Bank of Canada daily CAD per USD rate](https://www.bankofcanada.ca/rates/exchange/daily-exchange-rates/) for the effective date. For weekends and holidays use the most recent preceding published rate. If a business-day rate is pending or unexpectedly missing, retry and keep the result provisional. Store the original amount, effective date, source, rate and rate date. Never reprice past contributions with today's rate. Keep decimal amounts through calculation and round for display. Capital gains retains its own transaction-level FX evidence.

### Performance and benchmarks

Default to [Personal return (XIRR)](dashboard-mockup.html#performance). It reflects the size and timing of deposits and withdrawals. Preserve verified workbook results back to inception. [Portfolio return (TWR)](dashboard-mockup.html?return=twr#performance) measures performance independently of the timing of external flows. Both methods support Household and individual accounts. Keep the account and selected year when switching methods. Show YTD, trailing 1, 3, 5 and 10 years, and Lifetime. Annualize multi-year and lifetime results. Keep YTD and annual bars on their actual period basis.

Switch the summary, yearly bars, selected year, annual return column and CSV together. Label the method and keep the same opening value, net flows, dollar gain and closing value. Select a year from the dropdown or a chart bar to see its return and a link to the underlying flows. Keep both controls in sync. Show annual returns to two decimal places, shortening only the bar labels to one decimal on narrow screens. Use a dash for unavailable percentages, explain the coverage limit and export an empty numeric field with the reason. Never silently shorten a period or fill a missing TWR with XIRR.

**Time-weighted calculation.** From the first collection, preserve dated valuations, external flows and evidence of their order by account. Capture or reconstruct reliable values immediately before and after each external flow. A daily close alone cannot locate an intraday flow. Apply the [flow classifications](#from-activity-to-performance) separately for each scope. Use the combined portfolio value for Household. A matched Saven transfer leaves household principal intact, even while in transit.

For each interval, divide the value just before the next flow by the value just after the previous flow. Use the requested opening and closing values at the ends. Multiply the factors and subtract one, following the [GIPS calculation methodology](https://www.gipsstandards.org/wp-content/uploads/2021/03/gips-handbook-3rd-edition.pdf#page=331). With no flows this reduces to closing divided by opening less one. If required boundaries, flow timing or a positive starting base are missing, withhold the affected return. Preserve the observations needed to recompute it when late entries arrive.

**Household TWR comparisons.** Show three series on identical dates in CAD, with annual figures and the difference from baseline in percentage points. Individual accounts can play different roles within the strategy, so keep these comparisons on Household only.

- **Household** uses actual valuations after recorded costs and income.
- **Baseline without tactical deployment** models the same household with the tactical changes to the equity and fixed-income split disabled. Start with the same holdings, apply the same external flows and follow the rules effective at each date, including FX splits, restrictions, fees and cash availability. Keep this simulation separate from actual orders, transfer intent and live tactical state. Use consistent documented rebalance and execution assumptions. The difference includes execution and modelling effects. Do not retroactively apply today's targets to earlier periods.
- **S&P 500 (CAD)** uses the unhedged [total-return index in CAD](https://www.spglobal.com/spdji/en/indices/equity/sp-500/) with reinvested dividends for US equity market context. Record the series, provider, dates and currency. Use an authorized data source. Do not silently substitute a price index, USD series or ETF.

Start each series when its own evidence is sufficient. Missing benchmark inputs must leave actual returns available. The offline example uses fictional comparison returns, verified sample flow boundaries from 2022 and a January 2027 daily sequence. It illustrates the report independently of the rules editor.

### Returns and valuation

- **Investment gain** equals closing value less opening value less net contributions. A positive deposit increases net contributions. A withdrawal reduces them. Show day P&L from the planner's previous-close calculation separately from this period calculation.
- **Lifetime money-weighted return** uses one XIRR over dated signed contributions and a negative final valuation. Combine cash flows for the household before solving. Never average account returns.
- **Annual and YTD returns** follow the workbook. Include the January 1 opening value, dated flows and negative closing value on the period end date. Drop zero flows. Convert the annualized solution to the actual invested span with `(1 + XIRR) ^ (elapsed_days / 365) - 1`, measured from the first to the last nonzero flow. A midyear start uses its actual first investment. Blank future periods and explain unsolved or ambiguous results.
- Save account-level CAD observations with timestamps on successful valuations. Reconcile their sum plus explicit transit and source adjustments to the household total. Use the Vancouver reporting date. Keep broker and statement effective dates separate. Preserve existing daily latest and intraday high semantics for tactical decisions. A performance backfill must never rewrite tactical peaks or trigger a trade.
- **Calendar year-end** is December 31 just before midnight in Vancouver. Include activity effective through that date, using the next January 1 at 00:00 as the exclusive cutoff. Carry the same closing value into the next opening before January 1 activity. Use December 31 in the chart, annual reconciliation, returns and reports.
- Use the verified last business-day closing valuation for that year, including when December 31 falls on a weekend. Preserve its actual source date alongside the December 31 reporting date. A normal market closure creates no missing-valuation warning. Reconcile any subsequent year-end cash or other activity once. Keep a genuinely missing close or unexplained change provisional. Recompute dependent periods when late records arrive. Leave transaction, settlement, policy, tax-period and tactical observation dates unchanged.

## Capital gains

[Capital gains](dashboard-mockup.html#tax) is an accountant-review worksheet for realized security dispositions. Include **both personal taxpayers and the corporation from the first release**. Only mapped non-registered securities accounts contribute sales. No household tax total. Exclude registered accounts, insurance and savings interest from the disposition report. Use each owner's reporting period, including the configured corporate fiscal year-end. A legal taxpayer may have several non-registered accounts. Selecting one filters its sales while preserving the taxpayer's full applicable cost pool.

### Evidence and calculations

1. Store every posted buy, sale and relevant adjustment from the start of collection, including closed positions. Keep trade, settlement and posting dates, source and revision, account and owner IDs, security identity, units, native currency, gross amount, commission, outlays, net amount and exchange-rate evidence. Match executions to posted trades without counting both. Keep same-day fills distinct. Imported opening positions and source revisions retain their provenance. Do not treat trade proceeds as portfolio contributions.
2. Seed units and adjusted cost base (ACB) in CAD immediately before the first supported period from a reconciled prior closing record or replay verified history from inception. Include other accounts of the same taxpayer holding identical property. Never infer opening cost from market value, a current position or a filename. A verified flat position is different from missing history. Provide a local historical import and mapping preview by taxpayer. Use the corrected performance workbook for performance only. Its deposits are insufficient to establish security cost.
3. Pool identical property per beneficial tax owner across eligible accounts and currencies using a confirmed security mapping. Preserve the same pool on a journal between CAD and USD listings of the same property. Review transfers between owners, ambiguous identities and corporate actions. A ticker alone cannot establish identity.
4. Preserve actual event chronology and intraday ordering. Use settlement dates for the ordinary listed sale worksheet and broker comparison, with tax-year exceptions flagged for review. Keep the FX date and source for each purchase, disposition and fee. Use the applicable historical CAD equivalent, with a documented [Bank of Canada daily rate](https://www.bankofcanada.ca/rates/exchange/daily-exchange-rates/) where appropriate. Preserve approved exceptions. Never apply the sale-date rate to historical cost or reuse a single annual rate by default. Flag missing rates or unresolved dates.
5. Buys add units and CAD cost including acquisition fees. Reinvestments with units add both. Track verified reinvested distributions without new units separately. Return of capital reduces ACB without changing units. Reconcile issuer and T3 adjustments without double counting. Detect a below-zero cost adjustment or unsupported event and hold the affected result for review. Splits preserve total cost. A full sale clears the pool before a later purchase.
6. Immediately before each sale, compute average CAD cost as pooled ACB divided by units held. Allocate that cost to units sold. **Gain or loss = gross CAD proceeds − allocated ACB − selling costs.** Reduce units and pooled cost by the sale. Never deduct a commission twice from net proceeds. Use full decimal precision internally, exposing rounding differences in reconciliations.
7. Report realized losses using the same calculation and timing as gains. Leave tax deductibility and loss adjustments, including superficial losses, to the accountant. Do not scan other accounts for repurchases, start a waiting period or flag a sale just because it realized a loss. Recompute affected balances when verified source records change.

### What the report shows

- **Account and year.** Show CAD totals for realized gain/loss before tax adjustments, gross proceeds, ACB allocated to the units sold and selling expenses. Sum sale amounts across securities. Keep remaining cost, units and average cost per unit specific to each security. Identify missing or disputed amounts on the affected calculation and mark incomplete reports as drafts. Never silently total only the resolved rows as if complete.
- **Sales by security.** Show one alphabetical row per security sold, including positions fully sold during the period. Show symbol, name, sale count, proceeds, ACB sold, fees and gain/loss. Expand the row automatically for a single security. Otherwise start with all rows closed and allow several to stay open for comparison. For more than twelve securities, offer **Jump to security** without changing totals or export scope. On phones, keep the security, sale count and result visible and show the other amounts on expansion.
- **Inside each security**, show its sales and chronological ACB history together. Start every sale collapsed, even when there is only one. Expand a sale for source IDs, dates, currency and conversion, units and ACB before the sale, average cost per unit, units sold, proceeds, fees, arithmetic and the remaining position. A sale link from Transactions opens that exact security and sale. Grouped sales expand to their underlying fills.
- **ACB history.** Show the opening position and each dated buy, reinvestment, adjustment, transfer and sale with resulting units, CAD cost and average cost per unit. Use stacked entries on narrow screens. Include other eligible accounts that affect this taxpayer's pool, labelling their contributions to the calculation. Keep the sales totals scoped to the selected account.
- Check units, cost and proceeds against available evidence automatically. Display a discrepancy only when it needs attention, with the first affected event and the downstream impact. Do not require an accountant comparison, a second manually maintained ledger or a success badge to use the report. The [CRA T5008 guide](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4091/t5008-guide-return-securities-transactions.html) explains why a broker cost can differ from adjusted cost base.
- Print and export the filtered summary followed by each security's sales and ACB history, including collapsed rows. Restore the open rows after printing. Include any incomplete-data status, source, period, generation date and revision. Source revisions reopen affected years and retain prior versions. Let an administrator record an accountant-reviewed close. Keep complex determinations, tax payable, loss carryovers and filing outside the application.

**Private acceptance exercise.** Replay the three 2025 taxable accounts before relying on current-year results. Validate settlement dates and opening pools against actual records. Include multiple same-day sales, a full disposal followed by a repurchase, USD trades, reinvestments and a differing opening cost. Compare by owner, security and disposition. Reconcile units exactly and explain every cent of difference, recording the accepted source without overwriting originals. The 2027 performance handoff cannot serve as the tax-history cutoff.

**Reference rules.** See the [CRA capital gains guide](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4037/capital-gains.html) for foreign amounts and identical properties, [mutual fund guidance](https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/about-your-tax-return/tax-return/completing-a-tax-return/personal-income/line-12700-capital-gains/completing-schedule-3/tax-treatment-mutual-funds.html) for distributions and ACB, and [T2 Schedule 6 guidance](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4012/t2-corporation-income-tax-guide-chapter-3-page-3-t2-return.html) for corporate dispositions. Review rules for the selected tax year with the accountant before final use.

## Life insurance

Show a single [card below Household accounts](dashboard-mockup.html#policyValues) in household view. Keep historical amounts in private state. The preview uses fictional figures.

| Measure | Calculation and date |
| --- | --- |
| Amount invested | Sum all actual payments to date, including the initial payment, premiums and additional deposits. Count a combined payment once. Show the most recent payment date. |
| Cash value | Latest dated cash value. For December 31 use the confirmed cash surrender value. Keep an anniversary statement’s total cash value on its own date. |
| Annualized return | Apply the workbook’s lifetime XIRR method to dated policy payments and the negative cash value on its effective date. Show the dollar gain or loss separately. Exclude insurance coverage from both calculations. If dates or payment history are incomplete or no unique rate exists, show an unavailable return. |
| Joint last-to-die benefit | Show the latest reported amount of insurance and its effective date. Keep cash value separate from coverage. |

Expand **Add or edit a value** to enter a date and either or both amounts in CAD. Keep the saved value of a blank field. Allow zero, reject negative values and preserve cents. Default to the previous December 31 during January. Show existing amounts for a selected date. A cash-only update leaves the prior coverage amount and date intact. A benefit-only update leaves the cash value and return intact.

Expand [Record payment](dashboard-mockup.html#payments) on the life insurance card. Enter the actual payment date and positive CAD amount, then choose **Add payment**. Show payments newest first. **Edit** corrects a payment in place, even if the date changes. Keep distinct payments made on the same date.

**Delete** identifies the exact payment or dated value and asks for confirmation. For a date with both cash value and death benefit, select one or both explicitly. Keep the other figure and its date intact. Remove an empty valuation row. Recompute each latest figure from its own remaining observations. With no payments, show zero invested and no return. With no cash value, show no valuation, gain or return. [Undo](#correcting-mistakes) restores the original amounts and dates.

Update the amount invested immediately. Calculate return and dollar gain using only payments through the cash valuation date, and display that date alongside both. Later payments enter the calculation when a new cash value covers them. Recording a payment never increases the reported cash value or death benefit automatically.

Import historical policy payments separately from brokerage flows. A brokerage withdrawal alone cannot establish the policy payment amount or date. Recording the payment never creates another brokerage withdrawal. These policy records have no allocation target, buying power or effect on household results.

## Migration and data ownership

Use two paths into the same staged records and verification process. Keep the reusable importer in Settings. Run the household-specific conversion once, privately. Someone deploying the repository should only need their own accounts and broker exports. Neither path requires maintaining a spreadsheet after cutover.

### Questrade history

Open [Settings → Import history](dashboard-mockup.html#imports). Start with either report, or select original `.xlsx` files for several logins and years together. Allow later backfills. Keep Saven statements under Transactions and insurance entries on Overview. No generic spreadsheet mapping tool.

| Export | What to use | What to check |
| --- | --- | --- |
| [Account activity](https://www.questrade.com/learning/using-questrade/checking-your-account-activity) · Activities | Account number and type, transaction and settlement dates, activity type, action, symbol, description, quantity, price, gross, commission, net and currency. Preserve source order. | Retain signed amounts, reinvestments, transfers, blank actions and opaque security IDs. Normalize Buy/BUY and Sell for reporting. Reconcile ordinary gross plus signed commission to net. A GIC purchase may have zero gross and a real cash debit. |
| Investment summary · Balances | One account observation at the confirmed date. Keep CAD and USD cash, market value and equity, the stated FX rate and combined CAD totals. | Check currency totals and cash plus market value against equity. Use combined CAD equity once. |
| Investment summary · Positions | Join to Balances by account number. Preserve security, currency, units, price, market value and reported cost fields. | Compare position totals by account and currency. Ignore the allocation and securities presentation tabs. Reported cost is comparison evidence for ACB. |

1. **Identify the report by its sheets and headers.** Reject unsupported layouts with an explanation. Bound file sizes and decompression, ignore external resources and never execute formulas or macros. Keep account numbers as text. Match to confirmed provider identifiers in Connections. Hold unknown accounts and conflicting types for mapping, including closed accounts. Never infer a taxpayer from a filename, login or account type.
2. **Confirm dates.** The observed summaries have no valuation date inside. Suggest an unambiguous filename date such as `31Dec2025` or `2025-12-31`, otherwise ask for the selected as-of date. Never infer it from file creation or download time. Keep the actual observation date for matching. For a year-end close, also show the December 31 [reporting date](#returns-and-valuation) in verification and CSV. For example, December 30, 2022 and December 29, 2023 each supply their own year's December 31 close. Ordinary interim snapshots retain their dates. Resolve competing observations for the same close once.
3. **Show coverage per account.** Distinguish the requested export range, first and last observed activity, dated snapshots and independently verified coverage. A full available export can start years after the requested start. Never assume earlier balances or cost were zero. Mark missing opening evidence and unsupported periods explicitly. A snapshot does not fill gaps in transactions. Importing history must never initiate a transfer, advance the live planner or establish that today's collection succeeded.
4. **Compare before adding.** Apply [replay rules](#replays-and-repairs) to files and API records. Preserve identical fills or deposits within one export. For exact overlaps across files show the largest occurrence count per normalized row, with excess copies reported separately. Resolve conflicting counts, corrections and ambiguous API matches using source evidence before promotion. Compare snapshots by account and date. Repeated identical evidence adds nothing. Hold conflicting versions side by side. No transaction editor.
5. **Verify and import.** Show sources, account mappings, dates, counts, native totals, overlaps, missing evidence, differences and affected reports. Allow removing a file or discarding the batch. On explicit confirmation, recheck permissions and the current data revision, then commit verified changes and their report atomically. A failed check leaves the affected records unchanged. Keep a private downloadable report with source hashes, row references, decisions, actor, time and resulting revision. Discard raw uploads. Rebuild affected reports and keep unresolved results provisional.

**Matching Activities to the API.** For trades in the observed export layout, compare Excel’s **Transaction Date** with the Toronto day of the API’s `tradeDate`. Preserve the API’s `transactionDate` for posted activity coverage and keep `settlementDate` separate. Look across period boundaries for trades that post later. A December trade that posts in January is still one trade.

Match occurrences within a confirmed account by trade and settlement dates, type, action, currency, signed units, gross, commission and net. Compare description and security identity separately. Preserve both native prices if they agree at the lower published precision. Exchange suffixes and opaque identifiers can differ between sources. Require a verified security mapping before treating different symbols as equivalent. Leave ties or unexplained mismatches unresolved and keep each source row traceable.

**Mockup boundary.** Choose **Try example** or select original files in a current Edge browser. **Verify history** checks the selected batch in memory and offers an account-level CSV. The preview accepts up to 20 files of 8 MB each in the observed format. It checks snapshot arithmetic within two cents for displayed rounding. It has no connection to stored accounts, prior imports, the live API or tax records. Clear the files or reload to discard them. Only a downloaded report persists.

### One-time private conversion

The available Questrade exports cover only the brokerage portion of the household's history. Use earlier records to retain the full performance history. Keep the conversion scripts, source files, mappings and reconciliation results outside the public repository.

| Private source | Role in verification |
| --- | --- |
| Console `config/settings.yaml` | Read once in the private migration tool. Validate account mappings and portfolio rules, compare resolved targets with the console, then save the initial SQLite revision. Keep the converter outside the hosted app. |
| Finance Tracker | Preserve dated contributions and withdrawals, year-end observations, account continuity across brokers, inclusion rules and saved returns. Retain separately dated policy payments and values outside portfolio totals. |
| Questrade exports | Supply broker activity and dated comparisons. Link overlapping evidence to the existing economic event. Keep source dates, currencies and amounts when a year-end posting differs from the workbook. Compare like-for-like accounts and dates before treating any variance as an error. |
| Annual securities workbooks and accountant records | Compare each taxpayer's detail rows by account, security, settlement date, units, gross proceeds and fees. Check opening units and CAD cost independently. Compare detail with summary periods. Surface extra dispositions, including journalled securities, and differences in opening costs for review. A matched sale does not verify its gain. |
| Existing private state and savings statements | Carry forward account mappings, valuation history, provider evidence, outstanding transfers and planner state through the [cutover](#retiring-the-private-state-repository). Keep tactical observations distinct from backfilled valuations. |

Use a source boundary per account and period. For the verified historical performance period, use the workbook's flows and valuations once. Broker activity can supply trade detail for the same period without adding contributions a second time. Retain both observations when the data disagree. Resolve discrepancies through source checks and a repeatable conversion, without rewriting the originals.

The [closed-year rehearsal](architecture.md#historical-performance) preserves pre-report cash flows for lifetime calculations without inventing annual observations. Keep the original workbook reference and independent broker closes separately. Verify the workbook on its own terms before applying a confirmed closing correction. Use one consistent value on both sides of the handoff so the difference cannot appear as a January gain, loss or deposit.

1. **Freeze a reference copy for verification.** Read locally without executing macros. Propose December 31, 2026 as the inclusive historical close, subject to final valuations. Use the next day for new activity. Begin collecting as soon as possible, even if UI work is incomplete. Backfill to the boundary at first deployment and check overlap for late postings.
2. Map workbook account labels to stable private account keys across broker changes. Import each transaction's date, signed amount and account, plus dated balance observations and inclusion rules. Exclude synthetic current-holdings rows, spreadsheet notes and empty future sections. Preserve both legs as entered. Historical returns use recorded dates exactly. Investigate differences before changing imported classifications.
3. Compare counts, opening and closing balances, net contributions, gains and every saved return against a private reference report. Require exact counts, money within one cent and returns equal at workbook display precision. Repeat the import without duplicates. An overlap is evidence to reconcile, never a second financial entry. Revalidate the final workbook if it changes.
4. In parallel, reconcile the first new period against broker and savings statements. Keep Excel available as a read-only reference. Stop manual upkeep once the historical and live checks pass. A failed trial must leave the original workbook and production state intact.

### Local development and releases

**Current implementation.** [Run the local dashboard](../README.md#dashboard-development) for a read-only view of the latest captured portfolio alongside verified closed years. The offline server reads the latest complete set of balances, positions, marks and coverage from the protected snapshot. Only the existing collector connects to Questrade. The Windows conversion can explicitly publish a protected snapshot after verifying the approved workbook fingerprint, account links, amounts and saved returns. The corrected workbook close is the next opening. The broker statements remain independent evidence. The local server decrypts the snapshot in memory, uses the Finance Google client and keeps one authorized developer's sessions in memory until restart. The demo uses a separate synthetic database. The writable development workflow below follows the hosted handoff.

### Differences between the snapshot build and the mockup

The [interactive mockup](dashboard-mockup.html) remains the design reference. Compare both desktop and phone views before each UI handoff. Preserve the position and formatting of pending sections and table columns. Use **Coming soon** labels, disabled controls and explained dashes where data or actions are pending. Keep unavailable data out of totals and exports. Distinguish a pending capability from a failed collection and from a genuine zero. Remove each placeholder when its feature ships. Document and call out any intentional departure and why it is needed.

| Area | Current behaviour and reason |
| --- | --- |
| Navigation | Keep the six destinations in the agreed order. Rebalance and Capital gains remain inactive. Settings opens the read-only System health tab. The other administration tabs remain disabled. |
| Overview | Show the latest timestamped valuation, brokerage cash, dated savings, transfer adjustments, sortable positions, last trading session P&L, recorded peak, drawdown and captured planner accuracy or account mix. On phones stack the holdings data so value and day change stay visible. The intraday column awaits time series. Keep the chart about three quarters width on desktop. Household accounts and CSV retain all accounts. Policy values remain separate. Editing and plan review are pending. |
| Performance | Keep the method switch, period summary, selectable vertical bars, year detail and annual table. Wrap the bars for long histories and list the same years in the dropdown beside the account selector. The Performance report ends on December 31. Provisional YTD figures are on Overview until current activity is reconciled. Only show TWR for supported intervals. The synthetic demo illustrates the comparison series. Private benchmarks require verified inputs. |
| Transactions | Default to **All activity**. Combine verified Tracker flows with the remaining broker activity using the [historical source rule](#transaction-history). Only missing or disputed broker days in the selected scope trigger a collection notice. Broker rows show signed native amounts until historical CAD rates are verified. Keep the CAD field empty for USD in CSV. The private conversion accepts one full Activities export per account and rejects overlapping sources. Journal reconciliation, interactive imports, Saven statements and live capital gains links are pending. |
| Settings → System health | Show first and last export dates and row counts by broker account separately from the saved collection history. Report last attempt and success, requested windows and outcomes in Toronto time. Identify missing closed days within recorded requests and unresolved disputes. A successful quiet day counts. Neither a sparse export nor the unfinished current day proves a gap. Live monitoring and administration are pending. |

**Snapshot boundaries.** The private import keeps dated household values and intraday highs from the console separately from account valuations. The verified December 31 balance wins at each reporting boundary. Use the latest recorded valuation per day and preserve the highest reading. Daily ranges require observed endpoints. When only year ends exist, whole-year buttons show complete calendar years with their dates. Never project household history onto one account.

Current-year figures start after the verified close and remain provisional. Sum posted, signed CAD amounts and grants once. Withhold the affected comparison for missing coverage, unresolved transfers, savings changes awaiting statement reconciliation, in-kind movements or pending currency conversions. Keep the verified historical chart available in these cases. Day change uses the planner's price and prior close at the snapshot exchange rate, excluding cash and savings. It can refer to an earlier trading session on a weekend or holiday.

### Local workflow

Use the same application, calculation code and database migrations locally and on Fly. Pick the environment in server startup configuration. A request, query string or imported database cannot change it. The [local development preview](dashboard-mockup.html?environment=local#overview) illustrates this with fictional data. Like the rest of the HTML mockup it has no real sign-in, database or network access.

| Environment | Data and access | Behaviour |
| --- | --- | --- |
| Production | Live household database and Google allowlist on Fly | Owns Questrade token rotation, automatic refresh, scheduled collection, alerts, backups and real transfer tracking after handoff. |
| Private local development | Google sign-in on localhost with a local allowlist and a writable copy of a dated household snapshot | Show **Local development** on every page and the capture time on Overview. Allow local edits, imports and plan simulations. Use stored observations for refreshes. Disable live broker and market calls, token entry, production jobs, backup publication and notification delivery on the server. |
| Automated tests and public demo | Synthetic fixtures and simulated identities only | No production access or private data. Keep the demo separate from the local server's authentication path. |

**Local sign-in.** Bind only to loopback. Use a dedicated Finance project with one external Google web client and two exact callbacks, [localhost](https://developers.google.com/identity/protocols/oauth2/web-server) and the production HTTPS origin, both at `/auth/google/callback`. The local server uses port 8010. Each environment stores the shared client secret independently and has separate session keys, cookies and allowed identities. Local enrollment requires verified Google sign-in and explicit terminal approval before saving a subject. It never opens a financial snapshot. Use the same verified Google identity checks and session expiry as production. Bootstrap the local allowlist independently of the snapshot. Deny access if local authentication is missing. Never default to an administrator or accept a production session.

**One-way snapshot.** An explicit operator command creates a consistent read of production on Fly and writes a fresh database from an allowlist of financial fields. Include account mappings, positions, transactions, valuations, coverage, financial settings and revisions, FX and tactical state, transfer evidence, savings and policy records. Record the source release, schema version, capture time and latest collection run. Exclude auth tables, Google identities, access and refresh tokens, secrets, recovery material, notification destinations and queued jobs **before transfer**. A full recovery backup is unsuitable as a development snapshot.

Validate the result on Fly, transfer it privately and clean up temporary copies. Keep the verified snapshot and a separate disposable working database in private, access-restricted storage outside the checkout, build context and synced folders. Protect both at rest. Reject incompatible or incomplete snapshots without replacing a working copy. Keep financial data out of test output, screenshots, commits and CI. Local changes never flow back to production.

**PowerShell workflow** · [Test and development setup](../README.md#dashboard-development). Pull, reset and deployment commands describe the planned hosted workflow.

| Command | Behaviour |
| --- | --- |
| `./pull-data.ps1` | Explicitly fetch and verify a new snapshot. Preserve any active local experiment until reset. |
| `./dev.ps1` | Start the app with the existing working copy, creating it from the last verified snapshot on first use. Never pull, reset or contact Questrade on startup. |
| `./reset-data.ps1` | Confirm before discarding local edits. Recreate only the working copy from the last verified snapshot. |
| `./test.ps1` | Run the repeatable synthetic tests. Exercise a migration privately on a disposable snapshot copy before a schema change. |
| `./deploy.ps1` | Check the target, release revision and tests. Deploy only application code and migrations after explicit approval. Preserve production rules, data and credentials. |

For a production bug, reproduce it locally on the affected revision before changing code. Preserve a bounded sequence of recent timestamped broker observations, executions, cash, activity and the plan shown so delayed postings, Saven transfers and journals can be replayed in order. Keep only required business fields. Test fixes against the captured sequence and add a fictional regression case. For enhancements, compare the old and new results on identical inputs. Exercise explicit local experiments without changing the baseline snapshot.

Pushing to Git does not deploy. Rehearse migrations and verify a recoverable production backup before schema changes. After release, check the running version, sign-in, affected report and collection health. If rollback is needed, keep current credentials and financial records intact. Never promote a developer database. Live-only integration behaviour requires a controlled production check. Start without a permanent staging service.

### Proposed hosted storage

**Deployment isolation.** Use a dedicated Fly app with its own Machine, volume, secrets, scheduler, backups, Google client and [custom hostname](https://docs.fly.io/networking/custom-domain). Bind only the finance hostname and its certificate to this app. Configure the real domain and OAuth redirect per deployment. Keep the public example generic. Use a host-only session cookie unique to this application.

Keep deployment manual initially. The release command should run from this repository, check the expected finance app against its own `fly.toml`, reject conflicting `FLY_APP` or command-line overrides and pass the verified app explicitly to [Fly deploy](https://docs.fly.io/flyctl/cmd/fly_deploy). Test wrong targets without making a release. This protects the documented workflow from mistakes. For automated deployments, use a distinct [app-scoped deploy token](https://docs.fly.io/security/tokens) per app. Never share deployment credentials with the scheduler or watchdog.

Use one Fly Machine with SQLite on an encrypted [persistent volume](https://fly.io/volumes/). A single writer suits a household and removes the need to reconcile Git commits between computers. A single host can be unavailable during maintenance or failure. Accept that tradeoff only with tested recovery.

| Responsibility today | Proposed replacement |
| --- | --- |
| Private settings file | Store versioned settings in SQLite. Administrators preview, apply and restore validated revisions through Settings. |
| Encrypted tokens and Git publication | Only the server can refresh brokerage access. Encrypt rotating credentials in the database with a key held separately. Store deployment secrets such as that key, the OAuth client secret and session secret outside the database and source tree. |
| Encrypted data files | Migrate portfolio history, FX and tactical state, redemption lots, savings evidence and transfer tracking including outstanding intent. Store activity, coverage, valuations, source revisions and policy records in the same database. |
| Scheduled Actions and private issues | An external scheduler wakes the app twice daily. Use a narrowly authenticated, idempotent sync trigger with no access to financial responses. Monitor successful completion independently and deliver private alerts. Never expose portfolio details in the public code repository. |
| Git history and recovery | Record source revisions and configuration versions. Use automatic encrypted, consistent database backups outside Fly with separate recovery keys. Keep volume snapshots for quick recovery. Verify restores in isolation. |

Use [request-triggered wake](https://docs.fly.io/launch/autostop-autostart) and test that the Machine stays awake until collection, token persistence and backup work finish. A scheduler inside a suspended process cannot wake it. A successful HTTP response alone does not establish complete coverage.

[Questrade refresh tokens](https://www.questrade.com/api) are single-use. Serialize scheduled and interactive refreshes per login. Commit each encrypted replacement before the next broker call. Preserve an independent encrypted recovery copy on rotation. If saving or recovery fails, halt further rotation and alert immediately. Retry saving the replacement, never blindly repeat the exchange. A restored database may contain a spent token. Recover the latest verified credential or reauthorize before resuming. Invalidate restored browser sessions.

### Monitoring and recovery

**Deploy a separate external watchdog, initially alert-only.** Observe Fly without waking an idle application. Also require evidence that each data job finished correctly. [Fly health checks](https://fly.io/docs/reference/health-checks/) influence routing but do not themselves restart an unhealthy Machine.

- **Scheduler.** Use a dedicated [Cloudflare Worker Cron Trigger](https://developers.cloudflare.com/workers/configuration/cron-triggers/) at 10:00 and 22:00 UTC to wake the service with a signed, replay-protected job ID. The trigger has no permission to read financial data. Retain the current workflow until a controlled handoff. Never run two token writers.
- **Infrastructure.** A separate monitor with isolated, least-privilege credentials polls the [Fly Machines API](https://fly.io/docs/machines/api/machines-resource/) every five minutes. Normal suspension needs no intervention. Check host reachability even during suspension. Retry a temporary lookup failure once. Require two consecutive failed observations for an outage or ambiguous machine count. Notify immediately for permanent access/configuration failures. Never pick an arbitrary Machine. A second successful observation confirms infrastructure recovery. Keep deployment maintenance windows bounded.
- **Job completion.** The application sends a signed, minimal heartbeat after durable completion, identifying the scheduled slot, stage outcomes, oldest gap and backup age. No tokens, balances, account IDs or activity rows. A heartbeat monitor independent of the scheduler checks for missed slots, even if the scheduler itself fails. Alert after a proposed 60-minute grace period. A successful login, page request, quote update or HTTP acknowledgement cannot clear a missing activity interval.
- **Recovery.** Deduplicate alerts by incident, retry failed notification delivery and send one verified recovery message. Preserve immediate token persistence alerts, coverage gaps at 24 hours, the existing prolonged failure signal at 48 hours and drift notifications. Alert on an overdue daily backup independently. Surface recent events and a private runbook link under Settings. Use a dedicated private notification destination.
- **Why no automatic restarts initially.** Restarting during single-use token exchange could lose the replacement. Never auto-restore a volume, retry an uncertain token exchange or mutate account data from the watchdog. Consider a restart only after safe interruption and recovery tests, a confirmed single unhealthy running Machine on a healthy host, no active writer, a cooldown and independent verification. The external monitor never receives brokerage credentials.

Test suspension without waking the app, a healthy website with stalled activity, a missing scheduler, duplicate triggers, an unreachable host, zero or multiple Machines, failed alert delivery, backup age and recovery without replaying a token. Keep the scheduler and monitoring providers replaceable for independent deployments.

### Retiring the private state repository

**Proposed end state:** the public source repository remains. The hosted app has no runtime Git dependency or access to the private state repository. Archive the old repository only after migration. Deletion is a separate decision.

1. Keep the existing [state publisher](../src/state_sync.py) and private workflow authoritative during development. Rehearse import with an isolated copy and broker access disabled. Compare account mappings, balances, histories, outstanding transfers, eligibility, tactical state and proposed trades.
2. Verify off-host restore, a missed wake-up, failed token persistence, recovery and private alert delivery. Preserve drift alerts at displayed accuracy ≤95%, prolonged sync failure alerts after 48 hours and immediate token alerts.
3. At an approved cutover, pause the old scheduler and local refreshes, drain in-flight runs, confirm the latest state is published and import the final version. Enable exactly one writer. Verify a live rotation, both scheduled slots and a browser refresh. Check coverage across the handoff.
4. If rollback is necessary, stop hosted writes first and transfer current credentials and intervening changes back before resuming the old workflow. Never restart from a stale checkout. After verification, retire obsolete workflows, revoke unneeded credentials and retain a restricted archive for the agreed recovery period.

## Google sign-in and browser access

Follow the Google committee sign-in pattern using Authlib and [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect). Use a dedicated OAuth client, exact callback URL and separate secrets for this app. Request only identity and verified email. No Gmail access or email-based recovery.

- Validate state, nonce, signature, issuer, audience and expiry through the library. Require a verified email and an explicitly approved [Google account ID](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) (the `sub` claim). Enrol the first administrator through private deployment configuration. Never grant access to the first visitor or automatically relink a changed identity by email.
- Follow the Penta screener's committee session model. Use a random browser credential in a Secure, HttpOnly, SameSite=Lax host-only cookie. Keep its hash, identity, issue time, last activity, deadlines and revocation on the server. Check authorization and both deadlines on every protected request. Protect mutations against cross-site requests and disable financial response caching.
- Expire after **7 days idle or 30 days from sign-in**, whichever comes first. Refresh the idle deadline on authenticated user activity, recording it at most once per five minutes and never past the absolute deadline. Background market polling, scheduler activity and automatic retries cannot keep an unattended dashboard signed in. **Stay signed in on this device** starts unchecked. Opting in permits a persistent cookie for at most 30 days with the same server limits.
- Show the signed-in Google identity and an accessible **Sign out** control in the header. Send an identity-checked POST, revoke this browser session on the server and show the signed-out view after confirmation. Offer retry on failure. Leave other devices, the user's Google login, broker credentials and collection jobs alone.
- Revalidate on tab focus, return to visibility and session changes in another tab. Reject actions from a page displaying a different identity. Hide private data and stop polling on sign-out, expiry or loss of access. Offer Google sign-in again without replaying pending actions. Compare [signed out](dashboard-mockup.html?session=signed-out) and [expired](dashboard-mockup.html?session=expired) in the offline mockup. These illustrate the screens only. No authentication, persistence or live timeout runs in the demo.
- Keep Google login, scheduled job authentication and Questrade credentials independent. No real financial data in public fixtures, logs, issue bodies or screenshots. No third-party analytics. Serve chart scripts locally.

## Browser and console transition

Use one Python calculation path for scheduled and interactive runs. Proposed stack includes FastAPI, server-rendered Jinja templates and bundled interactive charts.

- Keep page reads side-effect free. After sign-in the visible client automatically requests due work through a protected endpoint. Serialize writes and check the record version on edits from multiple tabs or devices. A stale edit must offer a reload before overwriting newer evidence.
- Move day P&L, funding details, blocked sales and redemption reviews out of terminal formatting into shared report data. Preserve the distinction between available cash, pending payout and executable trades. Remember transfer recommendations only after the current authenticated plan is displayed successfully. Background sync and page preloading cannot create intent.
- Retire the interactive terminal report at cutover. Replace the private workflow's `python main.py --sync` invocation with the hosted sync trigger. Update the launch instructions, tests, import tools and deployment documentation. Review the breaking change with the owner before removing the terminal renderer and Git state machinery.
- Once the handoff and rollback checks pass and the agreed transition ends, remove retired entry points, adapters, dependencies, fixtures, tests and comments together. Keep a known-good Git revision and the restricted recovery archive. Delete terminal layout tests with the renderer. Preserve checks for financial behaviour, such as the intraday high, in the shared calculation tests. Keep browser coverage for what the user can see and do.
- No order placement, money movement, automatic advisor email or automated insurance decisions.

## Delivery and acceptance

Test that a private local start requires Google sign-in, rejects a production session and cannot reach a live broker or send an alert. Verify snapshot exclusions with synthetic sentinel values, including credentials embedded in source responses. Replay a delayed posting with a fixed clock. Check that restart preserves edits, reset restores the same inputs, an interrupted pull leaves the prior copy usable and the release package contains no local data.

| Stage | Exit check |
| --- | --- |
| 1. Protect new history | Collect account valuations, flow timing and effective rule revisions for future TWR and baseline comparisons from day one. Replay duplicate and late rows, identical legitimate deposits, a missing account, empty days, DST, a gap over 30 days, a 504, an FX outage and a failed write. Verify catch-up and alerting with the home PC off. Keep current collection running until handoff. |
| 2. Reproduce historical results | Verify the private comparison, isolation from tactical history and repeatable import. Test partial years, negative years, missing evidence and excluded policies. Replay overlapping files and API data, identical fills, missing dates, conflicting snapshots, account changes, GIC debits, year-end postings and interrupted imports. |
| 3. Use the dashboard | Verify all Overview ranges against each account and the household, trade filters and sale links, scoped CSV round trips, read-only activity, late postings across year boundaries, signed Questrade flows without matching, automatic Saven reconciliation, independently dated policy values, XIRR against the workbook, same-date edits and unchanged investment totals. Test stale views, denied Google IDs, revoked sessions, unauthenticated API requests and access from another device. |
| 4. Review capital gains | Reconcile the historical corporate and both personal worksheets, validate same-owner pooling, registered exclusions, fees, currency, a realized loss without a waiting period and an amended distribution. Verify drill-down and exported totals. |
| 5. Prove administration and monitoring | Start a blank deployment with different owners and account counts. Verify a denied login, equal access for approved administrators, revocation and last-administrator protection, invalid config rollback, mismatched token, duplicate or discontinuous statements, a stalled job and an interrupted credential rotation. |
| 6. Retire the console and hand off state | Compare plans from identical inputs, including FX, restricted sales, cash, transfer intent, GICs and projections. Pass the handoff, restore and rollback checks above before archiving anything. |

Regression cases include an FX pair added and removed after a decline to −16% and a rebound to −15% in the sample ladder. The result must stay at 10% fixed. Reaching −15% directly from baseline gives 15% fixed. Verify prior-year trades remain accessible through the year filter in January. Replay both savings directions, a bank top-up, a delayed posting across midnight, a late execution posting, a missing journal request and destination cash that is visible but unavailable. Compare each stage with the household total and ensure no repeated order or duplicate cash movement.

Test a weekend close, a genuinely missing close, a posting effective December 31 that arrives in January and an independent January 1 flow. Delete and restore one of two same-day payments, one of two insurance figures and the final observation. Reverse and re-import both Saven transfer directions and a batch partly covered by the API. Test stale undo, duplicate clicks and failed commits. Verify idle expiry with automatic polling, the absolute cap on an active session, logout failure, revocation across tabs and the signed-out browser Back path.

Test automatic refresh with simultaneous tabs and two devices, a rapid reopen after completion, hidden tabs, a market close, delayed quotes, HTTP 429 and a scheduled run overlapping a browser visit. Verify one fetch per due dataset, automatic recovery, no skipped activity windows, no unauthorized exports or edits and no tactical or transfer writes from quote polling.

Test a portfolio growing from $100,000 to $120,000, receiving $120,000 halfway through the year and ending at $216,000. Expect a $4,000 loss, about −2.5% personal return and +8% TWR. Verify that a missing flow valuation blocks the affected TWR while a supported XIRR remains available. Test a weekend USD deposit, a missing weekday rate, a late correction, changes to baseline rules and a missing benchmark. Compare exports with the selected account, dates and method.

## Decisions for review

| Question | Recommended first version | Why it matters |
| --- | --- | --- |
| Where should alerts and backups go? | Use a private alert channel and an independent encrypted backup destination. Confirm providers and run a delivery and restore test. | The scheduler and the dashboard can both be unavailable. |
