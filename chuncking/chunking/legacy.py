"""
Radio Chunking Pipeline
- Reads raw radio broadcast Excel,
  processes through keyword filtering, semantic relevance scoring,
  and sub-chunking, then saves processed output.

"""

import argparse
import glob
import json
import os
import re

import pandas as pd
import spacy
from sentence_transformers import SentenceTransformer, util


# Pipeline constants - using MINILM
EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
SPACY_MODEL_NAME = "en_core_web_sm"
IRRELEVANT_STREAK_THRESHOLD = 4
REQUIRED_CONFIG_KEYS = [
    "keywords", "country_words", "topic_words",
    "junk_phrases", "text_col", "sim_threshold"
]

nlp = None
model = None


def load_models():
    global nlp, model
    print("=" * 60)
    print("Loading NLP models...")
    try:
        nlp = spacy.load(SPACY_MODEL_NAME)
    except OSError:
        raise SystemExit(
            f"\n[ERROR] spaCy model '{SPACY_MODEL_NAME}' not installed.\n"
            f"Run: python -m spacy download {SPACY_MODEL_NAME}"
        )
    print(f"  spaCy : {SPACY_MODEL_NAME}")
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    print(f"  SentenceTransformer : {EMBEDDING_MODEL_NAME}")
    print("=" * 60)



# Mission selection and loading
def get_script_dir():
    return os.path.dirname(os.path.abspath(__file__))


def discover_missions(script_dir):
    """
    Scans script directory for valid mission folders.
    Folder should contain a config.json file.
    """
    missions = []
    for entry in os.scandir(script_dir):
        if entry.is_dir():
            if os.path.exists(os.path.join(entry.path, "config.json")):
                missions.append(entry.name)
    return sorted(missions)


def prompt_mission(available_missions):
    """
    Prompts user to type a mission name.
    """
    print("\nAvailable missions:")
    for m in available_missions:
        print(f"  - {m}")

    while True:
        raw = input("\nEnter mission name: ").strip().lower()
        match = next((m for m in available_missions if m.lower() == raw), None)
        if match:
            return match
        print(f"[ERROR] '{raw}' not recognised. "
              f"Choose from: {', '.join(available_missions)}")



def _config_suffix(config_filename):
    """Derives output suffix tag from config filename.
    config.json        → ''
    config_union.json  → '_union'
    """
    stem = os.path.splitext(config_filename)[0]
    if stem == "config":
        return ""
    if stem.startswith("config_"):
        return "_" + stem[len("config_"):]
    return "_" + stem


# Loading the config file
def load_config(mission_dir, config_filename="config.json"):
    """
    Loads and validates a config file from mission folder.
    """
    config_path = os.path.join(mission_dir, config_filename)
    print(f"\n[CONFIG] dir: {config_path}")

    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    missing = [k for k in REQUIRED_CONFIG_KEYS if k not in config]
    if missing:
        raise KeyError(
            f"{config_filename} missing keys: {missing}. "
            f"Required: {REQUIRED_CONFIG_KEYS}"
        )

    for list_key in ["keywords", "country_words", "topic_words", "junk_phrases"]:
        if not isinstance(config[list_key], list):
            raise TypeError(f"{config_filename}: '{list_key}' must be a list.")
    if not isinstance(config["text_col"], str):
        raise TypeError(f"{config_filename}: 'text_col' must be a string.")
    if not isinstance(config["sim_threshold"], (int, float)):
        raise TypeError(f"{config_filename}: 'sim_threshold' must be a number.")

    print(f" - keywords : {len(config['keywords'])} terms")
    print(f" - country_words : {len(config['country_words'])} terms")
    print(f" - topic_words : {len(config['topic_words'])} terms")
    print(f" - junk_phrases : {config['junk_phrases']}")
    print(f" - text_col : '{config['text_col']}'")
    print(f" - sim_threshold : {config['sim_threshold']}")

    return config



# File checking and discovery of already processed files
def get_paths(mission_dir):
    """Returns (raw_dir, processed_dir), creating folders if needed."""
    raw_dir = os.path.join(mission_dir, "data", "raw")
    processed_dir = os.path.join(mission_dir, "data", "processed")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(processed_dir, exist_ok=True)
    return raw_dir, processed_dir


