# RadioTalk search architecture — Phase 2

Status: agreed Phase 2 architecture, with core ingestion/search implemented in Phase 3A and the complete programmatic analysis API validated in Phase 4 on 2026-11-05. See [Phase 3A implementation and measurements](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase3a.md) for the current capability boundary; The Phase 5A local Streamlit interface is now implemented; durable asynchronous jobs remain deferred. Phase 1 evidence remains in [data_notes.md](data_notes.md). [Search semantics](search_semantics.md) is the normative measurement contract. These decisions apply at development-sample, one-month, and full-corpus scales; only source coverage and deployment capacity change.

## Research outputs and responsibilities

The future system has four responsibilities:

1. A deterministic streaming preparation job validates source records, assigns provenance IDs, externally sorts by capture parent and time, and materializes snippets plus contextual documents.
2. OpenSearch selects matching **documents** and produces document-count aggregations. It is not the authority for corpus occurrence totals via `doc_freq` or scoring statistics.
3. A bounded Python counting job enumerates the exact selected document population and uses the indexed analyzer's token positions/offsets to count explicit words and phrases. Results are keyed by snapshot, query, policy, filters, and measurement definitions.
4. Retrieval/export uses original snippet IDs and offsets to supply excerpts and nearby transcript records. Later presentation code consumes these results; it must not silently redefine the populations.

Every result must distinguish `matching_snippet_count`, `matching_context_count`, `snippets_in_matching_contexts_count`, and occurrence counts with named scopes. A snippet is a transcript clip/turn, not a claim that underlying audio is publicly retrievable. No count is a count of unique broadcasts, listeners, events, or people.

## Two indexes, one immutable build

Logical read aliases are configurable; examples use `radiotalk_snippets` and `radiotalk_context`. Physical names follow `{alias}--{corpus_id}--{build_id}`. A build manifest records both physical names/UUIDs, input checksums, exact OpenSearch and Lucene versions, analyzer/mapping/policy hashes, code commit, coverage, and validation results. No writes after publication. Publish both aliases in one alias update only after both indexes validate. An alias pair with different corpus/build IDs is an error.

The checked-in JSON mapping bodies contain common analysis and strict mappings. Merge only environment-specific shard/replica settings when creating a future index. Alias publication, streaming ingestion, and environment-setting merging are implemented in Phase 3A. Both mapping bodies were accepted by OpenSearch 3.7.0/Lucene 10.4.0 and tested with synthetic and real data.

| Concern | `radiotalk_snippets` | `radiotalk_context` |
|---|---|---|
| Unit | One preserved source record | One disjoint policy-defined sequence of source records |
| `_id` and `id` | Stable provenance-derived SHA-256 | SHA-256 of corpus/partition, ordered snippet IDs, complete policy |
| `content` | Original snippet string | Original strings joined by one newline |
| Temporal fields | Exact normalized start/end | First start, last end, and maximum member start |
| Metadata | Original station/city/state/show; scoped/raw speaker; audio ID | Homogeneous station/city/state/show; arrays of raw and scoped speaker IDs and full audio IDs |
| Retrieval | `original_record`, source URI/hash/line, `context_id` | Ordered `snippet_ids`; ordered disabled `members` payload |
| Empty transcript | Retained, `has_content=false` | Singleton barrier, retained for coverage/audit |

Mappings: [snippets](../config/opensearch/radiotalk_snippets.json), [context](../config/opensearch/radiotalk_context.json). `dynamic: strict` prevents accidental schema drift; `original_record` is stored as an unindexed object. New source fields stay there until a reviewed schema change. Do not silently discard unsupported fields or coerce invalid metadata into plausible values. Reject/quarantine records that cannot form valid normalized documents; build reports enumerate quarantines, never count them as successfully indexed.

### Text and metadata mapping

`content` uses `radiotalk_text_v1`: standard tokenizer, maximum token length 255, lowercase filter, no stemming, stopword removal, synonyms, or accent folding. Index and search analyzers are identical. Positions and offsets are retained in term vectors; postings also retain offsets for highlighting. This costs disk but avoids divergent Python tokenization and supports repeated-word/phrase accounting. Benchmark the overhead before a full-month index; do not remove term vectors while claiming the same counting implementation.

