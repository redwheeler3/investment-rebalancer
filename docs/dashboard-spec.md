# Household investment dashboard

**Draft for review** · [Open the interactive mockup locally](dashboard-mockup.html) · [Current architecture](architecture.md)

A household should be able to close the year, check returns and review a rebalance without maintaining a second ledger in Excel. Opening the app should answer three questions. How much do we have, how much did our investments earn, and what needs attention?

## Decisions so far

- The browser becomes the only user interface. Retire the interactive console completely after verifying parity. Keep unattended sync and operational logs.
- Preserve the figures, actionable alerts and conditional sections of the [rebalancer report](../src/display.py). Keep the complete plan together and order actions by what funds them.
- Host the dashboard on Fly.io for access from home, work and mobile. Collection must continue with the home computer off and nobody signed in.
- Use Google sign-in exclusively with a private allowlist. No email links, codes, passwords or public registration.
- Use Overview, Performance, Rebalance, Transactions and Capital gains. Keep Settings separate in the same navigation. Overview doubles as the daily market view. Automatic updates need no refresh buttons.
- Import the workbook once. Keep dated cash flows and valuations. Discard deposit and withdrawal notes. Charts and the underlying numbers belong together.
- Keep one compact life insurance card under Overview, separate from household investments. A cash-only update is sufficient. No insurance page or checklist.
- These are design requirements. The current system still uses the console. Defaults below are proposals until reviewed.

## A normal visit

Open the dashboard over HTTPS and sign in with Google. Show the last successful snapshot immediately, with a quiet updating indicator while new data arrives. Display separate timestamps for positions, quotes, account activity, savings and insurance. Distinguish when a request succeeded from when the underlying data was effective. An annual policy statement can be months old without a warning. A failed refresh leaves the last good view dated and disables stale trade instructions.

Upload a savings CSV through the authenticated browser when available. Validate its account and continuity before replacing cached evidence, then discard the upload. Recompute affected views automatically.

| View | Main question | What the user can do |
| --- | --- | --- |
| Overview | What do we own and how are we doing? | See portfolio value, daily change, YTD and lifetime performance, growth and drawdown. Sort holdings, inspect intraday charts, balances and accounts, or open a plan or outstanding task. |
| Performance | What did we earn? | Choose household or account, period and year. Inspect growth, annual return bars and the dated flows behind a result. Keep the annual reconciliation table visible at the bottom for year-by-year comparisons. |
| Rebalance | What should I do next? | Compare weights with targets, review restrictions and pending activity, then follow the plan from initial funding through trades and any remaining transfers. Inspect the projected result. |
| Transactions | Is the record complete? | Switch between All activity, Buys and sells, Contributions and withdrawals, and Needs review. Filter by date, account, category and source. Inspect coverage, resolve an ambiguous movement, link transfers, correct a classification or enter a missing flow. Preview affected totals before saving. |
| Capital gains | What did this taxpayer realize? | Review non-registered dispositions, inspect the cost calculation for each sale and export the supporting records. |
| Settings | How is this household managed? | All approved users can configure connections, portfolio rules and Google users and monitor service health. |

Use CAD for reported totals. Show native currency, rate and effective date on drill-down. Pair charts with accessible numbers, visible dates and keyboard controls. Keep account and period context when drilling down and returning. Use individual annual points before daily history begins. Never invent daily observations, missing year-end balances, or zero returns. Show balance drawdown separately from investment return. A withdrawal can reduce the balance.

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

Overview and Rebalance are separate destinations using the same portfolio snapshot. Household Overview shows holdings and account summary, followed by a separate life insurance card. Its allocation summary gives a brief reason to open Rebalance, including pending work when no trade is available. Keep routine activity status beside the snapshot date and direct coverage issues to Transactions.

Rebalance opens at the plan summary. Keep current vs target allocation, every applicable follow-up, recommended trades and projected allocation together on that page. Keep the holdings and account tables on Overview. Returning to Overview preserves the selected chart range. Opening the overview summary alone never records transfer intent.

Offer CSV exports for transactions, annual performance, account valuations and capital gains. Respect active filters. Include currency, effective dates, provenance and coverage status where applicable. Keep numeric amounts machine-readable and preserve identifiers and signs. Treat imported text as untrusted when generating spreadsheet-compatible exports.

