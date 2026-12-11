"""Streaming source validation, disk-backed sorting, and immutable two-index publication."""
from collections import Counter
from contextlib import ExitStack
from decimal import Decimal
import gzip
import json
from pathlib import Path
import re
import resource
import sqlite3
import subprocess
import sys
import time
from radiotalk.client import BulkWriter, OpenSearchError
from radiotalk.common import ROOT, canonical, epoch_ns, file_hash, identity, iso_ns, load_json, write_json, parse_time
from radiotalk.context import windows

MAX_LINE_BYTES = 8 * 1024 * 1024


def inputs_for(paths, release="v1.0"):
    """Validate immutable inputs before any index creation; use sample source-line sidecars."""
    inputs = []
    for value in paths:
        path = Path(value).resolve()
        checksum = file_hash(path)
        sidecar = path.with_suffix(path.suffix + ".manifest.json")
        if sidecar.exists():
            manifest = load_json(sidecar)
            lines = path.with_suffix(path.suffix + ".lines.txt")
            if checksum != manifest["sample_sha256"] or path.stat().st_size != manifest["sample_bytes"]:
                raise ValueError(f"Sample checksum/size mismatch: {path}")
            if file_hash(lines) != manifest["source_lines_sha256"]:
                raise ValueError("Source-line provenance checksum mismatch")
            source_name = Path(manifest["source"]).name
            source_sha = manifest["source_sha256"]
            layout = "sample"
            coverage = [manifest["start_inclusive_utc"], manifest["end_exclusive_utc"]]
            expected_records = manifest["records"]
            manifest_sha = file_hash(sidecar)
        else:
            source_name, source_sha = path.name, checksum
            if source_name == "radiotalk.json.gz":
                layout = "full"
            elif re.fullmatch(r"20\d{2}_\d{1,2}\.json(?:l)?(?:\.gz)?", source_name):
                layout = "monthly"
            else:
                # Explicit caller-chosen local fixture/source; never infer a month.
                layout = "source"
            lines, coverage, expected_records, manifest_sha = None, None, None, None
        prefix = "monthly/" if source_name != "radiotalk.json.gz" else ""
        inputs.append({"path":str(path), "input_sha256":checksum, "input_bytes":path.stat().st_size,
                       "source_object_sha256":source_sha, "source_uri":path.as_uri() if layout=="source" else f"s3://radio-talk/{release}/{prefix}{source_name}",
                       "source_release":release, "layout":layout, "source_lines":str(lines) if lines else None,
                       "coverage":coverage, "expected_records":expected_records, "input_manifest_sha256":manifest_sha})
    if not inputs:
        raise ValueError("At least one input is required")
    if len({i["input_sha256"] for i in inputs}) != len(inputs):
        raise ValueError("Duplicate input object")
    if len({i["source_object_sha256"] for i in inputs}) != len(inputs):
        raise ValueError("Overlapping samples/source objects must not be combined")
    layouts = {i["layout"] for i in inputs}
    if "full" in layouts and len(inputs) != 1:
        raise ValueError("Full corpus cannot be mixed with other inputs")
    if "sample" in layouts and len(inputs) != 1:
        raise ValueError("Sample snapshots cannot be mixed with other source layouts")
    return sorted(inputs, key=lambda item:(item["source_object_sha256"],item["path"]))


