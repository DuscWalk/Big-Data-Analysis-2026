"""Independent algorithm tools with a common durable training workflow."""
from typing import Literal
from copy import deepcopy
from pydantic import Field

from ..analysis.config import AnalysisConfig
from ..analysis.results import AnalysisResult
from ..analysis.sources import AnalysisSources
from ..analysis.answers import render
from ..contracts import ArtifactRef, Contract
from ..storage.tasks import RequestConflict
from .governance import ObjectResult, Receipt
from .registry import QueryTool, ToolRejected


class SourcesInput(Contract):
    pass


class AnalysisRunInput(Contract):
    dataset_ref: ArtifactRef
    configuration: AnalysisConfig = Field(default_factory=AnalysisConfig)


class PredictionInput(Contract):
    task_id: str = Field(min_length=1)
    user_id: int = Field(gt=0)
    movie_id: int = Field(gt=0)


class AnalysisReportInput(Contract):
    task_id: str = Field(min_length=1)
    section: Literal["overview", "evaluation", "limitations", "parameters"] = "overview"


class AnalysisQueryInput(Contract):
    task_id: str = Field(min_length=1)
    user_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=30, ge=1, le=100)


def selected_tools(algorithms):
    groups = {"decision_tree": "classification", "svm": "classification", "kmeans": "clustering",
              "dbscan": "clustering", "pca": "reduction", "svd": "reduction"}
    return {"analysis.sources", "analysis.models", "analysis.run", "analysis.report", "tasks.get"} | {
        groups[name] + "." + name for name in algorithms}


def available_models(store, session_id):
    with store.connect() as conn:
        ids = [row[0] for row in conn.execute("SELECT task_id FROM tasks WHERE session_id=? AND workflow='analysis.v2' AND status='succeeded' ORDER BY created_at DESC LIMIT 20", (session_id,))]
    items = []
    for task_id in ids:
        task = store.get(task_id, session_id)
        for artifact in task["artifacts"]:
            if artifact["kind"] != "analysis_bundle":
                continue
            files = {file["name"] for file in artifact["files"]}
            algorithms = [name for name in ("decision_tree", "svm", "pca", "svd") if name + ".joblib" in files]
            algorithms += [name for name in ("kmeans", "dbscan") if "original-" + name + ".joblib" in files]
            items.append({"task_id": task_id, "dataset_ref": artifact["summary"]["dataset_ref"],
                          "algorithms": algorithms, "configuration": artifact["summary"]["analysis_config"]})
    return items


def check_selection(context, result, algorithm=None):
    if context.selected_algorithms and algorithm and algorithm not in context.selected_algorithms:
        raise ToolRejected("ALGORITHM_NOT_SELECTED", "该算法未被选择；只有明确添加对比后才能调用另一种算法。")
    if context.selected_dataset and result.report["dataset_ref"] != context.selected_dataset.model_dump():
        raise ToolRejected("DATASET_SELECTION_CONFLICT", "结果的数据版本与本轮选择不同。")


