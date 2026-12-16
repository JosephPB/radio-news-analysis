# Programmatic search and analysis API

The complete synchronous API is `RadioTalkSearch` in
[`radiotalk_processing/src/radiotalk/analysis.py`](../radiotalk_processing/src/radiotalk/analysis.py). It uses only a configured
OpenSearch endpoint and the existing immutable snippets/context index pair.
Phase 4 adds no installation, ingestion, index rebuild, database, or UI.

## Python usage

```python
from radiotalk.analysis import RadioTalkSearch

search = RadioTalkSearch.from_config("config/opensearch/local.json")
result = search.search(
    "(Trump OR president) AND border NOT Canada",
    measurements=[
        {"id": "trump", "type": "term", "text": "Trump"},
        {"id": "donald_trump", "type": "phrase", "text": "Donald Trump"},
        {"id": "border", "type": "term", "text": "border"},
    ],
    start="2018-10-31T16:00:00Z",
    end="2018-11-01T00:00:00Z",
    interval="hour",       # hour, day, week; UTC, Monday-start weeks
    excerpt_limit=3,        # display only; every match is still counted
    seconds_before=60,
    seconds_after=60,
)
print(result["matching_snippet_count"])
print(result["occurrence_counts"]["matching_snippets"])
```

Optional `filters` use exact source values: `callsigns`, `states`, `cities`,
`show_names`, `show_name_missing`, and `speaker_scope_ids`. Lists OR within a field;
fields AND together. Bounds apply to snippet starts; all constituent starts must
qualify for a context. Offset-aware input times are normalized to UTC. Invalid or
empty time bounds fail, never silently becoming an unrestricted query.

Explicit `measurements` are required. A selection such as `Trump OR president`
does not define one scientifically meaningful occurrence count. Give each term,
phrase, or literal prefix a stable ID; each receives its own count. A prefix target
is `{"id":"immigration_family","type":"prefix","text":"immig"}`, without `*`.
Selection wildcards remain subject to the existing bounded query dialect. Targets
are analyzed by the pinned engine; Python does not substitute a tokenizer.

The user-requested `A NOT B` is now accepted as explicit conjunction exclusion
alongside `A AND NOT B`. The raw expression is submitted unchanged to native
`query_string` with the existing AND default. Mixed same-level `OR`/conjunction
still requires parentheses, and unanchored negatives remain unsupported. Live
fixtures and the real `(Trump OR president) AND border NOT Canada` query establish
equivalence to `AND NOT`. This additive input change is recorded by the execution
code hash and `input_dialect`; mappings and indexed policy hashes are unchanged.

## Result contract

| Result key | Meaning |
|---|---|
| `status` | `complete` only after all counts, aggregations, retrieval, and final snapshot checks succeed |
| `matching_snippet_count` | Individually matching original snippets, S |
| `matching_context_count` | Independently matching fixed context windows, C |
| `snippets_in_matching_contexts_count` | Unique constituent snippets of C, U |
| `excluded_partial_contexts_count` | Metadata-eligible windows partly outside time bounds; no text-match claim |
| `measurements` | Submitted targets plus engine-analyzed tokens |
| `occurrence_counts` | Target totals separately for `matching_snippets`, `matching_contexts`, and `snippets_in_matching_contexts` |
| `documents.snippets`, `documents.context` | Labelled document timelines, complete callsign/show/state/city breakdowns, highlighted excerpts |
| `occurrence_aggregations` | For each scope/target: total, UTC timeline, complete metadata breakdowns; unit `occurrences` |
| `constituent_aggregations` | Timeline/breakdowns over U; unit `constituent_snippets` |
| `provenance` | Raw request/hash, executed DSL, build/physical-index UUIDs, engine/Lucene pins, code hash/revision, policies/mappings, limits, timestamps and enumerated page/document counts |

