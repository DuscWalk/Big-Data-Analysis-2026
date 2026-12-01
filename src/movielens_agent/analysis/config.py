from typing import Literal
from pydantic import Field, model_validator
from ..contracts import Contract, ArtifactRef


class AnalysisSelection(Contract):
    dataset_ref: ArtifactRef
    task_type: Literal["classification", "clustering", "reduction"] | None = None
    algorithms: list[Literal["decision_tree", "svm", "kmeans", "dbscan", "pca", "svd"]] = Field(default_factory=list, max_length=2)
    automatic: bool = False

    @model_validator(mode="after")
    def same_task(self):
        groups = {"decision_tree": "classification", "svm": "classification", "kmeans": "clustering",
                  "dbscan": "clustering", "pca": "reduction", "svd": "reduction"}
        pairs = {"classification": ["decision_tree", "svm"], "clustering": ["kmeans", "dbscan"], "reduction": ["pca", "svd"]}
        if not self.algorithms:
            self.task_type = self.task_type or "classification"
            self.algorithms = pairs[self.task_type].copy()
            self.automatic = True
        if len(set(self.algorithms)) != len(self.algorithms) or len({groups[a] for a in self.algorithms}) != 1:
            raise ValueError("请选择同一任务的算法。")
        actual_task = groups[self.algorithms[0]]
        if self.task_type and actual_task != self.task_type:
            raise ValueError("算法与所选任务不一致。")
        self.task_type = actual_task
        if self.automatic and set(self.algorithms) != set(pairs[actual_task]):
            raise ValueError("未指定算法时必须对比该任务的两种算法。")
        return self


class AnalysisConfig(Contract):
    algorithms: list[Literal["decision_tree", "svm", "kmeans", "dbscan", "pca", "svd"]] = Field(
        default_factory=lambda: ["decision_tree"], min_length=1, max_length=6)
    comparison_clusterer: Literal["kmeans", "dbscan"] = "kmeans"
    seed: int = Field(default=42, ge=0, le=2147483647)
    min_history: int = Field(default=5, ge=1, le=1000)
    k: int = Field(default=5, ge=2, le=30)
    eps: float = Field(default=3.5, gt=0, le=100)
    min_samples: int = Field(default=5, ge=2, le=100)
    dimensions: int | None = Field(default=None, ge=2, le=100)
    variance_threshold: float | None = Field(default=None, gt=0, lt=1)
    silhouette_sample: int = Field(default=1000, ge=20, le=3000)

    @model_validator(mode="after")
    def dimension_choice(self):
        if len(set(self.algorithms)) != len(self.algorithms):
            raise ValueError("Algorithms must be unique.")
        if self.dimensions is not None and self.variance_threshold is not None:
            raise ValueError("Choose dimensions OR variance_threshold.")
        return self
