# RadioTalk research search

This project supports research searches over MIT RadioTalk, with separate measurements for matching transcript snippets, matching contextual windows, and actual analyzed word/phrase occurrences. The intended research period is October 2018–March 2019.

**Current checkpoint: Phase 5A.** A local Streamlit research interface now wraps the tested programmatic API, with raw Boolean queries, UTC dates, metadata filters, separate match/occurrence counts, timelines, summaries, highlighted excerpts, surrounding context and CSV/JSON export.

```sh
.venv/bin/python -m streamlit run streamlit_app.py
```

Open **http://127.0.0.1:8501**. See [the interface guide and validation](docs/phase5a.md), [Phase 5A evidence](docs/phase5a_validation.json), and the existing [Python API](docs/phase4.md). The existing indexed development corpus is used. Read [AGENTS.md](AGENTS.md), [data notes](docs/data_notes.md), [architecture](docs/architecture.md), and [search semantics](docs/search_semantics.md) before continuing.

## Python environment

Commands run from `/Users/er26343/Documents/radio_topic_analysis`. Phase 3A used Python 3.12.14 and a local venv. The current UI/development lock requires Python >=3.12; the core package supports Python >=3.11; this Mac's system Python 3.9.6 is unsuitable. `uv` was not available when the environment was established.

```sh
PYTHON=/Users/er26343/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3
"$PYTHON" -m venv .venv
.venv/bin/python -m pip install pip==26.0.1
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install -e '.[ui]'
```

The HTTP client and ingestion pipeline use Python's standard library, including SQLite for disposable external sorting. JSON Schema and RFC format validators are pinned dependencies for event definitions; pytest is a development dependency.

## Native local node

The installed and tested native Homebrew package is **OpenSearch 3.7.0**, **Lucene 10.4.0**, with **OpenJDK 25.0.4**. Docker is not required. Native installation used:

```sh
HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 /opt/homebrew/bin/brew install opensearch
```

Homebrew's available version can change. Client configuration rejects a different engine/Lucene pair; do not silently change the pins or upgrade a research index without conformance testing.

```sh
.venv/bin/python -m scripts.local_opensearch start
.venv/bin/python -m scripts.local_opensearch status
# When finished using the node:
.venv/bin/python -m scripts.local_opensearch stop
```

The optional lifecycle helper runs one launchd job in the current GUI login session. It uses a 1 GiB heap, four JVM-visible processors, `discovery.type: single-node`, and loopback HTTP/transport addresses. It does not add a login-startup file or start additional nodes. State/data/config/logs are under `~/Library/Application Support/RadioTalk/opensearch`; a JVM temporary path without spaces is under `~/Library/Caches/RadioTalk/tmp`. `RADIOTALK_NODE_HOME`, `--home`, `--java-home`, and `--heap` configure the helper. Homebrew's JVM GC-log path remains its default.

The actual client profile is [local.json](config/opensearch/local.json): `http://127.0.0.1:9200`, an explicit loopback-only HTTP opt-in with no credentials. Other HTTP hosts and disabled TLS verification are rejected. HTTPS [local](config/opensearch/local.example.json) and [remote](config/opensearch/remote.example.json) examples support CA/credential environment variables. The application uses only the configured endpoint; it does not depend on Homebrew, launchd, or the OpenSearch data directory.

## Ingest the existing development sample

The sample and provenance sidecars already exist locally. This is the Phase 3A ingestion command:

```sh
.venv/bin/python -m scripts.ingest \
  --config config/opensearch/local.json \
  --input data/dev_sample.jsonl \
  --corpus-id oct31-dev-v1
```

Both read aliases are published together after count validation and write blocking: `radiotalk_snippets` and `radiotalk_context`. The sample produces **224,669 snippets and 46,406 contexts**. An identical completed build is validated and reused. A failed unpublished build requires `--resume`, which replays that exact input/build idempotently; it does not resume from a guessed source line. Source changes or policy/code changes produce a different build. No ingestion command downloads data.

Input reading supports plain UTF-8 JSONL and `.gz`. It validates source hashes and the sample's source-line sidecar, parses precise timestamps, stages records on disk, and streams sorted rows into bounded context/bulk buffers. SQLite's page cache is capped at 32 MiB and temporary sorting uses disk. No complete corpus is loaded into Python memory. Records that cannot be indexed are reported and prevent publication; malformed JSON/gzip also fails the build.

Build manifests and disposable sort files are under `data/builds/<build_id>/`. Completed builds can reuse the manifest after `sort.sqlite` is removed. Failed staging can only be replaced by an explicit `--resume`. Retired physical indexes are retained by the general command; inspect alias/build identity before removing an old build. Downloaded sources, generated samples, staging, and manifests under `data/` are ignored by Git.

The same command accepts multiple explicit monthly paths, or one complete corpus file, in a later authorized phase. **Templates only; not executed in Phase 3A:**

```sh
.venv/bin/python -m scripts.ingest --input data/monthly/2018_10.json.gz --corpus-id october-v1
.venv/bin/python -m scripts.ingest --input data/monthly/*.json.gz --corpus-id monthly-corpus-v1
.venv/bin/python -m scripts.ingest --input data/radiotalk.json.gz --corpus-id full-corpus-v1
```

Do not mix the monolithic release with monthly files, duplicate source objects, or a sample with its source. File naming does not replace timestamp validation. Other months/full-corpus ingestion and capacity have not been tested here.