def discover_files(raw_dir, processed_dir, proc_suffix="_proc.xlsx"):
    """
    Scans raw_dir for .xlsx files.
    Checks processed_dir for matching <stem><proc_suffix>.

    Returns:
        to_process : list of (raw_path, proc_path) which are not yet done
        skipped : list of (raw_path, proc_path) which are already done
    """
    raw_files = sorted(glob.glob(os.path.join(raw_dir, "*.xlsx")))

    to_process, skipped = [], []

    for raw_path in raw_files:
        stem = os.path.splitext(os.path.basename(raw_path))[0]
        proc_name = stem + proc_suffix
        proc_path = os.path.join(processed_dir, proc_name)

        if os.path.exists(proc_path):
            skipped.append((raw_path, proc_path))
        else:
            to_process.append((raw_path, proc_path))

    return to_process, skipped



# Step 1 - Keyword filtering
def stage1_keyword_filter(df, keywords, country_words):
    """
    Keeps rows where at least one keyword AND one country word appear
    anywhere in the row (all columns are searched, case-insensitive).
    """
    keyword_pattern = "|".join(re.escape(w) for w in keywords)
    country_pattern = "|".join(re.escape(w) for w in country_words)

    df["_combined"] = df.astype(str).agg(" ".join, axis=1)
    mask = (
        df["_combined"].str.contains(keyword_pattern, case=False, na=False) &
        df["_combined"].str.contains(country_pattern, case=False, na=False)
    )
    result = df[mask].drop(columns=["_combined"]).reset_index(drop=True)
    return result



# Step 2 - Sentence-Level Relevance Scoring
def extract_relevant_sentences(text, keywords, topic_embs, sim_threshold):
    """
    Splits text into sentences. A sentence is a "hit" if:
      - it contains a hard keyword (exact match), OR
      - its cosine similarity to the topic_words cluster >= sim_threshold

    All sentences between the first and last hit are gap-filled
    to preserve narrative continuity. If a hit falls in the first
    3 sentences, everything from the start of the clip is kept.

    Returns:
        kept_sents : list of kept sentences, in order
        kept_relevant : list of bools, True where the kept sentence is a hit
        included_indices : positions of kept sentences in the original text
    """
    if not isinstance(text, str) or not text.strip():
        return [], [], []

    doc = nlp(text)
    sentences = [s.text.strip() for s in doc.sents]
    if not sentences:
        return [], [], []

    sent_embs = model.encode(sentences, convert_to_tensor=True)

    hits = set()
    for i, sent in enumerate(sentences):
        if any(kw.lower() in sent.lower() for kw in keywords):
            hits.add(i)
            continue
        sim = util.cos_sim(sent_embs[i], topic_embs).max().item()
        if sim >= sim_threshold:
            hits.add(i)

    if not hits:
        return [], [], []

    start = 0 if min(hits) < 3 else min(hits)
    included = list(range(start, max(hits) + 1))

    kept_sents = [sentences[i] for i in included]
    kept_relevant = [i in hits for i in included]
    return kept_sents, kept_relevant, included



# Step 3 - Sub-Chunking
def is_question(sent):
    return bool(re.search(r'\?[\s\-–—"\'\)]*$', sent.strip()))

def starts_thank_you(sent):
    return sent.strip().lower().startswith("thank you")

def is_signoff(sent):
    return bool(re.match(
        r'^[A-Z][a-z]+(?:\s[A-Z][a-z]+)*,\s*[A-Z][a-z]+(?:\s[A-Z][a-z]+)*,\s*[A-Z]{2,}$',
        sent.strip()
    ))

def is_time_or_date_announcement(sent):
    short = len(sent.split()) <= 6
    patterns = [
        r"\b(it('|’)s|today is|this is)\b.*\b(mon|tues|wednes|thurs|fri|satur|sun)day\b",
        r"\b(it('|’)s|today is|this is)\b.*\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\b",
        r"\b\d{1,2}[:.]\d{2}\s?(a\.?m\.?|p\.?m\.?)\b",
    ]
    return short and any(re.search(p, sent.lower()) for p in patterns)

def should_delete(sent, junk_phrases):
    return any(p.lower() in sent.lower() for p in junk_phrases)


