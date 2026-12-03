# RadioTalk research search

A Python/OpenSearch research tool for MIT RadioTalk (intended period October
2018–March 2019), with a Streamlit interface for raw Boolean queries, date/metadata
filters, timelines, summaries, highlighted excerpts, surrounding context and
CSV/JSON exports. Matching snippets, matching context windows, constituent snippets
and actual word/phrase occurrences are separately named scientific measurements.

**Current checkpoint: Phase 6.** The [independent pre-release audit](docs/phase6.md)
reconciled all 224,669 snippets and 46,406 context windows, replayed development
ingestion, verified source transcripts and exports, and passed 346 live tests in a
fresh Python environment. Invalid date bounds and completed-build reuse validation
were corrected. **GO for a controlled one-month scale test**; month-scale capacity
is still unmeasured. No month was downloaded or ingested in this audit.

**AWS handoff:** follow [the step-by-step EC2 guide](docs/aws.md) to copy this
repository and run the one-month experiment yourself. The local Phase 7 run was
interrupted; it has not produced an accepted full-month benchmark. No further
local experiment is being run. The new runner is October-only.

- [Deployment and installation](docs/deployment.md): platforms, configuration,
  sample acquisition, index/ingest lifecycle, persistent services and HPC jobs.
- [Scaling and recovery](docs/scaling.md): measured baseline, cautious capacity
  estimates, batching, durable state and limits.
- [Phase 6 evidence and limitations](docs/phase6.md): all 20 audit areas,
  independent counts, benchmarks, source checks and the scale-test gate.
- [Research interface](docs/phase5a.md) and [Python API](docs/phase4.md).
- [Data evidence](docs/data_notes.md), [architecture](docs/architecture.md),
  [search semantics](docs/search_semantics.md), and [saved events](docs/saved_events.md).

Read [AGENTS.md](AGENTS.md) and the persistent research documentation before making
changes. Keep a complete Git checkout: current schemas/mappings/policies are read
from the checkout. Deploy an editable install and run commands from its root.

## Environment setup

Use Python 3.12 on the target OS/CPU; do not reuse another machine's virtualenv.
The UI/development lock requires >=3.12; the core package supports >=3.11.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install pip==26.0.1
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e '.[ui]'
.venv/bin/python -m pip check
(umask 077; test -e .env || cp .env.example .env)
# Edit your trusted .env before loading it:
set -a
. ./.env
set +a
.venv/bin/python -m scripts.configure_profile
```

The application does not auto-load `.env`. The offline helper renders a new
`.local/opensearch.json` from an existing profile, alias/shard settings, and
credential environment references; it refuses overwriting. `.env` and `.local/`
are ignored; `.env.example` is a non-secret template. Use CLI `--config` explicitly
and `RADIOTALK_UI_CONFIG` for the UI. URL/auth/CA are read by the existing API client.

## Start the backend service

The persistent backend is **OpenSearch 3.7.0 / Lucene 10.4.0**. The Python search
API is a library/CLI; there is no additional HTTP backend daemon to start.

On the existing compatible Apple Silicon Homebrew installation:

```sh
.venv/bin/python -m scripts.local_opensearch start \
  --home "$(brew --prefix opensearch)/libexec" \
  --java-home "$(brew --prefix openjdk@25)/libexec/openjdk.jdk/Contents/Home"
.venv/bin/python -m scripts.local_opensearch status
```

A fresh Homebrew formula may offer another version; do not silently change pins.
See the [Mac/Linux deployment recipes](docs/deployment.md) for verified native
artifact selection and persistent services. The optional Mac helper is launchd-
specific. Linux/HPC clients use the same configured endpoint API. Persistent
OpenSearch/UI services belong on approved service hosts, not ordinary Slurm jobs
or shared login nodes. No Docker is required.

## Obtain the development sample

If the approved sample already exists, retain it with both `.manifest.json` and
`.lines.txt` sidecars and skip recreation. Otherwise, select the one official
October source explicitly:

```sh
.venv/bin/python -m scripts.download --month 2018_10 --output "$RADIOTALK_SOURCE"
.venv/bin/python -m scripts.create_sample \
  --input "$RADIOTALK_SOURCE" --output "$RADIOTALK_SAMPLE" \
  --start "$RADIOTALK_SAMPLE_START" --end "$RADIOTALK_SAMPLE_END"
```

Download and sampling refuse existing completed outputs. The sampler streams the
entire source to retain all qualifying records in the interval; it does not ingest
a month. Copy approved manifests unchanged when relocating data. Regenerating a
manifest at another source path can change its hash and therefore its event binding.
[Exact data findings and hashes](docs/data_notes.md).

## Create indexes and ingest the sample

```sh
.venv/bin/python -m scripts.ingest --config "$RADIOTALK_CONFIG" \
  --input "$RADIOTALK_SAMPLE" --corpus-id "$RADIOTALK_CORPUS_ID" \
  --work-dir "$RADIOTALK_BUILD_DIR"
```

Ingestion owns index creation, validation, write blocking and atomic alias
publication; there is no standalone empty-index command. It never downloads data.
The input is streamed and sorted on disk. Use a distinct work directory for each
new endpoint/alias namespace; an old build manifest does not transfer server
indexes. Exact completed builds reuse their matching original work directory.
`--resume` is limited to an exact failed unpublished build. No new ingestion or
full-month download was performed for Phase 5B.

## Start the UI or use Python/CLI

```sh
RADIOTALK_UI_CONFIG="$RADIOTALK_CONFIG" .venv/bin/python -m streamlit run streamlit_app.py
```

Open **http://127.0.0.1:8501**. The UI uses the existing API. Source selection,
explicit measurement targets, exact requests and export scope are documented in
[the interface guide](docs/phase5a.md). Aggregates are complete; transcript exports
contain the bounded returned excerpts.

In a separate shell with the same environment:

```sh
.venv/bin/python -m scripts.analyze_query --config "$RADIOTALK_CONFIG" \
  --query '(Trump OR president) AND border NOT Canada' \
  --term Trump --term president --term border --limit 2 \
  --output "$RADIOTALK_OUTPUT_DIR/analysis.json"
```

`RadioTalkSearch` is the programmatic entry point. Saved events and binding receipts
are supported by the API/CLI. Raw Boolean expressions have no single occurrence
count: supply the terms/phrases/prefixes being measured explicitly. [API contract](docs/phase4.md).

## Tests

Offline tests, even in a shell that loaded `.env`:

```sh
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  -u RADIOTALK_REAL_ANALYSIS_CONFIG -u RADIOTALK_STREAMLIT_TEST_CONFIG \
  .venv/bin/python -m pytest -q
```

Full validation requires the approved development sample and a dedicated writable
OpenSearch test/dev endpoint (synthetic indexes are created and removed):

```sh
RADIOTALK_SAMPLE="$RADIOTALK_SAMPLE" \
RADIOTALK_OPENSEARCH_TEST_CONFIG="$RADIOTALK_CONFIG" \
RADIOTALK_REAL_ANALYSIS_CONFIG="$RADIOTALK_CONFIG" \
RADIOTALK_STREAMLIT_TEST_CONFIG="$RADIOTALK_CONFIG" \
  .venv/bin/python -m pytest -q
```

All source data, generated outputs, environments and secrets remain local/ignored.
Historical phase reports retain observed machine paths as evidence; the installation
workflow above requires no user-specific path or Codex-managed interpreter.
