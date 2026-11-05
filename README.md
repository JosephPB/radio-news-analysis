# RadioTalk research search preparation

This project prepares the MIT RadioTalk corpus for researchers who will eventually use sophisticated Boolean text queries, metadata filters, contextual broadcast windows, and distinct document/window/term-occurrence measurements. The research period of interest is October 2018–March 2019.

**Current checkpoint: Phase 2 design.** Phase 1 supplied real-data inspection, streaming acquisition/parsing, and a reproducible local sample. Phase 2 supplies [architecture](docs/architecture.md), [search semantics](docs/search_semantics.md), mapping/config drafts, an event-query schema, and offline specification tests. No live index, production query/count backend, ingestion service, API, or UI has been implemented. Read [AGENTS.md](AGENTS.md), [data notes](docs/data_notes.md), and both design documents before continuing.

## Environment setup

No infrastructure or system package installation is needed. Runtime code uses only Python's standard library. `uv` was not on PATH, so Phase 1 used a local `venv`, Python 3.12.14, pinned pip, and pinned test dependencies. Phase 2 adds development-only JSON Schema validation. Python >=3.11 is required; the system `/usr/bin/python3` on this Mac was 3.9.6 and is unsuitable.

From `/Users/er26343/Documents/radio_topic_analysis`:

```sh
# Existing Codex bundled interpreter used on this Mac.
# On another machine, substitute the absolute path to Python >=3.11.
PYTHON=/Users/er26343/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3
"$PYTHON" -m venv .venv
.venv/bin/python -m pip install pip==26.0.1
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install -e .
```

`pyproject.toml` also pins the build backend. Run commands from the repository root; `scripts` is a repository module and `radiotalk` is installed from `src/`.

## Obtain the development source

Official [repository](https://github.com/mit-ccc/RadioTalk) and [public S3 listing](https://radio-talk.s3.amazonaws.com/?list-type=2&prefix=v1.0/). No AWS credentials are needed.

```sh
.venv/bin/python -m scripts.download --month 2018_10 --output data/2018_10.json.gz
```

This downloads **one** October monthly file (1,569,145,129 bytes). It refuses to replace an existing destination. Interrupted downloads retain `.part` and `.part.etag` sidecars; rerun the identical command to resume with an ETag-validated HTTP range. Do not run simultaneous downloads to the same destination. Size is checked at download completion; the subsequent full streaming sample pass validates gzip CRC/EOF and JSON decoding. An S3 multipart ETag is not a plain MD5 checksum.

The local source already exists after Phase 1; do not download it again. Budget about 1.7 GB for the source, uncompressed sample, provenance, and small reports, plus the venv. No full six-month download or database ingestion is needed.

## Recreate the development sample

```sh
.venv/bin/python -m scripts.create_sample \
  --input data/2018_10.json.gz \
  --output data/dev_sample.jsonl \
  --start 2018-10-31T16:00:00Z \
  --end 2018-11-01T00:00:00Z
```

Start is inclusive; end is exclusive, using each snippet's **start** timestamp. All qualifying source records are retained, irrespective of keywords, station, or show. End times may extend beyond the selection boundary. The input is scanned through EOF because it is not globally time sorted. No early stopping or record cap silently truncates the interval. Output is uncompressed UTF-8 `.jsonl`, preserves source fields and order, and is deterministic for identical input bytes and bounds.

Existing outputs and sidecars are protected; add `--overwrite` only to deliberately regenerate them. Sidecars contain:

- `.jsonl.lines.txt`: original 1-based source line for each output record, in matching order;
- `.jsonl.manifest.json`: source/sample SHA-256, source byte/record counts, exact bounds, sample byte/record count, and provenance checksum. Written last as the completion marker.

Source bytes plus the source-line number identify provenance; `signature` is not a unique record ID. Avoid concurrent writers to the same sample destination. Sampling fails on malformed JSON, invalid UTF-8, damaged gzip, or missing/invalid start timestamps instead of silently omitting records. The generic parser also exposes an explicit error callback for audited JSON skips.

## Inspect and audit

```sh
# Network: bounded prefixes only, plus the official S3 inventory.
.venv/bin/python -m scripts.inspect_release --output-dir docs
# Local initial date block: used to choose an interval, not prove completeness.
.venv/bin/python -m scripts.inspect_density --input data/2018_10.json.gz --output docs/density.json
# Local sample audits (safety limit 250,000 records).
.venv/bin/python -m scripts.analyze --input data/dev_sample.jsonl --output docs/sample_quality.json
.venv/bin/python -m scripts.inspect_context --input data/dev_sample.jsonl --output docs/context_quality.json
```

The quality audit keeps identifier sets and exact length distributions in memory for a bounded sample; do not run it on the whole corpus. Parsing and sampling stream the source. Tracked reports are small aggregate evidence; actual source/sample files, provenance sidecars, environments, and caches are ignored. Reports describe the sampled interval unless otherwise stated.

## Tests

```sh
.venv/bin/python -m pytest -q
RADIOTALK_SAMPLE=data/dev_sample.jsonl .venv/bin/python -m pytest -q
```

The default run uses committed synthetic fixtures and skips the optional real-data integration test. The second command additionally validates the local real sample, time boundaries, manifest checksum, and increasing original line references. Neither test command downloads data. See [data notes](docs/data_notes.md) for measured findings, limitations, and the Phase 1 checkpoint.

## Phase 2 design artifacts and validation

- [Snippet mapping](config/opensearch/radiotalk_snippets.json) and [context mapping](config/opensearch/radiotalk_context.json) share an analyzer and preserve positional evidence.
- [Context policy](config/context_policy.json) and [query policy](config/query_policy.json) version the research semantics.
- [Local](config/opensearch/local.example.json) / [remote](config/opensearch/remote.example.json) profiles reference credentials through environment variables. They are configuration examples, not deployment commands; exact engine/Lucene versions must be pinned after live conformance tests.
- [Event schema](schemas/event_query.schema.json), [example definition](examples/events/development_election.json), and [request examples](examples/requests/) are reviewable contracts, not a running service.
- [Synthetic cases](tests/fixtures/phase2/semantics.json) distinguish matching snippets, matching contexts, and per-scope word/phrase occurrences. The reference code lives under `tests/`; it has no raw Lucene parser or production API.

Update the existing venv with `.venv/bin/python -m pip install -r requirements-dev.lock`, then run the test commands above. The optional bounded real-sample context-policy check is:

```sh
.venv/bin/python tests/probe_context_policy.py --input data/dev_sample.jsonl --output docs/phase2_context_probe.json
```

It preserves all 224,669 source records once in 46,406 proposed contexts. This checks the design on the existing sample without downloading data or creating an index. Live mapping acceptance, tokenizer/query parity, and performance remain gates for a later implementation phase. Do not start that phase automatically.
