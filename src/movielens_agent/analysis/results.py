"""Only read checksummed, session-scoped, published analysis bundles."""
import json
import math
from pathlib import Path

import joblib
import numpy as np

from ..storage.tasks import file_digest
from ..tools.registry import ToolRejected


class AnalysisResult:
    def __init__(self, store, task_id, session_id):
        task = store.get(task_id, session_id)
        artifacts = [a for a in task["artifacts"] if a["kind"] == "analysis_bundle"]
        if task["status"] != "succeeded" or len(artifacts) != 1:
            raise ToolRejected("ANALYSIS_NOT_READY", "分析尚未完成，或当前任务不是迭代二分析任务。")
        self.artifact = artifacts[0]
        self.files = {file["name"]: file for file in self.artifact["files"]}
        self.report = self.json("report.json")

    def path(self, name):
        file = self.files[name]
        path = Path(file["path"])
        if not path.is_file() or path.stat().st_size != file["size_bytes"] or file_digest(path) != file["sha256"]:
            raise ToolRejected("ARTIFACT_INVALID", "分析产物缺失或摘要不一致，不能返回结果。")
        return path

    def json(self, name):
        return json.loads(self.path(name).read_text(encoding="utf-8"))

    def rows(self):
        with self.path("users.jsonl").open(encoding="utf-8") as stream:
            return [json.loads(line) for line in stream]

    def predict(self, algorithm, user, movie):
        if algorithm not in self.report["classification"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未训练所选分类器，请先运行该算法。")
        features = joblib.load(self.path("features.joblib"))
        if user not in features.users or movie not in features.movies:
            raise ToolRejected("UNKNOWN_ID", "用户或电影 ID 不存在，无法预测。")
        count = features.user_stats.get(user, [0])[0]
        model = joblib.load(self.path(algorithm + ".joblib"))
        matrix = np.asarray([features.row(user, movie)], dtype=np.float32)
        score = float(model.predict_proba(matrix)[0, list(model.classes_).index(1)] if algorithm == "decision_tree"
                      else model.decision_function(matrix)[0])
        result = {"algorithm": algorithm, "user_id": user, "movie_id": movie,
                  "prediction": int(model.predict(matrix)[0]), "score": score,
                  "score_kind": self.report["classification"][algorithm]["score_kind"],
                  "training_events": count, "history_insufficient": count < self.report["configuration"]["min_history"],
                  "applicability": "预测发生评分条件下的高分标签，画像冻结于训练截止时间；历史不足时可靠性有限。",
                  "model_ref": self.artifact["ref"], "training_cutoff": self.report["time_boundaries"]["train_end"],
                  "parameters": self.report["classification"][algorithm]["parameters"],
                  "resource_usage": {"fit_seconds": self.report["classification"][algorithm]["fit_seconds"],
                                     "test_seconds": self.report["classification"][algorithm].get("test_seconds"),
                                     "model_file_bytes": self.files[algorithm + ".joblib"]["size_bytes"]},
                  "evaluation": self.report["classification"][algorithm], "dataset_ref": self.report["dataset_ref"]}
        return result

    def visualization(self, algorithm, offset=0, limit=10000):
        if algorithm not in self.report["reduction"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "该任务没有所选降维结果，不能生成二维图。")
        comparator = self.report["configuration"].get("comparison_clusterer", "kmeans")
        rows = self.rows()
        items = []
        for row in rows[offset:offset + limit]:
            coordinates = row["coordinates"].get(algorithm)
            if (not coordinates or len(coordinates) != self.report["reduction"][algorithm]["dimensions"]
                or len(coordinates) < 2 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in coordinates)):
                raise ToolRejected("ARTIFACT_INVALID", "已发布坐标无效，不能绘制二维图。")
            items.append({"user_id": row["user_id"], "coordinates": coordinates,
                          "original_clusters": {comparator: row["clusters"][comparator]},
                          "reduced_clusters": {comparator: row["reduced_clusters"][algorithm][comparator]},
                          "training_events": row["training_events"]})
        return {"algorithm": algorithm, "items": items, "total": len(rows), "offset": offset,
                "has_more": offset + len(items) < len(rows), "model_ref": self.artifact["ref"],
                "dataset_ref": self.report["dataset_ref"], "comparison_clusterer": comparator,
                "original_dimensions": self.report["reduction"][algorithm]["original_dimensions"],
                "dimensions": self.report["reduction"][algorithm]["dimensions"]}
