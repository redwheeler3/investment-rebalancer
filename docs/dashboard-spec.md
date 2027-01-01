# Household investment dashboard

**Draft for review** · [Open the interactive mockup locally](dashboard-mockup.html) · [Current architecture](architecture.md)

A household should be able to close the year, check returns and review a rebalance without maintaining a second ledger in Excel. Opening the app should answer three questions. How much do we have, how much did our investments earn, and what needs attention?

## Decisions so far

- The browser becomes the only user interface. Retire the interactive console completely after verifying parity. Keep unattended sync and operational logs.
- Preserve the figures, actionable alerts and conditional sections of the [rebalancer report](../src/display.py). Keep the complete plan together and order actions by what funds them.
- Host the dashboard on Fly.io for access from home, work and mobile. Collection must continue with the home computer off and nobody signed in.
- Use Google sign-in exclusively with a private allowlist. No email links, codes, passwords or public registration.
- Import the workbook once. Keep dated cash flows and valuations. Discard deposit and withdrawal notes. Charts and the underlying numbers belong together.
- Keep the insurance policy separately visible and outside combined investment results, consistent with the workbook. Account for its annual funding and year-end information requests.
- These are design requirements. The current system still uses the console. Defaults below are proposals until reviewed.

## A normal visit

Open the dashboard over HTTPS and sign in with Google. Show the last successful snapshot, its timestamp and missing sources immediately. Refresh retrieves current brokerage data and prices, reconciles movements and builds the plan. Upload a savings CSV through the authenticated browser when available. Validate its account and continuity before replacing cached evidence, then discard the upload. Show progress in the page. A failed refresh leaves the last good view dated and disables stale trade instructions. Browsing saved history needs no broker call.

| View | Main question | What the user can do |
| --- | --- | --- |
| Overview | What do we own and how are we doing? | See value, day P&L, YTD and lifetime performance, growth, peak and drawdown. Inspect holdings and account balances. Check current allocation accuracy and open the plan or an outstanding task. |
| Today (proposed) | How are my holdings doing at work? | Use synced positions without re-entering trades in a second tracker. Show price and position timestamps separately, quote delays and daily moves by holding. Offer a percentage-only view with amounts and quantities omitted from the response. |
| Performance | What did we earn? | Choose household or account, period and year. Inspect growth, annual return bars, net flows versus gains and an expandable opening-to-closing table. Drill into the dated flows behind a number. |
| Rebalance | What should I do next? | Compare weights with targets, review restrictions and pending activity, then follow the plan from initial funding through trades and any remaining transfers. Inspect the projected result. |
| Transactions | Is the record complete? | Filter by date, account, category, source or review status. Inspect coverage, resolve an ambiguous movement, link transfers, correct a classification or enter a missing flow. Preview affected totals before saving. |
| Insurance | What is outstanding this year? | Follow the year-end request, premium payment and statement separately. Review dated values and copy the accountant summary. |

Use CAD for reported totals. Show native currency, rate and effective date on drill-down. Pair charts with accessible numbers, visible dates and keyboard controls. Keep account and period context when drilling down and returning. Use individual annual points before daily history begins. Never invent daily observations, missing year-end balances, or zero returns. Show balance drawdown separately from investment return. A withdrawal can reduce the balance.

### Proposed navigation

Overview and Rebalance are separate destinations using the same portfolio snapshot. Overview ends with holdings and account summary. Its allocation summary gives a brief reason to open Rebalance, including pending work when no trade is available. Show insurance reminders only while outstanding. Keep routine activity status beside the snapshot date and direct coverage issues to Transactions.

Rebalance opens at the plan summary. Keep current vs target allocation, every applicable follow-up, recommended trades and projected allocation together on that page. Link to the Overview tables for account and holding detail. Returning to Overview preserves the selected chart range. Opening the overview summary alone never records transfer intent.

