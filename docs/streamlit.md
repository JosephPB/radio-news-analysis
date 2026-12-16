# Streamlit research interface

The local research interface is `radiotalk_processing/streamlit_app.py`. All search/filtering, matching
populations, occurrence counting, aggregation and contextual reconstruction remain
in the existing `RadioTalkSearch` API. `ui_support.py` adapts input, reshapes API
buckets for display and serializes exports; it does not parse/evaluate queries,
tokenize transcripts, reconstruct windows, or count text.

## Run locally

From the repository root, using the existing **Python 3.12** virtual environment:

```sh
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install -e '.[ui]'
.venv/bin/python -m streamlit run radiotalk_processing/streamlit_app.py
```

Open **http://127.0.0.1:8501**. The project config binds loopback, disables usage
telemetry, and supplies the tested light theme. The current dependency lock is
tested on Python 3.12 (its NumPy pin requires >=3.12); the core package retains its
existing Python compatibility. Streamlit 1.67.0, Altair 6.3.0 and pandas 3.1.1 are
pinned in the optional `ui` extra; the lock includes their resolved dependencies.
No system-wide package or infrastructure change is needed.

The default profile is `config/opensearch/local.json`. Select another existing
endpoint profile explicitly:

```sh
RADIOTALK_UI_CONFIG=/absolute/path/to/profile.json \
  .venv/bin/python -m streamlit run radiotalk_processing/streamlit_app.py
```

Connection credentials/URLs remain managed by the existing configured API client
and its environment variables. The app does not install/start OpenSearch. It
connects to the already indexed corpus; the sidebar reports the pinned build and
source-selection bounds. **Reconnect to current indexes** deliberately resolves a
fresh API/index pair and clears displayed results. A connection failure shows an
error and a retry control.

## Research workflow

1. Enter a raw Boolean expression. Uppercase AND/OR/NOT, parentheses, quoted
   phrases and bounded wildcards follow the existing API dialect unchanged.
2. Enter explicit term/phrase/literal-prefix count targets, one per line. The UI
   never guesses targets from Boolean leaves; a complex expression has no single
   occurrence total. Blank lines and outer target whitespace are removed. Duplicate
   targets within a type and more than 32 targets are rejected.
3. Open **Date range and metadata filters** for UTC start/inclusive and
   end/exclusive date/time, exact callsign/state/city/show values, and explicit
   missing-show selection. Optional ISO overrides retain nanosecond boundaries.
   Contradictory show choices and invalid intervals fail before search.
4. Choose hour/day/week aggregation, number of returned excerpts, and requested
   context seconds (0–300 per side), then **Execute search**. Counts always cover
   the full matching population, independent of excerpt limits.
5. Use the sidebar **Result unit** to inspect snippets or contextual windows.
   Both populations are measured by the existing API on every submission; changing
   views, chart targets, tabs or expanders uses the stored completed analysis.

The three headline counts preserve matching original snippets, matching windows,
and constituent snippets represented by window matches. The occurrence table
shows every target in all three established scopes. Plot/summaries can show
matching-document counts or a selected target's occurrences in an explicit scope.
Station, state, city and show tables include all returned aggregation buckets;
missing metadata has a separate flag. No top-N summary is silently called complete.

Charts use UTC axes and **literal UTC tooltip labels**, independent of the
browser's local timezone. Weeks start Monday under the API contract. Document
histograms and occurrence timelines retain their respective API attribution and
sparse/zero bucket behavior; the UI does not infer missing source coverage.

**Excerpts & context** displays escaped engine highlighting, exact text/provenance,
and expandable neighboring snippets. Expanded-only rows, rows outside selected
filters/time, and rows from another context window are labelled. Expanding them
never changes counts. The highlight adapter permits engine `<em>` emphasis and
escapes all other markup; raw transcripts are rendered as text/code.

The executed expression stays visible above results. Editing the next form does
not relabel existing results: the exact last executed request remains attached.
Submitting a failing/invalid request clears previous metrics and downloads, so
stale results cannot look like a new answer. Errors are visible; no false zero or
partial-complete result is synthesized.

## Inspect, copy and export

