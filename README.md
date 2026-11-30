# Market-Intelligence-Cloud
Cloud-based quantitative research, market data collection, sector rotation and cross-asset intelligence.

## Scope and safety

Independent, cloud-only market research. This public repository contains code only.
Do not add API keys, private records, licensed raw market data or private research outputs.
No local or self-hosted runners, no trading or orders, no access to unrelated repositories,
and no writes outside the dedicated private app-owned Drive storage. Only explicitly approved source pilots and validated derived reports may write there.

## Current operational status — 2026-11-30

- **Private macro and official news:** initial real capture + independent replay PASS. Fixed pilots: macro 2026-11-30–12-06 UTC; official news 2026-12-01–12-07 UTC. Scheduled execution and final coverage are not yet proven.
- **Private context and viewer:** real report created and independently validated against browser parser. 27 macro metrics (20 available at first report), 83 news entries. [Private viewer](https://duster1921.github.io/Market-Intelligence-Cloud/dashboard.html). Open the owner-only latest.json in the app-owned market_context_private_v1 folder using the viewer's local file input. Refresh via PRIVATE MARKET CONTEXT manual workflow; no report-refresh cron yet.
- **Crypto, stock and DEX analytics:** offline implementation and tests PASS. Live analytics, archive rights, production capture and scheduled refresh remain blocked. No substitution of synthetic data for actual market values.
- **Final verified code baseline:** 400/400 Python + 6/6 Node tests; independent actual private report contract PASS. [Evidence](https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46439363981/job/141919915753).
- No paid services, new credentials or execution of trades. Historical sections below are chronological records, not the current operational state.

## Phase A — Daily data feed acceptance

Run **Actions → DATA FEED ACCEPTANCE → Run workflow → main**.
GitHub-hosted Ubuntu, Python 3.11, read-only repository permissions, manual trigger,
12-minute timeout, one concurrent job. No scheduled jobs are enabled.

The probe requests daily history since 2019-01-01 from Yahoo Finance (27 ETFs),
Alpaca SIP (SPY and 11 sector ETFs, all corporate-action adjustments), and FRED (4 macro series). It validates exchange
sessions, prices, volume, duplicates, missing bars, freshness, common-session alignment,
and cross-source adjusted-return differences. Individual coverage >=99.5%,
core common-session coverage >=99%; cross-source median absolute return difference
<=10 bps and 95th percentile <=50 bps are provisional engineering checks, not trading edge.
Only the quality report is published in logs/artifacts; no raw historical dataset is exported.
The report includes a historical 5-minute SIP/IEX probe for the last completed regular session, separately from daily acceptance. Live freshness, sustained intraday availability, Drive and dashboard integration are not approved.

The tests are synthetic and run before any network requests.
A successful daily probe does not approve an intraday feed or live trading.
Review provider terms and usage rights before storing or redistributing market data.

## Next gates (not enabled)

1. Review actual daily provider results and resolve failures.
2. Qualify a 5-minute feed, latency, session calendar, rate limits and backfill.
3. Validate private cloud storage and dashboard integration.
4. Only then enable five-minute scheduled collection; GitHub schedules are best effort.
5. Evaluate regression, ACF, PCA, lead-lag and regime/volatility models on aligned history.

### Alpaca access and independent verification

Stooq is retired from this acceptance workflow because access could not be established.
Set repository Actions secrets ALPACA_API_KEY and ALPACA_SECRET_KEY using the Paper
Trading account. Do not send or store keys in code, logs, issues, artifacts or chat.
The workflow uses only GET https://data.alpaca.markets/v2/stocks/bars, never trading endpoints.
Explicit SIP daily history from 2019 with adjustment=all is required for the independent
crosscheck; IEX is never substituted silently. Pagination is bounded and validated.
SIP and IEX 5-minute raw OHLCV are probed separately on SPY and all 11 sectors for
the previous completed regular session (XNYS calendar including early closes).
The expected grid requires every bar; IEX gaps can reflect venue-specific inactivity,
not necessarily a transport error. A historical probe does not measure live latency.
A 401/403/429 is recorded without URL, response body or credentials. If the account
cannot access SIP, independent verification remains NO_GO; do not buy a subscription
automatically. All 22 offline tests execute before credentials are passed into the probe.
FRED availability does not certify full history or point-in-time release alignment;
BAMLH0A0HYM2 history is provider-limited (https://fred.stlouisfed.org/series/BAMLH0A0HYM2).
No raw market data is exported. No schedule is enabled.

## Phase B — Cloud Feed Acceptance (manual, not production)

The daily acceptance run #2 at 2026-11-27 12:03:52 UTC confirmed 27/27 Yahoo
and 12/12 SIP daily instruments, 1,987 common sessions, 12/12 return crosschecks,
and 22/22 offline tests. Historical 5-minute SIP: 936/936; IEX: 935/936
(one XLRE bar missing). Evidence:
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/45995471618/job/140493669426

Both previously deprecated Node 20 actions now use v6 (Node 24).
New cloud run required to confirm warning removal.

Run **Actions → CLOUD FEED ACCEPTANCE → Run workflow → main → market**.
Choose crypto any time, stock or both during regular NYSE trading after the
first 5-minute bar becomes eligible with a 17-minute delay (09:52 ET or later).
The stock probe uses an exact regular-session grid and checks delayed
current-session availability once. Closed or too early is NOT_RUN, not PASS.
The crypto probe uses Binance public market-data-only endpoint, 27 fixed USDT
pairs, 300 closed 5-minute bars each, exact common cutoff, and validates OHLCV,
taker volume, trade count and time sequence. Provider refusals are not bypassed.
A single successful probe is not proof of sustained availability or production readiness.
There are now 41 offline tests across feed validation and rotation metrics
(22 previously passed; 19 added, not yet executed).

## Phase C — Rotation metrics contract (pure function, not wired to real feed)

`scripts/rotation_metrics.py` accepts 122+ consecutive expected sessions of
adjusted closes (SPY + 11 sector ETFs) and raw regular-session dollar turnover
(11 sector ETFs only). The caller must supply a validated session calendar and
appropriate raw turnover; adjusted prices or adjusted volume must not be used for
raw turnover. Prefer VWAP × volume; otherwise label close × volume as a proxy.
The function calculates descriptive 1/5/20-day relative return, prior-120-session
OLS beta and residual z-score, prior-20-session turnover RVOL and share ratio,
5-session relative persistence and sector ETF participation. No future data
enters the rolling fit. No claim of ETF creation/redemption flow, constituent
breadth, predictive edge or profit. Missing symbols, missing sessions, nonfinite
data or invalid denominators fail closed. No actual results are published in this stage.

Production gates remain: sustained intraday reliability and backfill, private
output destination and data usage rights, integration on real data, research
validation with chronological holdouts and costs, then scheduling. Keep crypto
automation and local SOL projects untouched.

## Phase 3 — DEX and on-chain feed qualification (manual)

Run **Actions → DEX ONCHAIN FEED ACCEPTANCE → Run workflow → main** at any
time, independently of the stock/crypto cloud acceptance. No new credentials,
packages, paid subscriptions, local runners or schedules. The original stock
and crypto workflows remain unchanged.

Pilot networks: Solana, Ethereum, Base. Public provider contracts:
- DeFiLlama free endpoints: https://api-docs.defillama.com/llms-free.txt
- GeckoTerminal public API: https://api.geckoterminal.com/docs/index.html
- DEX Screener: https://docs.dexscreener.com/api/reference

The probe requests 31 consecutive UTC daily observations for each network
(stablecoin nominal USD-peg circulating amount, TVL USD, DEX volume USD).
The required last date is UTC today minus two days, allowing daily publication
lag; the most recent closed date is reported separately. Today's incomplete
daily observation is excluded. The USD-peg supply proxy is not marked-to-market
value, a bridge flow, or a measured net capital inflow.

For each network, choose the pool with greatest reported reserve among eligible
first-page GeckoTerminal pools (at least USD 100,000 reported reserve).
This is a dynamic API qualification sample, not a fixed research universe,
not a market-wide ranking and not a token recommendation. Request 48 exact
closed 5-minute USD/base OHLCV bars (four hours), with a two-minute cutoff
buffer. Require complete UTC grid, valid geometry, finite positive prices and
nonnegative volume. Strict missing-bar failure can reflect inactivity or provider
coverage. Verify the same chain/pool/token addresses and numeric fields on
DEX Screener, allowing explicit reversed base/quote orientation. This is identity
and schema verification only: unsynchronized rolling-volume windows are not
equivalent to closed candles; no price agreement or freshness claim is made
for DEX Screener snapshots without source timestamp.

The probe makes 18 initial HTTP requests (6 GeckoTerminal, 3 DEX Screener,
9 DeFiLlama), plus at most two bounded GeckoTerminal retries for HTTP 429.
GeckoTerminal attempts are paced by at least 20 seconds between starts. No redirects. Failed/blocked provider access is
recorded without response content. No raw values are published. The report
contains only counts, sample pool addresses, timestamps and quality metadata.
29 Phase 3 synthetic tests, 70 total (41 previously passed before Phase 3). A single PASS would
qualify only this limited snapshot. Bridge net flows, wallets, fixed pool
registry, continuous ingestion, storage rights, private storage, dashboard
integration and predictive research remain NOT_RUN. No automated collection.

Crypto cloud acceptance #1 already passed 27/27 spot pairs, 8,100 closed bars,
41/41 tests and no Node 20 warning:
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46000981773/job/140512251269
Stock current-session qualification remains pending.

### Phase 3 first-run repair (2026-11-27)

First online probe: 12 PASS, 4 FAIL, 2 BLOCKED. TVL and DEX volume passed
on all three networks; Solana and Base pool identity and 48-bar grids passed.
Stablecoin requests returned HTTP 404 on all networks, so the stablecoin
host is now https://stablecoins.llama.fi (TVL and volume hosts unchanged).
Ethereum pool selection returned ValueError without a detailed reason. EVM
pool IDs can be 20-byte addresses or 32-byte identifiers (singleton AMMs
such as Uniswap v4). Pool and token validation are now separate; token
addresses remain 20-byte EVM addresses. Exact pool and token matching,
liquidity minimum and all previous strict acceptance gates remain unchanged.
The bytes32 issue is a plausible cause, not proven from the first log.
Reports now expose only allowlisted validation reasons, not response bodies.
A fresh manual run must verify the repair; no production approval.

### Phase 3 run #3: rate limit handling (2026-11-27)

Run #3: 17/18 checks passed. All nine 31-day daily series passed;
Solana and Ethereum OHLCV and all three DEX Screener checks passed.
Base GeckoTerminal OHLCV returned HTTP 429. The initial stablecoin host
and Ethereum pool selection problems did not recur. The public GeckoTerminal
API documentation describes an approximate, variable rate of 10 calls/min:
https://api.geckoterminal.com/docs/index.html
We now pace GeckoTerminal attempts at least 20 seconds apart, honor Retry-After
(delta seconds or HTTP-date) with a conservative minimum 60-second cooldown,
and allow at most one retry per request and two retries total per run. If
Retry-After exceeds 90 seconds, the retry budget is exhausted, or a retry
returns 429, stop GeckoTerminal calls and fail closed; no other host or IP
rotation. Preserve the original common cutoff and 900-second freshness limit.
Report attempts, 429 responses, retries and wait duration. Shared public
provider quotas remain outside our control. No paid service or new secrets.
Seven new offline tests cover pacing and bounded retry behavior; not yet run.

## Private cloud storage — manual acceptance only

Feed gates: DEX #4 passed 18/18 checks, 279 daily observations, 144 five-minute
bars, 6 paced GeckoTerminal calls and 0 rate limits. Stock/crypto both passed
on 2026-11-27 (12/12 SIP current-session instruments with 24 bars, 27/27
Binance instruments with 8,100 bars; 70 offline tests on both):
- https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46011330095/job/140547299509
- https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46021104360

Use a dedicated Google Cloud project, enable Drive API, and authorize only
`https://www.googleapis.com/auth/drive.file` with a dedicated OAuth web client.
Personal My Drive storage uses user OAuth, not a service account. Never use
full Drive scope. OAuth Playground (own credentials) is a browser-only bootstrap:
https://developers.google.com/oauthplayground/
Register its exact HTTPS redirect URI in the client temporarily. An external
Testing app can issue refresh tokens that expire after seven days; for sustained
operation configure the consent screen appropriately and re-authorize after
publishing. Do not bypass Google warnings or enable billing/paid services without
owner approval. Remove Playground redirect URI after obtaining the refresh token
if no longer needed. Keep refresh token and client secret in GitHub Actions
secrets only, never in chat, issues, logs, artifacts or repository files.

Set Actions secret `DRIVE_OAUTH_JSON` to a JSON object with exactly
`client_id`, `client_secret`, `refresh_token`. The client refreshes access
tokens at runtime and rejects missing/unverified or broader scope.

Run **PRIVATE DRIVE STORAGE ACCEPTANCE → bootstrap** on main. The app creates
(or reuses) its own private folder named Market Intelligence Storage v1.
This is intentional: drive.file cannot automatically access an arbitrary existing
folder by ID. Move this new folder into the previously designated private
Market-Intelligence-Cloud folder using Drive UI. Set Actions secrets
`DRIVE_PROJECT_FOLDER_ID` (existing project folder ID) and
`DRIVE_STORAGE_FOLDER_ID` (new app-created folder ID from its URL).
Then run the same workflow with **acceptance**. The script checks exact parent,
owner-only permissions, schema marker, creates a small synthetic JSON canary
if absent, reads it back byte-for-byte, verifies SHA-256 metadata, and repeats
the lookup/write operation without duplicate creation. Never overwrite or
delete existing files. Drive-generated file IDs are reused for bounded retries
within a request. Unknown results or duplicate matches fail closed. This
single-writer synthetic test is not a proof of cross-job exactly-once ingestion.
Only sanitized status is published, no Drive IDs, OAuth secrets or market data.
14 added offline tests (84 total; 70 previously passed).
No scheduled workflow, production collector, provider redistribution approval,
partition/backfill implementation, real market data storage or private dashboard
publication is enabled yet.


## P1/P2 — Production collector candidate (manual gates)

The production OAuth token passed 84/84 tests and private storage acceptance,
including unchanged canary, exact SHA-256 readback and zero duplicates:
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46186758595/job/141108294137

New modules: `scripts/partition_store.py`, `scripts/binance_collector.py`,
`tests/test_production_collectors.py`. No additional dependency, service,
secret, scope or schedule. Existing acceptance workflows remain intact.

**PRODUCTION COLLECTOR P1 P2** supports:
- Push CI: offline tests only (no secrets or network market requests).
- Manual `synthetic`: private Drive integration using a separate app-created
  `p1_p2_synthetic_v1` folder, 27 symbols, fake prices, fixed 2020-01-01/02
  dates, initial partial partition, append, rollover, replay, exact readback.
- Manual `market_probe`: 12 closed real 5-minute bars per 27 fixed Binance
  Spot USDT pairs; validation only, no Google credentials or raw data writes.
- Manual `collect`: implemented but blocked unless repository variable
  MIC_BINANCE_RESEARCH_APPROVAL equals PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1.
  Do not set it until applicable REST market-data retention/use rights are
  clarified and owner approves private research collection. No live trading,
  order execution, public redistribution, or automated signals. Binance
  Vision dataset terms (2026-08-26) restrict use; applicability to public REST
  endpoints must not be assumed. See:
  https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md
  https://github.com/binance/binance-public-data/issues/502

Data contract: UTC millisecond open/close, symbol, OHLC, base and quote volume,
trade count, taker-buy base and quote volume, observed_at_ms (first successful
retrieval, not exchange publication time; never backdate it). Exact decimal
strings; deterministic gzip CSV, fixed universe registry and schema. No raw
market prices, folder IDs, balances, tokens or account usage in reports.

Storage: one direct dataset folder under the verified private storage root,
one gzip CSV per UTC day for all 27 symbols. Immutable registry anchors the
start date (previous UTC day at first approved real run); once a day is complete
it is sealed and never overwritten. Only current incomplete day can be updated,
with exact previous metadata verification, overlapping market bars checked
for discrepancies, preserved observations, multipart metadata/media update
on the same Drive ID, privacy and byte-for-byte SHA-256 readback. No deletes.
Checkpoint is derived from latest validated durable partition; no separate
cursor to lose. A gap inside existing historical partitions, duplicates,
unexpected source revisions, missing registry or unreadable data fail closed.
Backfill at most three UTC partitions per execution, 27 bounded requests/day,
no rate-limit bypass; incomplete backlog yields CATCHUP_REQUIRED, not PASS.
A replay at same cutoff reads existing data without a write. Single writer
GitHub concurrency group mic-private-storage across storage and collector
workflows. External concurrent edits are not supported; Drive list visibility
and cross-job exactly-once behavior must be tested; ambiguous create/update
outcomes are not blindly retried with a new ID. Historical partition metadata
is checked every run, latest bytes are revalidated; full historical audit,
tail deletion detection, month sharding/multi-year indexing are future gates.

Quota: app-visible logical bytes under dedicated storage root <=1 GB; minimum
2 GB free across account services using Drive about.storageQuota. Fail closed
on missing quota fields; no automatic purchases or removal. Conservative
incoming-byte budget even for updates; physical revisions and other Drive
data count in account quota, not necessarily in project logical bytes. Bounded
2 MB compressed/8 MB uncompressed file, 64 directories, existing 2,000-item
per-list cap; scale by monthly/yearly sharding before reaching these caps.
No paid runner, server, database or added package.

First run synthetic, then market_probe; assess reports before any real write.
Do not enable cron until actual provider rights, real readback/replay,
measured compression, catchup and seven-day pilot gates pass. No production
schedule at this commit. Tests and live evidence must be verified separately.


## P1/P2 synthetic acceptance evidence (2026-11-29)

Run 46279905838: 111/111 offline tests passed; live synthetic append failed
because the Drive multipart PATCH path duplicated `/files`. Fixed in
67aad0b8ccbfbbb43000927a38b21b8199c043d6; two regression tests added in
84b806d0499b341673b34c8edf1af6eb747325f1.
Run 46290008188: 113/113 offline tests, synthetic PASS, 7,857 rows,
2 partitions, zero new rows on replay, privacy and integrity PASS.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46290008188/job/141431243737
Real Binance probe in the production collector is still pending. No real
market data written; rights approval gate and production schedule unchanged.
Next: manual market_probe; then independent replay and real-collection gates.


## P2 market acceptance and P3 stock collector candidate (2026-11-29)

P2 production collector market_probe passed 113/113 tests and 324/324
closed 5-minute bars for all 27 symbols; no market data stored:
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46290615680/job/141433150604

P3 uses the existing Alpaca SIP data API and PartitionStore, with no additional
dependency, secret or infrastructure. Separate dataset folders:
stocks_sip_intraday_v1 (12 instruments, regular-session raw 5-minute bars)
and stocks_sip_daily_v1 (27 ETFs, raw daily OHLCV/VWAP/count plus adjusted
close as observed at retrieval). The 27-symbol daily SIP extension needs
live qualification; Yahoo remains an independent research probe, not a
production storage source. Do not chain separately captured adjusted close
snapshots into a total-return series: later corporate actions may change
adjustments; future research needs a coherent adjustment vintage or a
corporate-action-aware return calculation. VWAP times raw volume is a
turnover estimate, not fund flows.

XNYS calendar: UTC timestamps, New York session labels, DST, holidays,
early closes; 17-minute delayed cutoff, including final bars after close;
daily bars eligible from the next NY calendar date. Current partial session
and prior completed sessions are distinguished. Fixed registry, exact grid,
full prefix comparison, immutable completed sessions, first retrieval time,
bounded three-session catchup per dataset/run, same single-writer concurrency
group. Provider revisions fail closed; no silent overwrite or IEX fallback.
Existing project quota and privacy gates retained.

Run PRODUCTION COLLECTOR P3 STOCKS manually:
- synthetic: separate fake-data folders, November 25 and 27, 2026,
  78+42 intraday bars per symbol (1440 total), 54 daily rows; holiday,
  partial session append, rollover and replay.
- market_probe: current eligible delayed partial session or last completed
  session plus last completed daily session; no real data saved.
- collect: disabled unless MIC_ALPACA_RESEARCH_APPROVAL equals
  PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1. Do not enable until applicable
  provider and exchange retention/non-display rights and owner approval
  are confirmed. No public redistribution, no orders, no schedule.

Sources: https://docs.alpaca.markets/us/reference/stockbars
and https://docs.alpaca.markets/us/docs/about-market-data-api .
15 additional offline tests, 128 total expected; actual test results pending.
P1/P2 independent replay, provider rights, full real-data storage validation,
P3 live checks and production scheduling remain separate gates.


## P3 synthetic acceptance evidence (2026-11-29)

Run 46293216281 failed during dependency installation: lxml 6.2.1 source build required libxml2/libxslt development libraries. Pinning the previously successful lxml 6.2.0 wheel resolved the installation issue. P3 CI now also triggers on requirements changes.
Run 46300287503: 128/128 offline tests, synthetic PASS, 1,440 intraday rows and 54 daily rows across four partitions, zero new rows on replay, privacy and integrity PASS. No market data written; production schedule remains disabled.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46300287503/job/141463405855
Next gate: manual P3 market_probe for 12 intraday and 27 daily SIP symbols. Outside market hours this qualifies the latest completed session, not live current-session latency. Rights gate remains unchanged.


## P3 market acceptance and P4 DEX collector candidate (2026-11-29)

P3 market_probe passed all 128 tests, 12/12 SIP intraday instruments,
504/504 closed bars (42 per symbol) and 27/27 daily ETF observations,
zero missing, completed 2026-11-27 shortened session. No data stored.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46302440983/job/141470170809
Current-session production latency and real storage are separate gates.

P4 reuses PartitionStore and the existing paced public feed implementation.
Fixed pool IDs are the three successful samples from DEX acceptance #4;
no dynamic replacement or market-wide ranking. GeckoTerminal base/quote
identity must match the immutable per-dataset registry on each real run;
DexScreener verifies the token set, records source orientation explicitly.
A reversed source is not equivalent to the Gecko base price or buy/sell
direction. No synchronized price comparison is asserted.

Datasets:
- dex_bars_v1: 5-minute USD/base OHLCV for three fixed pools, one gzip CSV
  per UTC day, strict closed grid, two-bar overlap and first observed time,
  maximum two daily partitions per run, no invented zero-volume candles.
- dex_chain_v1: one immutable gzip JSON vintage per UTC retrieval date,
  all nine chain/metric series for the preceding 31 eligible days ending
  UTC today minus two days. Repeated observations across vintages are
  intentional: preserve revisions rather than rewriting history. Not
  official point-in-time publication timestamps; missed vintages cannot
  be reconstructed. Stablecoin nominal USD-peg supply, TVL USD and DEX
  turnover are not measured net capital inflows.
- dex_snapshots_v1: one gzip JSON file per UTC date, one observed batch
  per 30-minute slot, per-pool observed timestamp, source orientation,
  price, liquidity, rolling m5/h1/h24 volume and buy/sell counts. No
  source timestamp supplied by DexScreener; do not treat rolling windows
  as synchronized candles or add overlapping volumes. Missed slots remain
  missing, not backfilled. Replay within a slot is read-only. Past snapshot
  days are not touched by normal collection; their storage state is open,
  not sealed. Cross-day snapshot gap audit and vintage completeness audit
  remain future integration gates.

Gecko pacing retained (20 seconds between starts, bounded 429 retry).
Manual market_probe validates identities and 288 closed 5-minute bars
per pool, 279 daily observations, three snapshots; no real writes.
Synthetic mode exercises isolated folders and 873 bars, 558 chain
observations across two vintages, six snapshot rows across two slots
with one intentional missed slot, and zero new rows on replay.
15 additional offline tests; expected total 143, confirm actual CI.
Collect requires explicit repository variable MIC_DEX_RESEARCH_APPROVAL
= PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1 after applicable retention/use
rights and owner approval are confirmed. No schedule or new dependencies.
Bridge flows, wallet flow attribution and production soak are not enabled.
Sources: https://api.geckoterminal.com/docs/index.html ,
https://api-docs.defillama.com/llms-free.txt ,
https://docs.dexscreener.com/api/reference .


## P4 synthetic acceptance evidence (2026-11-29)

Run 46306902957: 143/143 offline tests, synthetic PASS, 873 bar rows across two daily partitions, 558 chain observations, six snapshot rows, one intentionally missing snapshot slot, zero new rows on replay, privacy and integrity PASS. No real market data written; production schedule remains disabled.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46306902957/job/141484223555
Next gate: manual P4 market_probe, fixed pool identity, 288 closed bars per pool (864 total), 279 daily observations and three snapshots. Provider rights approval remains required for durable market-data collection.


### P4 market probe repair — 2026-11-29

Run 46308149314: 143/143 offline tests passed; real DEX market probe failed with DEX_BAR_GRID. Exact pool and discrepancy were not reported, so root cause is unconfirmed. GeckoTerminal supports include_empty_intervals; request it explicitly to obtain provider-returned empty intervals. Do not generate local candles or reduce exact 288-bar qualification per pool. Zero reported USD volume is not proof of a trade; provider-returned empty intervals may contain carried prices and must not be interpreted as executed trades. Real bars registry records the new source policy; synthetic registry and existing files remain unchanged. Per-pool counts report missing, duplicate, unexpected and out-of-window timestamps even on failure; no prices or raw bodies. Three regression tests added (146 total expected). No schedule, no actual market data storage.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46308149314/job/141488165878
Public API: https://api.geckoterminal.com/docs/index.html


## P4 market acceptance evidence (2026-11-29)

Run 46312689878: 146/146 offline tests, fixed pools 3/3, 864/864
closed bars, 279 chain observations and three snapshots. All grid
errors zero, one provider-reported zero-volume Ethereum interval,
six Gecko requests, zero 429 and retries. No real market data stored.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46312689878/job/141502466094
P4 source qualification PASS; durable production collection is still gated.

## P5A macro/news source qualification candidate

First qualify 18 FRED graph CSV series (rates, dollar, volatility,
credit, oil, inflation, labor, output, consumption, GDP), five official
RSS feeds (Fed monetary policy and speeches, BLS, BEA, ECB), and one
GDELT DOC ArtList 24-hour query sample. Manual source test only, no
credentials, no persistent storage, no schedule. Fixed endpoints,
bounded response size, no redirect or rate-limit bypass; every source
reports its own PASS/FAIL without printing raw values or headlines.
Missing values are not filled. FRED dates are observation dates,
latest vintage is not a historical information set; ALFRED vintage API
requires separate key/qualification. RSS publication times are separate
from collector observation time; date-only or timezone-unknown is
explicit, Atom updated is not publication. GDELT seendate is provider
index observation, not publication; 250-record cap is marked and the
query is not exhaustive. No fabricated consensus/surprise values,
no causal attribution, no full article downloads. Provider/exchange
rights remain a separate gate for durable storage (including licensed
third-party FRED series). P5B will implement persistent observed
vintages and event metadata after source qualification; no real
collectors or existing dashboards changed.

Manual workflow P5A MACRO NEWS SOURCE QUALIFICATION:
.github/workflows/macro-news-source-test.yml
15 additional offline tests, 161 total expected (verify CI).

Sources:
https://fred.stlouisfed.org/docs/api/fred/series/observations.html
https://fred.stlouisfed.org/docs/api/fred/series/vintagedates.html
https://www.federalreserve.gov/feeds/feeds.htm
https://www.bls.gov/help/hlp_rss.htm
https://www.bea.gov/index.php/resources/for-developers
https://www.ecb.europa.eu/home/html/rss.en.html
https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/


### P5A source qualification repair — 2026-11-30

Run 46350275104: 161/161 offline tests passed. 18 FRED ReadTimeout,
GDELT ReadTimeout, BLS HTTP 403, BEA NEWS_URL. Fed monetary/speeches and
ECB passed (15 entries each). No storage. Root cause of remote timeouts
unconfirmed. Group FRED requests by frequency (five instead of 18);
validate each returned series independently, preserve blanks and dates,
never interpolate or resample. Stop after two consecutive transport
failures or explicit access refusal. GDELT read timeout 60s; same query,
same cap, no retry storm. BEA relative RSS links resolve against feed URL
and explicit permalink GUID only when link absent; actual failed item
not available, repair remains unverified. BLS refusal remains BLOCKED,
not PASS; no alternate host, spoofing or access bypass. Overall PASS
still requires all 24 source/series checks; six new tests (167 expected).
If FRED remains unavailable, qualify the documented keyed FRED/ALFRED
API separately; never expose key. No production schedule.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46350275104/job/141621972369


### P5A recovery: official keyed API and independent gates (2026-11-30)

Run 46380198118: 167/167 offline tests; FRED graph CSV timed out
again (two requests, circuit opened), GDELT timed out, BLS HTTP 403.
BEA now PASS (50 timestamped entries), Fed monetary/speeches and ECB
PASS (15 each). Evidence:
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46380198118/job/141717205803

Do not keep retrying the graph CSV endpoint: the active core path uses
the documented FRED API v1 at api.stlouisfed.org/fred/series/observations,
with a dedicated free account API key, stored only as Actions secret
FRED_API_KEY. No key or invalid format -> BLOCKED, no HTTP requests.
The previous CSV helpers remain only for offline regression/legacy
diagnostics, not active qualification. Eighteen bounded native-frequency
requests, explicit date vintage (America/Chicago date), no transform,
no pagination truncation, no interpolation, bounded circuit breaker,
no fallback to graph CSV. A dated vintage is not intraday PIT evidence.
Full historical ALFRED revision qualification remains separate.
No key or raw provider response printed or uploaded.

Manual profile core: 18 FRED series + four previously successful RSS
feeds (22 required); extended: BLS + GDELT (two required); all: all 24
required. Each run explicitly reports selected_gate, core_gate,
extended_gate and full_gate; untested sources NOT_RUN and excluded from
PASS counts. Core PASS never implies 24/24 or full P5A acceptance. This
is an explicit scoped recovery decision to avoid repeat calls to known
unavailable optional news endpoints. BLS remains blocked until authorized
access works; GDELT still unqualified, not a replacement for official news.
No geopol event coverage claim from the core profile. No automatic
schedule, no persistent market data, no modifications to P1-P4.
Ten new offline tests (177 expected). Source qualification pending.
Create key: https://fred.stlouisfed.org/docs/api/api_key.html
API: https://fred.stlouisfed.org/docs/api/fred/series_observations.html


### P5A native-period date repair (2026-11-30)

Run 46383742616: 177/177 offline tests, all 18 keyed FRED requests
attempted without circuit opening; 9 series passed, 9 monthly/quarterly
series failed FRED_API_OBSERVATION_RANGE; four core RSS feeds passed.
Core 13/22; extended not run. The failure pattern is consistent with
native period labels preceding a mid-period lookback start. The old
report did not include the offending timestamps, so exact returned
boundaries were not proven.
Fix: calculate per-series request start from the native observation
frequency: floor monthly and quarterly start to first day of native
period; keep daily/weekly start unchanged. Preserve strict requested
range, native labels, original values, dates, freshness, ordering,
duplicate and vintage checks. Include safe requested/received date
bounds and out-of-range counts even on range failure. No resampling,
no period-specific allowlist. Regression fixtures cover all nine
series, different dates, bad native labels and true out-of-range data.
Four new tests; 181 expected. No new credentials or dependencies.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46383742616/job/141728820398
FRED date convention: https://fred.stlouisfed.org/help/data/understanding-the-data/date-format/


## P5A core acceptance evidence (2026-11-30)

Run 46385216473: success; Ran 181 tests in 2.757s. CORE 22/22 PASS: all 18 FRED API series and four official RSS feeds (95 entries, all with source timestamps). All nine previously failing native monthly/quarterly series passed. Date-range diagnostics reported no observations before requested start or after requested end. Missing values remain explicit; PASS is source qualification, not a guarantee of complete historical coverage. Extended BLS/GDELT NOT_RUN, full gate 22/24 NOT_QUALIFIED. Historical ALFRED vintage qualification remains pending. No market data written and no schedule enabled.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46385216473/job/141733722735
Next: P5B core private storage candidate and historical vintage qualification, retaining separate extended-source and provider-rights gates.


## P5B CORE macro/news private storage candidate (2026-11-30)

Two independent private datasets, reuse PartitionStore, same existing
FRED key, Drive OAuth, no new dependencies or scheduled workflows.
- p5_core_macro_v1: immutable gzip JSON per Chicago vintage date,
  all 18 native-frequency FRED responses, selected contract metadata,
  original observation value strings (including missing markers),
  realtime date bounds and per-series actual observed_at UTC. One
  observed snapshot per date; same-day revisions after first successful
  capture are not preserved. Replays validate stored bytes and do not
  refetch. Dates with missing captures are not filled retrospectively.
- p5_core_news_v1: one gzip JSON journal per UTC day, one poll per
  15-minute slot. Four qualified official RSS feeds only. Each event
  version is keyed by SHA256(source, exact URL, normalized title,
  publication value and precision); repeated content is stored once
  per day, and same stable IDs across days allow research deduplication.
  Every source poll retains actual observed_at and version references;
  first observed across days must be derived from earliest durable poll
  in full history, not publication time or feed update date. Changed
  metadata is a new version, not silent replacement. No full articles.
  No cross-source semantic dedup or claim of complete news history.
  Missing slots remain missing; no backfill. Cross-slot fetch rejected.
  Older days are not routinely rewritten; news partition state remains
  open, historical audit/sealing and cross-day completeness in P6.
- vintage_probe: three representative CPI, payroll and real GDP
  series, two historical as-of dates (365 and 180 days before now),
  six keyed FRED queries, compare overlapping numeric values and report
  revision counts. No historical value printed or stored. Historical
  availability is not governed by today's freshness thresholds; native
  date and vintage range, missing values, count and order remain
  validated. This is a representative vintage qualification, not an
  all-series point-in-time history or proof of intraday release time.

Synthetic isolated storage: two macro vintages, 72 synthetic numeric
observations, five distinct news versions, three poll slots including
one intentionally missed slot, replay zero new rows. Tests cover
missing series, missing feed, revision identity, corrupt bytes,
ambiguous update recovery, midnight stable IDs, historical staleness
policy and exact source capture. 18 additional tests (199 expected).
Modes synthetic, vintage_probe, collect_macro, collect_news. Collect
requires MIC_MACRO_NEWS_RESEARCH_APPROVAL=PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1
after provider rights and owner approval; never set automatically.
No production market writes, BLS/GDELT not included in CORE.


## P5B synthetic acceptance evidence (2026-11-30)

Run 46387848243: 199/199 offline tests passed in 3.432s; synthetic private storage PASS. Two macro vintages, 72 observations, five news versions, three news polls, one intentionally missing news slot, zero new rows on replay, privacy and integrity PASS. No real market data written; production schedule NOT_ENABLED. Historical vintage probe and approved collection steps skipped.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46387848243/job/141742590694
Next gate: manual P5B vintage_probe (CPIAUCSL, PAYEMS, GDPC1; two historical as-of dates; six FRED API requests). No storage credentials required for this mode. BLS/GDELT, complete historical vintage coverage, provider rights and production integration remain separate gates.


## P5B historical vintage acceptance (2026-11-30)

Run 46389675030: 199/199 offline tests; six historical as-of requests
PASS for 2025-11-30 and 2026-06-03. Common numeric observations/revised:
CPIAUCSL 29/29, PAYEMS 29/29, GDPC1 9/0. Representative sample only;
no exact intraday publication timing established, no market data stored.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46389675030/job/141748696524

## P6A independent read-only integration audit candidate

Audit the eight existing isolated synthetic datasets (8 registries,
14 partitions, 22 objects) from a fresh GitHub job. Exact expected names
and boundaries anchored to the accepted synthetic scenarios detect old
and terminal partition deletion; re-read all bytes with existing
privacy, digest, schema and calendar validators, confirm intentional
snapshot/news gaps; compare inventories after reading. No collector
invocation or generation of replacement data on Drive, no mutating
methods delegated, no production-folder traversal. Only existing
Drive OAuth credentials, no market keys, no new dependencies.
A deterministic manifest digest includes internal object identities,
sizes, schema properties and content hashes; only the digest and
counts are public. Independent second run can compare that digest.
Not an external immutable signature; not proof of historical market
coverage or detection of coordinated tampering before first audit.
Ten additional offline integration tests (209 expected).
Manual workflow .github/workflows/integration-audit-p6a.yml.
No cron, no real market collection or production permission changes.
P6B separate replay/restart and production readiness review follows
actual P6A acceptance. BLS/GDELT, broader ALFRED coverage and provider
rights remain separate open gates.


## P6A independent audit acceptance (2026-11-30)

Run 46391889496: 209/209 offline tests PASS (3.977s), eight datasets,
eight registries, 14 partitions, 22 objects, 45,771 compressed bytes.
All expected row counts and intentional missing slots verified.
Writes=0. Manifest SHA256:
594b7fa9ac727df4f4a7ec73777822a18c9c93e16c7ac5e24209f2381c18da66
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46391889496/job/141756117714

## P6B durable restart replay candidate

Use P6A's exact manifest digest as fixed acceptance anchor, not a
moving baseline. In a separate GitHub job, audit all existing synthetic
objects, reconstruct all eight collectors from their durable partitions
at the accepted cutoff, forbid provider fetch callbacks and writes,
audit again, and require an identical manifest. Drive transport
is GET-only after OAuth token acquisition. No new datasets, secrets,
dependencies or production writes. Seven new offline tests (216
expected), including ambiguous create recovery in a new in-memory
store for macro and chain data. These are simulated write failures,
not real cloud process-kill evidence. Fresh-job replay tests durable
restart behavior, not continuous production availability.
Manual workflow .github/workflows/restart-replay-p6b.yml.
Production rollout remains gated on provider rights, owner approval,
schedule/coverage review and a bounded real-data pilot. BLS/GDELT
remain unqualified; ALFRED representative sample only.


## P6B acceptance (2026-11-30)

Run 46393794449: 216/216 offline tests in 10.760s; eight collectors
replayed in a fresh job; 22 objects verified; zero writes and provider
fetches. Baseline and final manifest identical:
594b7fa9ac727df4f4a7ec73777822a18c9c93e16c7ac5e24209f2381c18da66
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46393794449/job/141762554195

## P7A production readiness: rights before retention

Technical acceptance is not permission to retain provider data. Review
as of 2026-11-30: FRED consolidated legal terms, Prohibitions for FRED API
(k), (l), expressly restrict AI/software development use and storing,
caching and archiving API content. Do not activate FRED collection,
and suspend further FRED qualification pending clarification/permission.
Existing synthetic fixtures remain usable; no real FRED data has been
written by accepted runs. Hard-block collect_macro even if a generic
owner approval variable is set. A future approved policy change requires
documented provider permission and code review, not a flag workaround.
Source: https://fred.stlouisfed.org/legal/terms/
https://fred.stlouisfed.org/news/2024/06/weve-updated-our-terms-of-use-action-requested

Binance public REST retention: permission remains unresolved (Vision
dataset terms and REST endpoint scope need confirmation).
https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md
https://github.com/binance/binance-public-data/issues/502
Alpaca: verify actual account's exchange agreements for delayed SIP
retention and personal noncommercial research.
https://alpaca.markets/disclosures/market-data
DEX: DeFiLlama terms restrict copying/mirroring; GeckoTerminal and
DEX Screener retention rights require separate scope confirmation.
https://defillama.com/terms
https://www.geckoterminal.com/terms-conditions
https://docs.dexscreener.com/api/api-terms-and-conditions
Do not activate a group collector if only part of its provider scope
is approved. Official RSS metadata rights must be checked individually.
No rights flags changed, no schedule activated.

Original-source route: BLS publishes public-domain numeric data
(exceptions for copyrighted images), requests attribution. Official
V1 public data API permits unregistered access. Qualify CPI, core CPI,
total nonfarm payroll level, unemployment rate directly, using a
single POST with three calendar years, four series, no key. No attempt
to bypass the blocked BLS RSS endpoint; independent documented API.
No historical point-in-time claims: the API returns latest revisions.
Do not silently merge this source with FRED vintage datasets. Report
only validated counts/period bounds; missing months are not fabricated.
Six new tests (222 expected). No real writes. If BLS API also refuses
access, stop without bypass. Next qualify original BEA/Treasury/Fed Board
and other permitted sources separately as needed.
https://www.bls.gov/opub/copyright-information.htm
https://www.bls.gov/developers/api_signature.htm
https://www.bls.gov/developers/api_python.htm

P7 proposed bounded pilot (not activated): 7 UTC days with explicit
start/end, approved source subset, private storage, 1GB project cap,
2GB account reserve; no new paid services. 15-minute Binance/news
checks, session-aware stock checks, 30-minute DEX snapshots, daily
macro/chain where permitted; consolidate schedule only after timed
runtime/coverage tests. GitHub public standard runners are free but
scheduling can delay/drop and inactivity can disable it. Measure
actual coverage and missed slots, do not equate a green run with full
seven-day coverage. Require manual owner approval and hard expiry
before enabling cron. Do not create cron while rights unresolved.
https://docs.github.com/en/actions/concepts/billing-and-usage
https://docs.github.com/en/actions/how-tos/troubleshoot-workflows


## P7A Treasury source candidate (2026-11-30)

BLS source qualification run 46395476521: 222/222 tests, 4/4 series PASS,
latest observed values, not historical PIT. No data stored.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46395476521/job/141768289867

Treasury source probe uses the documented official Atom XML feed, two calendar
years each for nominal and real par yields (four bounded requests). Eight
series, three same-date percentage-point spreads; the nominal-real difference
is an inflation compensation proxy, not pure expectations. Missing fields are
not filled; no assertion of full trading-calendar coverage. No source values
printed, no persistent writes, no schedule, no key or new dependencies.
Manual workflow P7A TREASURY SOURCE QUALIFICATION. 12 added tests (234 expected);
actual CI and live qualification pending. Provider rights remain a separate
gate. BEA official NIPA API requires a free key; Fed DDP is retiring and must
not be a new permanent dependency. No changes to FRED prohibition.
Sources: https://home.treasury.gov/treasury-daily-interest-rate-xml-feed
https://home.treasury.gov/developer-notice-xml-changes
https://apps.bea.gov/api/
https://www.federalreserve.gov/data/ddp-retirement-frequently-asked-questions.htm


## P7A Treasury acceptance (2026-11-30)

Run 46401483566: 234/234 tests, live Treasury PASS, eight series and three
derived spreads, 476 observations each, zero explicit missing, zero nominal-only
or real-only dates, 2025-01-02 through 2026-11-27. No storage or schedule.
Not proof of all trading calendar dates or historical PIT.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46401483566/job/141788799957

## P7A BEA NIPA candidate (2026-11-30)

Manual official API probe: three bounded table requests (T10106 quarterly,
T20804 and T20600 monthly), six target series, native period, metadata, units,
exact decimals, duplicate and freshness checks. Series/metadata mappings remain
candidate until verified against live responses. No values or credentials logged.
BEA_API_KEY is a free registered key stored only in GitHub Actions secrets.
Missing/malformed key blocks without any request. No fallback or retries.
12 new offline tests (246 expected); live qualification pending. No storage,
cron, dependencies or changes to accepted providers. Latest observed revisions,
not historical PIT. Official API: https://apps.bea.gov/API/docs/


### P7A BEA qualification repair — 2026-11-30

Run 46403558340: 246/246 offline tests passed, live BEA HTTP 503.
Provider availability failure, not evidence of invalid credentials or a parser
failure. One manual rerun requested; no automatic retries. Independently fix
real disposable income mapping to A067RX, table T20600 line 37 (aggregate,
not per capita), require exact level units and multipliers, add safe failed
table diagnostics and classify 5xx unavailable as BLOCKED. Four added tests
(250 expected). No key or raw payload logging; no storage or schedule.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46403558340/job/141795951772
Metadata references: https://apps.bea.gov/iTable/?1903=58&1921=survey&isuri=1&reqid=19&step=3
https://www.factiq.com/catalog/bea/nipa?page=2
Actual live BEA qualification remains required.


## P7A BEA NIPA acceptance (2026-11-30)

Run 46405382319, job 141802248564, commit edec89fe6cc970e4d9c6339f85699d709cf71af2:
251/251 tests PASS (5.962 s), live BEA 6/6 PASS. A191RX T10106 line 1:
11 quarterly observations, 2024-Q1 through 2026-Q3. DPCERG, DPCCRG,
A065RC, DPCERC and A067RX: 34 monthly observations each, January 2024
through October 2026. All six: zero explicit missing and zero missing periods
within observed bounds. Chained/current dollar levels multiplier 6, Fisher
price index multiplier 0. Credential accepted without logging it.
Latest observed revisions only; period-start labels are not publication times.
No real storage, no schedule and no reactivation of FRED. Qualification is
not production rollout approval.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46405382319/job/141802248564

## P7A next: Federal Reserve Board source selection

Avoid deprecated DDP package interfaces. Board confirms historical XML will
remain available directly from release pages; H.4.1 ZIP was listed at roughly
121.5 MB on 2026-11-30, so avoid repeated full-archive pulls for weekly updates.
Prefer a bounded qualification of the original current H.4.1 HTML release,
with explicit release date, Wednesday observation date, table identity and
USD-million units. Distinguish Wednesday stock levels from weekly averages.
Candidate concepts: consolidated total assets (table 5), reserve balances,
Treasury General Account, reverse repurchase agreements and securities held
outright. Total reverse repos are not domestic ON RRP; no equivalence claim.
Historical XML is a separate optional backfill path requiring schema, size,
rights and point-in-time review. NY Fed reference rates are a separate provider
with separate terms. Board disclaimer states Board information generally is
public domain unless otherwise indicated; scope review remains required.
No Fed qualification implemented or executed yet.
Sources:
https://www.federalreserve.gov/data/ddp-retirement-frequently-asked-questions.htm
https://www.federalreserve.gov/releases/h41/
https://www.federalreserve.gov/releases/h41/current/
https://www.federalreserve.gov/disclaimer.htm
https://markets.newyorkfed.org/static/docs/markets-api.html


## P7A Fed Board H.4.1 candidate (2026-11-30)

Direct current release HTML, bounded single GET, no credentials, no archive
pull, no DDP/FRED dependency. Five Wednesday-level concepts: consolidated
assets, securities held outright, reserve balances, TGA and total reverse
repos. Verify table 1 Wednesday column (not weekly averages), table 5
Wednesday column (not eliminations or changes), release and observation
alignment, three shared level checks and USD-million units. No numerical
values printed or persisted. Total reverse repos are not domestic ON RRP.
One current release, not historical coverage or historical PIT proof.
12 offline tests added (263 expected). Narrow path-triggered CI runs the
bounded live probe after offline regression; no cron, no secrets, no Drive
writes. Live acceptance pending. Source: https://www.federalreserve.gov/releases/h41/current/


## P7A Fed H.4.1 acceptance (2026-11-30)

Run 46408491538, job 141812924621: 265/265 offline tests PASS, five Fed
Wednesday-level series PASS; three shared cross-table checks PASS. Observation
2026-11-25; release 2026-11-27; USD millions; one release only. HTML recovery
handles real-world markup while semantic guards remain enforced. No storage.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46408491538/job/141812924621

## P7A original macro integration candidate

23 native series and three derived Treasury spreads, four original providers.
Optional in-memory capture from the same accepted parsers, not a second parser.
Strict native registry, frequency, units, exact decimal strings, period dates,
observation timestamps, Fed release date only, and explicit latest/current
vintage. Never claim historical availability from a period-start date. Missing
values are omitted, not filled. A failed provider yields no complete snapshot;
other providers still report their individual status. Public output is only
counts and statuses, no numeric observations, credentials or raw payloads.
Seven added tests (272 expected). Narrow path-triggered integrated live check
on main uses the existing BEA secret. No cron, no Drive writes, no dependencies.
Provider rights and storage/replay acceptance remain separate rollout gates.


## P7A original macro integration acceptance (2026-11-30)

Run 46411143461, rerun job 141822447872: 272/272 offline PASS; integrated
live PASS, 4 providers, 23 native series, 3 derived metrics, 5555 observations
(BLS 133, Treasury 5236, BEA 181, Fed 5). Initial attempt BEA HTTP 503,
correctly NOT_READY; one rerun succeeded. No real storage or schedule.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46411143461/job/141822447872

## P7B original macro immutable synthetic storage candidate

Reuse existing private PartitionStore, shared single-writer concurrency,
quota and SHA-256/readback checks. Dedicated folder p7b_original_macro_synthetic_v1;
immutable registry plus one sealed gzip snapshot per UTC capture day. Two
synthetic days, 26 series each, one numeric revision, 25 unchanged periods.
First observed timestamps reconstructed from immutable snapshots; unchanged
numeric formatting does not create a revision. Absent observations not filled.
Same-day replay never fetches or writes. Maximum 32 synthetic vintages and
10000 rows per snapshot; no overwriting. 13 new offline tests (285 expected).
Path-triggered private Drive acceptance uses only existing Drive secrets and
fixed synthetic inputs, no market-provider requests. Production storage and
cron are deliberately not exposed; source-by-source retention rights and
owner approval remain required. P6 scope remains the original eight datasets.
No claim of historical PIT. P7B live storage qualification pending.


## P7B synthetic private storage acceptance (2026-11-30)

Run 46413013785, job 141828490119: 285/285 offline PASS, actual private Drive
synthetic storage PASS. Two sealed vintages, 52 rows, 26 distinct periods,
one revision, 25 unchanged values, zero replay writes and provider fetches.
Accepted first-observed hash:
e545aa8487188562a72a5a868ffeab221143ff102133f24a37d3ff48e56d1ca8
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46413013785/job/141828490119

## P7C original macro durable restart candidate

Fresh runner with no provider secrets, GET-only Drive transport after OAuth,
strict three-object inventory, verify ownership/permissions, digest and
canonical content. Independent checks of expected synthetic values and dates,
fixed accepted P7B first-observed hash. Reconstruct and replay both captures
with forbidden fetch/write callbacks, require before/after identical manifest.
The manifest is first measured in P7C (not a previously accepted P7B hash).
Eight offline tests (293 expected). No data creation, no production collection,
no schedule; P7C tests fresh-job replay, not physical crash or continuous soak.
P6 baseline and scope remain unchanged. Live acceptance pending.


## P7C acceptance (2026-11-30)

Run 46414417571, job 141833349020: 293/293 offline PASS, independent Drive
replay PASS; 3 objects, 3556 bytes, 52 observations, one revision, no writes
or market provider fetches. Before/after manifest:
eee4449173f2ddf95088c1b958eb4d918a93388a34a160496301988ec0817d4e
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46414417571/job/141833349020

## P8 original macro private pilot candidate (2026-11-30)

Scope only original published numeric BLS, BEA NIPA, Treasury nominal and
real yields, and Fed Board H.4.1. Source-specific reuse evidence in registry:
BLS copyright/API terms, BEA public-domain FAQ/API terms, both Treasury
Data.gov CC0 entries, Fed Board disclaimer. Attribution and disclaimers on
project home page and immutable registry. No logos or third-party data.
This review is limited to those exact datasets; it is not general legal advice.
FRED remains hard blocked. Binance/Alpaca/DEX/news rights unchanged.

Manual-only seven UTC day campaign; start inclusive and end exclusive,
owner must type APPROVE_PRIVATE_MACRO_PILOT_V1 and supply a start date.
One sealed complete capture per UTC day, no future/retroactive captures,
no backdating missed days, no automatic retries. No numeric logs. Private
folder p8_original_macro_pilot_v1_<start>; existing synthetic data untouched.
Validate 23 native and three derived series including exact same-date spread
arithmetic; verify all prior snapshots and quota before writing. Missing days
reported, same-day replay does not fetch or write. Real data collection is
not scheduled; push runs read-only preflight only. Nine additional tests
(302 expected). No recurring cron until explicit pilot approval and review.
First real write and real-data restart remain unproven.


## P8 preflight acceptance (2026-11-30)

Run 46416623017, job 141840924331: 302/302 offline PASS, read-only
Drive preflight PASS. Owner approval required; zero real writes. The earlier
300/302 error was a test-double metadata signature mismatch, fixed in
84dfe482f8ebe4d5afb832e6ad555c2f2349587a. No real collection started.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46416623017/job/141840924331

## P8 independent real-pilot audit candidate

Separate fresh GitHub job after each successful manual collect, or manual
mode audit. GET-only Drive transport, no market secrets. Check registry,
full inventory, sealed payloads, SHA256, period alignment and exact derived
spreads; reconstruct first-observed timestamps and numerical revisions.
Before/after inventory identity, optional pinned manifest for an unchanged
capture set. Missing completed UTC dates are separated from pending dates.
Seven-day pilot acceptance only after expiry and seven captured dates;
expired incomplete coverage exits nonzero. Missing data never repaired by
this reader. Ten new offline tests (312 expected); real audit pending owner
approved first capture. No cron or new provider permissions.


## P8 final preflight and audit-code acceptance (2026-11-30)

Run 46417484302, job 141843779979, commit b7a41418a74ff12ce5ff7caa3b9e7ce9aba2a002:
312/312 tests PASS (5.787 s), read-only Drive preflight PASS. Collection
and independent real-data audit skipped as designed. No real market data
stored by this run. Evidence:
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46417484302/job/141843779979

### Owner launch procedure (manual only)

Open https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/workflows/p8-original-macro-pilot.yml
on main. Select Run workflow, mode collect, start_date equal to the chosen
first UTC capture date, and approval APPROVE_PRIVATE_MACRO_PILOT_V1.
For a campaign beginning 2026-11-30, eligible UTC capture dates are
2026-11-30 through 2026-12-06 inclusive, with expiry 2026-12-07 00:00 UTC.
Use the same start date on subsequent daily manual runs. Do not shift the
start date to conceal a missed capture. The independent audit job must pass
after collection. Verify outcome created on first run, unchanged on same-day
replay, and no provider fetches or writes in the independent audit. At expiry
run mode audit using the same start date; final acceptance requires all seven
dates. Do not provide expected_manifest for a growing capture set.
No cron yet; daily scheduling requires separate approval and design review.
Do not activate unapproved providers. No claim of real write acceptance or
complete seven-day coverage until actual evidence exists.


## P8 first real capture acceptance (2026-11-30)

Owner-dispatched run 46418288368: 312/312 tests PASS (8.766 s), collection
job 141846542158 PASS, outcome created, 5555 observations, 1/7 UTC days,
zero missed days. Independent fresh-job audit 141846976278 PASS: 2 objects,
39966 bytes, 5555 unique periods (Treasury 5236, BEA 181, BLS 133, Fed 5),
zero audit writes/provider fetches. Manifest SHA256:
903eb1d81c99c951e0f0da5fa94362f028754c728e66136b27bc1ef15ba7018e
First-observed SHA256:
92b42d417db881b00b853a842a2f4b6fe4cffca0a355792768ef5180730b8195
Campaign ACTIVE, start 2026-11-30, end exclusive 2026-12-07 UTC.
Pilot acceptance remains PENDING until all seven dates and expiry.
No schedule enabled, no historical PIT claim, other provider rights unchanged.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46418288368


## P8 approved bounded daily automation (2026-11-30)

Same-day production replay accepted: run 46418288368, attempt 2,
collection job 141851063003 (312/312 PASS, outcome unchanged, no market
write) and independent audit job 141851353062 (zero writes/fetches,
manifest unchanged at 903eb1d81c99c951e0f0da5fa94362f028754c728e66136b27bc1ef15ba7018e).
Owner subsequently approved the bounded automated continuation.
Separate workflow p8-bounded-macro-schedule.yml runs at 22:17 UTC on Dec 1–7.
Fixed UTC year/date gate: only 2026-12-01 through 2026-12-06 may collect;
2026-12-07 is independent final audit only. Other dates/years skip all
credential-bearing jobs. Push triggers tests and read-only audit, never
collection. Existing manual workflow remains available with same campaign
start. No other sources authorized. Existing concurrency group retained.
GitHub cron has no year field or automatic removal: the inert trigger may
wake the no-secret planner on the same December dates in future years until
removed. Collection stops at the fixed expiry regardless. GitHub schedules
are best effort and may be delayed/dropped; missing days are not fabricated.
Five new offline tests (317 expected); first scheduled run not yet proven.
The older scripts' production_schedule=NOT_ENABLED refers to those scripts
not managing schedules; this separate workflow is the bounded P8 scheduler.


## P8 bounded schedule push acceptance (2026-11-30)

Run 46421070450: plan job 141856074883 317/317 PASS; read-only audit job
141856327079 PASS, original real manifest unchanged, 5555 observations,
zero writes and provider fetches. Collection skipped on push as designed.
First real cron invocation not yet proven.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46421070450

## Official news metadata rights and narrow qualification (2026-11-30)

Fed Board own materials generally public domain with attribution:
https://www.federalreserve.gov/disclaimer.htm and official RSS guidance
https://www.federalreserve.gov/feeds/feeds.htm. BEA own website content
public domain unless indicated, with source citation:
https://www.bea.gov/about/policies-and-information/linking. ECB allows
accurate reuse of directly obtained material with attribution, subject to
exceptions for named-author documents:
https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html.
Scope is only original feed title, URL, publication precision/date/time and
observed time for first-party monetary releases, speech link metadata,
BEA news releases, and ECB press releases; no full text, papers, third-party
material or logos. Exact official host and narrow path filters; excluded
entries counted. No storage yet; live qualification without FRED or any
credentials, eight new tests (325 expected). Not complete news coverage or
news sentiment. No changes to P5B writer or macro schedule.

Binance public REST docs confirm the unauthenticated endpoint but not
private archive rights: https://developers.binance.com/en/docs/products/spot/rest-api.
Vision dataset terms are separate and cannot establish REST permission:
https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md.
Alpaca's free plan access is not proof of private SIP retention rights:
https://docs.alpaca.markets/us/docs/about-market-data-api and
https://files.alpaca.markets/disclosures/library/TermsAndConditions.pdf.
Both remain blocked for new production storage until account/provider
conditions establish scope. No bypass, paid fallback or public data export.


## Official news metadata LIVE acceptance (2026-11-30)

Run 46421916567, job 141858959776: 328/328 offline PASS, 4/4 first-party
feeds PASS; FED monetary 15, FED speeches 15, BEA 48, ECB 5 eligible,
83 total timestamped metadata records, 12 excluded, zero article fetches.
Five ECB press links had redundant leading path slashes, normalized only
on the exact HTTPS host and approved path. Unsafe/other paths stay excluded.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46421916567/job/141858959776

## Official news private journal candidate

Separate synthetic and real folders, immutable registry, reuse P5 daily
15-minute poll journal and version hashes. Every partition read/write
also checks the narrow first-party metadata contract, including canonical
links and publication-date semantics. Synthetic three polls, one gap,
five versions and no replay fetches/writes. Eight added tests (336 expected).
Push runs synthetic Drive acceptance only. Manual collect requires explicit
APPROVE_OFFICIAL_NEWS_PRIVATE_V1, never downloads article content or calls
FRED, and never schedules news. Real collection and independent restart
not yet qualified. No changes to macro pilot or prior P5 datasets.


## Official news private synthetic storage acceptance (2026-11-30)

Run 46422288447 job 141860248288: 336/336 offline PASS, actual private
Drive synthetic storage PASS, 3 polls, 12 source polls, 5 versions, one
gap; zero replay fetches/writes, no real news storage.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46422288447/job/141860248288

## Official news independent replay candidate

Fresh read-only Drive job after successful storage. Synthetic fixture exact
counts, slots, scope and version counts; real mode receives exact capture slot
from writer job, independent selected-day verification and same-slot replay.
Recompute first observed version times, source URL counts, gaps between first
and last poll, two-object manifest before/after. No provider fetches or
writes; no claim of cross-day completeness. Seven tests (343 expected).
Push only synthetic; real collect still requires explicit owner approval.
No news cron. Existing macro campaign unchanged.


## Official news independent replay acceptance (2026-11-30)

Run 46423425011: storage job 141864152707 343/343 offline PASS; audit
job 141864548320 PASS, two verified objects, 1351 bytes, 5 versions,
3 polls, 12 source polls, one missing slot, zero writes/fetches. Manifest
99c867db4fab35c75ed7bab9cb25082bcec2edb521ccb47545acaa9937302be6.
Real news capture still requires owner dispatch mode collect with
APPROVE_OFFICIAL_NEWS_PRIVATE_V1 at
https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/workflows/official-news-storage.yml.

## Macro feature engine initial candidate

Read-only private P8 campaign input, validated captures and stable manifest.
Select latest complete snapshot available at as-of timestamp, never use later
revisions. Exact calendar lags: CPI/core CPI/PCE YoY, PCE/core PCE MoM,
real disposable income MoM, real GDP annualized QoQ, payrolls monthly change,
unemployment level/change, Treasury levels and spreads, Fed levels and exact
prior Wednesday changes if observed. No substitution when period absent,
no historical release-time claims, no composite risk score or trade signals.
Raw numerical values remain in memory; public job prints only counts,
availability names and manifest. Nine tests (352 expected), live read-only
calculation on push. No scheduler or collector changes.


## First real official news capture and macro features acceptance (2026-11-30)

Owner-dispatched run 46433242335: storage job 141898295966, 353/353 tests PASS,
83 versions created across four sources, one poll, capture slot 1796046300.
Independent audit job 141898752535 PASS, 83 unique source URLs, 2 objects,
8197 bytes, no audit writes/provider fetches/article fetches. Source counts:
FED monetary 15, FED speeches 15, BEA 48, ECB 5. Manifest:
8129c6278571d89b0538a8924ba54b2844d1b34a31ef536d0ac8617124e4ae43
First observed hash:
c35291eccbbad9ba788074d991c04ee4e0c52eb3a0e8359c16802c9b7fc157bb
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46433242335
One real poll only, no cross-day coverage or news cron yet.

Macro features run 46430061664 job 141887124726 PASS, 353/353 tests;
27 features, 20 available, seven unavailable (CPI/core CPI YoY exact prior
periods, five Fed prior-Wednesday changes). No provider fetches or writes.
P8 input manifest unchanged: 903eb1d81c99c951e0f0da5fa94362f028754c728e66136b27bc1ef15ba7018e.
Prior 351/352 failure was a GDP fixture selecting the first sorted quarter
rather than the intended current quarter; fixed only in test helper with
explicit period identity and additional contraction test, commit
62903b1072c4188f87fbab1ec28c3d98b9cce0bc.
Evidence: https://github.com/DuStER1921/Market-Intelligence-Cloud/actions/runs/46430061664/job/141887124726


## Official news bounded seven-day pilot (2026-11-30)

Owner-approved continuation after accepted first real capture. Seven full UTC
days 2026-12-01 through 2026-12-07, 672 expected 15-minute slots. Separate
Nov 30 manual capture is a baseline, not counted toward coverage. Cron at
minute 03,18,33,48; actual observation slot, never retroactive. Date/year,
cron and slot gates, existing private folder and registry, global storage
concurrency. One standard runner per scheduled poll, new GET-only session
for readback/replay, no full regression every 15 minutes. Push tests only.
Dec 8 01:17 UTC final read-only audit, exact 672-slot coverage and cross-day
version deduplication, first observed within pilot, incomplete coverage exits
nonzero. No collection beyond expiry; future annual cron wakeups skip unless
workflow removed. GitHub schedules best effort, may delay/drop. No paid
runner, no extra credentials, no article fetches. Eight added tests (361
expected); first scheduled collection and final audit remain unproven.

## CPI missing-period explanation

BLS confirms October 2025 CPI survey data were not collected during the
appropriations lapse, preventing corresponding October 2026 12-month changes.
https://www.bls.gov/cpi/notices/2026/12m-changes-202610.htm
https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm
Keep exact-lag unavailable; no interpolation, no prior-month substitution,
no rewrite of sealed P8 captures. Fed weekly changes require the previous
Wednesday from an observed capture. No collector change needed.


## Crypto scanner offline candidate (2026-11-30)

News bounded scheduler regression 363/363 PASS, run 46434279965, job
141901951740. Actual cron execution remains pending. Scanner uses 27 fixed
USDT spot symbols, 300 aligned closed five-minute bars each, common cutoff,
7-minute maximum age, no future observations. Exact 5m/1h/4h/24h returns,
BTC-relative percentage-point differences, 4h ranking, breadth, 1h turnover
share, RVOL against median of preceding 20 nonoverlapping hours, taker buy
share and signed aggressor turnover, trade count. Undefined ratios are null.
Not net capital flows or predictions. Ten tests (373 expected); synthetic
8100 rows only. No real provider calls, storage, or public market values.
Binance retention/production rights remain unresolved.


## Stock rotation adapters offline candidate

Reuse P3 XNYS grid/normalizer and existing daily rotation calculation.
Intraday: 11 sector ETFs versus SPY, session open-to-latest eligible closed
bar return, relative strength, VWAP*volume turnover, session VWAP, trade
count, turnover share and breadth. Honor holidays, early closes, delayed
cutoff and previous completed session; no pretend fresh session on weekends.
Daily: exact 122 completed XNYS sessions, raw turnover, adjusted closes from
one coherent retrieval vintage, 120 prior-session beta and residuals,
1/5/20-session relative returns and turnover baseline. Reject mixed
adjusted capture vintages. No new Alpaca calls, real storage, public values
or predictive claims. Eight tests added (381 expected if scanner passes).


## Private cross-market context report candidate

Use only already-approved actual P8 macro and first-party news journals.
GET-only reader, manifest checks, latest complete as-of capture, news
version first-seen across up to eight UTC days (not historical publication
proof). Mark macro capture older than 36h and news poll older than 30m
stale. Block crypto, stocks and DEX panels explicitly; no arbitrary risk
score. Separate private derived folder market_context_private_v1 with
immutable registry and replaceable latest.json, digest and readback,
monotonic report timestamp, no raw-data writes or market API credentials.
Public logs counts/hash only. Push and manual report generation, not a
new recurring schedule. Eight tests (389 expected). Real report pending.


## Private dashboard viewer

Static GitHub Pages viewer docs/dashboard.html, CSS and browser module only.
Download private market_context_private_v1/latest.json from the app-owned
Drive directory, then select it in the viewer. No upload, no storage in
browser, no OAuth credentials in client, no external scripts, no automatic
network calls. CSP denies connections and form submission. DOM text rendering
for headlines; source links restricted to official HTTPS hosts/paths. Shows
freshness recomputed at load, macro features, news and explicit blocked
crypto/stock/DEX/risk panels. Six Node built-in tests. No paid hosting.
A public authenticated live dashboard is not claimed; local file selection
is the privacy-preserving first version. Private report generation must pass
before any real snapshot is available.


## DEX context offline candidate

Reuse P4 validated chain, fixed pool and snapshot schemas. Exact prior
7-day nominal stablecoin supply and TVL changes, DEX volume ratios/share
across three tracked chains, 48 closed 5m pool bars, open-to-close return,
one-hour turnover RVOL versus preceding three nonoverlapping hours,
zero-reported-volume count. Keep snapshot provider orientation and rolling
windows separate; price freshness not proven by retrieval timestamp.
No claim of capital inflows, bridge flow, or actual trades in zero-volume
intervals. Eight offline tests (397 expected). Provider usage rights still
unresolved; no real provider calls or retention.


## Integrated report and dashboard initial acceptance

Crypto scanner run 46437790159 job 141914348965: 373/373 offline PASS,
8100 synthetic rows. Stock rotation run 46438218082 job 141915852206:
381/381 PASS; initial error was calendar sessions_window length semantics,
fixed with explicit inclusive range and session offset. Both real feeds remain
blocked pending rights. Real private context run 46438493468 job 141916828160:
389/389 PASS, 27 macro metrics (20 available), 83 news entries, 40094 bytes,
private report created, zero provider fetches/raw writes. SHA256
5bd4fdefb585ce993cb7cab46d94cb3c56129a0a9d40af7fb28885d1f086ae95.
Viewer run 46438834323 job 141918032540: six Node tests PASS;
Pages deploy run 46438831505 successful. New independent GET-only report
reader verifies exact two objects, registry, digest and stable metadata,
passes actual report through an in-process pipe to the same JS parser used
by viewer, returns only counts/hash, never logs private input. Three new
Python tests (400 expected including DEX tests). Live parser contract pending.


## Final integrated engineering acceptance (2026-11-30)

DEX context run 46439160448 job 141919189797: 397/397 offline tests PASS,
3 chains, 3 fixed pools, 279 synthetic chain observations, 144 synthetic
pool bars, 3 snapshots. No actual market storage or provider fetches.
Dashboard contract run 46439363981 job 141919915753: 400/400 Python and
6/6 Node PASS; independent GET-only actual report parser PASS, 27 macro
metrics, 83 official news entries, 40094 bytes, zero writes/fetches.
Report digest identical to original creation:
5bd4fdefb585ce993cb7cab46d94cb3c56129a0a9d40af7fb28885d1f086ae95
Viewer deployed in run 46438831505; this qualifies parser and deployment,
not a full real-browser UI/visual E2E test. It is a local-file viewer, not
an authenticated web data service. No additional automatic collection
or report-refresh schedule added during these existing pilots.

## Remaining provider rights and scope (2026-11-30)

- Binance historical Vision license and public REST access are not treated
  as interchangeable. Official REST documentation directs public requests
  to data-api.binance.vision; the contributor response in issue 502
  conflicts with that description. Obtain written clarification from
  legal@binance.com and data.license@binance.com for exact private cloud
  retention and intended use. https://github.com/binance/binance-public-data/issues/502
- Alpaca personal/non-commercial terms and applicable SIP subscriber
  conditions do not clearly settle private cloud archive and automated
  analytics scope for this account. No activation based solely on access.
  https://files.alpaca.markets/disclosures/library/TermsAndConditions.pdf
- GeckoTerminal website terms distinguish API-specific permissions;
  DeFiLlama/DexScreener source-specific retention scope remains unresolved.
  https://www.geckoterminal.com/terms-conditions
- Coinbase alternative excludes certain AI/automated-system development
  uses and third-party redistribution; no assumption of unrestricted use.
  https://www.coinbase.com/legal/market_data
- Coin Metrics Community is a candidate for noncommercial reference-rate
  context, not equivalent to trade-volume/taker data. Current Talos docs
  describe limited granular history (seven points), older reference-rate
  docs describe 24 hours, so exact current access and governing scope need
  verification before retention. No new provider added or requested here.
  https://kb.talostrading.com/coinmetrics/packages/coin-metrics-community-data
  https://github.com/coinmetrics/data/blob/master/LICENSE

No claim of validated trading edge, complete market coverage, or cross-asset
risk-regime model. Remaining live activation requires confirmed source rights
and successful bounded pilots; no fabricated or silently substituted values.
