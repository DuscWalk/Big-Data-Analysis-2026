from typing import Literal

from pydantic import Field

from ..contracts import Contract


class GraphConfig(Contract):
    recommendation_algorithms: list[Literal["uucf", "iicf"]] = Field(
        default_factory=lambda: ["uucf", "iicf"], min_length=1, max_length=2)
    community_algorithms: list[Literal["modularity", "agglomerative"]] = Field(
        default_factory=lambda: ["modularity", "agglomerative"], min_length=1, max_length=2)
    link_algorithms: list[Literal["pagerank", "topic_pagerank"]] = Field(
        default_factory=lambda: ["pagerank", "topic_pagerank"], min_length=1, max_length=2)
    neighbors: int = Field(default=40, ge=5, le=200)
    recommendation_k: int = Field(default=10, ge=1, le=50)
    min_history: int = Field(default=5, ge=1, le=1000)
    community_neighbors: int = Field(default=12, ge=3, le=50)
    agglomerative_clusters: int = Field(default=12, ge=2, le=50)
    damping: float = Field(default=0.85, gt=0, lt=1)
    max_iter: int = Field(default=100, ge=10, le=500)
    tolerance: float = Field(default=1e-8, gt=0, le=1e-3)
    seed: int = Field(default=42, ge=0, le=2147483647)
