# Scaling and operational boundaries

**Phase 7 handoff, 3 December 2026:** the local month experiment was interrupted
and is not a measured full-month result. The user requested executable scripts
and an AWS setup guide instead of further local runs. Use [aws.md](aws.md) for the
private one-month EC2 setup and staged measurements. Six-month estimates must wait
for completed results; no partial ingest is presented as full-month evidence.

The same code supports an explicitly selected sample, a month, or an approved
source set. This document plans capacity and placement; it does not authorize or
claim a full-month/corpus ingest. Preserve the context/analyzer/occurrence contracts
in [architecture.md](architecture.md) and [search_semantics.md](search_semantics.md).
See [deployment.md](deployment.md) for environment variables and platform recipes.

## What belongs where

| Workload | Appropriate placement | State that must survive |
|---|---|---|
| Download/stage approved release files | Workstation/transfer host or finite site-approved job | Original bytes, checksums, transfer validators |
| Stream JSONL/gzip and create sample | Finite CPU/I/O job, including Slurm where approved | Sample, original-line sidecar, manifest |
| Ingest/external sort | One finite writer against a reachable service; suitable local/scratch disk | Build report and any required recovery state |
| OpenSearch | Persistent service VM/host with durable SSD and managed backup | Index data, config/certificates, snapshots |
| UI | Persistent approved web/service host or researcher workstation | Configuration and any exported results researchers choose to retain |
| Exhaustive occurrence analysis | Synchronous API/CLI; finite batch CLI is possible with endpoint access | Completed JSON/provenance; incomplete runs are failures |

Slurm resources are allocations, not an availability guarantee for a database or
web service. Queueing, walltime and purge rules can destroy state or interrupt
clients. Login nodes are shared submission environments. No part of this project
requires GPUs, MPI, Spark or a multi-node ingestion cluster. Check BluePebble/
Isambard policy and network access rather than copying another site's queue names.

## Measured baseline and cautious extrapolation

The approved October 31 eight-hour sample has 224,669 snippets, 46,406 disjoint
contexts, 97,325,521 JSONL bytes and its provenance sidecars. The original October
source is 1,569,145,129 compressed bytes and was streamed as 19,780,229 records in
Phase 1. [Data evidence](data_notes.md).

The Phase 3A Mac measurements were:

| Measurement | Sample observation |
|---|---:|
| Snippet primary store | 264,494,911 bytes |
| Context primary store | 183,704,562 bytes |
| Combined primary store | 448,199,473 bytes (about 427 MiB) |
| SQLite staging file | 513,351,680 bytes (about 490 MiB) |
| Python ingestion peak RSS | 109,871,104 bytes (about 105 MiB) |
| Node heap maximum | 1 GiB |
| Warm-cache ingest | 62.22 seconds |

These are a small, temporally concentrated sample, not a production sizing study.
Term vectors, original-record payloads and context-member payloads contribute disk
cost intentionally. [Original measurement context](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase3a.md).

October has about **88 times** as many released records as this sample. A purely
linear **planning illustration**, assuming the same text/context mix and index
settings, yields roughly **37 GiB of primary indexes** and **42 GiB of staging**.
These are not measured month sizes and not a sufficient disk reservation. Data
composition, compression, show metadata, merges, shard count and engine behavior
can change them. Do not multiply 62 seconds by 88 and promise a completion time.

Budget separately for:

- Source archives and any uncompressed samples/provenance copies.
- All active primary indexes, replicas, translogs and merge working space.
- Staging, quarantine/report files and temporary sorted data.
- A new immutable build alongside the current build during publication/recovery.
- Retired builds retained intentionally and backup/snapshot repositories.
- Exported result JSON/CSV, temporary files, filesystem quotas and operational headroom.

Replicas increase server storage, require enough nodes to allocate, and are not
backups. The reference single node uses replicas=0. The remote example's replica=1
must be overridden to zero for one node or allocated on an appropriately managed
service. Do not treat an unassigned replica as a healthy redundant deployment.
Do not estimate six-month record count from a publication's word total alone.

## Memory, I/O and batching

Input streams, on-disk SQLite sorting and bulk buffers avoid a corpus-sized Python
list. The existing sorter uses a 32 MiB SQLite page cache; bulk writes are bounded
by actions and about 5 MiB of payload. `--bulk-actions` is configurable; a separate
bulk-byte CLI option is not implemented. RAM depends on batches, maximum record
size, pending context and database runtime as well as page cache, so measured
105 MiB is not a universal upper bound.