The offline mockup uses fictional data. Open [Overview](dashboard-mockup.html) or compare [sending money to Saven](dashboard-mockup.html#rebalance) with [withdrawing from Saven and converting sale proceeds](dashboard-mockup.html?example=incoming#rebalance). Other examples show [pending settlement](dashboard-mockup.html?example=waiting#rebalance) and [within tolerance](dashboard-mockup.html?example=quiet#rebalance). The app selects the applicable sections automatically. There is no report selector. The preview does not connect to the broker or simulate authentication, hosting or Today.

### Portfolio growth

Lifetime compares portfolio value with cumulative net contributions since inception. The gap shows lifetime investment gain or loss.

YTD starts both lines at the January 1 opening balance before any transactions that day. Plot actual portfolio value against **Jan 1 balance + deposits − withdrawals** on one CAD scale fitted to the year. Step the second line on each dated external flow. Internal transfers have no effect on the household comparison. The signed difference at each observation is the investment gain or loss so far this year. If the opening valuation is missing, flag it and withhold the comparison.

For example, both lines start at $350,000. A $5,000 deposit lifts both to $355,000 with zero investment gain. If the portfolio then reaches $360,000, the gap shows a $5,000 YTD gain. A subsequent $2,000 withdrawal lowers the lines to $358,000 and $353,000 respectively and leaves the gain unchanged.

Show the selected date and both exact values on pointer, touch or keyboard inspection. In YTD, retain the latest value, the low of recorded daily values and the highest recorded intraday value. Show YTD net flows and gain separately. Retain the dated all-time high and drawdown in dollars and percent in either view.

### Report content and order

Show all applicable rows on their respective pages. Reuse the planner's results, including its configured tolerance and cash restrictions. Compare each section against the same console input before retiring the renderer.

| Section | Required detail |
| --- | --- |
| Overview summary | Household CAD value, day P&L and percentage, current accuracy, peak and drawdown. Link to the plan when tactical deployment is active. |
| Portfolio holdings | Symbol, quantity, native price, CAD value and day P&L in CAD and percent. Distinguish unavailable prices from zero change. Include CAD and USD cash, exchange rate, external balances, transit, offsets and totals. |
| Account summary | Owner, type, account number (masked with reveal), total CAD value, native CAD and USD cash, position count and symbols. Show savings evidence dates and adjustments separately. Reconcile to holdings without treating savings as available brokerage cash. |
| Rebalance summary | Plan status, current accuracy and projected accuracy when available. During active tactical deployment show the regime, equity/fixed split, reference high and date, drawdown and next recovery/deployment thresholds. |
| Current vs target allocation | Per-symbol weights, target, signed drift in percentage points, status and comparison bar. Preserve cash rows, GIC grouping, zero targets and the treatment of excluded holdings. |
| Temporary holdings | Show excluded symbol, quantity, account and reason even when there is no new conversion. |
| Currency conversions | For each Norbert's Gambit show account, direction, DLR symbol, quantity, price, source and destination amounts including the fee. |
| Saven transfers | Show route, CAD amount and status including planned, in transit, sent awaiting activity, received or awaiting export. Never repeat principal already in motion. |
| Peakhill redemption eligibility | Show account, symbol, eligible versus held units, next eligibility date and suggested mature units or reason a sale is blocked. Exclude unposted proceeds from buying power automatically. |
| Recommended trades | Group by account within each step, sells before buys. Include symbol, action, quantity, native price, estimate and funding dependency. Preserve manual GIC amounts. Say explicitly when there are no orders. |
| Projected allocation | Follow the final planned action with projected weights, targets, drift, status and accuracy when a projection exists. Include transfers and conversion fees once. State which actions the projection assumes. |

Hide empty follow-up sections. A blocked redemption or transfer in progress can appear even with no executable trades. Show the reason in the affected row. Reserve warnings for specific conditions that change what the user needs to do. Omit routine reminders and explanations of rules the planner already enforces. A collection alert must never hide a separate funding or redemption issue.

### When to act

Use the final plan to determine timing per account and currency. A section heading groups related work. Only the named dependent operation has to wait. For example, a pending Margin deposit does not hold up an RRSP sale.

| Stage | What belongs here |
| --- | --- |
| Status and reviews | Separate Peakhill reviews, restrictions and movements already in progress from new instructions. Show remaining dependencies without asking the user to repeat a transfer or conversion. |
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

## From activity to performance

| Event | Account treatment | Household treatment |
| --- | --- | --- |
| Outside deposit or withdrawal | Signed flow on its effective date | Same signed flow |
| Transfer between included accounts | Withdrawal at source, deposit at destination | Exclude matched principal. Keep value in transit exactly once across dates. |
| Bank top-up to an internal transfer | Record the full destination receipt | Count only outside money as a contribution |
| Trade, currency exchange, dividend, interest or investment fee | Reflected in value and investment result | No external contribution |
| In-kind transfer | Use supported transfer-date CAD value on each side | Match included sides. Review missing value or counterparty. |
| Education savings grant | Contribution, following the workbook | Include once |
| Premium funded from an included account | Brokerage withdrawal, separate policy premium when paid | One withdrawal from the investment portfolio |

Use [existing savings reconciliation](external-accounts.md) for actual transit and bank top-ups. A recommendation, an order or an estimated payment is never a posted flow. Executions can explain current cash before posting. They must not duplicate posted activity. Do not assume matching amounts prove two unrelated transfers are linked. Preserve existing automatic completion when statement evidence suffices.

For new USD flows, preserve the original amount and dated conversion evidence. Prefer a documented CAD equivalent. Where absent, require an approved historical FX rule or manual CAD value. Never reprice past contributions with today's rate. Keep decimal amounts through calculation and round for display.

### Returns and valuation

- **Investment gain** equals closing value less opening value less net contributions. A positive deposit increases net contributions. A withdrawal reduces them. Show day P&L from the planner's previous-close calculation separately from this period calculation.
- **Lifetime money-weighted return** uses one XIRR over dated signed contributions and a negative final valuation. Combine cash flows for the household before solving. Never average account returns.
- **Annual and YTD returns** follow the workbook. Include the January 1 opening value, dated flows and negative closing value on the period end date. Drop zero flows. Convert the annualized solution to the actual invested span with `(1 + XIRR) ^ (elapsed_days / 365) - 1`, measured from the first to the last nonzero flow. A midyear start uses its actual first investment. Blank future periods and explain unsolved or ambiguous results.
- Save account-level CAD observations with timestamps on successful valuations. Reconcile their sum plus explicit transit and source adjustments to the household total. Use the Vancouver reporting date. Keep broker and statement effective dates separate. Preserve existing daily latest and intraday high semantics for tactical decisions. A performance backfill must never rewrite tactical peaks or trigger a trade.
- At rollover, propose the last verified year-end values as next year's openings. Mark the close provisional until late activity, valuations and any gaps reconcile. If December 31 is missing, show the last observation's actual date and request evidence. A confirmed correction recomputes dependent periods and retains its source.

## Annual insurance workflow

Keep actual provider names, policy references, due dates, contacts, amounts and correspondence in private state or the user's own records. The public examples use generic labels. A policy has dated valuations and premiums, with no allocation target or brokerage buying power.

| When | Dashboard task | Completion evidence |
| --- | --- | --- |
| Early January | Request **cash surrender value and payout value as of December 31 of the prior year**. Offer copyable request text. Record request date and surface a follow-up after a proposed seven days. | Enter each value with its effective date and receipt date. Allow a missing payout to remain pending. |
| When values arrive | Prepare a concise accountant summary showing the policy label, December 31 date and cash surrender value. Keep payout separate. | User marks the summary shared. No automatic email or attachment storage. |
| Before premium due date | Show the expected amount and date from the latest notice. Prompt early enough to move funds from brokerage to bank and then pay the insurer. | Match a posted brokerage withdrawal. Confirm bank receipt and insurer payment separately. A withdrawal alone cannot prove payment. |
| Spring statement | Record its own as-of date and cash value. Compare the premium with the payment already recorded. | Link the existing payment or flag a difference. A later statement must not replace the December 31 value. |

Track the reporting year separately from the payment year. January's work can finish while the spring payment remains open. The intermediate bank is outside the investment portfolio. Never treat this route as a savings transfer or carry its cash as investable transit. Preserve the actual brokerage debit and premium dates and amounts even if they differ. Use cash surrender value for standalone policy performance only when dated evidence exists. Payout is informational. Show stale values with their dates. Do not treat premiums as increases in cash value.

## Migration and data ownership

1. **Freeze a reference copy for verification.** Read locally without executing macros. Propose December 31, 2026 as the inclusive historical close, subject to final valuations. Use the next day for new activity. Begin collecting as soon as possible, even if UI work is incomplete. Backfill to the boundary at first deployment and check overlap for late postings.
2. Map workbook account labels to stable private account keys across broker changes. Import each transaction's date, signed amount and account, plus dated balance observations and inclusion rules. Exclude synthetic current-holdings rows, spreadsheet notes and empty future sections. Preserve both legs as entered. Historical returns use recorded dates exactly. Investigate differences before changing imported classifications.
3. Compare counts, opening and closing balances, net contributions, gains and every saved return against a private reference report. Require exact counts, money within one cent and returns equal at workbook display precision. Repeat the import without duplicates. An overlap is evidence to reconcile, never a second financial entry. Revalidate the final workbook if it changes.
4. In parallel, reconcile the first new period against broker and savings statements. Keep Excel available as a read-only reference. Stop manual upkeep once the historical and live checks pass. A failed trial must leave the original workbook and production state intact.

### Proposed hosted storage

Use one Fly Machine with SQLite on an encrypted [persistent volume](https://fly.io/volumes/). A single writer suits a household and removes the need to reconcile Git commits between computers. A single host can be unavailable during maintenance or failure. Accept that tradeoff only with tested recovery.

| Responsibility today | Proposed replacement |
| --- | --- |
| Private settings file | Import and validate settings privately. Preserve a versioned configuration with an authenticated operator update path. Keep targets and tactical rules read-only in the dashboard initially. |
| Encrypted tokens and Git publication | Only the server can refresh brokerage access. Encrypt rotating credentials in the database with a key held separately. Store deployment secrets such as that key, the OAuth client secret and session secret outside the database and source tree. |
| Encrypted data files | Migrate portfolio history, FX and tactical state, redemption lots, savings evidence and transfer tracking including outstanding intent. Store activity, coverage, valuations, overrides and policy records in the same database. |
| Scheduled Actions and private issues | An external scheduler wakes the app twice daily. Use a narrowly authenticated, idempotent sync trigger with no access to financial responses. Monitor successful completion independently and deliver private alerts. Never expose portfolio details in the public code repository. |
| Git history and recovery | Record corrections and configuration versions. Use automatic encrypted, consistent database backups outside Fly with separate recovery keys. Keep volume snapshots for quick recovery. Verify restores in isolation. |

Use [request-triggered wake](https://docs.fly.io/launch/autostop-autostart) and test that the Machine stays awake until collection, token persistence and backup work finish. A scheduler inside a suspended process cannot wake it. A successful HTTP response alone does not establish complete coverage.

[Questrade refresh tokens](https://www.questrade.com/api) are single-use. Serialize scheduled and interactive refreshes per login. Commit each encrypted replacement before the next broker call. Preserve an independent encrypted recovery copy on rotation. If saving or recovery fails, halt further rotation and alert immediately. Retry saving the replacement, never blindly repeat the exchange. A restored database may contain a spent token. Recover the latest verified credential or reauthorize before resuming. Invalidate restored browser sessions.

### Retiring the private state repository

**Proposed end state:** the public source repository remains. The hosted app has no runtime Git dependency or access to the private state repository. Archive the old repository only after migration. Deletion is a separate decision.

1. Keep the existing [state publisher](../src/state_sync.py) and private workflow authoritative during development. Rehearse import with an isolated copy and broker access disabled. Compare account mappings, balances, histories, outstanding transfers, eligibility, tactical state and proposed trades.
2. Verify off-host restore, a missed wake-up, failed token persistence, recovery and private alert delivery. Preserve drift alerts at displayed accuracy ≤95%, prolonged sync failure alerts after 48 hours and immediate token alerts.
3. At an approved cutover, pause the old scheduler and local refreshes, drain in-flight runs, confirm the latest state is published and import the final version. Enable exactly one writer. Verify a live rotation, both scheduled slots and a browser refresh. Check coverage across the handoff.
4. If rollback is necessary, stop hosted writes first and transfer current credentials and intervening changes back before resuming the old workflow. Never restart from a stale checkout. After verification, retire obsolete workflows, revoke unneeded credentials and retain a restricted archive for the agreed recovery period.

## Google sign-in and browser access

Follow the Google committee sign-in pattern using Authlib and [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect). Use a dedicated OAuth client, exact callback URL and separate secrets for this app. Request only identity and verified email. No Gmail access or email-based recovery.

- Validate state, nonce, signature, issuer, audience and expiry through the library. Require a verified email and an explicitly approved [Google account ID](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) (the `sub` claim). Enrol the owner through private deployment configuration. Never grant access to the first visitor or automatically relink a changed identity by email.
- Issue a revocable server-side session in a Secure, HttpOnly, SameSite=Lax cookie. Recheck authorization on every protected request. Enforce idle and absolute expiry, revoke on logout and disable persistent sign-in by default. Protect mutations against cross-site requests and disable financial response caching.
- Keep Google login, scheduled job authentication and Questrade credentials independent. No financial data in public fixtures, logs, issue bodies or screenshots. No third-party analytics. Serve chart scripts locally.

## Browser and console transition

Use one Python calculation path for scheduled and interactive runs. Proposed stack includes FastAPI, server-rendered Jinja templates and bundled interactive charts.

- Keep page reads side-effect free. Serialize writes and check the record version on edits from multiple tabs or devices. A stale edit must offer a reload before overwriting newer evidence.
- Move day P&L, funding details, blocked sales and redemption reviews out of terminal formatting into shared report data. Preserve the distinction between available cash, pending payout and executable trades. Remember transfer recommendations only after the current authenticated plan is displayed successfully. Background sync and page preloading cannot create intent.
- Retire the interactive terminal report at cutover. Replace the private workflow's `python main.py --sync` invocation with the hosted sync trigger. Update the launch instructions, tests, import tools and deployment documentation. Review the breaking change with the owner before removing the terminal renderer and Git state machinery.
- No order placement, money movement, automatic advisor email or automated insurance decisions.

## Delivery and acceptance

| Stage | Exit check |
| --- | --- |
| 1. Protect new history | Replay duplicate and late rows, identical legitimate deposits, a missing account, empty days, DST, a gap over 30 days, a 504, an FX outage and a failed write. Verify catch-up and alerting with the home PC off. Keep current collection running until handoff. |
| 2. Reproduce historical results | Verify the full private comparison, isolation from tactical history and repeatable import. Test partial-year accounts, negative years, missing evidence and excluded policies. |
| 3. Use the dashboard | Verify charts, corrections across year boundaries, transfers, savings uploads, premiums and separate January and spring values. Test stale views, denied Google IDs, revoked sessions, unauthenticated API requests and access from another device. |
| 4. Retire the console and hand off state | Compare plans from identical inputs, including FX, restricted sales, cash, transfer intent, GICs and projections. Pass the handoff, restore and rollback checks above before archiving anything. |

## Decisions for review

| Question | Recommended first version | Why it matters |
| --- | --- | --- |
| How should we compare returns? | Keep workbook XIRR. Add time-weighted returns and a matching CAD total-return benchmark together once reliable valuation and flow timing exist. | Comparing a personal cash-flow return directly to an index can obscure the effect of deposit timing. |
| How should we price historical USD flows without a broker CAD amount? | Use a dated, reproducible reference rate with a documented non-trading-day rule, or a confirmed manual value. Decide the source before automation. | The choice affects reported contributions and gains permanently. |
| Should an upcoming premium reserve brokerage cash? | Start with a reminder and visible funding requirement. Do not change buying power or trades until an explicit reserve policy is agreed. | The planner may otherwise invest money intended for the premium. |
| Which services should wake and monitor the app? | Use an external schedule and independent missed-run alerts. Choose the provider, private notification channel and backup destination before cutover. | The dashboard may stay closed for weeks. |
| Which settings belong in the UI? | Allow transaction corrections and policy inputs. Keep allocation and tactical rules read-only. | Changing a target changes the next trade plan. |
