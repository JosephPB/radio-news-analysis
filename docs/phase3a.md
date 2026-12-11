# Phase 3A — native OpenSearch and real sample ingestion

Completed locally on 2026-11-05. The existing development sample is searchable through the configured OpenSearch endpoint. Only that sample and small synthetic test data were ingested; no full-month ingestion, UI, Docker, or distributed deployment was started.

## Environment and running service

- Apple Silicon `arm64`, macOS 26.7.2; host memory 24 GiB.
- Native Homebrew OpenSearch **3.7.0**, Lucene **10.4.0**, OpenJDK **25.0.4**. The installed Homebrew bottle was 3.7.0; installation used the existing package-manager metadata with automatic updates disabled. Both application profiles pin the actually tested engine/Lucene pair.
- One node, cluster `radiotalk-local`, node `radiotalk-mac`, endpoint `http://127.0.0.1:9200`. HTTP and transport bind to loopback; there are no additional nodes or replicas. The [checked-in local profile](../config/opensearch/local.json) explicitly opts into unauthenticated loopback HTTP. Remote HTTP and disabled certificate verification are rejected by the client.
- JVM heap: 1 GiB; four JVM-visible processors. No kernel/sysctl/swap tuning or automatic login startup was added.
- A per-user launchd job (`org.radiotalk.local`) owns the native process for the current GUI login session. Runtime files are under `~/Library/Application Support/RadioTalk/opensearch`; temporary files use `~/Library/Caches/RadioTalk/tmp`. These are separate from the Git checkout and source archive. `radiotalk_processing.scripts.local_opensearch` provides start/status/stop.

Homebrew's OpenSearch dependency includes its native JDK and transitive graphics/font libraries; those package-manager dependencies were installed. No separate Java registration or global shell-profile edit was required. See the [Homebrew formula](https://github.com/Homebrew/homebrew-core/blob/HEAD/Formula/o/opensearch.rb) for the native packaging approach and [official Java compatibility guidance](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/index/) for supported runtimes. The exact observed version/build is recorded in the [verification report](phase3a_results.json), rather than inferred from the currently published formula.

An initial shell-started child did not persist across command calls. A launchd attempt from the Documents runtime path exited with configuration status; the reliable deployment uses user application data. OpenSearch's JVM option launcher also split a temporary path containing spaces, producing `Could not find or load main class Support.RadioTalk.opensearch.tmp`; a cache path without spaces fixes that observed issue. These are local lifecycle details, not changes to application endpoint dependencies or search semantics.

## Implemented pipeline

1. Validate explicit source paths, checksums, sample manifest, and original-line sidecar before indexing. A sample keeps the original monthly source hash/line identity. Plain JSONL and gzip streams are supported; malformed JSON, invalid UTF-8, truncated gzip, and over-limit lines fail clearly. Duplicate/mixed full-plus-monthly inputs are rejected.
2. Normalize timestamps from decimal source values to exact UTC nanosecond strings. Preserve source fields in `original_record`, source URI/release/hash/line, full audio ID, candidate parent, and scoped speaker identity. Invalid indexable records are recorded in quarantine and prevent publication; the real sample had none.
3. Stage rows in a disposable SQLite file, with 32 MiB page cache and disk temporary sorting. An ordered B-tree supplies source/parent/time/suffix/line order. This implements the agreed bounded external sort; it is not a persistent corpus database or an in-memory corpus list.
4. Stream sorted rows into `parent-contiguous-v1` windows and bulk buffers (500 actions, approximately 5 MiB by default). The agreed 2-second gap, 120-second span, metadata/empty-text/suffix boundaries, disjoint membership, newline joining, and UTF-16 member offsets are unchanged.
5. Inspect every bulk response; retry transient failed items with fixed IDs. Validate both index counts, flush and write-block both indexes, then publish the two read aliases together. A completed build is immutable and reused after metadata/count validation. An explicit `--resume` replays the same failed unpublished build rather than guessing a partial source position.

Physical names and code/policy hashes are recorded in `data/builds/<build_id>/build.json`. Final build ID: `4e8c19bca40989fd`. Reports distinguish the source Git base commit from uncommitted implementation files using `code_worktree_dirty` plus a canonical hash of the ingestion source files. The final Phase 3A Git checkpoint contains the hash-matching implementation; the verification command asserts that source hash equality. Canonical JSON hashes and hashes of file bytes are different named measurements.

Completed disposable sort files and superseded verification indexes were removed after successful validation. Source files, provenance sidecars, build manifests, and the final active indexes remain. The general ingest command retains retired physical indexes for explicit review/cleanup; it never deletes an unrelated index.

