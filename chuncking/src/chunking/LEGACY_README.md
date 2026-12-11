# Radio Chunking Pipeline

For each clip it:

1. **Keyword filter** – keeps rows that mention at least one mission keyword **and** one country word.
2. **Sentence relevance** – splits the text into sentences and marks a sentence relevant if it contains a keyword or is semantically close to the topic words (MiniLM embeddings). Keeps the span from the first to the last relevant sentence.
3. **Sub-chunking** – splits that span into coherent clippings (on questions, sign-offs, time/date announcements, and long runs of off-topic sentences), removes junk phrases and repeated sentences.

The output has **one row per clipping**.

---

## 1. Setup

Run commands from the repository root after the editable installation described in
[the repository README](../../../README.md). The optional legacy dependencies are separate
from the normal lexical chunking workflow.

```bash
python -m pip install -r chuncking/src/chunking/requirements.txt
python -m spacy download en_core_web_sm
```

The first run downloads the `all-MiniLM-L6-v2` embedding model (~90 MB) from Hugging Face automatically.

## 2. Folder layout

The script looks for mission folders **next to `legacy.py`**. Each mission folder needs a `config.json` and a `data/raw/` folder:

```
chuncking/src/chunking/
├── legacy.py
├── requirements.txt
└── monusco/                  ← mission name (any folder with a config.json)
    ├── config.json
    └── data/
        ├── raw/              ← put input .xlsx files here
        └── processed/        ← output is written here (created automatically)
```

To add a mission, create a new folder (e.g. `unmiss/`) with its own `config.json` and `data/raw/`.

## 3. Input file

- Format: **`.xlsx` only** (CSV files in `raw/` are ignored).
- Must contain the text column named in `text_col` (default `Translation`, i.e. the English translation).
- Any other columns are kept and copied through to the output. Typical columns:
  `Clip ID, File Name, Date of Reported, Radio Name, Source Text, Filters, Translation, Keywords detected`

Note: Step 1 searches **all columns** of a row (not only the text column), so a keyword in e.g. `Keywords detected` or `File Name` also counts.

## 4. Config file (`config.json`)

All six keys are required:

| Key | Type | What it does |
|---|---|---|
| `keywords` | list | Mission terms (names, acronyms, actors). Used in Step 1 and to mark sentences as relevant in Step 2. Case-insensitive substring match. |
| `country_words` | list | Country / place terms. A row must contain at least one of these in Step 1. |
| `topic_words` | list | Topic vocabulary. A sentence whose embedding is close to any of these is treated as relevant. |
| `junk_phrases` | list | Sentences containing any of these are deleted (e.g. station jingles like `"top congo fm"`). Can be `[]`. |
| `text_col` | string | Name of the column holding the transcript text. |
| `sim_threshold` | number | Cosine similarity cut-off for Step 2 (0–1). Default `0.45`. Lower = keeps more sentences, higher = stricter. |

Minimal example:

```json
{
    "keywords": ["MONUSCO", "peacekeepers", "M23"],
    "country_words": ["DRC", "RDC", "Congo"],
    "topic_words": ["military", "humanitarian", "conflict", "security"],
    "junk_phrases": ["top congo fm"],
    "text_col": "Translation",
    "sim_threshold": 0.45
}
```

You can keep several configs in one mission folder (e.g. `config_2.json`) and choose one with `--config`. The part after `config_` is added to the output filename, so results from different configs don't overwrite each other.

## 5. Running

```bash
# Interactive: lists missions and asks which one
python -m chunking.legacy

# Non-interactive
python -m chunking.legacy --mission monusco

# Use an alternative config in the mission folder
python -m chunking.legacy --mission monusco --config config_2.json
```

Every `.xlsx` in `data/raw/` is processed. Files that already have an output in `data/processed/` are **skipped** — delete the output file to re-process it.

Step 2 runs on CPU and can take a while on large files (10+ minutes for ~2,000 clips).

## 6. Output

Saved to `<mission>/data/processed/`:

| Config used | Output file |
|---|---|
| `config.json` | `<input_name>_proc.xlsx` |
| `config_union.json` | `<input_name>_proc_union.xlsx` |

Columns = all original input columns, plus:

| Column | Meaning |
|---|---|
| `relevant_chunk` | The relevant span of the clip after Step 2 (same for every clipping from that clip). |
| `included_indices` | Sentence positions (0-based) of that span in the original text. |
| `clipping` | The final sub-chunk — **use this column for analysis**. |

A clip that yields 3 clippings appears as 3 rows.

## 7. Troubleshooting

| Message | Fix |
|---|---|
| `No mission folders with config.json found` | Put a mission folder with `config.json` in the same folder as `legacy.py`. |
| `spaCy model 'en_core_web_sm' not installed` | `python -m spacy download en_core_web_sm` |
| `text_col 'Translation' not in Excel columns` | Set `text_col` in the config to your column name (the error lists available columns). |
| `config.json missing keys: [...]` | Add the listed keys (see section 4). |
| `All files already processed` | Delete the matching file in `data/processed/` to run it again. |
| `No rows passed keyword filter` | Check `keywords` / `country_words` — a row needs one of each. |