def raw_records(source):
    """Bounded line reader. Gzip truncation/CRC/UTF-8/JSON errors fail the build."""
    path = Path(source["path"])
    opener = gzip.open if path.suffix == ".gz" else open
    with ExitStack() as stack:
        stream = stack.enter_context(opener(path, "rb"))
        provenance = stack.enter_context(open(source["source_lines"])) if source["source_lines"] else None
        line_number = previous_line = 0
        while line := stream.readline(MAX_LINE_BYTES+1):
            line_number += 1
            if len(line) > MAX_LINE_BYTES:
                raise ValueError(f"Source line exceeds {MAX_LINE_BYTES} byte safety limit: {line_number}")
            original_line = int(next(provenance)) if provenance else line_number
            if original_line <= previous_line:
                raise ValueError("Source provenance lines must be strictly increasing")
            previous_line = original_line
            try:
                decoded = line.decode("utf-8")
                record = json.loads(decoded, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
                precise = json.loads(decoded, parse_float=Decimal)
                if not isinstance(record, dict):
                    raise ValueError("Record is not an object")
            except (UnicodeError, ValueError) as exc:
                raise ValueError(f"Malformed source at original line {original_line}: {exc}") from exc
            yield original_line, record, precise
        if provenance and provenance.read():
            raise ValueError("Extra source provenance lines")
        if source["expected_records"] is not None and source["expected_records"] != line_number:
            raise ValueError("Input record count differs from sample manifest")


def normalize(record, precise, source, line, corpus_id, build_id):
    doc_id = identity([source["source_release"], source["source_object_sha256"], line])
    for field in ("content", "callsign"):
        if not isinstance(record.get(field), str) or (field == "callsign" and not record[field]):
            raise ValueError(f"Invalid required field {field}")
    start, end = epoch_ns(precise.get("segment_start_time")), epoch_ns(precise.get("segment_end_time"))
    if end < start:
        raise ValueError("End timestamp precedes start")
    flags = []
    full_id = record.get("audio_chunk_id")
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})/([^/]+)/(\d{2}_\d{2}_\d{2})/(\d+)", full_id or "") if isinstance(full_id, (str,type(None))) else None
    if match and match[2] == record["callsign"]:
        parent, suffix = full_id.rsplit("/", 1)[0], int(match[4])
    else:
        parent, suffix = "isolated:"+doc_id, 0
        flags.append("malformed_audio_chunk_id")
    doc = {"id":doc_id, "corpus_id":corpus_id, "build_id":build_id, "schema_version":"radiotalk-v1",
           "content":record["content"], "content_sha256":identity(record["content"]), "has_content":bool(record["content"].strip()),
           "callsign":record["callsign"], "segment_start_time":iso_ns(start), "segment_end_time":iso_ns(end),
           "parent_audio_id":parent, "source_release":source["source_release"], "source_object_sha256":source["source_object_sha256"],
           "source_uri":source["source_uri"], "source_line":line, "snippet_ordinal":suffix,
           "show_name_missing":record.get("show_name") is None, "original_record":record}
    for field in ("state", "city", "show_name", "audio_chunk_id", "speaker_id", "signature", "studio_or_telephone", "guessed_gender"):
        value = record.get(field)
        if value is not None:
            if not isinstance(value, str) or len(value.encode()) > 32000:
                raise ValueError(f"Invalid keyword {field}")
            doc[field] = value
    if "speaker_id" in doc:
        doc["speaker_scope_id"] = identity([source["source_object_sha256"], record["callsign"], parent, doc["speaker_id"]])
    if isinstance(record.get("mean_word_confidence"), (float,int)) and not isinstance(record["mean_word_confidence"],bool):
        doc["mean_word_confidence"] = record["mean_word_confidence"]
    edge = False
    if source["coverage"]:
        bounds = [parse_time(x) for x in source["coverage"]]
        edge = start < bounds[0]+122*10**9 or end > bounds[1]-122*10**9
        if not bounds[0] <= start < bounds[1]:
            raise ValueError("Sample member outside its declared source-selection interval")
    else:
        flags.append("unknown_selection_coverage")
    doc["quality_flags"] = flags
    doc["_sort"] = {"start":start, "end":end, "suffix":suffix, "edge":edge}
    return doc


class DiskSorter:
    """SQLite disk B-tree supplies bounded external ordering; no corpus-sized Python lists."""
    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            raise FileExistsError(f"Refusing to replace staging file {path}")
        self.connection = sqlite3.connect(self.path)
        self.connection.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE; PRAGMA cache_size=-32768;")
        self.connection.execute("CREATE TABLE records (corpus TEXT, source TEXT, callsign TEXT, parent TEXT, start INTEGER, end INTEGER, suffix INTEGER, line INTEGER, payload TEXT)")
        self.count = 0

    def add(self, doc):
        info = doc["_sort"]
        self.connection.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?)", (doc["corpus_id"],doc["source_object_sha256"],doc["callsign"],doc["parent_audio_id"],info["start"],info["end"],info["suffix"],doc["source_line"],canonical(doc)))
        self.count += 1
        if self.count % 5000 == 0:
            self.connection.commit()

    def records(self):
        self.connection.commit()
        self.connection.execute("CREATE INDEX ordered_records ON records (corpus,source,callsign,parent,start,end,suffix,line)")
        self.connection.commit()
        for row in self.connection.execute("SELECT payload FROM records INDEXED BY ordered_records ORDER BY corpus,source,callsign,parent,start,end,suffix,line"):
            yield json.loads(row[0])

    def close(self):
        self.connection.close()


