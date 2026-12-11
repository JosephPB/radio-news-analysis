# Phase 7 — one-month scaling experiment

**Status — 3 December 2026:** local experimentation stopped at the user’s
request. No experiment process remains running. The local manifest still says
`running` after interruption; no completed full-month result is claimed. Remaining
verification/benchmarks are handed off through [the AWS runbook](aws.md) and the
portable `radiotalk_processing.experiments.run_month_experiment` entry point. The methodology below records
the prepared experiment, not completed acceptance evidence.

This experiment uses **only the complete October 2018 monthly release object**,
`v1.0/monthly/2018_10.json.gz`. The already downloaded archive is retained, with
SHA-256 `5f683e4431ea7ba1a70dde2a3d76635d9289fdb61887d30dc9f925416c756395`.
No additional month is acquired or indexed. The development aliases remain intact.
The month has separate `radiotalk_oct2018_snippets` and
`radiotalk_oct2018_context` aliases and corpus ID `oct2018-v1`.

October is a practical representative **capacity workload**: its compressed size
is close to those of the other five target monthly objects, it includes a complete
release month, and the source was previously verified. It is not a random sample
of six-month content, station composition or query prevalence. The monthly object
is indexed through EOF without applying a UTC date filter. Filename/chunk dates
are not strict UTC bounds; measured timestamp coverage is retained in the evidence.

## Measurement method

The existing streaming reader, validation, SQLite ordering, context construction,
bulk writer, mappings, analyzer and publication code are unchanged. The experiment
uses the existing local OpenSearch 3.7.0 / Lucene 10.4.0, one primary shard per index,
zero replicas, 500 bulk actions, four JVM-visible processors and a 1 GiB heap.
The host is an Apple M5 Pro with 15 logical/physical CPUs and 24 GiB RAM, running
macOS 26.7.3 and Python 3.12.14. It is an ordinary workstation, not an isolated
performance lab; no CPU affinity, cache purge or exclusive-host reservation is
claimed. Development-sample timings are historical Phase 6 observations.

[`measure_process.py`](../radiotalk_processing/scripts/measure_process.py) wraps each explicit command
and samples child/OpenSearch process RSS and CPU, JVM heap and GC counters, and
filesystem free bytes every five seconds. Median means the median of these samples;
sampled maxima can miss brief peaks. Python ingestion also reports `getrusage`
peak RSS. JVM RSS includes resident mapped files and is not equivalent to heap or
an estimate of required RAM. Filesystem free-space changes include unrelated host
activity and cannot be attributed entirely to the experiment.

Ingest duration includes input checksum verification, gzip reading, validation,
external ordering, document construction, bulk indexing, count validation, flush,
and alias publication. Throughput is source records divided by that duration;
combined snippet/context output rate is a separately named quantity. Primary index
sizes come from OpenSearch store stats, not compressed source or filesystem totals.
No forced merge is applied. Completion and later observed store sizes are retained
because ordinary merges can change them.

[`benchmark_scale.py`](../radiotalk_processing/experiments/benchmark_scale.py) measures sequential requests:

- Exact search: full exact hit count plus five ordered IDs, with no source payload
  or aggregations; snippets and contexts timed separately.
- Document aggregations: exact counts, UTC daily histogram, complete station/show/
  state/city composite buckets, and context constituent totals. This includes query
  evaluation and bucket pagination, not just engine-reported aggregation CPU time.
- Complete analysis: the unchanged API with explicit targets, all three occurrence
  populations, all aggregations, one excerpt per population and 60-second expansion.
  Excerpt limits do not cap counting. Filtered, Boolean, phrase and broad term cases
  are measured separately. No document-frequency proxy replaces occurrences.

Three document/aggregation observations and two complete-analysis observations per
case are retained individually. No cache flush occurs: the first observation is
not labelled a cold-cache result. These are single-client local measurements;
remote latency and collaborative concurrency remain unmeasured.

[`probe_scale_ui.py`](../radiotalk_processing/experiments/probe_scale_ui.py) runs Streamlit AppTest against
the real month backend. It measures initial connection/render, a complete Boolean
submission, and three switches between snippet/context views. It asserts the view
switches reuse the completed result and invoke the analysis API only once. These
are server-side timings, distinct from browser/network/paint latency. Browser
observations are recorded separately.

## Reproduction and evidence

No final `phase7_results.json` has been produced. Completed AWS stages will retain
build/source identities, counts, resource summaries and timings in their run directory. Detailed
local logs, SQLite staging, results and samples remain ignored under `data/phase7`.
The [recorded orchestration](../radiotalk_processing/experiments/finish_phase7_measurements.py) waits for
the specified October build, independently recounts the gzip file, compares
evenly spaced source records, and then runs the measurements sequentially.
It is preserved as experiment evidence, not a general deployment command.
The measurement scripts do not download corpus inputs. The experiment's
explicit command is:

```sh
data/phase6-clean-venv/bin/python -m radiotalk_processing.scripts.measure_process \
  --output data/phase7/ingest -- \
  data/phase6-clean-venv/bin/python -m radiotalk_processing.scripts.ingest \
  --config data/phase7/profile.json --input data/2018_10.json.gz \
  --corpus-id oct2018-v1 --work-dir data/phase7/builds --bulk-actions 500
```

For another installation, follow [deployment.md](deployment.md), use its own venv,
and use [the October local profile](../config/opensearch/oct2018.local.json), or
adapt its connection settings for the chosen server. The measured local
`data/phase7/profile.json` is byte-identical to that checked-in profile.
Use a fresh measurement output and matching build work directory; never overwrite
an existing run to hide an unsuccessful attempt. Host/profile paths are execution
bindings, not portable identifiers. Neither this command nor the estimation table
authorizes any remaining-month ingestion.

See [scaling.md](scaling.md) for measured-versus-estimated capacity, platform
suitability, remaining performance limits and the recommended deployment.

## Host measurement qualifications

A mid-run host snapshot observed about 717 MiB of swap in use and approximately
88 MB/s aggregate disk activity during one one-second interval. These are host-wide
observations, not per-process attribution or sustained disk benchmarks. Other
workstation applications were not stopped. RSS excludes compressed/swapped-out
pages, so a low sampled RSS is not a standalone RAM requirement. Resource
recommendations reserve memory for the operating system and filesystem cache as
well as the JVM and Python processes.

## Reproducibility boundary for this monthly build

The raw-query API/UI records the immutable build hash, physical index UUIDs,
source checksum, request and policy hashes. A single raw monthly input has no
sample-manifest sidecar, so its indexed `input_manifest_sha256` is null. The
existing saved-event schema requires a 64-character manifest checksum and
`search_event` requires exact equality with that indexed field. Consequently,
saved-event binding is not supported for this particular single-file monthly
build; use the recorded raw request and pinned build for this experiment.
This is a known integration limitation, not a missing occurrence count or a
reason to rewrite an already published immutable index. Any future saved-event
workflow must establish and validate a non-null corpus-manifest identity before
building its intended production snapshot.