def further_chunk(sentences, is_relevant, junk_phrases):
    """
    Splits sentence list into topically coherent sub-chunks which is the same logic

    Rule 1 - Delete junk sentences which are mission-specific;
             break after sign-offs / "thank you", before time/date announcements
    Rule 2 - Split on question sentences
    Rule 3 - Split when a hit follows 4+ non-hit sentences
             (the last 2 non-hits are carried into the new chunk as context)
    Rule 4 - Remove duplicate sentence pairs
    """
    # Rule 1: delete junk, mark break points
    items = []
    break_at = set()

    for sent, rel in zip(sentences, is_relevant):
        if should_delete(sent, junk_phrases):
            continue
        if is_time_or_date_announcement(sent):
            break_at.add(len(items))
        items.append((sent, rel))
        if is_signoff(sent) or starts_thank_you(sent):
            break_at.add(len(items))

    # Rule 2: split on question sentences
    clippings = []
    current = []
    prev_q = False

    for i, (sent, rel) in enumerate(items):
        q = is_question(sent)
        if i in break_at and current:
            clippings.append(current)
            current = []
        if q and not prev_q:
            if current:
                clippings.append(current)
            current = [(sent, rel)]
        else:
            current.append((sent, rel))
        prev_q = q

    if current:
        clippings.append(current)

    # Rule 3: split on irrelevant streaks
    final = []
    for clip in clippings:
        sub_clips = []
        temp = []
        streak = 0

        for sent, rel in clip:
            if rel:
                if streak >= IRRELEVANT_STREAK_THRESHOLD:
                    sub_clips.append(temp[:-2])
                    temp = temp[-2:]
                streak = 0
            else:
                streak += 1
            temp.append(sent)

        if temp:
            sub_clips.append(temp)

        # Rule 4: remove duplicate sentence pairs
        for sub in sub_clips:
            cleaned = []
            i = 0
            while i < len(sub):
                repeat = False
                if i + 1 < len(sub) and sub[i] == sub[i + 1]:
                    i += 1
                    repeat = True
                elif (i + 3 < len(sub) and
                      sub[i] == sub[i + 2] and sub[i + 1] == sub[i + 3]):
                    i += 2
                    repeat = True
                if not repeat:
                    cleaned.append(sub[i])
                    i += 1
            if cleaned:
                final.append(cleaned)

    return [" ".join(c) for c in final if c]


def run_stage2_and_3(df, config):
    """
    Runs sentence-level relevance scoring and sub-chunking (Step 2 + 3).
    """
    keywords = config["keywords"]
    sim_threshold = config["sim_threshold"]
    text_col = config["text_col"]
    junk_phrases = config["junk_phrases"]
    topic_embs = model.encode(config["topic_words"], convert_to_tensor=True)

    extracted = df[text_col].apply(
        lambda x: extract_relevant_sentences(x, keywords, topic_embs, sim_threshold)
    )
    df["relevant_chunk"] = extracted.apply(lambda x: " ".join(x[0]))
    df["included_indices"] = extracted.apply(lambda x: x[2])
    df["clippings"] = extracted.apply(lambda x: further_chunk(x[0], x[1], junk_phrases))

    df_exp = df.explode("clippings").reset_index(drop=True)
    df_exp = df_exp.rename(columns={"clippings": "clipping"})
    df_exp = df_exp[
        df_exp["clipping"].notna() &
        (df_exp["clipping"].astype(str).str.strip() != "")
    ].reset_index(drop=True)

    return df_exp



# Processing each file
def process_file(raw_path, proc_path, config):
    """Full pipeline for a single raw Excel file."""
    basename = os.path.basename(raw_path)
    print(f"\n {'─' * 60}")
    print(f" File : {basename}")
    print(f" {'─' * 60}")

    print(f" Loading...")
    df_raw = pd.read_excel(raw_path)
    print(f"    Rows loaded : {len(df_raw):,}  |  Columns : {len(df_raw.columns)}")

    if config["text_col"] not in df_raw.columns:
        print(f"    [ERROR] text_col '{config['text_col']}' not in Excel columns.")
        print(f"    Available columns: {list(df_raw.columns)}")
        return None

    print(f"\n [Step 1] Keyword filtering...")
    df_filt = stage1_keyword_filter(df_raw, config["keywords"], config["country_words"])
    dropped = len(df_raw) - len(df_filt)
    pct = 100 * dropped / len(df_raw) if len(df_raw) > 0 else 0
    print(f"    Rows after filter : {len(df_filt):,}  "
          f"(dropped {dropped:,} = {pct:.1f}%)")

    if len(df_filt) == 0:
        print(f"    [SKIP] No rows passed keyword filter.")
        return None

    print(f"\n [Step 2] Sentence relevance scoring "
          f"(threshold={config['sim_threshold']})...")
    print(f"\n [Step 3] Sub-chunking...")
    print(f"    Processing {len(df_filt):,} rows - may take a few minutes...")

    df_proc = run_stage2_and_3(df_filt.copy(), config)
    avg = len(df_proc) / len(df_filt) if len(df_filt) > 0 else 0
    print(f"    Rows after processing : {len(df_proc):,}  "
          f"(avg {avg:.2f} sub-chunks per clip)")

    df_proc.to_excel(proc_path, index=False)
    print(f"\n Saved : {os.path.basename(proc_path)}")

    return df_proc