def publish(client, names, aliases):
    actions = []
    for name, alias in zip(names, aliases):
        try:
            existing = client.request("GET", f"/_alias/{alias}")
        except OpenSearchError as exc:
            if exc.status != 404:
                raise
            existing = {}
        for old_name in existing:
            actions.append({"remove":{"index":old_name,"alias":alias}})
        actions.append({"add":{"index":name,"alias":alias}})
    client.request("POST", "/_aliases", {"actions":actions})


def ingest(client, paths, corpus_id, *, work_dir, release="v1.0", resume=False, bulk_actions=500, expected_build_hash=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", corpus_id):
        raise ValueError("corpus_id must be a lowercase index-safe identifier")
    if "monthly_collection" in client.config:
        raise ValueError("A monthly collection profile is for searches only")
    started = time.perf_counter()
    version = client.version()
    sources = inputs_for(paths, release)
    policy = load_json(ROOT / client.config["policies"]["context"])
    query_policy = load_json(ROOT / client.config["policies"]["query"])
    mappings = [load_json(ROOT / f"config/opensearch/{name}.json") for name in ("radiotalk_snippets","radiotalk_context")]
    code_hash = identity({name:file_hash(ROOT/"radiotalk_processing/src/radiotalk"/name) for name in ("common.py","client.py","context.py","ingest.py")})
    spec = {"corpus_id":corpus_id, "inputs":sources, "policy":policy, "query_policy":query_policy, "mappings":mappings,
            "engine":version["version"], "index_settings":client.config["index_settings"], "code_hash":code_hash}
    build_hash = identity(spec)
    if expected_build_hash is not None and build_hash != expected_build_hash:
        raise ValueError("Build identity changed. Retry with the original checkout, inputs and settings.")
    build_id = build_hash[:16]
    aliases = [client.config["indexes"][key] for key in ("snippets_alias","context_alias")]
    names = [client.config["indexes"]["physical_name_pattern"].format(alias=a,corpus_id=corpus_id,build_id=build_id) for a in aliases]
    if len(set(names+aliases)) != 4 or any(not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", n) for n in names+aliases):
        raise ValueError("Distinct valid physical names and aliases are required")
    work = Path(work_dir) / build_id
    work.mkdir(parents=True, exist_ok=True)
    report_path = work / "build.json"
    if report_path.exists() and load_json(report_path).get("status") in ("complete", "ready", "publication_failed"):
        report = load_json(report_path)
        for name, expected in zip(names,[report["indexed_snippets"],report["indexed_contexts"]]):
            mapping = client.request("GET", f"/{name}/_mapping")[name]
            settings = client.request("GET", f"/{name}/_settings")[name]["settings"]["index"]
            count = client.request("GET",f"/{name}/_count")
            if (mapping["mappings"]["_meta"].get("build_hash") != build_hash
                or settings["uuid"] != report["index_uuids"][name]
                or (report["status"] == "complete" and str(settings.get("blocks",{}).get("write",False)).lower() != "true")
                or count.get("_shards",{}).get("failed",0) or count["count"] != expected):
                raise ValueError("Existing build failed identity/count validation")
        for name in names:
            client.request("PUT",f"/{name}/_settings",{"index.blocks.write":True})
        publish(client,names,aliases)
        report.update(status="complete")
        write_json(report_path,report)
        return {**report,"reused":True}
    for name, mapping in zip(names,mappings):
        if client.exists(name):
            meta = client.request("GET",f"/{name}/_mapping")[name]["mappings"]["_meta"]
            if not resume or meta.get("build_hash") != build_hash:
                raise ValueError(f"Existing index {name}; --resume is allowed only for this exact unpublished build")
            blocks = client.request("GET",f"/{name}/_settings")[name]["settings"]["index"].get("blocks",{})
            if str(blocks.get("write",False)).lower() == "true":
                raise ValueError("Cannot resume an immutable published index")
        else:
            body = json.loads(canonical(mapping))
            body["settings"].update(client.config["index_settings"])
            body["settings"]["refresh_interval"] = "-1"
            body["mappings"]["_meta"].update(build_hash=build_hash, corpus_id=corpus_id, build_id=build_id,
                input_manifest_sha256=sources[0]["input_manifest_sha256"] if len(sources)==1 else identity(sources),
                query_policy_sha256=identity(query_policy),context_policy_sha256=identity(policy),
                mapping_sha256=identity(mapping),engine_version=version["version"]["number"],lucene_version=version["version"]["lucene_version"],
                selection_coverage=sources[0]["coverage"] if len(sources)==1 else None)
            client.request("PUT",f"/{name}",body)
    try:
        commit = subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(["git","status","--porcelain"],cwd=ROOT,text=True))
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = None, None
    report = {"status":"running","build_id":build_id,"build_hash":build_hash,"corpus_id":corpus_id,
              "physical_indexes":names,"aliases":aliases,"source_inputs":sources,"engine":version["version"],
              "policy_sha256":identity(policy),"query_policy_sha256":identity(query_policy),"mapping_sha256":[identity(m) for m in mappings],"code_hash":code_hash,"code_commit":commit,
              "code_worktree_dirty":dirty}
    write_json(report_path,report)
    staging = work / "sort.sqlite"
    if staging.exists():
        if not resume:
            raise FileExistsError("Staging exists; use --resume to rebuild this unpublished attempt")
        staging.unlink()  # only the exact matching build's disposable scratch file
    sorter = DiskSorter(staging)
    quarantined, break_counts = 0, Counter()
    try:
        with (work / "quarantine.jsonl").open("w") as quarantine:
            for source in sources:
                count = 0
                for line,record,precise in raw_records(source):
                    try:
                        doc = normalize(record,precise,source,line,corpus_id,build_id)
                    except (ValueError,TypeError,UnicodeError) as exc:
                        quarantine.write(canonical({"source_uri":source["source_uri"],"source_line":line,"reason":str(exc)})+"\n")
                        quarantined += 1
                        continue
                    sorter.add(doc)
                    count += 1
                    if count % 50000 == 0:
                        print(f"Validated/staged {count:,} records from {Path(source['path']).name}",flush=True)
        if quarantined:
            raise ValueError(f"{quarantined} quarantined records; refusing publication. Inspect {work/'quarantine.jsonl'}")
        validated_at = time.perf_counter()
        snippets = contexts = 0
        writer = BulkWriter(client,max_actions=bulk_actions)
        for context,members in windows(sorter.records(),policy):
            if contexts % 5000 == 0:
                print(f"Bulk indexing: {snippets:,} snippets, {contexts:,} contexts",flush=True)
            if members[0]["_sort"]["suffix"] != 0:
                context["quality_flags"].append("initial_suffix_nonzero")
            break_counts[context["break_after"]] += 1
            writer.add(names[1],context)
            for doc in members:
                source_doc = {k:v for k,v in doc.items() if k != "_sort"}
                source_doc["context_id"] = context["id"]
                writer.add(names[0],source_doc)
                snippets += 1
            contexts += 1
        writer.flush()
        for name in names:
            client.request("PUT",f"/{name}/_settings",{"index":{"refresh_interval":"1s"}})
            client.request("POST",f"/{name}/_refresh")
        for name,expected in zip(names,[snippets,contexts]):
            response = client.request("GET",f"/{name}/_count")
            if response.get("_shards",{}).get("failed",0) or response["count"] != expected:
                raise ValueError("Indexed document count mismatch or shard failure")
        stats = client.request("GET",f"/{','.join(names)}/_stats/store,docs")
        uuids = {name:client.request("GET",f"/{name}/_settings")[name]["settings"]["index"]["uuid"] for name in names}
        report.update(status="ready", indexed_snippets=snippets,indexed_contexts=contexts,quarantined=quarantined,
                      break_after_counts=dict(break_counts),elapsed_seconds=time.perf_counter()-started,
                      validate_stage_seconds=validated_at-started,stage_bytes=staging.stat().st_size,
                      ingest_process_max_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform=="darwin" else 1024),
                      index_sizes_bytes={name:stats["indices"][name]["primaries"]["store"]["size_in_bytes"] for name in names},
                      index_uuids=uuids)
        write_json(report_path,report)
        for name in names:
            client.request("POST",f"/{name}/_flush")
            client.request("PUT",f"/{name}/_settings",{"index.blocks.write":True})
        publish(client,names,aliases)
        final_stats=client.request("GET",f"/{','.join(names)}/_stats/store,docs")
        report.update(status="complete",elapsed_seconds=time.perf_counter()-started,
                      index_sizes_bytes={name:final_stats["indices"][name]["primaries"]["store"]["size_in_bytes"] for name in names},
                      ingest_process_max_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform=="darwin" else 1024))
        write_json(report_path,report)
        return report
    except BaseException as exc:
        report.update(status="publication_failed" if report["status"] in ("ready","complete") else "failed",quarantined=quarantined,error=str(exc),elapsed_seconds=time.perf_counter()-started)
        write_json(report_path,report)
        raise
    finally:
        sorter.close()
