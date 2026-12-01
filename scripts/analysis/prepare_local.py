"""Replay the existing governance functions locally on real raw data.

This is a portable verification path, not a claim that Hadoop ran. It writes a
new version and never replaces the pinned iteration-one Hadoop handoff.
"""
import argparse
import base64
from contextlib import redirect_stdout
import heapq
from itertools import chain, islice
import json
from pathlib import Path
import sys
from uuid import uuid4
import zipfile

from movielens_agent.cli import save_profile
from movielens_agent.contracts import DatasetManifest
from movielens_agent.governance import streaming as mr
from movielens_agent.governance.config import GovernanceConfig, canonical
from movielens_agent.governance.report import limitations
from movielens_agent.workflows.governance import make_artifact


def lines(*paths):
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            yield from stream


def external_sort(path, work):
    chunks = []
    with path.open(encoding="utf-8") as stream:
        while batch := list(islice(stream, 30000)):
            target = work / f"sort-{len(chunks)}.txt"
            target.write_text("".join(sorted(batch)), encoding="utf-8")
            chunks.append(target)
    streams = [path.open(encoding="utf-8") for path in chunks]
    try:
        yield from heapq.merge(*streams)
    finally:
        for stream in streams:
            stream.close()
        for path in chunks:
            path.unlink()


def job(rows, name, work, config, mode="score", parents=None, raw_parents=None):
    print(name, flush=True)
    mapped, reduced = work / (name + "-map.jsonl"), work / (name + ".jsonl")
    with mapped.open("w", encoding="utf-8") as stream, redirect_stdout(stream):
        mr.map_rows(rows, config, parents or {}, raw_parents or {}, mode)
    ordered = external_sort(mapped, work)
    try:
        with reduced.open("w", encoding="utf-8") as stream, redirect_stdout(stream):
            mr.reduce_rows(ordered, mode, config)
    finally:
        ordered.close()
        mapped.unlink()
    return reduced


def index(path):
    result = {"users": {}, "movies": {}}
    for line in lines(path):
        row = json.loads(line)
        if row["kind"] == "parent":
            result[row["table"]][str(row["id"])] = {"conflict": row["conflict"]}
    return result


def aggregate(paths, name, work, config):
    mapped, result = work / (name + "-counts.jsonl"), work / (name + ".json")
    with mapped.open("w", encoding="utf-8") as stream, redirect_stdout(stream):
        mr.aggregate_map(lines(*paths), config)
    with result.open("w", encoding="utf-8") as stream, redirect_stdout(stream):
        mr.aggregate_reduce(lines(mapped), config)
    return json.loads(result.read_text(encoding="utf-8"))


def envelopes(directory, tables, ref):
    for table in tables:
        offset = 0
        with (directory / (table + ".dat")).open("rb") as stream:
            for number, raw in enumerate(stream, 1):
                yield mr.encode({"kind": "raw", "table": table, "raw_b64": base64.b64encode(raw).decode(),
                    "source_ref": {"file_name": table + ".dat", "byte_offset": offset, "line": number, "dataset_ref": ref}})
                offset += len(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    raw, work, published = root / "raw", root / "work", root / "published"
    for path in (raw, work, published):
        path.mkdir()
    with zipfile.ZipFile(args.zip) as archive:
        for name in ("users.dat", "movies.dat", "ratings.dat"):
            (raw / name).write_bytes(archive.read("ml-1m/" + name))
    profile = save_profile(raw, root / "profile", root / "catalog.sqlite3")
    ref = profile["dataset_ref"]
    configuration = GovernanceConfig.read(Path("configs/governance/default.json"))
    config = configuration.model_dump(mode="json")
    parents = job(envelopes(raw, ("users", "movies"), ref), "before-parents", work, config)
    ratings = job(envelopes(raw, ("ratings",), ref), "before-ratings", work, config, parents=index(parents))
    before = aggregate([parents, ratings], "before", work, config)
    cleaned_parents = job(envelopes(raw, ("users", "movies"), ref), "clean-parents", work, config, mode="clean")
    cleaned_ratings = job(envelopes(raw, ("ratings",), ref), "clean-ratings", work, config,
                          mode="clean", parents=index(cleaned_parents), raw_parents=index(parents))
    clean_scores = job(lines(cleaned_parents, cleaned_ratings), "after-scores", work, config, parents=index(cleaned_parents))
    after = aggregate([clean_scores, cleaned_parents, cleaned_ratings], "after", work, config)
    streams = {table: (published / (table + ".jsonl")).open("w", encoding="utf-8") for table in ("users", "movies", "ratings")}
    counts = dict.fromkeys(streams, 0)
    try:
        for line in lines(cleaned_parents, cleaned_ratings):
            row = json.loads(line)
            if row["kind"] == "record":
                streams[row["table"]].write(canonical(row["data"] | {"source_ref": row["source_ref"]}) + "\n")
                counts[row["table"]] += 1
    finally:
        for stream in streams.values():
            stream.close()
    for table in counts:
        disp = after["dispositions"][table]
        if (counts[table] != after["tables"][table]["rows"] or before["tables"][table]["rows"] !=
            counts[table] + disp.get("deduplicated", 0) + disp.get("quarantined", 0)):
            raise ValueError("Row conservation failed.")
    task_id = "local-replay-" + uuid4().hex
    summary = {"input_ref": ref, "config_refs": configuration.refs(), "configuration": config,
               "format": "jsonl", "encoding": "utf-8", "rows": counts, "splits": after["splits"],
               "split_materialization": "filter-by-timestamp", "usable_for_training": all(counts.values()),
               "execution_backend": "local-streaming-replay"}
    artifact = make_artifact(task_id, "cleaned", "cleaned_dataset", [published / (t + ".jsonl") for t in streams], summary)
    quality = {"schema_version": "1", "task_id": task_id, "input_ref": ref, "cleaned_ref": artifact["ref"],
               "config_refs": configuration.refs(), "configuration": config, "before": before, "after": after,
               "execution_backend": "local-streaming-replay", "limitations": limitations(configuration)}
    for name, value in (("dataset-manifest.json", artifact), ("quality.json", quality),
                        ("reference.json", {"ref": artifact["ref"], "producer_task_id": task_id})):
        (published / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rows": counts, "splits": after["splits"], "ref": artifact["ref"],
                      "execution_backend": "local-streaming-replay"}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
