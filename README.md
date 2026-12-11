# Radio and news analysis pipeline

[![Tests and build](https://github.com/JosephPB/radio-news-analysis/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/JosephPB/radio-news-analysis/actions/workflows/ci.yml)
[![Test coverage](https://raw.githubusercontent.com/JosephPB/radio-news-analysis/coverage-badge/coverage.svg)](https://github.com/JosephPB/radio-news-analysis/actions/workflows/ci.yml)

This repo contains the necessary code for retrieving radio and news text, extracting topic-coherent passages, and clustering narratives across sources.

| Area | Responsibility |
|---|---|
| [radiotalk_processing](radiotalk_processing/README.md) | [RadioTalk](https://arxiv.org/abs/1907.07073) dataset acquisition, context construction, retrieval using OpenSearch, and initial analysis |
| [chuncking](chuncking/README.md) | Algorithm for breaking up long form text into topic-coherent chuncks, utility functions for radio and news data and chunking runners |
| [news_processing](news_processing/README.md) | News ingestion and normalization |
| [narrative_clustering](narrative_clustering/README.md) | Placeholder for similarity-based clustering across news and radio chunks |

Full news articles and radio contexts will use the same general extraction functions. Source-specific adapters preserve provenance. Segmentation and relevance determine passages; no fixed passage-length target is imposed.

## Setup and tests

Run commands from the repository root:

```sh
python -m pip install -r requirements-dev.lock
python -m pip install --no-build-isolation --no-deps -e .
python -m pytest -q -m 'not opensearch and not local_data'
```

The folder is named `chuncking` as requested; the reusable Python API remains `chunking`. Radio modules retain the `radiotalk` API. Both libraries use a `src/` layout:
`radiotalk_processing/src/radiotalk/` and `chuncking/src/chunking/`. Reinstall the editable package after updating an existing checkout.

## Retrieve and extract

```sh
python -m chuncking.scripts.run_chunking_queries examples/context_queries/october_march/*.yaml \
  --config .local/ec2/october-march.json \
  --output-dir analysis-output/topic-chunks
```

OpenSearch selects contexts with full Boolean queries. Extraction writes flattened and full-Boolean chunk CSVs, source provenance and highlighted reviews. See each area’s README for details.

Shared resources remain at the root: `config/`, `schemas/`, `examples/`, `tests/`, and [docs](docs/architecture.md). Local `data/` and `analysis-output/` remain Git-ignored. Historical result manifests retain their original code hashes and paths.

See the [repository layout and command migration](docs/repository_layout.md) when updating an existing checkout.


GitHub Actions runs offline tests on Python 3.12/3.13, core-library tests on 3.11,
and disposable OpenSearch integration tests. Successful checks build downloadable
source/wheel artifacts. See [testing and CI](docs/testing.md) for coverage gates,
fixture coverage, local-data checks and commands to reproduce the pipeline.

Use the [paper analyses folder](analysis/README.md) to generate context-length figures from saved runs.