All target occurrences in the selected population count, including repetitions and
overlapping phrases. Corpus document frequency, global term statistics, BM25, and
highlight tags are never occurrence totals. `doc_freq` and `ttf` are not requested.
Context phrases may cross permitted snippet joins. Constituent-scope phrases stop
at each source snippet. Distinct measurements can overlap and must not be summed
as a unique occurrence union.

Document timelines anchor to the document start. Occurrence timelines anchor to
the original snippet containing the **first token** of each span; this remains an
estimate at snippet resolution, not an audio word timestamp. The live fixture
`😀 new` followed by `york` across an hour boundary proves UTF-16 ownership and
separate phrase/term attribution. State/city/show/callsign are homogeneous within
a window; missing values appear as explicit null buckets. UTC week starts Monday.
Occurrence/constituent series are sparse, omitting zero buckets. Engine document
histograms include interior empty buckets between observed hits; none of these
series claim complete source coverage outside the indexed selection.

Excerpts retain `_source`, original identifiers and HTML-escaped engine highlight
fragments. Each has `neighboring_context`; context hits also include ordered
`source_snippets`. Expansion takes at most 300 requested seconds on either side,
stays within source/station/capture-parent, preserves context-boundary metadata,
and labels expanded-only records and records outside the requested selection.
Selection uses snippet starts; matched constituents are always included. Available
versus requested extents are returned; absent/gapped transcript is never invented.
For scoped-speaker context filters, an out-of-selection flag describes that
individual source snippet, while the context predicate means any member has the
selected label. Expansion and highlighting never change counts. Raw transcript
text is unescaped in `_source`; downstream HTML renderers must escape it.

The API pins physical indexes and verifies their UUID/write-block invariants at
both ends. PIT pagination and bounded term-vector batches exhaust the selected
population; each document total is reconciled against enumeration, histograms,
and metadata buckets. Missing/malformed token evidence, partial searches,
truncated/repeated pages, missing source members, or snapshot changes raise errors.
No result marked complete is returned after such a failure. Memory grows with
page size, bounded excerpts and distinct output buckets, not all corpus records.

## Saved events and commands

```python
from radiotalk.events import read_json

saved = read_json("examples/events/saved_election.json")
settings = read_json("examples/events/execution_settings.json")
result = search.search_event(saved, settings=settings, excerpt_limit=2)
```

`search_event` also accepts an existing execution definition or a complete binding
receipt. Receipt hashes/content are verified; the pinned corpus must match. Raw
query, time/filter/measurement selections, requested occurrence scopes, timeline,
and display expansion follow the definition without overrides. Complete curation
metadata and hashes are retained in result provenance. JSON is supported; YAML
remains deferred. A definition hash alone is not a result-cache key.

From the repository root:

```sh
.venv/bin/python -m radiotalk_processing.scripts.analyze_query \
  --query 'Trump AND border' --term Trump --term border --limit 1 \
  --output data/phase4_cli_check.json
.venv/bin/python -m radiotalk_processing.scripts.analyze_query \
  --event examples/events/saved_election.json \
  --settings examples/events/execution_settings.json --limit 1 \
  --output data/phase4_event_check.json
.venv/bin/python -m radiotalk_processing.experiments.verify_analysis
```

The new CLI supports repeated `--callsign`, `--state`, `--city`, `--show`,
`--missing-show`, `--start/--end`, `--interval`, and `--term/--phrase/--prefix`.
`--before/--after` control display expansion. `--output` writes the full JSON
analysis and prints a short count summary. The earlier `radiotalk_processing.scripts.search` and
`SearchBackend` remain compatible lower-level entry points.

## Real-data validation