`callsign`, `state`, `city`, `show_name`, identifiers, and categorical flags use `keyword` with exact, case-sensitive source values. Preserve original spelling; do not silently trim/fold metadata. Missing values remain absent, with explicit flags such as `show_name_missing`; use missing buckets rather than a sentinel that could collide with real text. `signature` is a duplicate-candidate label, never an identity key. `mean_word_confidence=-1.0` is preserved as metadata and not interpreted as a calibrated score. `guessed_gender`/`studio_or_telephone` remain imputed metadata, not verified facts.

`segment_start_time` and `segment_end_time` use `date_nanos` with `strict_date_optional_time_nanos` **only**. Emit ISO UTC strings, not raw epoch seconds, which could otherwise be mistaken for milliseconds. Parse numeric source seconds using decimal arithmetic; require exact nanosecond representability, preserve original numbers in `original_record`/source archive, and flag unsupported precision rather than rounding without disclosure. Precision of representation is not accuracy of the recording clock. [OpenSearch date mapping](https://docs.opensearch.org/latest/mappings/supported-field-types/date-nanos/) supports this representation; histogram buckets remain coarse calendar/time units, not evidence of nanosecond timing accuracy.

`original_record` and context `members` have `enabled:false`: these are retrieval/provenance payloads, not searchable nested fields. Never run a plain object query that combines one member's text with another member's time. Context filtering operates on explicitly defined top-level homogeneous fields.

## Context construction: `parent-contiguous-v1`

This is a conservative **observable adjacency unit**, not a verified show, conversation, or broadcast. Phase 1 found unique full `audio_chunk_id` values, shared parent paths, overlapping capture parents, recycled speaker labels, missing shows, and substantial gaps. Therefore neither file adjacency, callsign alone, full audio-ID equality, nor speaker equality can define a safe window.

The complete parameter record is [context_policy.json](../config/context_policy.json). It is part of every build and event result; changing any parameter requires a new policy hash and rebuild.

1. Read only the approved input manifest. Preserve every source record, including empty text. Validate callsign, parseable full audio ID, timestamps, and string content. A malformed parent/suffix cannot be guessed: retain the snippet if otherwise valid and isolate it as a flagged context singleton; invalid timestamps/callsigns that prevent indexing go to quarantine with source provenance. The bounded reference model tests the well-formed input path.
2. Partition by `(corpus_id, source_object_sha256, callsign, parent_audio_id)`, where `parent_audio_id = audio_chunk_id.rsplit('/', 1)[0]`. Never join different parents, stations, or source objects based on apparently continuous clock times. Parent names are candidate capture identifiers, not globally certified identities.
3. Within a partition, sort by exact start, end, numeric final ID component, then original source line. This removes reliance on source ordering. Different capture parents remain separate even when their content/time overlaps.
4. Build greedy, non-overlapping windows. A new member must have `0 <= next.start - previous.end <= 2 seconds`; numeric suffix must increment by one; show/city/state must remain equal (missing and null normalize to unknown for grouping, while raw fields remain preserved); UTC start date must remain equal. A speaker change is permitted. A known-to-unknown show transition is a break; two unknown shows do not prove programme continuity but may remain within one parent.
5. Break before adding a member that would exceed 120 seconds from the first start to the new end, 128 members, or 32,768 UTF-16 code units of joined content including separators. Exactly 120 seconds and exactly 2 seconds gap are allowed. Overlap, suffix gaps, metadata changes, and UTC-day transitions always break. A single oversized snippet is retained as a flagged singleton; never split or truncate its transcript silently. Query/highlight/count size limits must surface an explicit unsupported/failed result for such a singleton, not return a false zero.
6. Whitespace-only/empty content is an unknown-transcription barrier: emit the preceding window, retain the empty snippet as a singleton, and start afresh afterward. It must not manufacture a phrase across missing speech. Nonempty punctuation-only strings follow the analyzer's punctuation rules; they are not proof of uninterrupted spoken words. This residual ASR uncertainty is explicit.
7. Join member strings with `\n`, never as a text array and never without a separator. Store ordered members with `snippet_id`, source line, original times, speaker/show labels, and half-open UTF-16 start/end offsets in the joined text. Keep original full IDs. `_analyze`/term-vector offsets supply token ownership; no word-level audio timing is invented.
8. Each source snippet belongs to exactly one context under a build. Store the `context_id` on the snippet and `snippet_ids` on the context. `break_before`/`break_after` and `quality_flags` explain boundaries. Mark `incomplete_at_selection_edge` conservatively for contexts within 122 seconds of a known source-selection edge; flag unknown coverage and nonzero initial suffix separately. Do not claim that a sample-edge context is a complete capture.

The 2-second gap is an explicit conservative threshold, not a learned natural boundary. Phase 1 measured a same-parent p95 gap of 3.05 seconds; this policy intentionally separates longer discontinuities. A 120-second cap limits accidental long-distance co-occurrence while retaining adjacent turns. Neither value is scientifically universal. Later validation should compare reasonable alternative policies and report sensitivity, without silently changing an event definition.

Non-overlapping windows give unambiguous membership and avoid artificial double-counting from sliding windows. They sacrifice recall across cap/parent/gap boundaries. `A AND B` or a phrase split across two such windows is not a context hit, even if a researcher can see both in expanded display context. The system must disclose this limitation. Future overlapping-window policies would need new counting/deduplication semantics; they are not enabled here.

### Targeted check on the existing development sample

The bounded offline model produced **46,406 contexts** from all **224,669 snippets**, preserving each once. Median 3 snippets/context, maximum 24; median span 23.19 seconds, maximum 120 seconds. There are 18,806 singletons, including 11,244 empty-transcript singletons. This validates proposed grouping mechanics on the known sample, not acoustic boundaries, production scalability, or Lucene behavior. [Probe report](phase2_context_probe.json) pins the sample and policy hashes.

Reproduce without new downloads or an index:

```sh
.venv/bin/python tests/probe_context_policy.py --input data/dev_sample.jsonl --output docs/phase2_context_probe.json
```

The test-only model loads at most 250,000 records. Production preparation must stream and external-sort (bounded sorted runs plus merge) instead of loading a complete month. Streaming over partition boundaries must carry the pending window across input batches; output cannot depend on batch size. A completed immutable build, rather than a future extra input file, defines the context universe.

## Provenance and duplicate policy

A snippet ID is SHA-256 over a canonical JSON tuple `(release, original source object SHA-256, original 1-based line)`. A development sample must reuse its `.lines.txt` provenance, not substitute its own line numbers. Full audio IDs are not assumed globally unique. Reprocessing the same source is idempotent; different source lines remain different observations even if text/signature matches.

A corpus manifest chooses either monthly release objects or the monolithic object, never both covering the same source population. The Phase 1 sample manifest is the approved development input. Before indexing more coverage, validate the source set and boundaries; different file layouts do not automatically share IDs. A future logical cross-release identity would require explicit reconciliation.

Default scientific counts are **raw released-record counts**. Overlapping capture parents, syndicated text, and repeated speech may therefore contribute more than once. Do not silently deduplicate by signature or exact transcript. Optionally attach duplicate-candidate flags, but any adjusted estimate must be a separately named, versioned measure. Persist archived source bytes by checksum; reconstructing a line in ordinary gzip may require a streaming scan, so interactive retrieval uses the snippet index rather than seeking compressed byte offsets.

## Query and exact-count execution

Resolve both aliases once to an immutable build manifest; do not resolve mutable aliases again during a long report. Validate the event definition, raw syntax, metadata filters, coverage, and limits. Use OpenSearch's strict `query_string` on `content`; use structured `bool.filter` clauses for metadata/time. The same text expression runs independently against snippets and contexts, with the scope-specific time rule in [search_semantics.md](search_semantics.md).

For exact document counts set `track_total_hits:true`, reject `timed_out`, failed shards, or `hits.total.relation != "eq"`. Set `allow_partial_search_results=false` in request parameters. Never use `terminate_after` or top-N hits for a research total. Use PIT plus `search_after`, deterministic `(segment_start_time, id)` ordering, and bounded pages for all matching IDs. Keep PITs alive until the job completes or mark the job incomplete and restart; do not stitch changed snapshots. [PIT documentation](https://docs.opensearch.org/latest/search-plugins/searching-data/point-in-time/) describes the pagination mechanism.

For occurrence counts, fetch stored term vectors in bounded batches from the pinned immutable physical index. Request content positions and offsets, disable `term_statistics`/`field_statistics`, and do not apply term-vector filtering/truncation. A term's per-document frequency can verify token counts; corpus `doc_freq`, `ttf`, scores, and highlight fragments cannot provide a filtered occurrence total. Term-vector reads are not assumed PIT-bound: immutability of the physical build is what makes their data consistent with PIT hits. See [Term Vectors API](https://docs.opensearch.org/latest/api-reference/document-apis/termvector/).

The counter uses the **engine-produced** token stream and analyzes measurement text with the identical named analyzer. Never use `str.split`, regex tokenization, Python casefold, or raw substring matches as the production equivalent. Offline fixtures have manually annotated tokens precisely to avoid pretending to test Lucene tokenization. Retain per-occurrence token spans/source ownership when exports require auditing; stream totals to disk instead of retaining all hits in RAM.

Counts may be expensive and belong in a resumable job with `pending/running/complete/failed/incomplete` state, processed/expected document counts, and a manifest. A result is exact only after successful exhaustive enumeration. Phase 3A implements synchronous exhaustive counting; a durable background job runner remains deferred.

## Aggregations, retrieval, and expansion

Document timelines bucket snippet start or context first start, labelled with that unit. Default UTC; use fixed one-hour or calendar day/week intervals explicitly. Metadata breakdowns use keyword fields. Paginate composite buckets to exhaustion using returned `after_key`, including `missing_bucket:true`; top-N `terms` output is only a preview. [Composite API](https://docs.opensearch.org/latest/aggregations/bucket/composite/) supports complete bucket traversal. Avoid approximate cardinality for exact counts; enumerate unique IDs or derive from the disjoint membership invariant.

Occurrence timelines/breakdowns are produced by the Python counting job over actual spans, not OpenSearch document histogram counts. Anchor a span to the start timestamp of the snippet containing its first token. For a cross-snippet phrase this is a **snippet-level time estimate**, not a word timestamp. Contexts may span hours, so occurrence and context-hit timelines need not have the same bucket counts. Sum raw integer occurrence contributions with missing metadata reported separately. No denominator means no defensible share-of-radio estimate; return observed snippet/token coverage separately when rates are added later.

Retrieve a matched context's constituent snippets by ordered IDs (`_mget`); reconstruct source order explicitly because API response order must not be treated as the window order. Retrieve a matched snippet's parent context via `context_id`. Display neighboring snippets in a bounded same-parent time range (example ±60 seconds, maximum ±300), same station, sorted by exact time and tie breakers. Display show changes, gaps, unknown text, and policy boundaries rather than hiding them. Crossing a parent into an overlapping capture is a separate opt-in inspection, not default expansion.

Expansion can reveal a capped neighboring window but **never** changes a match or count. Mark expanded-only snippets and those outside original filters/date bounds. Keep all request restrictions that govern access. Return requested versus available range and truncation reasons. No public audio URL is constructed from the path-like audio ID without independently verified audio access.

Highlighting is an excerpt aid only. Unified highlighting on `content` can produce context snippets; HTML-escape source text. [OpenSearch warns](https://docs.opensearch.org/latest/search-plugins/searching-data/highlight/) that highlighters do not fully reflect Boolean logic. Exact measurement spans come from positions/offsets; they may include terms from a non-satisfying OR branch when the selected document matches another branch. A negative condition has no positive highlight proving absence. Store half-open UTF-16 offsets and convert explicitly at Python/browser boundaries; Python code-point indexing is not interchangeable when astral characters exist.

## Configuration and deployment boundary

[Local](../config/opensearch/local.example.json) and [remote](../config/opensearch/remote.example.json) profiles share aliases, mappings, analyzer, policies, and execution rules. Only connection, credentials, capacity, and replica settings differ. Both examples use HTTPS with certificate verification and environment references for credentials/CA path; no secret values are checked in. The remote placeholder must be replaced. Plain HTTP is an explicit opt-in restricted to loopback, not a remote fallback. TLS failures must fail closed. Basic authentication is the example; a hosted provider requiring another scheme needs an explicit adapter, not embedded secrets.

Phase 3A pins OpenSearch 3.7.0 and Lucene 10.4.0 after live conformance testing. The client refuses unset pins or a mismatch; local and remote profiles use the same combination. The native runtime used OpenJDK 25.0.4. A feature-compatible major version alone is insufficient for reproducible analyzer behavior. [Phase 3A notes](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase3a.md) document installation and lifecycle commands.

The one-primary-shard settings are a development starting point, not a full-corpus capacity recommendation. Remote example replicas=1 requires enough data nodes; local replicas=0 avoids an intentionally unassigned replica. Benchmark index size, term-vector overhead, ingest throughput, query expansion, and count-job latency before sizing a month or the corpus.

## Event definitions, run manifests, and exports

[JSON Schema](../schemas/event_query.schema.json) defines the portable event object, also usable for safe-loaded YAML with the same JSON data model. [Example](../examples/events/development_election.json) is an illustrative development query, not a curated historical-event claim. JSON is the implemented validation path in tests; YAML import is future work and must disable arbitrary constructors, reject duplicate keys, and avoid implicit date conversion.

A definition pins corpus manifest SHA-256, event ID/revision, raw expression, semantics/context policy, `[start,end)` UTC interval, metadata filters, explicit measurement IDs/types/text, occurrence scopes, timeline, and display expansion. Structural validation is followed by semantic checks: start < end, unique measurement IDs, no contradictory show filters, analyzer-resolved term/phrase cardinality, prefix validity, and supported raw syntax. Do not let JSON Schema's structural success stand in for these checks.

A run manifest additionally records canonical definition SHA-256, original submitted text, submitted/normalized measurement forms, mapping/analyzer/policy hashes, code commit, engine/Lucene versions, physical index UUIDs, query request body, exact limits, start/end execution times, completed pages/documents, warnings, and all count units. A cached result is reusable only for the same manifest and parameters. CSV/JSON exports later include explicit unit/scope columns and provenance; long exports share the same immutable snapshot as counts.

## Acceptance evidence and unresolved risks

Offline tests cover the grouping policy, hand-tokenized Boolean/phrase truth tables, overlapping phrase counts, separate occurrence populations, metadata/time boundaries, UTF-16 provenance, schema validation, and configuration invariants. Those original offline tests do not execute Lucene. Phase 3A additionally executes the raw fixture strings against the pinned engine, checks both mappings, and validates the implemented dialect guard, positional counts, pagination, and source retrieval. See the current evidence in [Phase 3A notes](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase3a.md).

Phase 3A created temporary test indexes on the pinned engine and verified mapping acceptance and every raw query/measurement fixture. Combined live and offline checks covered `_analyze` parity for punctuation/apostrophes, stopwords, Unicode and long tokens; prefix/wildcard normalization; term-vector offsets; pagination completeness/failure handling; and exact aggregation totals. Current source ASR errors, missing shows, overlapping captures, uncertain speaker scope, policy-boundary false negatives, sample-edge truncation, storage cost, and large-query counting latency remain explicit risks.

## Phase 3B saved-event definitions

[Saved events and offline specifications](saved_events.md) add a portable curation schema and explicit, hashed binding to the existing execution definition. Event date/name/notes/query version remain in the binding receipt. Corpus and policy settings are mandatory at binding; this receipt supplements, rather than replaces, the completed run manifest. OpenSearch installation, ingestion, indexes, and execution remain unchanged.

## Phase 4 programmatic analysis

`RadioTalkSearch` orchestrates the existing endpoint backend into one synchronous complete result. Positional occurrence aggregation streams over the pinned build, attributes each span to its first source token, and preserves the three measurement populations. Complete source retrieval and bounded neighboring display context accompany excerpts. Saved-event receipts and corpus pins are checked before execution. Final UUID/write-block checks, exact enumeration reconciliation, and explicit error handling prevent incomplete results being labelled complete. See [analysis API](analysis_api.md) for the API, concrete validation evidence, and retained scientific/runtime limits. No installation, mapping, ingestion, or context policy change was required.

## Phase 5A presentation layer

The [Streamlit interface](streamlit.md) delegates complete research analysis to `RadioTalkSearch.search`. It preserves all populations/scopes and uses API-provided buckets, highlights and neighbors. Session state retains a completed result; view/plot/export interactions do not execute another search. CSV/JSON exports distinguish complete aggregates from bounded returned excerpts. Backend, mappings, context policy and ingestion are unchanged.

## Downstream topic extraction pilot

The [Boolean chunking pilot](chunking_pilot.md) adds a separate extraction layer
for comparison with passages extracted from full news articles using the same core functions. The existing immutable
snippet/context construction, retrieval and occurrence-count contracts remain
unchanged. Batch CSV exports now retain optional member offset/time and context
policy metadata. The chunking core has an explicit local tokenizer and records
any local-query attrition; it is not asserted equivalent to Lucene. Chunks preserve
exact text spans, carry member provenance where available, and distinguish
parent matches from local Boolean matches. The executed development-sample pilot
is a lexical baseline; the optional semantic scorer has not yet been empirically
validated on these inputs.

### Two chunk matching levels and bounded regression fixtures

`boolean-topic-spans-v2` always applies the complete Boolean expression at parent
selection. Within selected parents, all positive query atoms seed common candidate
passages. `flattened_boolean` (default) retains candidates with any positive atom;
`full_boolean` retains only those satisfying the entire expression. Phrases and
wildcards retain their meaning, and NOT atoms do not become relevance keywords.
Each candidate records both flags; rejected candidates remain auditable. This
supersedes v1's restriction to atoms in successful parent branches. Context and
indexed search/count semantics are unchanged. Routine regression work uses the
12 synthetic cases and six source-linked real contexts in
`tests/fixtures/chunking`, without rebuilding or scanning October.

### Authoritative upstream handoff

`boolean-topic-spans-v3` adds an explicit upstream-parent assertion to the generic
core. The RadioTalk adapters use it only after verifying a completed retrieval
receipt bound to the input CSV and YAML. The new `chuncking.scripts.run_chunking_queries`
runner executes each YAML through the existing pinned OpenSearch context backend,
streams a complete enriched export, verifies context-index identity/write blocks,
and chunks once into both CSV matching levels. Local parent-query truth is retained
as a diagnostic, not used as a second selection gate. Offline/raw input defaults
remain local. The receipt records the raw definition, DSL, snapshot/analyzer
metadata, counts and hashes; it is an integrity record, not a cryptographic proof
of a remote search. Event folders publish atomically after both stages succeed.
CSV outputs contain directly usable member provenance, and shared passages have
the same ID across both levels. Chunk-level flags remain local-tokenizer results.

### Retention explanations and timestamp validation

`boolean-topic-spans-v4` adds exact per-unit retention annotations and passage
boundary reasons without changing segmentation, continuity settings, Boolean
selection or passage lengths. Reviews distinguish lexical, semantic, combined,
bridging and surrounding units; CSVs expose structured annotations and upstream
boundary flags. RadioTalk timestamp adapters validate timezone-aware member
intervals and order parsed nanosecond instants for envelopes, preserving source
strings. The six-context baseline pins passage offsets/text/flags before this
annotation change; tests assert identical extraction results afterward.
