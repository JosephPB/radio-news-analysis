# Boolean topic extraction radio pilot — 2026-12-10

The comparison target is news titles, optionally plus the first sentence, rather
than complete articles. The extraction objective is topic coherence. Length is
not constrained to match the news proxy. The generic core can also accept longer
texts; the pilot uses existing conservative RadioTalk contexts as its first input.

## Implementation

`chunking/chunking.py` supplies nested Boolean selection and exact-offset topical
passage extraction independently of dataset/file formats. `chunking/utils.py`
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
python -m scripts.run_chunking_sample_pilot \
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