The already indexed sample contains **224,669 snippets and 46,406 contexts**.
No new real data were ingested. [Verification evidence](https://github.com/JosephPB/radio-news-analysis/blob/dc6743c6acb28aaa5ac79e32d6f7b87afca701db/docs/phase4_results.json)
contains all six required raw queries, per-scope target counts, inspected result
IDs/text/highlights/neighbors, engine/index identity, and a real combined
station/state/city/show/time-filter check. Detailed result JSON is ignored under
`data/phase4_results/`.

| Raw query | Matching snippets | Matching windows | Underlying snippets |
|---|---:|---:|---:|
| `Trump` | 7,212 | 4,634 | 40,930 |
| `"Donald Trump"` | 975 | 850 | 7,918 |
| `Trump OR president` | 11,547 | 6,398 | 55,455 |
| `Trump AND border` | 311 | 530 | 5,106 |
| `(Trump OR president) AND (border OR immigration)` | 913 | 1,293 | 12,136 |
| `(Trump OR president) AND border NOT Canada` | 602 | 832 | 7,827 |

`Trump` has **8,554 occurrences** in its 7,212 matching snippets. `"Donald Trump"`
has **1,024 phrase occurrences** in 975 matching snippets. For `Trump AND border`,
the snippet population contains 318 Trump and 338 border occurrences; the context
population contains 831 and 1,032 respectively. These are different populations,
not conflicting estimates. No single scalar occurrence count is assigned to AND.

Inspection also identified useful limitations: the broad OR query returns a WMFE
station-manager reference to “president”; a KBUL hit is political advertising; a
WHKT border hit contains obvious ASR corruption. Matching is lexical and does not
establish historical-event relevance or transcription accuracy. A quoted phrase
can appear in two highlight fragments, so rendered fragments cannot be counted.
The separately exercised saved-election definition produced 366 `election day`
phrase occurrences in context scope versus 363 within constituent snippets: three
occurrences cross permitted snippet joins. A narrow KBUL time/show/geography selection retains one matching snippet but
excludes its partial context window, as required by the fixed-window contract.

Each returned validation excerpt was re-analyzed by the pinned engine and checked
against an explicit predicate for that query, and reconstructed original snippets
were checked against returned text. This is more than HTTP status validation;
it is not a claim of exhaustive human semantic annotation of every result.

## Tests and remaining limits

```sh
# Full suite, including original ingestion tests, Phase 3B live truth tables,
# local sample integrity and the six real-data search checks.
RADIOTALK_SAMPLE=data/dev_sample.jsonl \
RADIOTALK_OPENSEARCH_TEST_CONFIG=config/opensearch/local.json \
RADIOTALK_REAL_ANALYSIS_CONFIG=config/opensearch/local.json \
  .venv/bin/python -m pytest -q
# Offline suite; optional integrations explicitly disabled.
env -u RADIOTALK_SAMPLE -u RADIOTALK_OPENSEARCH_TEST_CONFIG \
  -u RADIOTALK_REAL_ANALYSIS_CONFIG .venv/bin/python -m pytest -q
```

Live tests create/remove only isolated synthetic indexes. They execute all 23
Phase 3B answer specifications with forced small pages, inspect source membership,
and reconcile all scope totals and breakdowns. Additional tests cover exact phrase
ownership across the hour/UTF-16 boundaries, hourly/daily/weekly buckets, HTML
escaping, saved-event tampering/corpus mismatch, missing vector evidence, zero
results, excerpt-limit independence, display-only filter-edge neighbors, changed
snapshots, and incomplete/repeated PIT pagination.

Counts are exact under the declared analyzer/window/source-record contracts.
Acoustic continuity, ASR accuracy, overlapping/syndicated captures, and the choice
of context cutoffs remain scientific limitations. The API is synchronous; large
jobs can take time and fail explicitly on engine/resource errors. Durable job
scheduling, CSV/individual-span export, full-corpus capacity, and a final Streamlit
UI are outside this phase. Stop after the validated Phase 4 Git checkpoint.

## Validation checkpoint

Final full-suite result: **305 passed, no failures or skips** (38.14 seconds).
Offline mode: **238 passed, 67 optional integration tests skipped**. Both raw-query
and saved-event CLI examples were exercised against the real indexed sample.
The refreshed six-query verification report records the final execution code
hash; observed query durations were roughly 0.9–10.5 seconds on this local run.
These are development observations, not full-corpus performance guarantees.