## Complete search and analysis

```sh
.venv/bin/python -m scripts.analyze_query \
  --query '(Trump OR president) AND border NOT Canada' \
  --term Trump --term president --term border --interval hour --limit 2 \
  --output data/analysis.json
```

The Python entry point is `radiotalk.analysis.RadioTalkSearch`. Explicit measurement targets keep occurrence counts meaningful. See [the full API contract and saved-event examples](docs/phase4.md). `scripts.analyze_query --help` lists geographic/show/time filters and display options.

## Lower-level search and count

```sh
.venv/bin/python -m scripts.search --query '"election day"' --limit 1
.venv/bin/python -m scripts.search \
  --query '(election OR midterm*) AND (vote OR voting) AND NOT sports' \
  --start 2018-10-31T16:00:00Z --end 2018-11-01T00:00:00Z \
  --breakdowns --limit 0
.venv/bin/python -m scripts.search \
  --query '"election day"' --term election --phrase 'election day' \
  --limit 0 --output data/phrase_search.json
.venv/bin/python -m scripts.search \
  --event examples/events/development_election.json \
  --breakdowns --limit 0 --output data/event_search.json
```

Default scope is `both`; `--scope snippets` or `--scope context` selects one. Date boundaries are UTC and half-open. Context eligibility requires every member's start to be in range. `--callsign` can be repeated. Timeline intervals are `hour`, `day`, or `week`; other metadata filters are available through event JSON or the Python API.

`matching_document_count` is labelled by scope. Occurrence totals are separate under `matching_snippets`, `matching_contexts`, and `snippets_in_matching_contexts`. Counts exhaust the matching population under PIT pagination and use stored engine positions; they are not limited by the excerpt count. Wildcard expansion is bounded before execution. Partial/failed searches are errors, never final exact totals. Query/count execution is synchronous in Phase 3A; durable background counting jobs and per-occurrence exports/timelines remain later work.

The saved example is illustrative, not a validated historical-event definition. Prefix measurements accept literal ASCII letters/digits; unsupported normalization fails explicitly. Other dialect limits and cross-snippet behavior are specified in [search semantics](docs/search_semantics.md).

The Python API exposes `SearchBackend.source_snippets(context_id)` and `expand(snippet_id)`. Expansion is same-parent display context and never changes search/count results. Highlights are presentation hints, not occurrence evidence.

## Verification and tests

```sh
# Independent synthetic tests; local-data/live-engine tests skip unless enabled.
.venv/bin/python -m pytest -q
# Complete suite, including real sample and live engine conformance.
RADIOTALK_SAMPLE=data/dev_sample.jsonl \
RADIOTALK_OPENSEARCH_TEST_CONFIG=config/opensearch/local.json \
RADIOTALK_REAL_ANALYSIS_CONFIG=config/opensearch/local.json \
RADIOTALK_STREAMLIT_TEST_CONFIG=config/opensearch/local.json \
  .venv/bin/python -m pytest -q
# Small aggregate report from the real indexed sample; does not ingest.
.venv/bin/python -m scripts.verify_backend --local-resources
```

Live tests use random isolated synthetic index/alias names and remove those indexes afterward. They exercise gzip streaming, every Phase 2 Boolean fixture, cross-snippet phrase/NOT behavior, exact counts, forced multi-page enumeration, metadata/time boundaries, analyzer/UTF-16 behavior, immutable publication, source retrieval, policy drift, and build reuse. They do not ingest a month.

## Phase 1 source/sample reproduction

Official [repository](https://github.com/mit-ccc/RadioTalk) and [public inventory](https://radio-talk.s3.amazonaws.com/?list-type=2&prefix=v1.0/). The one October source file is already local; skip download when it exists.

```sh
.venv/bin/python -m scripts.download --month 2018_10 --output data/2018_10.json.gz
.venv/bin/python -m scripts.create_sample \
  --input data/2018_10.json.gz --output data/dev_sample.jsonl \
  --start 2018-10-31T16:00:00Z --end 2018-11-01T00:00:00Z
```

Download resumes an ETag-validated partial transfer and refuses to replace a complete destination. Sampling scans to EOF because the source is not globally time ordered; existing sample/sidecars require deliberate `--overwrite`. The `.lines.txt` sidecar preserves original 1-based source lines; `.manifest.json` records hashes, bounds, and counts. Never substitute sample line numbers as original-source provenance.

Phase 1 inspection/audit scripts remain available; their measured findings and exact reproduction commands are in [data notes](docs/data_notes.md). No next phase starts automatically.

## Phase 3B: saved research events

Portable saved-event definitions now include event ID/name/date, raw Boolean query, query version, UTC search bounds, optional geography/metadata filters and notes, and explicit occurrence targets/scopes. Validate or bind one without OpenSearch:

```sh
.venv/bin/python -m radiotalk.events examples/events/saved_election.json
.venv/bin/python -m radiotalk.events examples/events/saved_election.json \
  --settings examples/events/execution_settings.json \
  --output data/saved_election_binding.json
```

The output file must not already exist. A binding receipt retains the full curated definition and both definition hashes. Its `execution_definition` member follows the existing backend event schema; the complete wrapper is not a `scripts.search --event` input. See [saved-event documentation and exact fixture answers](docs/saved_events.md) for the schema, provenance contract, and 23 new synthetic scenarios. Installation and ingestion are unchanged. Phase 3B tests run offline; no new live search or ingestion is required.
