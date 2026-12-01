"""Durable analysis stages and all-or-nothing model/report publication."""
import hashlib
import html
import json
from pathlib import Path

from ..analysis.config import AnalysisConfig
from ..analysis.engine import run_analysis, save_json
from ..analysis.sources import AnalysisSources
from ..contracts import ArtifactRef
from ..storage.cleaned import CleanedDataset
from .governance import make_artifact


def implementation_digest():
    root = Path(__file__).resolve().parents[1]
    paths = sorted((root / "analysis").glob("*.py")) + [Path(__file__), root / "tools" / "analysis.py"]
    checksum = hashlib.sha256()
    for path in paths:
        checksum.update(path.name.encode())
        checksum.update(path.read_bytes())
    return checksum.hexdigest()


def scatter_svg(rows, method):
    points = [(row["coordinates"][method][:2], next(iter(row["clusters"].values()))) for row in rows]
    xs, ys = [v[0][0] for v in points], [v[0][1] for v in points]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    colors = ["#286eaa", "#cf6f25", "#33875b", "#a3549b", "#c04b55", "#6b6b6b"]
    pieces = ['<svg xmlns="http://www.w3.org/2000/svg" width="800" height="520" viewBox="0 0 800 520">',
              '<rect width="800" height="520" fill="white"/>',
              f'<text x="35" y="30" font-family="sans-serif" font-size="18">{method.upper()} components 1 / 2; original groups</text>',
              '<path d="M55 55V470H765" stroke="#888" fill="none"/>']
    for row, (point, group) in zip(rows, points):
        x = 65 + (point[0] - xmin) / max(xmax - xmin, 1e-9) * 680
        y = 455 - (point[1] - ymin) / max(ymax - ymin, 1e-9) * 390
        pieces.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.5" opacity="0.55" fill="{colors[group % len(colors)]}"><title>User {row["user_id"]}; cluster {group}</title></circle>')
    pieces.append('</svg>')
    return "\n".join(pieces)


def render_report(report):
    lines = ["# 迭代二分析报告", "", f"- 任务：`{report['task_id']}`",
             f"- 清洗数据：`{report['dataset_ref']['version']}`",
             f"- 时间边界：`{json.dumps(report['time_boundaries'])}`",
             f"- 分区计数：`{json.dumps(report['splits'])}`", ""]
    if report["classification"]:
        lines += ["## 分类", "", "分类标签为评分不低于 4 分。测试指标仅在验证选定参数后计算。", "",
                  "| 算法 | 验证 F1 | 测试 F1 | 测试准确率 | 测试 ROC AUC |", "| --- | ---: | ---: | ---: | ---: |"]
    for name, value in report["classification"].items():
        test = value["test"]
        lines.append(f"| {name} | {value['validation']['f1']:.6f} | {test.get('f1')} | {test.get('accuracy')} | {test.get('roc_auc')} |")
    if report["clustering"] or report["reduction"]:
        lines += ["", "## 聚类与降维", "", "| 表示 | 聚类算法 | 簇数 | 噪声比例 | 轮廓系数 |", "| --- | --- | ---: | ---: | ---: |"]
    representations = {"original": report["clustering"]} | {name: item["clustering"] for name, item in report["reduction"].items()}
    for representation, results in representations.items():
        for name, item in results.items():
            m = item["metrics"]
            lines.append(f"| {representation} | {name} | {m['clusters']} | {m['noise_fraction']:.6f} | {m['silhouette']} |")
    for name, item in report["reduction"].items():
        lines += ["", f"### {name.upper()}", "", f"- 维数：{item['original_dimensions']} → {item['dimensions']}。",
                  f"- 解释方差比例之和：{item['information_retained']:.6f}；重构 MSE：{item['reconstruction_mse']:.6f}。",
                  f"- 拟合秒数：{item['fit_seconds']:.6f}；数组字节：{item['input_array_bytes']} → {item['output_array_bytes']}。",
                  f"- 二维图：[{name}.svg]({name}.svg)。高于二维时只显示前两维。"]
    lines += ["", "## 完整参数与证据", "", "同目录 report.json 保留候选参数、最终参数、全部指标、群体摘要、软件版本与实际资源开销。",
              "只发布本任务所选算法及必要依赖的模型、结果文件；具体文件、大小与哈希以 analysis-manifest.json 为准。", "",
              "## 局限", ""] + ["- " + item for item in report["limitations"]]
    return "\n".join(lines) + "\n"


class AnalysisWorkflow:
    def __init__(self, store, run_root):
        self.store, self.root = store, Path(run_root).resolve()

    def __call__(self, task):
        payload, task_id = task["payload"], task["task_id"]
        if payload["implementation_sha256"] != implementation_digest():
            raise ValueError("分析代码已变化，请重新提交任务。")
        source = AnalysisSources(self.store.path).get(ArtifactRef.model_validate(payload["dataset_ref"]))
        if source["quality_sha256"] != payload["quality_sha256"]:
            raise ValueError("评估报告版本已变化。")
        dataset = CleanedDataset(source["manifest_path"], expected_ref=ArtifactRef.model_validate(payload["dataset_ref"]),
                                 expected_task_id=source["producer_task_id"])
        directory = self.root / task_id / "published"
        directory.mkdir(parents=True, exist_ok=False)
        sequence = None

        def progress(stage, message):
            nonlocal sequence
            if sequence is not None:
                self.store.end_stage(task_id, sequence)
            sequence = self.store.start_stage(task_id, stage, directory.parent / "analysis.log")
            self.store.update_progress(task_id, sequence, message=message)

        try:
            report = run_analysis(dataset, AnalysisConfig.model_validate(payload["analysis_config"]), directory, progress)
            progress("analysis.publish", "核对模型、坐标、报告和文件摘要，准备发布")
            report.update(task_id=task_id, implementation_sha256=payload["implementation_sha256"],
                          quality_sha256=source["quality_sha256"],
                          quality_evidence_kind=source.get("quality_evidence_kind", "full_quality_report"))
            if source.get("quality_evidence_kind") == "archived_verification_summary":
                report["limitations"].append("本次质量依据为仓库保存的同生产任务验收摘要（含五维指标、处置计数与外部作业记录）；data.zip 未含原始 quality.json 的逐项明细。")
            save_json(directory / "report.json", report)
            (directory / "report.md").write_text(render_report(report), encoding="utf-8")
            rows = ([json.loads(line) for line in (directory / "users.jsonl").read_text(encoding="utf-8").splitlines()]
                    if report["reduction"] else [])
            for method in report["reduction"]:
                (directory / f"{method}.svg").write_text(scatter_svg(rows, method), encoding="utf-8")
            artifact = make_artifact(task_id, "analysis", "analysis_bundle", sorted(directory.iterdir()),
                {"dataset_ref": payload["dataset_ref"], "config_refs": source["config_refs"],
                 "analysis_config": payload["analysis_config"], "implementation_sha256": payload["implementation_sha256"],
                 "quality_sha256": source["quality_sha256"]})
            save_json(directory.parent / "analysis-manifest.json", artifact)
            self.store.end_stage(task_id, sequence)
            return [artifact]
        except Exception as error:
            if sequence is not None:
                self.store.end_stage(task_id, sequence, "failed", str(error))
            raise
