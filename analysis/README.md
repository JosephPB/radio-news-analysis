# Paper analyses

Keep final paper analysis scripts and methods here. Generated figures go under
`analysis/figures/`. The figures can be regenerated from saved query outputs.

The 17 October–March paper queries are in [queries/](queries/). Run them
from the repository root with your indexed corpus profile and a fresh output folder:

```sh
python -m chuncking.scripts.run_chunking_queries analysis/queries/*.yaml \
  --config .local/ec2/october-march.json \
  --output-dir analysis-output/paper-chunks-v1
```

From the repository root, using the project environment with Pillow installed:

```sh
python -m analysis.context_histograms
```

By default the script scans all of `analysis-output/` recursively for
`contexts.csv` and `contexts.jsonl`. For a paper run, specify the exact batch
folder or folders to avoid mixing development, fixture and final outputs:

```sh
python -m analysis.context_histograms analysis-output/paper-chunks-v1
```

The two 300 DPI PNGs are `words_per_context.png` and `minutes_per_context.png`.
The script pools distinct context IDs across queries, repeated runs and CSV/JSONL
copies. A context that matched multiple queries contributes one observation.
Conflicting transcript or duration values for the same ID cause an error.
Records stream into a temporary SQLite index containing IDs, text fingerprints
and numeric measures.

Word counts use the same Unicode tokenizer as the chunker, including internal
apostrophes. Duration is elapsed time from the context start to its end in
minutes, including gaps between member snippets. The x-axes use equal-width
bins within each figure. The script starts at 25 words or 10 seconds per bin
and widens bins for longer ranges. The y-axis shows the number of contexts.

The figures generated from this checkout's existing local runs describe the
development and fixture outputs. For six-month paper results, run the indexed
batch and pass its output directory explicitly. See the [bulk run instructions](../chuncking/README.md).
