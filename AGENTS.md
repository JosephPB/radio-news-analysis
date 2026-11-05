# RadioTalk Search Project

This repository builds a searchable research interface for the MIT RadioTalk corpus covering October 2018 to March 2019.

## Before making substantive changes

Read, when present:

- `AGENTS.md`
- `docs/data_notes.md`
- `docs/architecture.md`
- `docs/search_semantics.md`

Treat these files as the persistent project record across separate ChatGPT Work / Codex sessions.

## Core principles

- Use deterministic Python for bulk data processing.
- Do not use LLM calls to process individual RadioTalk transcripts.
- Never load the complete RadioTalk corpus into memory.
- Stream large compressed input files.
- Preserve provenance back to original RadioTalk records.
- Keep development and production search behaviour consistent.
- Keep OpenSearch connection details and index names configurable.
- Distinguish clearly between:
  - number of matching documents/snippets;
  - number of contextual windows;
  - number of actual word/phrase occurrences.
- Do not treat OpenSearch document frequency as raw occurrence count.
- Preserve timestamp, station, show and geographic metadata.
- Run automated tests before declaring a phase complete.
- Use the real RadioTalk development sample for integration testing.
- Use synthetic fixtures for exact correctness tests.
- Do not download or ingest more data than the current phase requires.
- Do not start the next project phase automatically.
- Avoid unnecessary infrastructure or dependencies.
- Do not introduce Kubernetes, Spark, vector databases, embeddings or LLM APIs unless a later task explicitly requires them.

## Development approach

The project should support three scales using the same codebase:

1. small local development sample;
2. one complete RadioTalk month;
3. complete October 2018–March 2019 corpus.

The application must not depend on whether OpenSearch is running locally or on a remote server.

## Research objective

Researchers should eventually be able to issue complex Boolean queries over RadioTalk transcripts and measure:

- matching transcript snippets;
- matching contextual broadcast windows;
- actual occurrences of relevant terms and phrases;
- temporal patterns;
- station/show/geographic distributions;
- surrounding transcript context.

Users are technically competent. Do not unnecessarily simplify the Boolean query interface.

## Working style for Codex / ChatGPT Work

Before beginning a new phase:

1. inspect the current repository;
2. read the persistent documentation listed above;
3. run relevant existing tests;
4. preserve previously validated architectural decisions unless there is a concrete reason to change them.

When completing a phase:

1. run tests;
2. update relevant documentation;
3. make the repository internally consistent;
4. inspect Git status and diff;
5. create a Git commit for that phase;
6. report the resulting commit hash;
7. STOP rather than beginning the next phase.