OpenSearch also needs OS/filesystem cache and off-heap/process memory beyond JVM
heap. Its 1 GiB development heap is not a month/corpus recommendation. Profile a
representative approved pilot before increasing coverage. Keep active node index
files on storage with suitable random I/O, locking and durability; do not place a
persistent index on purgeable Slurm scratch or assume a shared parallel filesystem
is an ideal search-server disk. Use separately approved persistent volumes.

Query counting paginates PIT searches and term-vector batches. `page_size` and
`termvector_batch_size` in the external JSON profile control request/buffer sizes,
not the total population measured. Metadata bucket enumeration is complete, not
limited to popular terms. Latency and concurrency can grow with matching documents,
context text length, target count, wildcard expansion, remote RTT and disk cache
misses. Output-bucket cardinality also consumes memory; “streaming input” does not
make every output constant-sized.

Phase 4 warm sample searches were roughly 0.9–10.5 seconds in the recorded run.
The current UI waits synchronously for complete analysis. Returning fewer excerpts
reduces display cost, not exhaustive count work. Expensive institutional workloads
need queue/concurrency/timeout planning; there is no implemented durable background
job service to invent in deployment instructions. Failures must remain failures,
not partial results labelled exact. Preserve PIT keep-alive and request limits as
part of run provenance; no top-N shortcut can claim raw occurrence totals.

## Build identity, movement and recovery

A snippet ID preserves release, original source object hash and original line.
A build additionally records inputs/paths, manifest bytes, code, policies, mappings,
engine and index settings. Therefore host/path changes can produce a new build even
when original snippet identities are stable. Copy sample/line/manifest sidecars
unchanged when reproducing an approved sample; use new execution bindings for a
new manifest rather than changing recorded checksums.

Use a separate build work directory for each endpoint/alias namespace. The current
completed-build reuse path expects the corresponding physical indexes to exist;
an archived `build.json` does not install them on a new server. To restore, use an
administrator-supported index snapshot and matching manifest, or explicitly rebuild
from approved source inputs in a fresh deployment work directory. Do not overwrite
existing work or reuse a completed work directory for a different namespace.

The existing `--resume` replays an exact failed unpublished build; it is not an
append-only incremental ingest or general migration tool. Published indexes are
immutable. Stage the full approved source set, then publish its two aliases
atomically after validation; run a single writer per alias pair. Arbitrary job
arrays splitting a file/parent can change context boundaries or race publication.
Independent download/sampling/audit jobs are fine when their outputs are explicit
and they do not publish the same corpus aliases.

For a later authorized month ingestion, use the same existing command with a
reviewed monthly input and new corpus/work namespace. The monolithic release and
monthly objects must not be combined over the same source population. Changing
shards, policies, analyzer, or engine requires a reviewed new build and conformance
tests, not editing a saved research result. Alias publication can be followed by
explicit UI reconnect; in-flight pinned sessions continue to describe their old
snapshot. Retain old builds until their provenance/recovery purpose is resolved.

Back up original source checksums, sample sidecars, event/query definitions,
completed build and execution manifests, configuration versions, and supported
OpenSearch snapshots. Replication and a live filesystem copy are not equivalent
backup plans. Restore into an isolated namespace and check physical UUIDs, counts,
policy/mapping hashes, and representative query/occurrence results before cutover.
Institutional working/project storage may not be backed up automatically; Isambard
explicitly documents this and project/job retention boundaries. [Storage policy](https://docs.isambard.ac.uk/user-documentation/information/system-storage/).

## Pilot acceptance before increasing coverage

Record node architecture, OS, Python/engine/JDK pins, source coverage/checksums,
service disk free space/quota, staging location, ingest elapsed time and RSS, index
primary/replica bytes, and representative count-query latency under expected
concurrency. Reconcile snippet/context/member totals, occurrence scopes, metadata
and timeline sums using the existing fixtures. Confirm connectivity from actual
batch nodes and the persistent UI host, TLS trust, permissions and recovery paths.
Only then choose capacity and approve another coverage step. None was run in
Phase 5B; no cluster, infrastructure component or container was created.

## Phase 6 gate

The [independent pre-release audit](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase6.md) gives a **GO for a controlled,
single-user one-month scale test**, with fresh namespace and measured resource/
correctness gates. Its sample replay took 64.75 seconds and representative complete
analysis medians ranged from 0.045 to 9.799 seconds. These are development
observations, not month predictions. No full-month download or ingestion was run.
