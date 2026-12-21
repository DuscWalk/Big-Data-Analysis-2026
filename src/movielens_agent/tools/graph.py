"""Iteration-three graph job and independent query tools."""
from typing import Literal

from pydantic import Field

from ..analysis.sources import AnalysisSources
from ..contracts import ArtifactRef, Contract
from ..graph.config import GraphConfig
from ..graph.results import GraphResult
from ..storage.tasks import RequestConflict
from .governance import ObjectResult, Receipt
from .registry import QueryTool, ToolRejected


class GraphRunInput(Contract):
    dataset_ref: ArtifactRef
    analysis_task_id: str | None = Field(default=None, min_length=1)
    configuration: GraphConfig = Field(default_factory=GraphConfig)


class GraphReportInput(Contract):
    task_id: str = Field(min_length=1)


class RecommendationInput(GraphReportInput):
    user_id: int = Field(gt=0)
    limit: int = Field(default=10, ge=1, le=50)


class CommunityInput(GraphReportInput):
    user_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


class RankingInput(GraphReportInput):
    genre: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


class SubgraphInput(GraphReportInput):
    algorithm: Literal["modularity", "agglomerative"] = "modularity"
    user_id: int = Field(gt=0)
    limit: int = Field(default=8, ge=1, le=20)


class CommunityOverviewInput(GraphReportInput):
    algorithm: Literal["modularity", "agglomerative"]
    community_limit: int = Field(default=8, ge=2, le=12)
    nodes_per_community: int = Field(default=5, ge=3, le=8)


def register_graph_tools(registry, store):
    sources = AnalysisSources(store.path)

    def submit(arguments, context):
        from ..workflows.graph import implementation_digest
        if not context.request_id:
            raise ToolRejected("REQUEST_ID_REQUIRED", "知识图谱任务需要 request_id。")
        try:
            source = sources.get(arguments.dataset_ref)
            payload = {"dataset_ref": arguments.dataset_ref.model_dump(),
                       "analysis_task_id": arguments.analysis_task_id,
                       "graph_config": arguments.configuration.model_dump(mode="json"),
                       "quality_sha256": source["quality_sha256"],
                       "implementation_sha256": implementation_digest()}
            task_id, created = store.submit(context.session_id, context.request_id, "graph.v3", payload)
        except RequestConflict as error:
            raise ToolRejected("REQUEST_CONFLICT", str(error)) from error
        except (ValueError, OSError) as error:
            raise ToolRejected("DATA_UNAVAILABLE", str(error)) from error
        return Receipt(task_id=task_id, created=created), [arguments.dataset_ref]

    def result(arguments, context):
        return GraphResult(store, arguments.task_id, context.session_id)

    registry.register(QueryTool("graph.sources", "3", "列出可用于迭代三的已验证清洗数据版本。",
        Contract, ObjectResult, lambda arguments, context: (ObjectResult(value={"sources": sources.list()}), [])))
    registry.register(QueryTool("graph.run", "3", "基于同一训练图运行推荐、社区发现和链接分析并发布版本化图包。",
        GraphRunInput, Receipt, submit, mode="job"))
    registry.register(QueryTool("graph.report", "3", "读取迭代三真实图统计、算法评价、来源和局限。",
        GraphReportInput, ObjectResult, lambda a, c: (ObjectResult(value=result(a, c).report),
            [ArtifactRef.model_validate(result(a, c).artifact["ref"])])))
    registry.register(QueryTool("graph.subgraph", "3", "查询用户所在社区的局部相似用户邻域，用于辅助解释单用户社区归属。",
        SubgraphInput, ObjectResult, lambda a, c: (ObjectResult(value=result(a, c).subgraph(a.algorithm, a.user_id, a.limit)),
            [ArtifactRef.model_validate(result(a, c).artifact["ref"])])))
    registry.register(QueryTool("graph.community_overview", "3", "读取两种社区算法的代表性整体网络、社区密度、类型与代表电影。",
        CommunityOverviewInput, ObjectResult,
        lambda a, c: (ObjectResult(value=result(a, c).community_overview(
            a.algorithm, a.community_limit, a.nodes_per_community)),
            [ArtifactRef.model_validate(result(a, c).artifact["ref"])])))
    for algorithm in ("uucf", "iicf"):
        registry.register(QueryTool("recommendation." + algorithm, "3", "从已发布知识图谱返回真实推荐及相似度证据。",
            RecommendationInput, ObjectResult, lambda a, c, name=algorithm: (ObjectResult(value=result(a, c).recommendations(name, a.user_id, a.limit)),
                [ArtifactRef.model_validate(result(a, c).artifact["ref"])])))
    for algorithm in ("modularity", "agglomerative"):
        registry.register(QueryTool("community." + algorithm, "3", "查询已发布用户社区、群体摘要和图评价。",
            CommunityInput, ObjectResult, lambda a, c, name=algorithm: (ObjectResult(value=result(a, c).communities(name, a.user_ids, a.offset, a.limit)),
                [ArtifactRef.model_validate(result(a, c).artifact["ref"])])))
    for algorithm in ("pagerank", "topic_pagerank"):
        registry.register(QueryTool("link." + algorithm, "3", "查询电影相似图的结构中心性排名。",
            RankingInput, ObjectResult, lambda a, c, name=algorithm: (ObjectResult(value=result(a, c).ranking(name, a.limit, a.genre)),
                [ArtifactRef.model_validate(result(a, c).artifact["ref"])])))