**Executed request & export** supplies a copyable JSON code block with the raw
query, exact UTC bounds, filters, measurements and display/count settings. The
underlying executed DSL and full snapshot provenance are available in an expander.
Exports are tied to that stored result/request hash:

| Export | Contents |
|---|---|
| Analysis JSON | Complete API analysis, all aggregate totals, exact request/provenance and bounded excerpts/neighbors |
| Aggregates CSV | All population totals, occurrence totals, timelines and metadata buckets; explicit unit, scope, measurement ID/type/text, query, bounds/filter JSON, interval, request hash and build hash |
| Returned excerpts CSV | Exactly the returned rows for the selected snippet/context view, with source identifiers, text and request hash |
| Request JSON | Exact executed API arguments for inspection/copy/reuse |

CSV counts are raw integers. Metadata bucket values are JSON-encoded so missing
nulls and literal text remain distinguishable. CSV cells beginning with spreadsheet
formula indicators are prefixed with an apostrophe; JSON preserves original text.
The CSV is UTF-8 with a BOM for spreadsheet interoperability. CSV export is a
presentation operation; it never recalculates counts.

**The returned-excerpt CSV and analysis JSON do not contain every matching
transcript.** They contain the configured bounded excerpt set; all aggregate counts
remain exhaustive. Large asynchronous exports of every match remain outside this
phase. This scope is explicitly stated beside the download controls.

## Validation

The complete suite passed **319 tests, no failures or skips**, with all existing
backend, source-sample, real-query and new UI integrations enabled. `pip check`
reported no broken requirements. Offline mode passed **251 tests**, with 68
optional integration checks skipped.

```sh
RADIOTALK_SAMPLE=data/dev_sample.jsonl \
RADIOTALK_OPENSEARCH_TEST_CONFIG=config/opensearch/local.json \
RADIOTALK_REAL_ANALYSIS_CONFIG=config/opensearch/local.json \
RADIOTALK_STREAMLIT_TEST_CONFIG=config/opensearch/local.json \
  .venv/bin/python -m pytest -q
```

The [Streamlit AppTest](https://docs.streamlit.io/develop/api-reference/app-testing) checks use a small committed synthetic API receipt to test form
submission/delegation, view changes without rerunning search, exact-bound filters,
count labels, export units/targets, HTML escaping, UTC tooltips, stale-result
prevention and recoverable connection errors. They do not substitute a search
implementation. Optional integrations can be disabled explicitly:

```sh
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  -u RADIOTALK_REAL_ANALYSIS_CONFIG -u RADIOTALK_STREAMLIT_TEST_CONFIG \
  .venv/bin/python -m pytest -q
```

`test_live_streamlit.py` drives the real app with Streamlit AppTest against the
already indexed corpus. It verifies `Trump AND border` (311 snippets, 530 windows,
5,106 constituents), `"Donald Trump"` (975 snippets, 850 windows, 1,024 snippet phrase
occurrences), exact WHKT/VA/Portsmouth/Dennis Prager Show filters, weekly buckets,
partial-context time boundaries and invalid syntax recovery.

The local server was also opened and operated in the browser: actual highlighted
context text and same-parent neighbors were expanded, the exact request inspected,
and JSON/CSV downloaded and parsed. The downloaded Boolean analysis contained
318 Trump occurrences in snippet scope versus 831 in context scope; the CSV
included 3,201 explicitly labelled aggregate rows. [Validation evidence](https://github.com/JosephPB/radio-news-analysis/blob/dc6743c6acb28aaa5ac79e32d6f7b87afca701db/docs/phase5a_validation.json)
records these checks and export hashes/sizes without committing generated data.

Browser testing found and fixed highlight contrast, truncated metric-unit labels,
and a timezone mismatch where date tooltips showed Asia/Beirut time beside a UTC
axis. Regressions are covered by the presentation tests and UTC tooltip spec check.

The app remains a synchronous local research interface. Long counting jobs can
block a submission until the existing API finishes or raises an error. ASR errors,
overlapping captures, context boundaries and missing metadata retain the scientific
limitations documented in earlier phases. No backend redesign, installation,
index rebuild, further ingestion or subsequent phase was undertaken.
