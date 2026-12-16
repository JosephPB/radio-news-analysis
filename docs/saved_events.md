# Saved research events and offline count specifications — Phase 3B

Phase 3B adds a portable curation definition and explicit binding to the existing
Phase 3A execution schema. Installation, ingestion, context policy, mappings, and
backend execution are unchanged. All new validation/specification tests run offline.

## Saved-event format

[saved_event.schema.json](../schemas/saved_event.schema.json) is strict JSON Schema
2020-12. [saved_election.json](../examples/events/saved_election.json) is illustrative;
it is not evidence that a historical event appears in radio coverage.

| Field | Contract |
|---|---|
| `schema_version` | Format version, currently integer 1 |
| `event_id` | Stable lowercase identifier for one research definition |
| `event_name` | Human-readable, nonblank event name |
| `event_date` | Valid calendar `YYYY-MM-DD`; curated event date, independent of search bounds |
| `query_version` | Positive integer revision; bump when changing the query, bounds, filters, targets, scopes, or research interpretation |
| `query` | Raw Boolean expression; preserve capitalization, parentheses, quotes, and escapes |
| `search_start`, `search_end` | UTC `Z` timestamps, up to nine fractional digits, start inclusive/end exclusive, start < end |
| `filters` | Optional structured exact metadata filters, including `states` and `cities`; omit for no restriction |
| `notes` | Optional rationale, uncertainties, and curation notes; retained verbatim in saved provenance |
| `measurements` | Explicit unique IDs with term/phrase/prefix targets; a Boolean expression has no single occurrence total |
| `occurrence_scopes` | Explicit populations from the existing three-scope measurement contract |

Filter lists OR values within each field and AND different fields. In addition to
geography, the existing execution filter structure supports callsigns, show names,
missing-show selection, and scoped speaker IDs. No location hierarchy or speaker
identity is inferred. Empty lists, duplicate list entries, contradictory show
filters, unknown keys, duplicate measurement IDs, and invalid dates are rejected.
The event date can fall outside the search interval, including pre-event baselines.

JSON import rejects duplicate object keys and NaN/Infinity rather than silently
choosing a value. YAML support remains deferred. Offline validation reuses the
existing dialect guard; it does not evaluate Lucene queries, analyze measurement
text, check vocabulary expansion cost, or establish corpus coverage.

## Reproducibility and binding

From the repository root:

```sh
# Validate and print the canonical saved definition and SHA-256; no engine access.
.venv/bin/python -m radiotalk.events examples/events/saved_election.json
# Bind to explicit corpus/policy settings and write a NEW receipt file.
.venv/bin/python -m radiotalk.events examples/events/saved_election.json \
  --settings examples/events/execution_settings.json \
  --output data/saved_election_binding.json
```

`--output` refuses to overwrite an existing file. Without it, JSON is printed to
stdout. The settings example pins the existing sample manifest, semantics/context
policy, timeline, and display expansion; no endpoint or credential is embedded.
Changing corpus/settings requires deliberate selection, not a mutable default.

Python callers use `load_event(path)`, `validate_event(event)`, `event_sha256(event)`,
and `bind_event(event, settings)` from `radiotalk.events`. Binding returns:

- `saved_event`: complete original definition, including event date/notes/version;
- `saved_event_sha256`: SHA-256 of canonical UTF-8 JSON (sorted keys, compact separators);
- `execution_definition`: compatible with the existing `event_query.schema.json`;
- `execution_definition_sha256`: hash of that exact bound definition;
- `binding_schema_version`: receipt format version 1.

Key order/JSON indentation do not affect identity. Raw query whitespace, array
order, timestamp spelling, omitted optional fields, notes, and revision do affect
identity. This hash identifies a definition, not logical query equivalence. There
is no automatic version registry: researchers must increment revisions and retain
old definitions in Git; the hash detects differences even if a revision is reused.

Binding maps `event_name` to `title`, `query_version` to `revision`, and bounds to
`time.start_inclusive/end_exclusive`. It copies targets/filters/scopes unchanged.
The receipt retains event date and notes because the existing backend execution
schema has no dedicated event-date field. Notes supply execution `description`
(or the name if notes are blank). Preserve the complete receipt alongside results;
an execution definition alone loses curated event-date metadata.

The existing backend accepts the receipt's **`execution_definition`**, not the
receipt wrapper or portable saved-event object. A Python caller may pass that
member to the existing event execution API, or serialize that member to use the
existing `radiotalk_processing.scripts.search --event` command. Phase 3B does not change that API/CLI.
The binding receipt is not a completed run manifest: execution must still record
physical build/index UUIDs, engine versions, mapping/analyzer/policy hashes,
request/limits, warnings, and completion evidence under the architecture contract.
Do not reuse results based on saved-event hash alone when execution settings differ.

## Synthetic answer specifications

[events_and_counts.json](../tests/fixtures/phase3b/events_and_counts.json) contains
23 independent, wholly synthetic scenarios. Every case includes a saved event,
original-style transcript fields, stable fixture provenance, manually annotated
ASCII tokens and Boolean AST, explicit expected window membership/hit IDs, and
hand-specified integer totals. Expected answers are committed constants, not
computed by the code being tested. `s0`, `s1`, etc. are local fixture IDs only.

