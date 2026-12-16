# RadioTalk search and measurement semantics — v1

Status: Phase 2 design contract, 2026-11-05. Applies identically locally/remotely. See [architecture](architecture.md) for storage, context formation, provenance, and deployment gates. The Phase 4 synchronous API implements counts, distributions, saved-event execution and contextual retrieval; current coverage and remaining work are listed in [Phase 4 notes](analysis_api.md).

## Units and populations

For one pinned corpus/build, event query `Q`, and metadata/time filter `F`:

- `S = {snippet s : F_snippet(s) AND Q(s.content)}`. `matching_snippet_count = |S|`.
- `C = {context c : F_context(c) AND Q(c.content)}`. `matching_context_count = |C|`.
- `U = union of source snippet IDs in C`. `snippets_in_matching_contexts_count = |U|`. These are **constituent snippets**, not snippets individually satisfying `Q`.

`S` and `U` need not contain each other. Context matching is not an OR over individually matched snippets and cannot be obtained by joining snippet hits. Run the same Boolean expression independently over the two different document units. A context AND can become true across snippets; a context NOT can become false because of a neighboring snippet. Do not assert that adding context only increases recall.

All raw source records are retained, including empty strings. `has_content` is an audit flag, not a blanket filter: omitting empty records before building context would bridge unknown speech. Positive text queries naturally exclude wholly empty contexts. Pure negative/match-all textual searches are outside v1's research-query dialect; coverage is a separate metadata-only operation.

## Raw Boolean syntax

Use strict OpenSearch `query_string`, not `simple_query_string` with silent syntax recovery. OpenSearch is the authoritative parser/evaluator. The preflight validator validates the supported dialect, limits, and field restrictions but must not independently rewrite precedence or emulate Lucene evaluation.

Supported input:

- Uppercase `AND`, `OR`, `NOT`, balanced parentheses, double-quoted zero-slop phrases.
- Terms and bounded prefix/internal wildcard atoms, e.g. `elect*`, `vo?e`, `elec*on`.
- Nested expressions such as `(election OR midterm*) AND (vote OR voting) AND NOT sports`.
- Lucene escaping for a literal reserved character where meaningful after analysis. A quote or backslash must survive JSON escaping correctly.

Require explicit operators between atoms (an omitted operator is a validation error, even though the backend has a defensive `default_operator: AND`). Parenthesize mixed conjunction/disjunction at each Boolean level: `(A OR B) AND C` is accepted; `A OR B AND C` is rejected. `A NOT B` is also supported as conjunction exclusion under the AND default (Phase 4, live-validated); the raw expression is preserved. `A OR B NOT C` must be parenthesized. `A AND NOT B` is allowed, as is `A AND NOT (B OR C)`. Negative-only queries or disjunctive branches such as `A OR NOT B` are rejected in v1 to avoid ambiguous universe/complement expectations; negation remains an exclusion attached to a positive expression. Do not treat `NOT` as a measurable positive occurrence.

