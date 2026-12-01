"""Admin-only import of pinned, portable governance outputs."""
import json
from pathlib import Path

from ..contracts import ArtifactRef
from ..governance.config import canonical
from ..storage.cleaned import CleanedDataset
from ..storage.tasks import TaskStore, file_digest


class AnalysisSources:
    def __init__(self, catalog):
        self.store = TaskStore(catalog)

    def _initialize(self, conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS analysis_sources (
            version TEXT PRIMARY KEY, value TEXT NOT NULL)""")

    def register(self, manifest, reference, quality_report):
        reference = json.loads(Path(reference).read_text(encoding="utf-8"))
        ref = ArtifactRef.model_validate(reference.get("ref", reference))
        task_id = reference.get("producer_task_id", ref.artifact_id.removesuffix(".cleaned"))
        dataset = CleanedDataset(manifest, expected_ref=ref, expected_task_id=task_id)
        dataset.verify()
        report_path = Path(quality_report).resolve()
        quality = json.loads(report_path.read_text(encoding="utf-8"))
        archived = "producer_implementation_sha256" in quality
        quality_configuration = (quality.get("splits", {}).get("configuration") if archived else quality.get("configuration"))
        expected_configuration = dataset.config.split.model_dump(mode="json") if archived else dataset.summary["configuration"]
        quality_splits = quality.get("splits", {}).get("counts") if archived else quality.get("after", {}).get("splits")
        if (quality.get("task_id") != task_id or quality.get("cleaned_ref") != ref.model_dump()
            or quality.get("input_ref") != dataset.summary["input_ref"]
            or quality.get("config_refs") != dataset.summary["config_refs"]
            or quality_configuration != expected_configuration
            or quality_splits != dataset.summary["splits"]):
            raise ValueError("评估报告与清洗数据、时间分区或版本不一致。")
        if archived:
            if (quality.get("status") != "succeeded"
                or quality["producer_implementation_sha256"] != dataset.summary.get("implementation_sha256")
                or {name: value.get("output") for name, value in quality.get("data_counts", {}).items()} != dataset.summary["rows"]
                or set(quality.get("metrics", {})) != {"Accurate", "Complete", "Consistent", "Unique", "Up-to-date"}
                or any(not isinstance(value.get("after"), (int, float)) or not 0 <= value["after"] <= 100
                       for value in quality["metrics"].values())):
                raise ValueError("归档验收摘要不完整，或与清洗版本的生产记录不一致。")
        if not dataset.summary["usable_for_training"]:
            raise ValueError("数据未标记为可用于训练。")
        # Consume every partition to check counts before registration.
        for table in ("users", "movies"):
            for _ in dataset.entities(table):
                pass
        for split in ("train", "validation", "test"):
            for _ in dataset.ratings(split):
                pass
        value = {"dataset_ref": ref.model_dump(), "producer_task_id": task_id,
                 "manifest_path": str(Path(manifest).resolve()),
                 "quality_path": str(report_path), "quality_sha256": file_digest(report_path),
                 "manifest_sha256": file_digest(manifest),
                 "quality_evidence_kind": "archived_verification_summary" if archived else "full_quality_report",
                 "development_only": dataset.summary.get("execution_backend") == "local-streaming-replay",
                 "rows": dataset.summary["rows"], "splits": dataset.summary["splits"],
                 "config_refs": dataset.summary["config_refs"],
                 "time_boundaries": dataset.config.split.model_dump(mode="json")}
        with self.store.connect() as conn:
            self._initialize(conn)
            conn.execute("INSERT INTO analysis_sources VALUES (?,?) ON CONFLICT(version) DO UPDATE SET value=excluded.value",
                         (ref.version, canonical(value)))
        return self.public(value)

    @staticmethod
    def public(value):
        return {key: value[key] for key in ("dataset_ref", "producer_task_id", "rows", "splits", "config_refs", "time_boundaries", "quality_sha256")} | {
            "quality_evidence_kind": value.get("quality_evidence_kind", "full_quality_report"),
            "development_only": value.get("development_only", False)}

    def list(self):
        with self.store.connect() as conn:
            self._initialize(conn)
            return [self.public(json.loads(row[0])) for row in conn.execute("SELECT value FROM analysis_sources ORDER BY version")]

    def get(self, ref):
        with self.store.connect() as conn:
            self._initialize(conn)
            row = conn.execute("SELECT value FROM analysis_sources WHERE version=?", (ref.version,)).fetchone()
        if not row:
            raise ValueError("数据不可用：请先导入迭代一清洗数据及匹配的评估报告。")
        value = json.loads(row[0])
        if value["dataset_ref"] != ref.model_dump():
            raise ValueError("清洗产物 ID 与版本不一致。")
        for path_key, hash_key in (("manifest_path", "manifest_sha256"), ("quality_path", "quality_sha256")):
            path = Path(value[path_key])
            if not path.is_file() or file_digest(path) != value[hash_key]:
                raise ValueError("数据不可用：已登记清单或评估报告缺失或被改写。")
        return value
