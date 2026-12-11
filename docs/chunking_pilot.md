# Boolean topic extraction radio pilot — 2026-12-10

The comparison target is news titles, optionally plus the first sentence, rather
than complete articles. The extraction objective is topic coherence. Length is
not constrained to match the news proxy. The generic core can also accept longer
texts; the pilot uses existing conservative RadioTalk contexts as its first input.

## Implementation

`chuncking/src/chunking/chunking.py` supplies nested Boolean selection and exact-offset topical
passage extraction independently of dataset/file formats. `chuncking/src/chunking/utils.py`
handles RadioTalk batch CSV, UI excerpt CSV and analysis JSON, preserving supplied
metadata and distinguishing complete exports from bounded excerpt subsets.

The original pipeline and its documentation remain byte-identical in `legacy.py`
and `LEGACY_README.md`. The new method is explicitly versioned separately. It
retains optional MiniLM relevance (lazy loading and a required immutable model
revision), but the executed pilot is the **lexical Boolean baseline**. No embedding
models were downloaded or executed, and no LLM inference was used.

Positive relevance anchors come only from satisfied Boolean branches. Extraction
retains small irrelevant gaps and configurable surrounding units, splitting at
long irrelevant gaps or configured junk barriers. Output is unchanged contiguous
source text. No fixed length target or repeated-sentence deletion is applied.
Full-parent selection and local chunk truth remain separate; strict local-query
filtering is an explicit option. Unit boundaries use punctuation/semicolons and
newlines, or caller-supplied exact spans; there is no claim of grammatical clause
recovery from unpunctuated ASR.

The local tokenizer is explicitly named and is not certified as Lucene-equivalent.
Original OpenSearch retrieval/count semantics were not modified. The exporter now
adds member offsets/times and context metadata to CSV, without changing selected
populations or timelines. Older CSVs retain context-level provenance; missing
member detail is never fabricated.

## Executed pilot

No exported contexts or running local OpenSearch service were available. The
approved development sample was verified against its manifest/source-line hashes,
then normalized and disk-sorted with production code. Context construction used
the unchanged `parent-contiguous-v1` policy. All 17 existing October–March YAML
queries were evaluated using the declared local Boolean dialect, with all-member
date eligibility. These are **offline pilot selections**, not an asserted rerun
of six-month OpenSearch results.

| Unit | Count |
|---|---:|
| Source snippets | 224,669 |
| Reconstructed contexts | 46,406 |
| Selected event–context pairs | 956 |
| Extracted chunks | 1,103 |
| Chunks independently satisfying the full query | 923 |
| Topical fragments not satisfying the full query locally | 180 |

Event–context pairs can overlap across queries. Neither their sum nor the number
of chunks is a count of unique broadcasts, events, or keyword occurrences. The
sample covers October 31, 16:00 UTC to November 1, 00:00 UTC. Events outside this
interval may return zero; zero is not evidence of no six-month coverage. A lexical
match also does not establish discussion of the historically intended event.

Machine-readable counts and audit checks are in `chunking_pilot_results.json`.
The final local review is `analysis-output/chunking-pilot-dev-v2/review.html`.
Outputs are Git-ignored; source code, tests, documentation and compact evidence
are committed. Earlier `dev-v1` outputs were exploratory and are not the final
code-hash-verified pilot.

Reproduce into a new directory:

```sh
python -m chuncking.experiments.run_chunking_sample_pilot \
  --queries examples/context_queries/october_march/*.yaml \
  --output-dir analysis-output/chunking-pilot-dev-v2
```

The command refuses to overwrite results. Each event directory holds an enriched
`contexts.csv`, original query and a `chunks/` directory with a manifest, full
JSONL/CSV outputs and HTML review. The preview shows the first 100 chunks per event,
not a representative subsample. Every complete output is available in JSONL.

## Inspection findings and limits

- AND operands can be split by a long off-topic gap. Their parent matches, but the
  separate passages may not. Local truth flags and `require_chunk_query` make this
  choice inspectable rather than changing the meaning of Boolean matching silently.
- Surrounding context can include adverts, station announcements or unrelated
  speech. Examples in the hurricane and election outputs demonstrate the need to
  assess the default one-unit context setting and semantic relevance against human
  review. The current implementation is a reproducible extraction pilot, not a
  validated guarantee of topical purity.
- Radio snippets may be unpunctuated or contain ASR substitutions. Exact source
  preservation exposes these problems; it does not repair them. Longer inputs may
  benefit from a separately validated segmenter.
- A broader radio input can be supplied later, but joining captures/windows must
  have its own explicit continuity and provenance policy. This pilot does not
  silently relax source boundaries to obtain longer text.
- Semantic scoring is implemented and its protocol tested with controlled scorers,
  but real MiniLM execution and cross-media calibration remain unvalidated.

## Verification

`RADIOTALK_SAMPLE=data/dev_sample.jsonl .venv/bin/python -m pytest -q`:
**326 passed, 71 skipped**. Skipped tests include services/infrastructure not
available in this run; no live OpenSearch validation is claimed. New tests cover
Boolean nesting/negation, wildcard and phrase handling, successful-branch evidence,
semantic gating, gap removal, exact text spans, strict local-query mode, Unicode
and UTF-16 mappings, old/new exports, analysis/UI subsets, HTML escaping, atomic
output and reproducible IDs. A real existing analysis JSON was also read with
member-level provenance.

