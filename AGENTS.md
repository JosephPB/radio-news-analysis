# RadioTalk research pipeline

- Use deterministic Python and stream compressed input. Keep memory bounded and avoid external model calls for transcript processing.
- Preserve source provenance, timestamps, station, show, and geography. Keep OpenSearch endpoints and index names configurable.
- Keep snippet counts, context counts, and actual term occurrences distinct. OpenSearch document frequency is not an occurrence count.
- Run relevant tests. Use synthetic fixtures for exact assertions and the approved development sample for real-data checks where available.

See [architecture](docs/architecture.md), [search semantics](docs/search_semantics.md), [data notes](docs/data_notes.md), and the [test guide](docs/testing.md) for the project contracts.