## Measured ingestion

| Measurement | Observed value |
|---|---:|
| Indexed snippets | 224,669 |
| Indexed contexts | 46,406 |
| Quarantined records | 0 |
| Final end-to-end ingest duration, including final flush/publication | 62.22 seconds |
| Hash/validation/staging portion | 6.18 seconds |
| Snippet primary-store size at verification | 264,494,911 bytes (252.24 MiB) |
| Context primary-store size at verification | 183,704,562 bytes (175.19 MiB) |
| Python ingestion peak RSS | 109,871,104 bytes (104.78 MiB) |
| Disposable disk-sort file before cleanup | 513,351,680 bytes (489.57 MiB) |
| JVM maximum heap | 1,073,741,824 bytes |
| JVM process RSS at verification | 657,752,064 bytes (627.28 MiB) |
| JVM CPU at verification | 27% |

These are development measurements, not a cold-cache benchmark. The final sample build was rerun after metadata/measurement hardening; an earlier verification build took about 68.13 seconds. Only the same development sample was reprocessed. Peak RSS is measured for the Python ingestion process; JVM RSS/CPU/heap are post-ingest snapshots, not measured ingest peaks. Primary-store sizes can change during background merges. No force-merge or distributed sizing assumption was used.

## Real searches and occurrence evidence

| Query | Matching snippets | Matching contexts |
|---|---:|---:|
| `"election day"` | 749 | 702 |
| `(election OR midterm*) AND (vote OR voting) AND NOT sports` | 558 | 1,176 |

For `"election day"`, there are **794 phrase occurrences in matching snippets**, **800 in matching contexts**, and **794 within the individual constituent snippets of those contexts**. Six context phrase occurrences cross snippet boundaries. Thus neither the document count nor context count is a raw occurrence count.

The phrase-selected populations contain 854 occurrences of `election` in matching snippets and 1,117 in matching contexts. Those counts are unconditional within the selected population, as specified in Phase 2. Metadata breakdown sums and document timeline sums were checked against the matching-document totals. These are released-record observations; overlapping captures and ASR errors are not deduplicated or corrected.

The backend supports strict validated Boolean syntax, phrases, bounded ASCII prefix/internal wildcard atoms, structured filters, exact document totals, document timelines, complete composite metadata buckets, and synchronous exact word/phrase/prefix counts. It resolves immutable physical indexes once and checks engine, mapping, policy, and build compatibility. Counting uses PIT/search-after enumeration and engine term-vector positions, including overlapping phrase spans and the three specified counting scopes. Source snippet retrieval and same-parent display expansion are available in the Python API.

## Live findings and changes from the request drafts

No adjacency, analyzer, duplicate, or counting-scope decision was changed.

- The Phase 2 request example placed `realtime:false` in a term-vector JSON body. OpenSearch 3.7 rejects that field there; the implementation uses `?realtime=false` on the API URL, and the example body was corrected.
- Multi-term-vector responses were observed in a different order from the requested IDs. Counting associates results by verified ID, never by response order.
- Lucene's tested standard tokenizer retains the emoji in the Unicode fixture. It lowercases text, preserves stopwords and accents, splits the tested hyphenated word, preserves the apostrophe in `O'Neil`, and uses UTF-16 offsets. Expectations are based on live engine behavior rather than a replacement Python tokenizer. Long-token splitting and uppercase ASCII prefix normalization are also covered by the engine test suite.
- Parent-start boundary labels are reset when a new parent follows an empty singleton; the correction does not change window membership or counts.
- Oversized text, unsupported wildcard/measurement normalization, policy drift, incomplete search pages, and failed shards are explicit errors rather than false zero/exact totals.

## Validation and remaining boundary

The full suite passes **178 tests** with real-sample and live-engine flags enabled. It includes all 25 original Phase 2 Boolean fixtures against the running engine, gzip-to-index streaming, forced multi-page counts, cross-snippet AND/phrase/NOT differences, repeated/overlapping occurrences, timestamps and context boundaries, keyword filters, source retrieval, display expansion, policy drift, immutable build reuse, and isolated index cleanup. Default tests skip external integrations. See the [README](../README.md) for exact commands.

This phase delivers local searchability and the ingestion/backend foundation. It does not implement a UI, durable asynchronous counting service, saved run/job registry, per-occurrence timeline/breakdown/export pipeline, YAML loader, cross-parent expansion, or a general production deployment service. JSON output and synchronous event execution are available now. Wider language/normalization coverage, source acoustic identity, duplicate-adjusted estimates, and month/corpus capacity remain unresolved and explicitly outside this checkpoint. No full-month ingestion or next phase was started.
