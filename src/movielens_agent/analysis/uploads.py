"""Attach verified cleaned data from the workbench or a portable ZIP."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4
import zipfile

from ..contracts import ArtifactRef
from ..storage.cleaned import CleanedDataset
from ..storage.tasks import file_digest
from .sources import AnalysisSources

TABLE_FILES = {name + ".jsonl" for name in ("users", "movies", "ratings")}
PACKAGE_FILES = TABLE_FILES | {"dataset-manifest.json", "quality.json"}
MAX_UPLOAD = 128 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024


class DataPrerequisiteError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def attachment_state(store, session_id, value=None):
    with store.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS analysis_attachments (session_id TEXT PRIMARY KEY, value TEXT NOT NULL)")
        if value is not None:
            conn.execute("INSERT INTO analysis_attachments VALUES (?,?) ON CONFLICT(session_id) DO UPDATE SET value=excluded.value",
                         (session_id, json.dumps(value, ensure_ascii=False)))
            return value
        row = conn.execute("SELECT value FROM analysis_attachments WHERE session_id=?", (session_id,)).fetchone()
    return json.loads(row[0]) if row else None


def attach_source(store, session_id, ref):
    sources = AnalysisSources(store.path)
    try:
        source = sources.get(ref)
    except ValueError:
        # Only resolve producer paths from an owned, successfully published task.
        producer = ref.artifact_id.removesuffix(".cleaned")
        try:
            task = store.get(producer, session_id)
        except KeyError:
            mismatch = any(item["dataset_ref"]["artifact_id"] == ref.artifact_id for item in sources.list())
            raise DataPrerequisiteError("DATA_VERSION_MISMATCH" if mismatch else "DATA_UNAVAILABLE",
                "清洗数据版本不一致，无法开始分析。" if mismatch else "前置清洗数据缺失，无法开始分析。") from None
        if task["status"] != "succeeded" or not any(
            item["kind"] == "cleaned_dataset" and item["ref"] == ref.model_dump()
            for item in task["artifacts"]
        ):
            raise ValueError("请选择已完成的清洗结果。")
        files = {file["name"]: file for item in task["artifacts"] for file in item["files"]}
        for name in ("dataset-manifest.json", "quality.json"):
            if name not in files or file_digest(files[name]["path"]) != files[name]["sha256"]:
                raise ValueError("清洗清单或评估报告缺失、内容发生变化。")
        manifest = files["dataset-manifest.json"]["path"]
        sources.register(manifest, manifest, files["quality.json"]["path"])
        source = sources.get(ref)
    CleanedDataset(source["manifest_path"], expected_ref=ref,
                   expected_task_id=source["producer_task_id"]).verify()
    return sources.public(source)


def import_zip(archive, store, session_id):
    sources = AnalysisSources(store.path)
    try:
        with zipfile.ZipFile(archive) as package:
            names = package.namelist()
            missing = TABLE_FILES - set(names)
            if missing:
                raise DataPrerequisiteError("DATA_MISSING", "清洗数据不完整：缺少 " + "、".join(sorted(missing)) + "。请补齐同一版本的数据后重试；未启动算法。")
            if (len(names) != len(set(names)) or set(names) not in (TABLE_FILES, PACKAGE_FILES)
                or any(info.flag_bits & 1 for info in package.infolist())
                or sum(info.file_size for info in package.infolist()) > MAX_EXPANDED):
                raise ValueError("请上传三张清洗 JSONL，或包含清单和质量报告的完整 ZIP；文件直接放在压缩包根目录。")
            identities = {}
            for name in sorted(TABLE_FILES):
                checksum, size = hashlib.sha256(), 0
                with package.open(name) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        size += len(block)
                        if size > MAX_EXPANDED:
                            raise ValueError("解压后的数据超过大小限制。")
                        checksum.update(block)
                identities[name] = {"size_bytes": size, "sha256": checksum.hexdigest()}
            if set(names) == TABLE_FILES:
                for item in sources.list():
                    source = sources.get(ArtifactRef.model_validate(item["dataset_ref"]))
                    manifest = json.loads(Path(source["manifest_path"]).read_text(encoding="utf-8"))
                    expected = {file["name"]: {key: file[key] for key in ("size_bytes", "sha256")}
                                for file in manifest["files"]}
                    if identities == expected:
                        return attach_source(store, session_id, ArtifactRef.model_validate(item["dataset_ref"]))
                raise DataPrerequisiteError("DATA_VERSION_MISMATCH", "清洗数据与已登记版本不一致。请提供同一版本的三表、dataset-manifest.json 和 quality.json；未启动算法。")
            root = Path(store.path).resolve().parent / "uploads"
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="checking-", dir=root) as temporary:
                directory = Path(temporary)
                # Copy only exact allowlisted basenames; ZIP paths are never executed or extracted.
                for name in sorted(PACKAGE_FILES):
                    if name.endswith(".json") and package.getinfo(name).file_size > 16 * 1024 * 1024:
                        raise ValueError("清单或质量报告过大。")
                    with package.open(name) as reader, (directory / name).open("xb") as writer:
                        shutil.copyfileobj(reader, writer, 1024 * 1024)
                manifest = directory / "dataset-manifest.json"
                temporary_catalog = directory / "verification.sqlite3"
                AnalysisSources(temporary_catalog).register(manifest, manifest, directory / "quality.json")
                destination = root / uuid4().hex
                destination.mkdir()
                try:
                    for name in PACKAGE_FILES:
                        (directory / name).replace(destination / name)
                    manifest = destination / "dataset-manifest.json"
                    return sources.register(manifest, manifest, destination / "quality.json")
                except Exception:
                    shutil.rmtree(destination)
                    raise
    except (zipfile.BadZipFile, RuntimeError, KeyError, json.JSONDecodeError) as error:
        raise ValueError("无法读取有效的清洗数据 ZIP，请检查压缩包是否完整。") from error