Independent checks on all 1,103 final pilot chunks verified exact source slices,
member overlap slices, local Boolean truth, distinct chunk IDs, no within-parent
chunk overlap, and input/output/current-code hashes. The distributable wheel built
without fetching dependencies and includes both `radiotalk` and `chunking`.

## Follow-up: two levels and fast fixtures

The results above remain the historical v1 extraction pilot. The current
`boolean-topic-spans-v2` adds explicit full and flattened Boolean chunk matching;
the complete parent query remains mandatory. All positive atoms, including terms
from an unsuccessful OR branch, can seed topical candidates inside a selected
parent. Full matching then retains a subset of the same candidate passages.
Both labels are exported, and filtered candidates remain in the audit output.

Routine development now uses 12 hand-annotated cases and six real contexts copied
from the existing exports, with source hashes and member provenance retained.
Run `python -m pytest -q tests/test_chunking.py tests/test_chunking_fixtures.py`.
No full-month run or source reconstruction is needed. The fixture README documents
selection and limitations. The larger pilot above has not been rerun for this
change; its original hashes and results are deliberately preserved.

Follow-up validation: **70 focused tests passed in 0.25 seconds**; the complete
ordinary suite passed **354 tests, with 72 skipped**, in 1.70 seconds. No full-month
processing or larger development-sample reconstruction was performed. The committed
fixture directory is approximately 68 KB. A two-level review of the six real
contexts produced seven flattened matches and six full matches; the additional
midterm passage qualifies through positive terms within an already-selected
context. Local review: `analysis-output/chunking-matching-levels-small-v2/review.html`.

## Follow-up: indexed YAML runner and authoritative context selection

`chuncking/scripts/run_chunking_queries.py` now executes the intended workflow end to end:
existing YAML definitions → full-Boolean OpenSearch context retrieval → one
extraction pass → flattened and full-Boolean chunk CSVs. The complete input CSV
and query are bound to a retrieval receipt containing the pinned index/build,
analyzer/engine metadata, exact enumeration count, timestamps and checksums.
Verified upstream-selected parents are never rejected by the local Boolean check;
disagreements remain diagnostic. Raw/offline inputs keep their original local
selection behavior. The core method version is `boolean-topic-spans-v3`.

Each completed event folder includes enriched context CSV, original YAML,
retrieval and overall manifests, both chunk CSVs with identical shared IDs,
full JSONL audit/provenance and an HTML review. CSV rows expose member offsets,
source hashes, station/show/geographic metadata, timing envelopes and evidence.
The entire event folder publishes only after both retrieval and extraction
complete; existing results are not overwritten. Re-chunking with the receipt
can run without another OpenSearch request.

Validation: **87 focused tests passed**, and **371 passed / 72 skipped** in the
ordinary suite. Tests use the six committed real contexts plus synthetic cases
and mocked retrieval. They cover normal and multi-index snapshots, query/date
forwarding, local-parent disagreement, identical rows/IDs across matching levels,
single-pass semantic scoring, altered input/receipt/query rejection, failed
pagination, changed snapshots, empty output, and atomic publication. CLI help and
the documented invocation were checked structurally. No production OpenSearch
job, full-October scan, or real embedding-model execution was performed for this
implementation. Run commands and exact artifact layout are in the package README.

## Follow-up: annotated review and exact timestamp envelopes

The v4 annotation update keeps the existing segmentation, gap/context settings,
Boolean matching and unlimited passage lengths. On the six committed real
contexts, all seven flattened passages (six also full-Boolean matches) retain
identical source text, offsets and match flags compared with the captured v3
baseline. The review labels 15 units lexical, four bridging, and 11 surrounding.
No embedding model or production corpus job ran; semantic/combined colours are
implemented and tested with controlled scores, not shown as real semantic results.

Each passage now exports per-unit retention roles/evidence/scores/offsets and
start/end boundary explanations. CSVs expose upstream context boundary and
selection-edge flags. Member timestamps are validated and envelopes compare exact
parsed instants rather than timestamp strings, with timezone and nanosecond tests.
Original strings and snippet-level timing limitations remain explicit.

Final local artifact: `analysis-output/chunking-annotated-small-v2/review.html`.
Reproduce with `python -m chuncking.experiments.review_chunking_fixture_sample --output-dir NEW_DIR`.
The overview shows all seven passages and links both CSV levels for each event.
HTML text-preservation/escaping tests and output/code hash checks passed. The
in-app browser refused local-file URLs, so a browser-rendered visual inspection
was not performed; the local HTML artifact is supplied directly for inspection.

Validation: **386 passed, 72 skipped** in the ordinary test suite. New tests cover
all five retention roles, gap/junk/source/padding boundaries, clipped offsets,
exact escaped highlighting, timezone ordering, nanosecond precision, invalid or
reversed member times, CSV flags, and unchanged passages on the six real contexts.