def register_analysis_tools(registry, store):
    sources = AnalysisSources(store.path)

    def list_sources(arguments, context):
        return ObjectResult(value={"sources": sources.list(), "empty_status": "数据不可用；请先导入清洗数据及匹配评估报告"}), []

    def submit(arguments, context):
        from ..workflows.analysis import implementation_digest
        if not context.request_id:
            raise ToolRejected("REQUEST_ID_REQUIRED", "分析训练需要 request_id。")
        if context.selected_algorithms and set(arguments.configuration.algorithms) != set(context.selected_algorithms):
            raise ToolRejected("ALGORITHM_NOT_SELECTED", "只可运行用户本轮选定的算法；不能自动添加算法或对比。")
        if context.selected_dataset and arguments.dataset_ref != context.selected_dataset:
            raise ToolRejected("DATASET_SELECTION_CONFLICT", "只能使用本轮选定的清洗数据版本。")
        try:
            source = sources.get(arguments.dataset_ref)
            payload = {"dataset_ref": arguments.dataset_ref.model_dump(),
                       "analysis_config": arguments.configuration.model_dump(mode="json"),
                       "quality_sha256": source["quality_sha256"], "implementation_sha256": implementation_digest()}
            task_id, created = store.submit(context.session_id, context.request_id, "analysis.v2", payload)
        except RequestConflict as error:
            raise ToolRejected("REQUEST_CONFLICT", str(error)) from error
        except (ValueError, OSError) as error:
            raise ToolRejected("DATA_UNAVAILABLE", str(error)) from error
        return Receipt(task_id=task_id, created=created), [arguments.dataset_ref]

    def predict(algorithm):
        def handler(arguments, context):
            result = AnalysisResult(store, arguments.task_id, context.session_id)
            check_selection(context, result, algorithm)
            return ObjectResult(value=result.predict(algorithm, arguments.user_id, arguments.movie_id)), [ArtifactRef.model_validate(result.artifact["ref"])]
        return handler

    def report(arguments, context):
        result = AnalysisResult(store, arguments.task_id, context.session_id)
        check_selection(context, result)
        value = deepcopy(result.report)
        if context.selected_algorithms:
            available = set(value["classification"]) | set(value["clustering"]) | set(value["reduction"])
            if not available.intersection(context.selected_algorithms):
                raise ToolRejected("ALGORITHM_NOT_READY", "该任务没有所选算法的报告，请从 analysis.models 选择匹配模型，或先训练所选方法。")
            for section in ("classification", "clustering", "reduction"):
                value[section] = {name: item for name, item in value[section].items() if name in context.selected_algorithms}
        return ObjectResult(value={"report": value, "section": arguments.section,
                                   "model_ref": result.artifact["ref"]}), [ArtifactRef.model_validate(result.artifact["ref"])]

    def query(kind, algorithm):
        def handler(arguments, context):
            result = AnalysisResult(store, arguments.task_id, context.session_id)
            check_selection(context, result, algorithm)
            section = "clustering" if kind == "clustering" else "reduction"
            if algorithm not in result.report[section]:
                raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未运行所选算法，请先单独运行该算法。")
            rows = result.rows()
            user_map = {row["user_id"]: row for row in rows}
            if arguments.user_ids is not None:
                if any(user <= 0 for user in arguments.user_ids) or len(set(arguments.user_ids)) != len(arguments.user_ids):
                    raise ToolRejected("INVALID_USERS", "用户集合必须是互不重复的正整数 ID。")
                selected = [user_map[user] for user in arguments.user_ids if user in user_map]
                features = None
                unavailable = []
                for user in arguments.user_ids:
                    if user not in user_map:
                        if features is None:
                            import joblib
                            features = joblib.load(result.path("features.joblib"))
                        unavailable.append({"user_id": user, "status": "history_insufficient" if user in features.users else "unknown_user"})
            else:
                selected, unavailable = rows, []
            page = selected[arguments.offset:arguments.offset + arguments.limit]
            if kind == "clustering":
                items = [{"user_id": row["user_id"], "cluster": row["clusters"][algorithm],
                          "noise": row["clusters"][algorithm] == -1, "training_events": row["training_events"],
                          "profile": row["profile"]} for row in page]
                metrics = result.report["clustering"][algorithm]
            else:
                comparator = result.report["configuration"].get("comparison_clusterer", "kmeans")
                items = [{"user_id": row["user_id"], "coordinates": row["coordinates"][algorithm],
                          "original_clusters": {comparator: row["clusters"][comparator]},
                          "reduced_clusters": {comparator: row["reduced_clusters"][algorithm][comparator]}} for row in page]
                metrics = deepcopy(result.report["reduction"][algorithm])
                metrics["clustering"] = {comparator: metrics["clustering"][comparator]}
            value = {"algorithm": algorithm, "items": items, "unavailable": unavailable,
                     "has_more": arguments.offset + len(page) < len(selected), "total": len(selected),
                     "evaluation": metrics, "profiles": result.report["profiles"],
                     "metric_population": "整个训练期合格用户集合；选择用户仅过滤展示，不重新拟合。参数通过 analysis.run.configuration 指定。",
                     "model_ref": result.artifact["ref"], "dataset_ref": result.report["dataset_ref"]}
            value["status"] = "partial" if unavailable and items else "unavailable" if unavailable else "completed"
            value["parameters"] = metrics["parameters"]
            value["resource_usage"] = {key: metrics[key] for key in ("fit_seconds", "input_array_bytes", "output_array_bytes") if key in metrics}
            model_name = ("original-" + algorithm if kind == "clustering" else algorithm) + ".joblib"
            value["resource_usage"]["model_file_bytes"] = result.files[model_name]["size_bytes"]
            if kind == "reduction":
                value["original_clustering"] = {comparator: result.report["clustering"][comparator]}
            return ObjectResult(value=value), [ArtifactRef.model_validate(result.artifact["ref"])]
        return handler

    registry.register(QueryTool("analysis.sources", "2", "List imported, verified cleaned datasets and T1/T2. No arbitrary paths.", SourcesInput, ObjectResult, list_sources, renderer=render))
    registry.register(QueryTool("analysis.models", "2", "List available trained analysis models in this conversation with task IDs, exact data versions and configurations. Reuse matching models before queuing training.", SourcesInput, ObjectResult,
        lambda arguments, context: (ObjectResult(value={"models": available_models(store, context.session_id)}), [])))
    registry.register(QueryTool("analysis.report", "2", "Read the actual published analysis report, all six algorithms, metrics and limitations. Use for overview and follow-up comparisons.", AnalysisReportInput, ObjectResult, report, renderer=render))
    registry.register(QueryTool("analysis.run", "2", "Queue only configuration.algorithms selected by the user (default decision_tree). For an explicit comparison pass the two requested algorithms. Supports k/eps/min_samples/dimensions OR variance_threshold; reduction uses comparison_clusterer for the required before/after comparison. Never run all algorithms implicitly.", AnalysisRunInput, Receipt, submit, mode="job"))
    for algorithm in ("decision_tree", "svm"):
        registry.register(QueryTool("classification." + algorithm, "2", "Predict rating>=4 with a published " + algorithm + "; return real score, version, parameters and validation/test metrics. Unknown IDs fail explicitly.", PredictionInput, ObjectResult, predict(algorithm), renderer=render))
    for algorithm in ("kmeans", "dbscan"):
        registry.register(QueryTool("clustering." + algorithm, "2", "Read published training-user clusters, noise flags, profiles and group summaries from " + algorithm + ". Missing history/unknown IDs are explicit.", AnalysisQueryInput, ObjectResult, query("clustering", algorithm), renderer=render))
    for algorithm in ("pca", "svd"):
        registry.register(QueryTool("reduction." + algorithm, "2", "Read published " + algorithm + " coordinates, variance retained, resource use and original/reduced cluster comparisons. Paginate user coordinates.", AnalysisQueryInput, ObjectResult, query("reduction", algorithm), renderer=render))
