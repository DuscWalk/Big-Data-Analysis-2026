"""Import a data-only archive using independently pinned handoff evidence.

Rebuild a portable manifest only if its CONTENT identity exactly matches the
committed original reference. Never invent an original quality.json: use the
actual archived verification summary and retain that evidence scope.
"""
import argparse
import json
from pathlib import Path
import zipfile

from movielens_agent.analysis.sources import AnalysisSources
from movielens_agent.governance.config import GovernanceConfig
from movielens_agent.storage.tasks import file_digest
from movielens_agent.workflows.governance import make_artifact


def prepare(archive, output, reference_path, evidence_path, configuration_path):
    reference = json.loads(Path(reference_path).read_text(encoding="utf-8"))
    evidence = json.loads(Path(evidence_path).read_text(encoding="utf-8"))
    config = GovernanceConfig.read(Path(configuration_path))
    if (config.refs() != reference["config_refs"] or config.split.model_dump(mode="json") != reference["time_boundaries"]
        or evidence["task_id"] != reference["producer_task_id"] or evidence["cleaned_ref"] != reference["ref"]):
        raise ValueError("固定数据引用、治理配置与验收摘要不一致。")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as source:
        expected = {file["name"]: file for file in reference["files"]}
        if sorted(source.namelist()) != sorted(expected):
            raise ValueError("此入口只接受恰好包含三张清洗 JSONL 的压缩包。")
        for name, pinned in expected.items():
            if name not in ("users.jsonl", "movies.jsonl", "ratings.jsonl"):
                raise ValueError("固定引用包含非预期文件名。")
            if source.getinfo(name).file_size != pinned["size_bytes"]:
                raise ValueError("压缩包文件大小与固定交接版本不同：" + name)
            target = output / name
            with source.open(name) as reader, target.open("xb") as writer:
                for block in iter(lambda: reader.read(1024 * 1024), b""):
                    writer.write(block)
            if target.stat().st_size != pinned["size_bytes"] or file_digest(target) != pinned["sha256"]:
                raise ValueError("压缩包数据与固定交接版本不同：" + name)
    task_id = reference["producer_task_id"]
    summary = {"input_ref": reference["input_ref"], "config_refs": reference["config_refs"],
        "configuration": config.model_dump(mode="json"), "encoding": "utf-8", "format": "jsonl",
        "rows": reference["rows"], "splits": reference["splits"], "split_materialization": "filter-by-timestamp",
        "hdfs_directory": "/movielens/tasks/" + task_id + "/dataset",
        "implementation_sha256": evidence["producer_implementation_sha256"], "usable_for_training": True}
    manifest = make_artifact(task_id, "cleaned", "cleaned_dataset",
        [output / (name + ".jsonl") for name in ("users", "movies", "ratings")], summary)
    if manifest["ref"] != reference["ref"]:
        raise ValueError("恢复的可移植清单未匹配原内容版本；需要原清单，不能猜测元数据。")
    path = output / "dataset-manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=Path("var/catalog.sqlite3"))
    parser.add_argument("--reference", type=Path, default=Path("docs/iterations/01-governance/handoff/dataset-reference.json"))
    parser.add_argument("--verification", type=Path, default=Path("docs/iterations/01-governance/reports/2026-09-25-Agent联调实测.json"))
    parser.add_argument("--config", type=Path, default=Path("configs/governance/default.json"))
    args = parser.parse_args()
    manifest = prepare(args.zip, args.output, args.reference, args.verification, args.config)
    result = AnalysisSources(args.catalog).register(manifest, args.reference, args.verification)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
