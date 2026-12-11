# Repository structure and command migration

The four implementation areas are:

| Directory | Contents |
|---|---|
| `radiotalk_processing/` | Radio acquisition/preparation, search and analysis modules, deployment and verification scripts, Streamlit interface |
| `chuncking/` | Shared `chunking` Python package, RadioTalk adapters and extraction/review runners; future news adapters |
| `news_processing/` | Documented placeholder for news ingestion and normalization |
| `narrative_clustering/` | Documented placeholder for similarity-based clustering of radio/news passages |

`docs/`, `tests/`, `config/`, `schemas/` and `examples/` remain shared. Local data
and previous analysis outputs have not moved or been regenerated. Full news article
text will use the same general extraction functions as radio; dataset-specific
adapters preserve each source's metadata and provenance.

## Migration

Reinstall the editable package from the repository root:

```sh
python -m pip install --no-build-isolation -e '.[batch,chunking]'
```

The `radiotalk` and `chunking` import APIs remain unchanged. The requested directory
spelling `chuncking` is separate from the established Python API spelling.

| Previous path or command | New path or command |
|---|---|
| `src/radiotalk/` | `radiotalk_processing/src/radiotalk/` |
| `chunking/` | `chuncking/chunking/` |
| `python -m scripts.download` | `python -m radiotalk_processing.scripts.download` |
| Other radio `scripts.*` commands | `radiotalk_processing.scripts.*` |
| `python -m scripts.run_chunking_queries` | `python -m chuncking.scripts.run_chunking_queries` |
| `python -m scripts.run_chunking_sample_pilot` | `python -m chuncking.scripts.run_chunking_sample_pilot` |
| `python -m scripts.review_chunking_fixture_sample` | `python -m chuncking.scripts.review_chunking_fixture_sample` |
| `streamlit run streamlit_app.py` | `streamlit run radiotalk_processing/streamlit_app.py` |
| `python -m chunking.pilot` | Unchanged |

Run operational commands from the repository root. Deployment service generation
uses the new interface path; update an existing service's command when deploying
this checkout. Previously generated services and external checkouts are not edited
by this local reorganization.

No extraction, query, context or counting behavior is intentionally changed.
Repository resource lookup and execution-code hash collection use the new source
locations. Historical JSON manifests retain their original paths/hashes, and an
older run is not re-labelled as a run of this revision. Existing indexes are not
rebuilt automatically.

Validation: full suite **386 passed, 72 skipped**; editable installation and wheel
build passed. Imports and the new radio/chunking command help were checked from
outside the checkout. Maintained Markdown links were checked after moving the
READMEs. Small fixture tests preserve passage text, offsets and Boolean results.
