"""Checksummed readers for published iteration-three graph bundles."""
import json
from pathlib import Path

import joblib
import numpy as np

from ..storage.tasks import file_digest
from ..tools.registry import ToolRejected
from .queries import recommendation_with_evidence, top_ranked


class GraphResult:
    def __init__(self, store, task_id, session_id):
        task = store.get(task_id, session_id)
        artifacts = [item for item in task["artifacts"] if item["kind"] == "knowledge_graph_bundle"]
        if task["status"] != "succeeded" or len(artifacts) != 1:
            raise ToolRejected("GRAPH_NOT_READY", "知识图谱尚未完成，或当前任务不是迭代三任务。")
        self.artifact = artifacts[0]
        self.files = {item["name"]: item for item in self.artifact["files"]}
        self.report = self.json("report.json")
        self._model = None

    def path(self, name):
        item = self.files[name]
        path = Path(item["path"])
        if not path.is_file() or path.stat().st_size != item["size_bytes"] or file_digest(path) != item["sha256"]:
            raise ToolRejected("ARTIFACT_INVALID", "知识图谱产物缺失或摘要不一致。")
        return path

    def json(self, name):
        return json.loads(self.path(name).read_text(encoding="utf-8"))

    @property
    def model(self):
        if self._model is None:
            self._model = joblib.load(self.path("graph-model.joblib"))
        return self._model

    def recommendations(self, algorithm, user_id, limit):
        if algorithm not in self.report["recommendation"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未运行所选推荐算法。")
        try:
            items, profile = recommendation_with_evidence(self.model, user_id, algorithm, limit)
        except KeyError as error:
            raise ToolRejected("UNKNOWN_USER", "用户 ID 不在当前图版本中。") from error
        return {"algorithm": algorithm, "user_id": user_id, "user_profile": profile, "items": items,
                "status": "completed" if items else "unavailable",
                "unavailable_reason": None if items else "训练期历史不足，或没有未看过的正分候选",
                "evaluation": self.report["recommendation"][algorithm],
                "training_cutoff": self.report["training_cutoff"],
                "graph_ref": self.artifact["ref"], "dataset_ref": self.report["dataset_ref"]}
    def communities(self, algorithm, user_ids, offset, limit):
        if algorithm not in self.report["community"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未运行所选社区算法。")
        lookup = self.model["user_lookup"]
        labels = self.model["communities"][algorithm]
        selected = list(map(int, self.model["user_ids"])) if user_ids is None else user_ids
        items = [{"user_id": user_id, "community": int(labels[lookup[user_id]]),
                  "status": "completed" if labels[lookup[user_id]] >= 0 else "history_insufficient"}
                 for user_id in selected if user_id in lookup]
        unavailable = [user_id for user_id in selected if user_id not in lookup]
        page = items[offset:offset + limit]
        return {"algorithm": algorithm, "items": page, "unknown_users": unavailable,
                "total": len(items), "has_more": offset + len(page) < len(items),
                "evaluation": self.report["community"][algorithm],
                "graph_ref": self.artifact["ref"], "dataset_ref": self.report["dataset_ref"]}

    def ranking(self, algorithm, limit, genre):
        if algorithm not in self.report["link_analysis"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未运行所选链接分析算法。")
        try:
            items = top_ranked(self.model, algorithm, limit, genre)
        except KeyError as error:
            raise ToolRejected("UNKNOWN_TOPIC", "主题类型不存在；请从报告的 topic_names 中选择。") from error
        return {"algorithm": algorithm, "genre": genre, "items": items,
                "parameters": {key: self.report["configuration"][key]
                               for key in ("damping", "max_iter", "tolerance")},
                "graph_ref": self.artifact["ref"], "dataset_ref": self.report["dataset_ref"]}

    def subgraph(self, algorithm, user_id, limit):
        if algorithm not in self.report["community"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未运行所选社区算法。")
        model = self.model
        user_index = model["user_lookup"].get(user_id)
        if user_index is None:
            raise ToolRejected("UNKNOWN_USER", "用户 ID 不在当前图版本中。")
        labels = model["communities"][algorithm]
        community = int(labels[user_index])
        central = {"id": "user:" + str(user_id), "kind": "user", "user_id": user_id,
                   "label": "用户 " + str(user_id), "role": "selected"}
        if community < 0:
            return {"algorithm": algorithm, "user_id": user_id, "community": -1,
                    "status": "history_insufficient", "nodes": [central], "edges": [],
                    "graph_ref": self.artifact["ref"], "dataset_ref": self.report["dataset_ref"]}
        neighbors = []
        for index, similarity in zip(model["user_neighbors"][user_index], model["user_similarities"][user_index]):
            if similarity > 0 and labels[index] == community:
                neighbor_id = int(model["user_ids"][index])
                neighbors.append((int(index), neighbor_id, float(similarity)))
            if len(neighbors) == limit:
                break
        nodes = [central]
        edges = []
        for _, neighbor_id, similarity in neighbors:
            nodes.append({"id": "user:" + str(neighbor_id), "kind": "user", "user_id": neighbor_id,
                          "label": "用户 " + str(neighbor_id), "role": "neighbor"})
            edges.append({"source": central["id"], "target": "user:" + str(neighbor_id),
                          "kind": "similarity", "weight": similarity})
        return {"algorithm": algorithm, "user_id": user_id, "community": community,
                "status": "completed", "nodes": nodes, "edges": edges,
                "explanation": "这是单个用户的局部邻域解释：边表示训练期评分余弦相似度，邻居只保留与查询用户属于同一社区的用户。它用于解释社区归属，不代表社区发现的整体输出。",
                "parameters": {"neighbors": self.report["configuration"]["neighbors"],
                               "community_neighbors": self.report["configuration"]["community_neighbors"],
                               "min_history": self.report["configuration"]["min_history"]},
                "graph_ref": self.artifact["ref"], "dataset_ref": self.report["dataset_ref"]}

    def community_overview(self, algorithm, community_limit, nodes_per_community):
        if algorithm not in self.report["community"]:
            raise ToolRejected("ALGORITHM_NOT_READY", "本次任务未运行所选社区算法。")
        model = self.model
        labels = model["communities"][algorithm]
        eligible = np.flatnonzero(labels >= 0)
        local_labels = labels[eligible]
        graph = model["community_graph"].tocsr()
        counts = [(int(label), int(np.sum(local_labels == label))) for label in np.unique(local_labels)]
        selected_communities = sorted(counts, key=lambda item: (-item[1], item[0]))[:community_limit]
        summaries, selected_local = [], []
        for label, size in selected_communities:
            members = np.flatnonzero(local_labels == label)
            global_members = eligible[members]
            internal = graph[members][:, members]
            possible = size * (size - 1) / 2
            genre_totals = np.asarray((model["likes"][global_members] @ model["movie_genres"]).sum(axis=0)).ravel()
            top_genre_indices = np.argsort(-genre_totals, kind="stable")[:3]
            movie_totals = np.asarray(model["likes"][global_members].sum(axis=0)).ravel()
            top_movie_indices = np.flatnonzero(movie_totals > 0)
            top_movie_indices = top_movie_indices[np.argsort(-movie_totals[top_movie_indices], kind="stable")[:4]]
            summaries.append({"community": label, "users": size,
                "internal_edges": int(internal.nnz // 2),
                "density": float((internal.nnz // 2) / possible) if possible else 0.0,
                "mean_training_ratings": float(np.mean(np.diff(model["ratings"][global_members].indptr))),
                "top_genres": [{"genre": model["genres"][index], "high_rating_events": int(genre_totals[index])}
                               for index in top_genre_indices if genre_totals[index] > 0],
                "representative_movies": [{"movie_id": int(model["movie_ids"][index]),
                    "title": model["movies"][int(model["movie_ids"][index])]["title"],
                    "high_rating_users": int(movie_totals[index])} for index in top_movie_indices]})
            degrees = np.asarray(graph[members].sum(axis=1)).ravel()
            seed_position = int(np.argmax(degrees))
            seed = int(members[seed_position])
            start, end = graph.indptr[seed], graph.indptr[seed + 1]
            candidates = [(int(other), float(weight)) for other, weight in
                          zip(graph.indices[start:end], graph.data[start:end]) if local_labels[other] == label]
            candidates.sort(key=lambda item: (-item[1], int(model["user_ids"][eligible[item[0]]])))
            chosen = [seed] + [other for other, _ in candidates[:nodes_per_community - 1]]
            if len(chosen) < nodes_per_community:
                fallback = members[np.argsort(-degrees, kind="stable")]
                chosen += [int(other) for other in fallback if int(other) not in chosen][:nodes_per_community - len(chosen)]
            selected_local.extend(chosen)
        selected_local = list(dict.fromkeys(selected_local))
        selected_set = set(selected_local)
        nodes = [{"id": "user:" + str(int(model["user_ids"][eligible[index]])),
                  "user_id": int(model["user_ids"][eligible[index]]),
                  "community": int(local_labels[index]),
                  "weighted_degree": float(graph[index].sum())} for index in selected_local]
        edges = []
        for source in selected_local:
            start, end = graph.indptr[source], graph.indptr[source + 1]
            for target, weight in zip(graph.indices[start:end], graph.data[start:end]):
                if target in selected_set and source < target:
                    edges.append({"source": "user:" + str(int(model["user_ids"][eligible[source]])),
                                  "target": "user:" + str(int(model["user_ids"][eligible[target]])),
                                  "weight": float(weight),
                                  "same_community": bool(local_labels[source] == local_labels[target])})
        evaluation = self.report["community"][algorithm]
        score = evaluation.get("modularity", evaluation.get("modularity_on_user_projection"))
        return {"algorithm": algorithm, "total_communities": len(counts),
                "eligible_users": len(eligible), "modularity": score,
                "displayed_communities": [label for label, _ in selected_communities],
                "summaries": summaries, "nodes": nodes, "edges": edges,
                "sampling": {"rule": "按社区规模选择社区；每个社区选择加权度最高用户及其最强同社区邻居",
                             "community_limit": community_limit, "nodes_per_community": nodes_per_community},
                "graph_ref": self.artifact["ref"], "dataset_ref": self.report["dataset_ref"]}