`S` means individually matching snippets; `C` means independently matching fixed
context windows; `U` means their unique constituent snippets. Occurrences below
are for the case's explicit target in `S / C / U` scopes. A phrase in `C` can cross
an allowed join; the same phrase in `U` must stay within each original snippet.

| Scenario | S documents | C windows | U snippets | Target occurrences S / C / U |
|---|---:|---:|---:|---|
| `single_occurrence` | 1 | 1 | 2 | 1 / 1 / 1 |
| `repeated_term` | 1 | 1 | 2 | 3 / 3 / 3 |
| `quoted_phrase` | 1 | 1 | 2 | 2 / 2 / 2 |
| `and_inside_snippet` | 1 | 1 | 2 | 1 / 1 / 1 |
| `or_documents_vs_occurrences` | 2 | 1 | 2 | 2 / 2 / 2 |
| `not_inside_snippet` | 0 | 0 | 0 | 0 / 0 / 0 |
| `nested_boolean` | 1 | 0 | 0 | 1 / 0 / 0 |
| `and_across_allowed_join` | 0 | 1 | 2 | 0 / 1 / 1 |
| `phrase_across_allowed_join` | 0 | 1 | 2 | 0 / 1 / 0 |
| `neighbor_negates_context` | 1 | 0 | 0 | 1 / 0 / 0 |
| `and_across_context_boundary` | 0 | 0 | 0 | 0 / 0 / 0 |
| `phrase_across_context_boundary` | 0 | 0 | 0 | 0 / 0 / 0 |
| `empty_text_is_boundary` | 0 | 0 | 0 | 0 / 0 / 0 |
| `half_open_date_bounds` | 1 | 1 | 1 | 1 / 1 / 1 |
| `date_excludes_whole_partial_context` | 0 | 0 | 0 | 0 / 0 / 0 |
| `date_partial_context_retains_snippet_hit` | 1 | 0 | 0 | 1 / 0 / 0 |
| `metadata_or_within_and_between_fields` | 1 | 1 | 1 | 1 / 1 / 1 |
| `metadata_exact_case` | 0 | 0 | 0 | 0 / 0 / 0 |
| `missing_show_explicit` | 1 | 1 | 1 | 1 / 1 / 1 |
| `overlapping_phrase` | 1 | 1 | 2 | 1 / 2 / 1 |
| `count_unconditional_on_or_branch` | 1 | 1 | 1 | 2 / 2 / 2 |
| `duplicate_leaf_no_double_count` | 1 | 1 | 1 | 2 / 2 / 2 |
| `bounded_prefix` | 1 | 1 | 2 | 3 / 3 / 3 |

The half-open date case includes a record exactly at the lower bound and excludes
one exactly at the upper bound. Partial-context cases prove that a query cannot
trim an out-of-range neighbor and rebuild a hit. Metadata cases prove list OR,
field AND, exact case, and explicit unknown-show selection. Gap/parent/empty-text
cases prove that displayable neighbors across a context boundary cannot satisfy
AND or phrases together. The nested-NOT case shows that adding context can remove
a match. Repetition and overlapping phrases prove that document counts are not
occurrence counts; duplicate query leaves never multiply a target's count.

The test-only `phase2_reference.py` is reused to evaluate the annotated truth tables
and fixed window policy. This avoids adding a production parser/tokenizer or
changing ingestion. Raw strings and ASTs are explicit parallel specifications;
offline tests validate raw syntax but cannot prove their Lucene equivalence.
New cases have not been run against the live engine in this phase; they are ready
for future engine conformance tests. Existing Phase 3A engine tests remain unchanged.

Run without local data or live OpenSearch:

```sh
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  .venv/bin/python -m pytest -q
```

Remaining risks are the established analyzer/ASR/context-boundary uncertainties,
manual query-version discipline, and the need to retain a binding receipt plus a
completed execution manifest for a reproducible scientific result. No UI, registry,
new search service, infrastructure change, or further ingestion belongs to Phase 3B.

## Phase 3B validation checkpoint

The full suite passed with the existing local sample enabled and live-engine
access disabled: **217 passed, 32 live-backend tests skipped**. With both optional
environment variables unset: **216 passed, 33 skipped**. The saved-event binding
CLI was exercised against the checked-in example; overwrite rejection and strict
JSON/error paths are automated tests. No new dependencies were installed. No
OpenSearch lifecycle command, index write, or ingestion was performed in Phase 3B.

## Phase 4 follow-up

The earlier limitation above describes the Phase 3B checkpoint. All 23 cases are now exercised against the pinned live engine in `tests/test_live_analysis.py`. `RadioTalkSearch.search_event` consumes portable events plus explicit settings, verified binding receipts, or existing execution definitions. It retains curation provenance, validates corpus identity, and honors selected occurrence scopes. See [Phase 4 usage and evidence](analysis_api.md).