# Running the full pipeline
def run_pipeline():

    parser = argparse.ArgumentParser(description="Radio Chunking Pipeline (MiniLM)")
    parser.add_argument(
        "--config", default="config.json",
        help="Config filename inside the mission folder (default: config.json)"
    )
    parser.add_argument(
        "--mission", default=None,
        help="Mission name (e.g. monusco). If omitted, prompts interactively."
    )
    args = parser.parse_args()
    config_filename = args.config

    print("\n" + "=" * 60)
    print("Running Radio Chunking Pipeline")
    print("=" * 60)

    script_dir = get_script_dir()

    available = discover_missions(script_dir)
    if not available:
        print("\n[ERROR] No mission folders with config.json found next to chunking.py.")
        return

    if args.mission:
        match = next((m for m in available if m.lower() == args.mission.lower()), None)
        if not match:
            print(f"\n[ERROR] Mission '{args.mission}' not found. Available: {available}")
            return
        mission_name = match
    else:
        mission_name = prompt_mission(available)
    mission_dir = os.path.join(script_dir, mission_name)
    print(f"\n Mission : {mission_name}")
    print(f" Dir : {mission_dir}")

    try:
        config = load_config(mission_dir, config_filename)
    except FileNotFoundError:
        print(f"\n[ERROR] Config file '{config_filename}' not found in {mission_dir}")
        return
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        print(f"\n[ERROR] Config problem: {e}")
        return

    proc_suffix = "_proc" + _config_suffix(config_filename) + ".xlsx"
    print(f" Output suffix : {proc_suffix}")

    raw_dir, processed_dir = get_paths(mission_dir)
    print(f"\n[FILES] Scanning...")
    print(f"  raw/ : {raw_dir}")
    print(f"  processed/ : {processed_dir}")

    to_process, skipped = discover_files(raw_dir, processed_dir, proc_suffix)
    total = len(to_process) + len(skipped)

    if total == 0:
        print(f"\n  [INFO] No .xlsx files found in raw/.")
        return

    print(f"\n  Total raw files : {total}")
    print(f"  Already processed : {len(skipped)} (skipping)")
    print(f"  To process : {len(to_process)}")

    if skipped:
        print(f"\n  Skipped (already processed files):")
        for raw_path, proc_path in skipped:
            print(f"    {os.path.basename(raw_path)}"
                  f" -> {os.path.basename(proc_path)}  [exists]")

    if not to_process:
        print(f"\n [INFO] All files already processed. Nothing new to process.")
        return

    load_models()

    print(f"\n{'=' * 60}")
    print(f"Processing {len(to_process)} File(s) for {mission_name.upper()}")
    print(f"{'=' * 60}")

    summary = []
    for i, (raw_path, proc_path) in enumerate(to_process, 1):
        print(f"\n File {i} / {len(to_process)}")
        result = process_file(raw_path, proc_path, config)
        summary.append({
            "file": os.path.basename(raw_path),
            "output": os.path.basename(proc_path),
            "rows": len(result) if result is not None else 0,
            "status": "done" if result is not None else "failed/skipped",
        })

    print(f"\n Complete for {mission_name.upper()}")
    print(f"\n Processed files : {len(to_process)}")
    for row in summary:
        print(f"  {row['file']} -> {row['output']}  ({row['rows']:,} rows, {row['status']})")
    print(f"\n Output dir : {processed_dir}")
    print()


if __name__ == "__main__":
    run_pipeline()
