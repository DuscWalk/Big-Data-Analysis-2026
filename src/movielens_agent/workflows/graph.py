"""Durable iteration-three graph workflow and atomic publication."""
import hashlib
from pathlib import Path

from ..analysis.results import AnalysisResult
from ..analysis.sources import AnalysisSources
from ..contracts import ArtifactRef
from ..graph.config import GraphConfig
from ..graph.engine import run_graph, save_json
from ..storage.cleaned import CleanedDataset
from .governance import make_artifact


def implementation_digest():
    root = Path(__file__).resolve().parents[1]
    paths = sorted((root / "graph").glob("*.py")) + [Path(__file__), root / "tools" / "graph.py"]
    checksum = hashlib.sha256()
    for path in paths:
        checksum.update(path.name.encode())
        checksum.update(path.read_bytes())
    return checksum.hexdigest()


def render_report(report):
    lines = ["# 迭代三知识图谱分析报告", "", f"- 数据版本：`{report['dataset_ref']['version']}`",
             f"- 训练截止：`{report['training_cutoff']}`", f"- 用户节点：{report['fact_graph']['nodes']['users']}",
             f"- 电影节点：{report['fact_graph']['nodes']['movies']}", f"- 类型节点：{report['fact_graph']['nodes']['genres']}",
             f"- 训练评分边：{report['fact_graph']['edges']['ratings']}", "", "## 推荐评价（验证分区）", "",
             "| 算法 | Precision@K | Recall@K | NDCG@K | 用户数 |", "| --- | ---: | ---: | ---: | ---: |"]
    for name, value in report["recommendation"].items():
        lines.append(f"| {name.upper()} | {value['precision_at_k']:.6f} | {value['recall_at_k']:.6f} | {value['ndcg_at_k']:.6f} | {value['users']} |")
    lines += ["", "最终测试分区在算法与参数固定后读取。", "",
              "| 算法 | Test Precision@K | Test Recall@K | Test NDCG@K | 用户数 |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for name, value in report["recommendation"].items():
        test = value["test"]
        lines.append(f"| {name.upper()} | {test['precision_at_k']:.6f} | {test['recall_at_k']:.6f} | {test['ndcg_at_k']:.6f} | {test['users']} |")
    lines += ["", "## 社区发现", ""]
    for name, value in report["community"].items():
        score = value.get("modularity", value.get("modularity_on_user_projection"))
        lines.append(f"- {name}：{value['communities']} 个社区，用户相似图模块度 {score:.6f}。")
    lines += ["", "## 链接分析", "", "- PageRank：电影相似图全局结构中心性。",
              "- Topic-Sensitive PageRank：以电影类型节点事实作为个性化重启分布。", "", "## 局限", ""]
    lines += ["- " + value for value in report["limitations"]]
    return "\n".join(lines) + "\n"


class GraphWorkflow:
    def __init__(self, store, run_root):
        self.store, self.root = store, Path(run_root).resolve()

    def __call__(self, task):
        payload, task_id = task["payload"], task["task_id"]
        if payload["implementation_sha256"] != implementation_digest():
            raise ValueError("迭代三代码已变化，请重新提交任务。")
        ref = ArtifactRef.model_validate(payload["dataset_ref"])
        source = AnalysisSources(self.store.path).get(ref)
        if source["quality_sha256"] != payload["quality_sha256"]:
            raise ValueError("清洗质量证据版本已变化。")
        dataset = CleanedDataset(source["manifest_path"], expected_ref=ref,
                                 expected_task_id=source["producer_task_id"])
        iteration2_ref = None
        if payload.get("analysis_task_id"):
            analysis = AnalysisResult(self.store, payload["analysis_task_id"], task["session_id"])
            if analysis.report["dataset_ref"] != payload["dataset_ref"]:
                raise ValueError("迭代二产物与迭代三数据版本不一致。")
            iteration2_ref = analysis.artifact["ref"]
        directory = self.root / task_id / "published"
        directory.mkdir(parents=True, exist_ok=False)
        sequence = None

        def progress(stage, message):
            nonlocal sequence
            if sequence is not None:
                self.store.end_stage(task_id, sequence)
            sequence = self.store.start_stage(task_id, stage, directory.parent / "graph.log")
            self.store.update_progress(task_id, sequence, message=message)

        try:
            report = run_graph(dataset, GraphConfig.model_validate(payload["graph_config"]), directory,
                               progress, iteration2_ref)
            progress("graph.publish", "核对图模型、社区、排名和报告并发布")
            report.update(task_id=task_id, implementation_sha256=payload["implementation_sha256"],
                          quality_sha256=source["quality_sha256"])
            save_json(directory / "report.json", report)
            (directory / "report.md").write_text(render_report(report), encoding="utf-8")
            artifact = make_artifact(task_id, "graph", "knowledge_graph_bundle", sorted(directory.iterdir()),
                {"dataset_ref": payload["dataset_ref"], "graph_config": payload["graph_config"],
                 "iteration2_artifact_ref": iteration2_ref,
                 "implementation_sha256": payload["implementation_sha256"],
                 "quality_sha256": source["quality_sha256"]})
            save_json(directory.parent / "graph-manifest.json", artifact)
            self.store.end_stage(task_id, sequence)
            return [artifact]
        except Exception as error:
            if sequence is not None:
                self.store.end_stage(task_id, sequence, "failed", str(error))
            raise