The offline mockup uses fictional data. Open [Overview](dashboard-mockup.html), [Capital gains](dashboard-mockup.html#tax), [Settings](dashboard-mockup.html#settings) or [a missed collection](dashboard-mockup.html?example=gap#transactions). Compare [sending money to Saven](dashboard-mockup.html#rebalance) with [withdrawing from Saven and converting sale proceeds](dashboard-mockup.html?example=incoming#rebalance). Other examples show [pending settlement](dashboard-mockup.html?example=waiting#rebalance) and [within tolerance](dashboard-mockup.html?example=quiet#rebalance). The preview uses synthetic records, a sample token and a sample-only CSV import. Settings previews reset on reload. It makes no broker calls and provides no authentication or server-side filtering.

For review, try [first-time setup](dashboard-mockup.html#setup), [portfolio rules](dashboard-mockup.html#rules), [Google users](dashboard-mockup.html#users) and [monitoring](dashboard-mockup.html#health). In [Transactions](dashboard-mockup.html#transactions), choose **Buys and sells** and **All years**. Open a taxable sale to see its calculation. In Capital gains, select the second personal account for USD sales or 2026 for a loss awaiting review.

### Accounts and first use

The unit of deployment is one private household. Keep this a self-hostable Questrade application. The public repository contains code, schema migrations, a sample configuration, an offline demo, deployment and recovery instructions, and synthetic tests. No personal account IDs, addresses, provider credentials, owner names, lot history or statement contents belong there. Collaborators who clone the repo supply their own infrastructure, identity registration and financial data. A shared multi-tenant service and support for arbitrary brokers are outside the first release.

**Setup for a new household**

1. Deploy a blank instance with a persistent database. Configure the host, timezone, Google client, pre-authorized administrator identity, encryption key and separate backup destination using private deployment settings. Provide a documented example for Fly and an isolated demo path without credentials. Deny access until the first administrator is configured.
2. Connect one or more broker logins. Discover accounts using [Questrade account listing](../src/questrade_client.py). Confirm an account directory with owner, display label, provider, account number, registration, tax owner, currency support and household inclusion. A corporate account under a personal login can have a different tax owner.
3. Choose optional savings and insurance features. For each savings adapter confirm its account and linked broker endpoint. Use the existing validation rules for distinct routes. Name the insurance card and store dated values and payments only when enabled. Omit absent features completely.
4. Collect posted activity even before trading rules are configured. Import optional historical records and verify opening balances, units and tax costs. No sample target or strategy is active by default. Enable recommendations after validation and an initial complete valuation. Unresolved tax history blocks the affected tax results independently.
5. Verify scheduled collection, alert delivery and a restore from an encrypted backup. Show the first-run steps only until the household is ready. Existing users can revisit individual settings.

**Account selection.** Default to Household, covering all included investment accounts, external savings and transit adjustments exactly once. Exclude the separate insurance policy. The only other choices on Overview, Performance and Transactions are individual accounts. Group options by owner and show owner, type and full account number, including when two people have the same registration. Type-ahead and direct links from Account summary keep a dozen accounts manageable on mobile and desktop. Preserve the selection between these views, drill-downs and exports. Show complete numbers directly in authorized views, with no reveal button. Keep identifiers out of logs, links and alerts. Always key reports by a stable internal account ID. Never merge two accounts because their display names match.

**One Overview layout.** Selecting an account changes the data in place. Preserve the summary row, growth chart, period and custom dates, flow markers, returns, high and drawdown, sortable holdings and account summary. Use that account’s own units, prices, currency balances, dated flows and observed history throughout. Filter the account table and CSV to one row. Keep the same scope on Performance and Transactions. A savings account shows statement dates and cash rather than a market price change.

Targets apply to the household. In a single account, replace the household accuracy card with that account’s mix of positions and cash plus links to Performance and Transactions. Keep insurance and separate in-transit adjustments on Household. Switching back restores the household rollup. Changing the selector must never recalculate the trade plan against just one account.

Show the scope beside each report. Rebalance remains household-wide and identifies the account on each action. Capital gains uses the eligible subset described below. A discovered account stays pending until mapped. If a known account disappears or appears under two logins, flag it without duplicating or silently zeroing balances. Preserve closed accounts and their transactions in historical periods.

### Entering financial records

Keep data entry next to its financial context. **Transactions** owns [Saven statement imports](dashboard-mockup.html#savenImport) with shortcuts from the savings balance, its freshness date and any transfer awaiting an export. **Overview** owns insurance values and payments, with a Transactions shortcut. **Settings** manages provider connections and account mappings. It links to these forms without creating duplicate editors.

1. An administrator selects a Saven transaction CSV. Display the cached balance and last transaction date before upload. For multiple configured accounts, match and display the destination explicitly. A PDF, incorrect account or malformed file leaves existing records untouched.
2. Validate the upload server-side with the [Saven parser](../src/saven_export.py), [external balance checks](../src/external_accounts.py) and [transfer ledger](../src/transfer_tracking.py). Enforce format, encoding, file-size and row-count bounds. Treat names, timestamps, CSV text and MIME types as untrusted. Keep uploads out of public storage and logs. Discard input bytes after parsing. Follow the [OWASP upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html).
3. Match the statement account, newest-first dates, adjacent balance changes and overlap with the prior snapshot. Derive direction from balances. Treat the oldest transaction as an opening anchor if its direction cannot be proven. Reject older or discontinuous history and report the missing date range. Duplicate files and overlapping rows must not create a second entry, new observation date or duplicate interest.
4. Show a preview with last activity, old and new balance, new entries, interest, remaining transit and any outside top-up. Commit once on import, rechecking the snapshot revision. Save the normalized records, source hash, balance and transfer evidence atomically. A statement proving receipt completes the matched transfer automatically. No separate receipt confirmation.
5. Recalculate affected accounts, performance and plan freshness. A matched receipt replaces transit dollar for dollar. Interest changes investment gain, and outside money changes net contributions. Never show recommendations from the previous snapshot as current. Keep a dated import history and a correction trail.

### Settings and access

[Settings](dashboard-mockup.html#settings) is available to every approved user. Check active membership on every protected server endpoint. Keep Google dashboard users, brokerage logins and legal taxpayers distinct.

| Area | Controls |
| --- | --- |
| Connections | Connect or reauthorize each Questrade login, confirm discovered accounts, edit mappings, enable optional providers and select the linked savings account. Show connection health and last successful read. |
| Portfolio rules | Edit targets, drift threshold, conversion fee, temporary symbols, FX target rules, tactical levels and fixed-income composition, eligible GIC accounts, minimums and redemption holding periods. Reuse current validators and show units. |
| Users | Add a Google identity, approve full household access, inspect pending or active access, revoke sessions and remove access. |
| System health | Inspect last attempt and last success separately for sync, statement import, account coverage, credential persistence, monitoring, backup and restore tests. Show notification delivery history and allow a private test alert. |

**Broker credentials.** Follow [Questrade manual authorization](https://www.questrade.com/api/documentation/getting-started). Provide a masked, write-only paste field per login. Keep file-based credential imports out of the initial design. Require recent administrator authentication, TLS, origin and CSRF checks. Never send an existing broker token back to the page. Clear the field immediately after submission or cancellation. Exclude secrets from URLs to the dashboard, analytics, error payloads, logs and audit entries.

Serialize replacement against live and scheduled reads. Persist the rotated candidate securely before verifying the returned account list. Keep it isolated until identity and mappings match. A mismatch, expired token, interrupted exchange or failed persistence must be visible to administrators and block affected reads. Never silently attach another person's accounts, assume the old token remains valid, or retry an ambiguous exchange. Keep recovery instructions available even when all broker connections fail.

**Configuration.** Stage a versioned draft with a before/after comparison, resulting target total, projected current drift and effect on recommendations. Validate the whole configuration, including resolved FX/tactical targets and referenced accounts. A preview cannot move cash, create transfer intent or advance tactical state. Require explicit Apply, reject concurrent edits, retain the prior version and actor, and invalidate any affected plan. Reverting creates a new revision. Keep keys and scheduler credentials outside the browser.

**Google users.** Every approved household member is a full administrator. No role selector. Before adding someone, state that access includes all personal and corporate data, exports, configuration, broker connections and managing other users. A dashboard login does not grant brokerage order execution.

An administrator enters a pending Google email. After verified sign-in, an existing administrator confirms the identity and approves access bound to the Google subject ID. Pending identities cannot see the household. Revocation invalidates active sessions immediately. Prevent removal of the last active administrator. Require recent authentication for sensitive changes. Never export operational secrets.

### Portfolio growth

Lifetime compares portfolio value with cumulative net contributions since inception. The gap shows lifetime investment gain or loss.

Offer 1M, 3M, YTD, 1Y, 3Y, 5Y, 10Y, Lifetime and Custom. For each bounded period, use the opening valuation and subsequent net external flows as in YTD. Show the dates and resolution actually available. Leave unsupported periods unavailable and explain missing boundary values. Performance summarizes YTD, trailing 1-, 3-, 5- and 10-year returns and lifetime XIRR for the selected scope. Annualize multi-year and lifetime results.

YTD starts both lines at the January 1 opening balance before any transactions that day. Plot actual portfolio value against **Jan 1 balance + deposits − withdrawals** on one CAD scale fitted to the year. Step the second line on each dated external flow. Internal transfers have no effect on the household comparison. The signed difference at each observation is the investment gain or loss so far this year. If the opening valuation is missing, flag it and withhold the comparison.

For example, both lines start at $350,000. A $5,000 deposit lifts both to $355,000 with zero investment gain. If the portfolio then reaches $360,000, the gap shows a $5,000 YTD gain. A subsequent $2,000 withdrawal lowers the lines to $358,000 and $353,000 respectively and leaves the gain unchanged.

Show the selected date and both exact values on pointer, touch or keyboard inspection. In YTD, retain the latest value, the low of recorded daily values and the highest recorded intraday value. Show YTD net flows and gain separately. Retain the dated all-time high and drawdown in dollars and percent in either view.

### Report content and order

Show all applicable rows on their respective pages. Reuse the planner's results, including its configured tolerance and cash restrictions. Compare each section against the same console input before retiring the renderer.

| Section | Required detail |
| --- | --- |
| Overview summary | Selected CAD value, day P&L and percentage, peak and drawdown. Show accuracy for Household and position weights for an individual account. Link to the plan when tactical deployment is active. |
| Portfolio holdings | Symbol, quantity, native price, CAD value and day P&L in CAD and percent. Distinguish unavailable prices from zero change. Include CAD and USD cash, exchange rate, external balances, transit, offsets and totals. |
| Account summary | Owner, type, full account number, total CAD value, native CAD and USD cash, position count and symbols. Show savings evidence dates and adjustments separately. Reconcile to holdings without treating savings as available brokerage cash. |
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

## Collect activity first

The [workflow template](../templates/private-state-repo/portfolio_sync.yml) runs at 10:00 and 22:00 UTC. Preserve both runs through the transition. Existing [scheduled sync](../main.py) records household values and selectively consults activities for transfers and redemption eligibility. Neither provides complete history across all accounts. The hosted service will own collection once the [handoff checks](#retiring-the-private-state-repository) pass.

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

The documented activity fields do not include a stable row ID. Compare **counts** of normalized rows within an account and source day. Use available source identifiers, dates, type, action, security, currency, quantity and amounts. Two identical deposits in one response must survive as two. Repeating that response adds none. Keep enough structured evidence to distinguish corrections from additions. Flag unexplained removals or replacements for review. Never silently delete a saved flow or overwrite a user correction.

Keep a distinction between observed activity and its interpretation. A new activity type can be safely captured before it is classified. Show unresolved items against the affected account and period. Label dependent returns provisional or unavailable. Recheck the previous year during January and compare with statements at close. If history is unavailable, import or enter the missing statement entries through the dashboard, reconcile against balances and mark the covered interval and source. Preserve a visible record of the repair.

## Transaction history

Transactions is the complete posted activity ledger for every included account, including registered accounts. Default to all activity for the current reporting year, newest first. Offer **All years** for the full history. **Buys and sells** includes every posted buy and sell, regardless of whether it appears on a tax report. Keep reinvestments, income, fees, adjustments and transfers visible under All activity. Preserve distinct fills where supported and link provisional execution evidence to its posting without duplicating it. A proposed order never appears as an executed trade.

Show date, owner, account type and number, action, symbol, units, native price and fee, signed CAD amount and source. Retain the trade date, settlement date, native amounts and applied FX rate in the detail and export. Use a compact row per transaction on small screens. The CSV follows the current filters. The contributions filter and net contribution total exclude trading activity. Performance drill-down opens the corresponding account and period with that filter selected.

A taxable sale links to that exact calculation in Capital gains. Its underlying events come from the same ledger. A registered sale has no capital-gain link. Keep the Annual reconciliation table on Performance independent of the tax report.

## From activity to performance

| Event | Account treatment | Household treatment |
| --- | --- | --- |
| Outside deposit or withdrawal | Signed flow on its effective date | Same signed flow |
| Transfer between included accounts | Withdrawal at source, deposit at destination | Exclude matched principal. Keep value in transit exactly once across dates. |
| Bank top-up to an internal transfer | Record the full destination receipt | Count only outside money as a contribution |
| Trade, currency exchange, dividend, interest or investment fee | Reflected in value and investment result | No external contribution |
| In-kind transfer | Use supported transfer-date CAD value on each side | Match included sides. Review missing value or counterparty. |
| Education savings grant | Contribution, following the workbook | Include once |
| Premium funded from an included account | Record the actual brokerage withdrawal once | One external withdrawal, with no additional flow when entering a policy value |

Use [existing savings reconciliation](external-accounts.md) for actual transit and bank top-ups. A recommendation, an order or an estimated payment is never a posted flow. Executions can explain current cash before posting. They must not duplicate posted activity. Do not assume matching amounts prove two unrelated transfers are linked. Preserve existing automatic completion when statement evidence suffices.

For new USD flows, preserve the original amount and dated conversion evidence. Prefer a documented CAD equivalent. Where absent, require an approved historical FX rule or manual CAD value. Never reprice past contributions with today's rate. Keep decimal amounts through calculation and round for display.

### Returns and valuation

- **Investment gain** equals closing value less opening value less net contributions. A positive deposit increases net contributions. A withdrawal reduces them. Show day P&L from the planner's previous-close calculation separately from this period calculation.
- **Lifetime money-weighted return** uses one XIRR over dated signed contributions and a negative final valuation. Combine cash flows for the household before solving. Never average account returns.
- **Annual and YTD returns** follow the workbook. Include the January 1 opening value, dated flows and negative closing value on the period end date. Drop zero flows. Convert the annualized solution to the actual invested span with `(1 + XIRR) ^ (elapsed_days / 365) - 1`, measured from the first to the last nonzero flow. A midyear start uses its actual first investment. Blank future periods and explain unsolved or ambiguous results.
- Save account-level CAD observations with timestamps on successful valuations. Reconcile their sum plus explicit transit and source adjustments to the household total. Use the Vancouver reporting date. Keep broker and statement effective dates separate. Preserve existing daily latest and intraday high semantics for tactical decisions. A performance backfill must never rewrite tactical peaks or trigger a trade.
- At rollover, propose the last verified year-end values as next year's openings. Mark the close provisional until late activity, valuations and any gaps reconcile. If December 31 is missing, show the last observation's actual date and request evidence. A confirmed correction recomputes dependent periods and retains its source.

## Capital gains

[Capital gains](dashboard-mockup.html#tax) is an accountant-review worksheet for realized security dispositions. Include **both personal taxpayers and the corporation from the first release**. Only mapped non-registered securities accounts contribute sales. No household tax total. Exclude registered accounts, insurance and savings interest from the disposition report. Use each owner's reporting period, including the configured corporate fiscal year-end. A legal taxpayer may have several non-registered accounts. Selecting one filters its sales while preserving the taxpayer's full applicable cost pool.

### Evidence and calculations

1. Store every posted buy, sale and relevant adjustment from the start of collection, including closed positions. Keep trade, settlement and posting dates, source and revision, account and owner IDs, security identity, units, native currency, gross amount, commission, outlays, net amount and exchange-rate evidence. Match executions to posted trades without counting both. Keep same-day fills distinct. Imported opening positions, additions and corrections retain their source. Do not treat trade proceeds as portfolio contributions.
2. Seed units and adjusted cost base (ACB) in CAD immediately before the first supported period from a reconciled prior closing record or replay verified history from inception. Include other accounts of the same taxpayer holding identical property. Never infer opening cost from market value, a current position or a filename. A verified flat position is different from missing history. Provide a local historical import and mapping preview by taxpayer. Use the corrected performance workbook for performance only. Its deposits are insufficient to establish security cost.
3. Pool identical property per beneficial tax owner across eligible accounts and currencies using a confirmed security mapping. Preserve the same pool on a journal between CAD and USD listings of the same property. Review transfers between owners, ambiguous identities and corporate actions. A ticker alone cannot establish identity.
4. Preserve actual event chronology and intraday ordering. Use settlement dates for the ordinary listed sale worksheet and broker comparison, with tax-year exceptions flagged for review. Keep the FX date and source for each purchase, disposition and fee. Use the applicable historical CAD equivalent, with a documented [Bank of Canada daily rate](https://www.bankofcanada.ca/rates/exchange/daily-exchange-rates/) where appropriate. Preserve approved exceptions. Never apply the sale-date rate to historical cost or reuse a single annual rate by default. Flag missing rates or unresolved dates.
5. Buys add units and CAD cost including acquisition fees. Reinvestments with units add both. Track verified reinvested distributions without new units separately. Return of capital reduces ACB without changing units. Reconcile issuer and T3 adjustments without double counting. Detect a below-zero cost adjustment or unsupported event and hold the affected result for review. Splits preserve total cost. A full sale clears the pool before a later purchase.
6. Immediately before each sale, compute average CAD cost as pooled ACB divided by units held. Allocate that cost to units sold. **Gain or loss = gross CAD proceeds − allocated ACB − selling costs.** Reduce units and pooled cost by the sale. Never deduct a commission twice from net proceeds. Use full decimal precision internally, exposing rounding differences in reconciliations.
7. Screen loss sales for possible superficial losses, including acquisitions during the 30 days before and after the sale and continued ownership at the end of that period. Flag possible affiliated and registered-account acquisitions for review without adding those sales to taxable totals. Check corporate loss restrictions separately. Missing outside holdings and an incomplete review window remain explicit. Do not automatically deny or transfer losses. Allow documented accountant adjustments and rerun later balances from the affected event.

### What the report shows

- Choose taxpayer/account and tax year. Show CAD proceeds, allocated cost, selling expenses, realized gain/loss and review status. A draft identifies missing or disputed amounts. Never silently total only the resolved rows as if complete.
- Expand a security, then a sale. Show source transaction IDs, dates, currency and conversion, units and ACB before, average per unit, units sold, proceeds, fees, arithmetic, remaining units and ACB. Link to dated buys, reinvestments, adjustments and transfers. A grouped total always expands to its underlying fills.
- Show a chronological ledger per security. Check units, cost and proceeds against available evidence automatically. Display a discrepancy only when it needs attention, with the first affected event and the downstream impact. Do not require an accountant comparison, a second manually maintained ledger or a success badge to use the report. The [CRA T5008 guide](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4091/t5008-guide-return-securities-transactions.html) explains why a broker cost can differ from adjusted cost base.
- Export the filtered summary and full calculation trail in CSV, plus a printable statement. Include draft/review status, source, period, generation date and revision. Corrections reopen affected years and retain prior versions. Let an administrator record an accountant-reviewed close. Keep complex determinations, tax payable, loss carryovers and filing outside the application.

**Private acceptance exercise.** Replay the three 2025 taxable accounts before relying on current-year results. Validate settlement dates and opening pools against actual records. Include multiple same-day sales, a full disposal followed by a repurchase, USD trades, reinvestments and a differing opening cost. Compare by owner, security and disposition. Reconcile units exactly and explain every cent of difference, recording the accepted source without overwriting originals. The 2027 performance handoff cannot serve as the tax-history cutoff.

**Reference rules.** See the [CRA capital gains guide](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4037/capital-gains.html) for foreign amounts, identical properties and superficial losses, [mutual fund guidance](https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/about-your-tax-return/tax-return/completing-a-tax-return/personal-income/line-12700-capital-gains/completing-schedule-3/tax-treatment-mutual-funds.html) for distributions and ACB, and [T2 Schedule 6 guidance](https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4012/t2-corporation-income-tax-guide-chapter-3-page-3-t2-return.html) for corporate dispositions and loss adjustments. Review rules for the selected tax year with the accountant before final use.

## Life insurance

Show a single [card below Account summary](dashboard-mockup.html#policyValues). Keep historical amounts in private state. The preview uses fictional figures.

| Measure | Calculation and date |
| --- | --- |
| Amount invested | Sum all actual payments to date, including the initial payment, premiums and additional deposits. Count a combined payment once. Show the most recent payment date. |
| Cash value | Latest dated cash value. For December 31 use the confirmed cash surrender value. Keep an anniversary statement’s total cash value on its own date. |
| Annualized return | Apply the workbook’s lifetime XIRR method to dated policy payments and the negative cash value on its effective date. Show the dollar gain or loss separately. Exclude insurance coverage from both calculations. If dates or payment history are incomplete or no unique rate exists, show an unavailable return. |
| Joint last-to-die benefit | Show the latest reported amount of insurance and its effective date. Keep cash value separate from coverage. |

Expand **Add or edit a value** to enter a date and either or both amounts in CAD. Keep the saved value of a blank field. Allow zero, reject negative values and preserve cents. Default to the previous December 31 during January. Show existing amounts for a selected date. A cash-only update leaves the prior coverage amount and date intact. A benefit-only update leaves the cash value and return intact.

Expand **Record payment** on the life insurance card, or follow the link from Transactions to [the same form](dashboard-mockup.html#payments). Enter the actual payment date and positive CAD amount, then choose **Add payment**. Show payments newest first. **Edit** corrects a payment in place, even if the date changes. Keep distinct payments made on the same date.

Update the amount invested immediately. Calculate return and dollar gain using only payments through the cash valuation date, and display that date alongside both. Later payments enter the calculation when a new cash value covers them. Recording a payment never increases the reported cash value or death benefit automatically.

Import historical policy payments separately from brokerage flows. A brokerage withdrawal alone cannot establish the policy payment amount or date. Recording the payment never creates another brokerage withdrawal. These policy records have no allocation target, buying power or effect on household results.

## Migration and data ownership

1. **Freeze a reference copy for verification.** Read locally without executing macros. Propose December 31, 2026 as the inclusive historical close, subject to final valuations. Use the next day for new activity. Begin collecting as soon as possible, even if UI work is incomplete. Backfill to the boundary at first deployment and check overlap for late postings.
2. Map workbook account labels to stable private account keys across broker changes. Import each transaction's date, signed amount and account, plus dated balance observations and inclusion rules. Exclude synthetic current-holdings rows, spreadsheet notes and empty future sections. Preserve both legs as entered. Historical returns use recorded dates exactly. Investigate differences before changing imported classifications.
3. Compare counts, opening and closing balances, net contributions, gains and every saved return against a private reference report. Require exact counts, money within one cent and returns equal at workbook display precision. Repeat the import without duplicates. An overlap is evidence to reconcile, never a second financial entry. Revalidate the final workbook if it changes.
4. In parallel, reconcile the first new period against broker and savings statements. Keep Excel available as a read-only reference. Stop manual upkeep once the historical and live checks pass. A failed trial must leave the original workbook and production state intact.

### Proposed hosted storage

Use one Fly Machine with SQLite on an encrypted [persistent volume](https://fly.io/volumes/). A single writer suits a household and removes the need to reconcile Git commits between computers. A single host can be unavailable during maintenance or failure. Accept that tradeoff only with tested recovery.

| Responsibility today | Proposed replacement |
| --- | --- |
| Private settings file | Import and validate settings privately. Preserve a versioned configuration with an authenticated operator update path. Allow administrators to preview, apply and revert validated settings. |
| Encrypted tokens and Git publication | Only the server can refresh brokerage access. Encrypt rotating credentials in the database with a key held separately. Store deployment secrets such as that key, the OAuth client secret and session secret outside the database and source tree. |
| Encrypted data files | Migrate portfolio history, FX and tactical state, redemption lots, savings evidence and transfer tracking including outstanding intent. Store activity, coverage, valuations, overrides and policy records in the same database. |
| Scheduled Actions and private issues | An external scheduler wakes the app twice daily. Use a narrowly authenticated, idempotent sync trigger with no access to financial responses. Monitor successful completion independently and deliver private alerts. Never expose portfolio details in the public code repository. |
| Git history and recovery | Record corrections and configuration versions. Use automatic encrypted, consistent database backups outside Fly with separate recovery keys. Keep volume snapshots for quick recovery. Verify restores in isolation. |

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
- Issue a revocable server-side session in a Secure, HttpOnly, SameSite=Lax cookie. Recheck authorization on every protected request. Enforce idle and absolute expiry, revoke on logout and disable persistent sign-in by default. Protect mutations against cross-site requests and disable financial response caching.
- Keep Google login, scheduled job authentication and Questrade credentials independent. No real financial data in public fixtures, logs, issue bodies or screenshots. No third-party analytics. Serve chart scripts locally.

## Browser and console transition

Use one Python calculation path for scheduled and interactive runs. Proposed stack includes FastAPI, server-rendered Jinja templates and bundled interactive charts.

- Keep page reads side-effect free. After sign-in the visible client automatically requests due work through a protected endpoint. Serialize writes and check the record version on edits from multiple tabs or devices. A stale edit must offer a reload before overwriting newer evidence.
- Move day P&L, funding details, blocked sales and redemption reviews out of terminal formatting into shared report data. Preserve the distinction between available cash, pending payout and executable trades. Remember transfer recommendations only after the current authenticated plan is displayed successfully. Background sync and page preloading cannot create intent.
- Retire the interactive terminal report at cutover. Replace the private workflow's `python main.py --sync` invocation with the hosted sync trigger. Update the launch instructions, tests, import tools and deployment documentation. Review the breaking change with the owner before removing the terminal renderer and Git state machinery.
- No order placement, money movement, automatic advisor email or automated insurance decisions.

## Delivery and acceptance

| Stage | Exit check |
| --- | --- |
| 1. Protect new history | Replay duplicate and late rows, identical legitimate deposits, a missing account, empty days, DST, a gap over 30 days, a 504, an FX outage and a failed write. Verify catch-up and alerting with the home PC off. Keep current collection running until handoff. |
| 2. Reproduce historical results | Verify the full private comparison, isolation from tactical history and repeatable import. Test partial-year accounts, negative years, missing evidence and excluded policies. |
| 3. Use the dashboard | Verify all Overview ranges against each account and the household, trade filters and sale links, scoped CSV round trips, corrections across year boundaries, transfers, savings uploads, independently dated policy values, XIRR against the workbook, same-date edits and unchanged investment totals. Test stale views, denied Google IDs, revoked sessions, unauthenticated API requests and access from another device. |
| 4. Review capital gains | Reconcile the historical corporate and both personal worksheets, validate same-owner pooling, registered exclusions, fees, currency, a loss spanning year-end and an amended distribution. Verify drill-down and exported totals. |
| 5. Prove administration and monitoring | Start a blank deployment with different owners and account counts. Verify a denied login, equal access for approved administrators, revocation and last-administrator protection, invalid config rollback, mismatched token, duplicate or discontinuous statements, a stalled job and an interrupted credential rotation. |
| 6. Retire the console and hand off state | Compare plans from identical inputs, including FX, restricted sales, cash, transfer intent, GICs and projections. Pass the handoff, restore and rollback checks above before archiving anything. |

Test automatic refresh with simultaneous tabs and two devices, a rapid reopen after completion, hidden tabs, a market close, delayed quotes, HTTP 429 and a scheduled run overlapping a browser visit. Verify one fetch per due dataset, automatic recovery, no skipped activity windows, no unauthorized exports or edits and no tactical or transfer writes from quote polling.

## Decisions for review

| Question | Recommended first version | Why it matters |
| --- | --- | --- |
| How should we compare returns? | Keep workbook XIRR. Add time-weighted returns and a matching CAD total-return benchmark together once reliable valuation and flow timing exist. | Comparing a personal cash-flow return directly to an index can obscure the effect of deposit timing. |
| How should we price historical USD flows without a broker CAD amount? | Use a dated, reproducible reference rate with a documented non-trading-day rule, or a confirmed manual value. Decide the source before automation. | The choice affects reported contributions and gains permanently. |
| Where should alerts and backups go? | Use a private alert channel and an independent encrypted backup destination. Confirm providers and run a delivery and restore test. | The scheduler and the dashboard can both be unavailable. |