The [OpenSearch query-string documentation](https://docs.opensearch.org/latest/query-dsl/full-text/query-string/) explicitly warns that conventional Boolean operators do not obey normal precedence rules. The parenthesis rule is therefore a reproducibility requirement, not cosmetic formatting. The saved expression remains raw Lucene-style syntax; no beginner query builder is prescribed.

`default_field: content` alone does **not** prohibit explicit field clauses. The preflight parser must inspect tokens/escapes and reject field selectors, `_exists_`, field wildcards, ranges, or field groups before submitting the request. Metadata filters are structured and ANDed outside the text expression. Do not attempt this validation with a naive regex that can be confused by quoted/escaped colons. The offline reference model does not implement this validator; Phase 3A adds the actual lexer/validator before native engine execution.

Deferred syntax: regex, fuzziness, proximity/slop, boosts, `+`/`-` shorthand, field selection/ranges, bare match-all, and arbitrary `minimum_should_match`. These require additional contracts rather than accidental engine passthrough. Backend syntax errors and unsupported features produce a clear error, not an empty result set.

Policy limits in [query_policy.json](../config/query_policy.json): 4,096 query characters, 128 Boolean leaves, 16 nesting levels, maximum two wildcard operators per atom, at least two literal leading characters before a wildcard, no leading wildcard, and 1,024 vocabulary expansions per wildcard. No wildcard inside quotes; `"new yor*"` is rejected rather than interpreted as a phrase prefix. The executor checks expansion cost against the pinned vocabulary (or a compatible bounded engine mechanism) and fails explicitly if the cap cannot be established. The `max_expanded_terms_per_wildcard` value is an application guard, not a claim that `query_string` exposes such a parameter. Do not silently truncate expansions or change `search.allow_expensive_queries` cluster policy to get a result.

Backend request flags: analyzer/quote analyzer `radiotalk_text_v1`, `phrase_slop:0`, `allow_leading_wildcard:false`, `analyze_wildcard:false`, `lenient:false`. Literal text analysis and multi-term normalization are engine-defined. Wildcards operate on normalized indexed terms, not arbitrary substrings of original transcript text. Internal wildcard matching must be validated on the chosen engine. A prefix measurement uses a literal normalized prefix, **without** its trailing `*` in the saved measurement text.

## Tokenization and phrase meaning

`radiotalk_text_v1` uses the standard tokenizer plus lowercase, with no stopword removal, stemming, synonyms, or accent folding. Thus stopwords remain meaningful; `vote` is distinct from `voting`, and accented/unaccented forms are not deliberately equated. “Exact phrase” means adjacent tokens at consecutive positions after this analyzer, **not** byte-for-byte punctuation or capitalization. For example, punctuation can disappear between tokens. Source strings remain unchanged for display and audit. [Standard tokenizer documentation](https://docs.opensearch.org/latest/analyzers/tokenizers/standard/) describes its Unicode segmentation rules; do not approximate it with Python whitespace splitting.

Context content is one newline-joined string, so a phrase may cross an allowed snippet boundary. The join adds a token separator, not an extra position gap. Text arrays would introduce position-gap behavior and are deliberately not used. A phrase cannot cross a context break, even if it appears in expanded display text. Within a permitted join, a gap of up to two seconds and a speaker change may occur: a “context phrase occurrence” is an analyzed textual sequence across observed snippets, not proof that one speaker uttered an uninterrupted acoustic phrase.

Nonempty punctuation-only records and ASR omissions remain limitations. A whitespace-only empty record is a hard barrier. No stemming or normalization choice repairs ASR recognition errors, and no count proves semantic discussion of an event.

## Occurrence measurements

Definitions must explicitly enumerate `measurements`, each with a stable unique ID, `type`, and `text`. Do not automatically strip operators/negative branches from a raw query to guess measurement targets. Researchers can count a narrower or different word/phrase from the selection query; the output names both. A complex Boolean expression has no canonical scalar “number of occurrences”.

Supported measurement types:

| Type | Definition | Validation |
|---|---|---|
| `term` | Each token position equal to the analyzed target token | Exactly one emitted token; otherwise require phrase or revise text |
| `phrase` | Each starting token position where the ordered analyzed target occurs at consecutive positions | 1–16 tokens, zero slop, single linear position sequence |
| `prefix` | Each token position whose normalized indexed term starts with the normalized literal prefix | Single nonempty token-like prefix, at least two literal characters, no wildcard syntax |

Use `_analyze` with the exact named analyzer to produce targets; use engine-compatible multi-term normalization for prefixes. Reject zero-token targets, token graphs, unsupported Unicode prefix normalization, or oversized analysis input until parity is proven. No synonyms/graphs are configured in v1. Store the normalized target beside the submitted form. Exact counts use engine term vectors with positions/offsets, not a separately written Python analyzer.

Count three explicitly named scopes:

1. `matching_snippets`: count within each snippet in `S`; a phrase never crosses a snippet boundary.
2. `matching_contexts`: count within each context in `C`; a phrase may cross member boundaries according to the policy.
3. `snippets_in_matching_contexts`: count within each unique constituent snippet in `U`; phrases stop at each original snippet boundary. It is deliberately different from scope 2.

Repeated token/phrase occurrences count independently. Phrase spans may overlap: `a a a` contains two occurrences of `"a a"`. A term has one occurrence per matching token position, not one per unique token string or document. Duplicate Boolean leaves (`alpha OR alpha`) do not multiply a measurement count. Different measurement IDs are separate series; do not sum `vote` and `vot*` as a unique combined total because their occurrences overlap. If a future combined measure is desired, it needs an explicit union-of-spans definition.

For each selected document, collect term positions. For a phrase with analyzed tokens `t0 ... tk`, enumerate positions `p` where every `ti` occurs at `p+i`; emit each start once. Attach end position and character offsets, allowing overlapping spans. Single-token counts can cross-check stored per-document `term_freq`. Neither `doc_freq` (documents containing a term), `ttf` (term statistics outside the selected population), BM25, nor returned highlight fragment counts are substitutes. The [term-vector mapping documentation](https://docs.opensearch.org/latest/field-types/mapping-parameters/term-vector/) distinguishes these stored features.

Occurrence identity is `(corpus/build, scope, measurement ID, document ID, start position, end position)`; for source-level auditing additionally map each token span to `(snippet ID, source-local position/offset)`. Contexts have disjoint snippet membership, so window replication cannot inflate totals. Different released captures may still repeat the same real speech and remain separate observations. Do not subtract cross-capture duplicates without a new named measure.

Counting is **unconditional within the selected document population**, not restricted to a Boolean branch's minimal evidence. For `(alpha AND beta) OR gamma`, a document selected through `gamma` can still contribute occurrences of the explicitly requested `alpha` measurement even if `beta` is absent. This must not be described as “occurrences of the whole query.”

## Worked cross-snippet cases

Assume snippets share one allowed context and no metadata/time exclusions:

| Snippets in source order | Query | Matching snippets | Matching contexts | Specified measurement: snippet / context / constituents |
|---|---|---:|---:|---|
| `alpha` ; `beta` | `alpha AND beta` | 0 | 1 | `alpha`: 0 / 1 / 1 |
| `new` ; `york` | `"new york"` | 0 | 1 | phrase: 0 / 1 / 0 |
| `alpha` ; `beta` | `alpha AND NOT beta` | 1 | 0 | `alpha`: 1 / 0 / 0 |
| `alpha alpha` ; `beta alpha` | `alpha OR beta` | 2 | 1 | `alpha`: 3 / 3 / 3 |
| `a a` ; `a` | `"a a"` | 1 | 1 | phrase: 1 / 2 / 1 |

If a gap exceeds two seconds, a parent/station/show boundary occurs, an empty record intervenes, or a cap separates the snippets, the first two rows no longer produce a context match. A phrase may therefore have zero matches in both indexes despite words being visible in a wider display. This is expected under the declared scope.

[Fixture cases](../tests/fixtures/phase2/semantics.json) provide raw expressions, hand-annotated tokens, explicit ASTs, and expected memberships/counts. The test-only oracle evaluates the AST; it does not certify raw Lucene parsing. Phase 3A live contract tests submit those raw strings unchanged and compare the resulting populations/counts.

## Filters and attribution

Time intervals are UTC, half-open `[start,end)`, and constrain **snippet start timestamps**. A snippet may end after the upper boundary and still qualify; no unsupported word-level trimming is attempted.

For a context to qualify, **all member start times must be in the interval**: `context.segment_start_time >= start AND context.max_snippet_start_time < end`. This prevents an out-of-range member from satisfying a phrase/AND or negating a match. It also excludes otherwise relevant boundary contexts; return a separate `excluded_partial_contexts_count` computed from contexts whose member-start range overlaps the request but is not fully eligible (apply the same non-time metadata filters; do not call this a matching-context count). Do not trim a context and re-evaluate it invisibly at query time. The policy window universe is fixed before the query. This means snippet and context time-filtered populations differ legitimately near edges.

Station/city/state/show filters match exact keyword values; values within a field are ORed, different fields ANDed. Context construction keeps those values homogeneous. Missing show selection is explicit; `show_name_missing:true` and nonempty `show_names` together are rejected as contradictory. Unknown metadata is never imputed from a neighboring known value.

A raw `speaker_id` is not a global person. Only scoped speaker filters are exposed: a scope ID hashes source object, station, parent path, and diarization label. In context mode it means **any member has that scoped label**, while the entire context text is queried/counted. It does not imply that the selected speaker uttered every matching word. Speaker-constrained text queries would need separate member-level semantics and are deferred. Raw speaker arrays may be displayed but must not be aggregated as unique people.

Document timelines anchor to document start; occurrence timelines anchor to the source snippet of the span's first token, with snippet-level time resolution stated. Station/city/state/show follow that source member; context metadata is homogeneous. A phrase crossing speakers is attributed to its first token's scoped speaker only if such an exploratory breakdown is explicitly requested, never as a claim of single-speaker authorship. Metadata aggregations count documents; occurrence breakdowns sum emitted spans. Totals from different units are not interchangeable.

## Exactness, highlighting, and reproducibility

`track_total_hits:true` is mandatory for exact matching-document totals. Every search page must be successful with no timeout/failed shards and `relation:eq` when returning a total. Page all matching IDs under an immutable physical build/PIT; never count only the first page. If work stops due to resource limits, publish `incomplete` with processed/expected counts, not a final exact total or misleading zero.

No general finite cap on sampled hits is allowed for an “exact” occurrence result. Bounds on per-request page/batch sizes are fine. Expensive jobs may finish asynchronously. Result-cache keys include source/build IDs, engine/Lucene/analyzer/mapping/policy versions, normalized event definitions, and measurement scope; credentials are excluded.

Highlight excerpts are presentation hints and may miss repeated occurrences or include terms that did not determine the Boolean match. Use exact span offsets for auditable measurement highlights; never count rendered `<em>` tags. Preserve the text's original UTF-16 offset model when associating highlights with members, including surrogate pairs. Surrounding display expansion is labelled non-matching context and excluded from every count.

Phase 3A validates JSON event structure, date/URI formats, snapshot identity, query dialect, filters, and analyzer-resolved measurements before execution. YAML is an alternate future serialization of the same schema. Saved raw query, exact time bounds, corpus checksum, policy IDs, explicit targets/scopes, and revision are mandatory. Pin the engine before asserting tokenizer/parser conformance. Phase 2 supplies offline proofs, and Phase 3A adds pinned-engine conformance plus measured development-sample ingestion/search. Full-month/corpus performance and acoustic meaning remain unverified; durable asynchronous jobs and per-occurrence timelines/exports remain outside Phase 3A.

## Phase 3B reproducibility fixtures

[Saved-event definitions and answer specifications](saved_events.md) preserve this contract. The 23 new offline scenarios explicitly name snippet hits, context membership/hits, constituent snippets, and all three occurrence scopes. They cover date-edge exclusion, geographic/metadata predicates, repeated and overlapping occurrences, and positive/negative Boolean conditions across permitted joins and forbidden context boundaries. Hand-annotated ASTs/tokens prove the declared truth tables; live Lucene conformance for these new cases remains untested in Phase 3B.

## Phase 4 implementation evidence

The [complete analysis API](analysis_api.md) implements occurrence timelines and metadata distributions with first-token source attribution, constituent distributions, saved-event execution, and display-only expansion alongside the existing exact counts. All 23 Phase 3B scenarios now run on the pinned live engine. The six real-data queries and inspected records are saved in [phase4_results.json](https://github.com/JosephPB/radio-news-analysis/blob/dc6743c6acb28aaa5ac79e32d6f7b87afca701db/docs/phase4_results.json). `A NOT B` is an additive accepted input spelling; existing indexed analysis/context policies and their hashes are unchanged. Input dialect and execution code hash distinguish this implementation.

## Phase 5A interface contract

The [research interface](streamlit.md) keeps matching snippets, matching context windows, constituent snippets and scoped occurrence counts distinct. Choosing the displayed unit changes presentation only; both populations remain measured. Explicit count targets are never inferred from a query. UTC chart tooltips are timezone-independent. Expansion is display-only. Exact executed arguments and provenance accompany exports; all aggregates are complete while excerpt exports contain only the labelled returned subset. Failed submissions clear stale results. No search/count semantics were changed.

## Phase 6 audit clarification

[Independent verification](https://github.com/JosephPB/radio-news-analysis/blob/b8befe64e8bcdc7865d42386c0430d7bcb0785fd/docs/phase6.md) confirms that document frequency and actual
occurrences differ on the development corpus. Use an explicit target and named
scope when reporting “mentions”; never rename a matching-document count as an
occurrence count. Invalid supplied bounds, including blank strings and malformed
numeric timezone offsets, now fail in the lower-level backend as well as the
complete API. No supported query or count definition changed. See the separate
[sampling/ASR limitations](data_notes.md#sampling-and-asr-limitations--phase-6-review).
