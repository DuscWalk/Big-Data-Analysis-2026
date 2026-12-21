"""Sparse, reproducible iteration-three graph algorithms."""
from __future__ import annotations

from collections import defaultdict
import json
import math
import platform
import time
from pathlib import Path

import joblib
import numpy as np
import scipy
from scipy import sparse
import sklearn
from sklearn.cluster import Birch
from sklearn.neighbors import NearestNeighbors
from threadpoolctl import threadpool_limits

from .config import GraphConfig
from .queries import recommend


def save_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _nearest(matrix, count):
    count = min(count + 1, matrix.shape[0])
    model = NearestNeighbors(n_neighbors=count, metric="cosine", algorithm="brute", n_jobs=2)
    distances, indices = model.fit(matrix).kneighbors(matrix)
    return indices[:, 1:].astype(np.int32), np.maximum(0.0, 1.0 - distances[:, 1:]).astype(np.float32)


def _sym_graph(indices, weights, size):
    rows = np.repeat(np.arange(size, dtype=np.int32), indices.shape[1])
    graph = sparse.csr_matrix((weights.ravel(), (rows, indices.ravel())), shape=(size, size))
    graph = graph.maximum(graph.T)
    graph.setdiag(0)
    graph.eliminate_zeros()
    return graph


def _modularity_labels(graph, max_iter, seed):
    """One-level Louvain local moving on the fixed user projection."""
    graph = graph.tocsr()
    n = graph.shape[0]
    labels = np.arange(n, dtype=np.int32)
    degrees = np.asarray(graph.sum(axis=1)).ravel()
    total = degrees.copy()
    m2 = float(degrees.sum())
    rng = np.random.default_rng(seed)
    for _ in range(max_iter):
        changed = 0
        for node in rng.permutation(n):
            start, end = graph.indptr[node], graph.indptr[node + 1]
            neighbors = graph.indices[start:end]
            weights = graph.data[start:end]
            if not len(neighbors):
                continue
            current = int(labels[node])
            degree = degrees[node]
            total[current] -= degree
            connected = defaultdict(float)
            for other, weight in zip(neighbors, weights):
                connected[int(labels[other])] += float(weight)
            best, best_gain = current, connected.get(current, 0.0) - degree * total[current] / m2
            for community, weight in connected.items():
                gain = weight - degree * total[community] / m2
                if gain > best_gain + 1e-12 or gain == best_gain and community < best:
                    best, best_gain = community, gain
            labels[node] = best
            total[best] += degree
            changed += best != current
        if not changed:
            break
    unique = {value: index for index, value in enumerate(sorted(set(labels.tolist())))}
    return np.asarray([unique[int(value)] for value in labels], dtype=np.int32)


def _modularity(graph, labels):
    degrees = np.asarray(graph.sum(axis=1)).ravel()
    m2 = float(degrees.sum())
    internal = 0.0
    for row in range(graph.shape[0]):
        start, end = graph.indptr[row], graph.indptr[row + 1]
        mask = labels[graph.indices[start:end]] == labels[row]
        internal += float(graph.data[start:end][mask].sum())
    totals = np.bincount(labels, weights=degrees)
    return internal / m2 - float(np.sum((totals / m2) ** 2))


def _ranking_metrics(model, events, algorithms, k):
    relevant = defaultdict(set)
    for row in events:
        if row["rating"] >= 4 and row["user_id"] in model["user_lookup"] and row["movie_id"] in model["movie_lookup"]:
            relevant[row["user_id"]].add(row["movie_id"])
    result = {}
    for algorithm in algorithms:
        precision, recall, ndcg = [], [], []
        started = time.perf_counter()
        for user_id, truth in relevant.items():
            rows = recommend(model, user_id, algorithm, k)
            predicted = [row["movie_id"] for row in rows]
            hits = [1 if movie in truth else 0 for movie in predicted]
            precision.append(sum(hits) / k)
            recall.append(sum(hits) / len(truth))
            dcg = sum(hit / math.log2(rank + 2) for rank, hit in enumerate(hits))
            ideal = sum(1 / math.log2(rank + 2) for rank in range(min(len(truth), k)))
            ndcg.append(dcg / ideal if ideal else 0.0)
        result[algorithm] = {"users": len(relevant), "k": k,
                             "precision_at_k": float(np.mean(precision)) if precision else None,
                             "recall_at_k": float(np.mean(recall)) if recall else None,
                             "ndcg_at_k": float(np.mean(ndcg)) if ndcg else None,
                             "seconds": time.perf_counter() - started}
    return result


def _pagerank(graph, damping, max_iter, tolerance, personalization=None):
    count = graph.shape[0]
    transition = graph.tocsr().astype(np.float64)
    sums = np.asarray(transition.sum(axis=1)).ravel()
    inverse = np.divide(1.0, sums, out=np.zeros_like(sums), where=sums != 0)
    transition = sparse.diags(inverse) @ transition
    teleport = np.full(count, 1.0 / count) if personalization is None else np.asarray(personalization, dtype=np.float64)
    teleport /= teleport.sum()
    rank = np.full(count, 1.0 / count)
    for iteration in range(1, max_iter + 1):
        dangling = rank[sums == 0].sum()
        updated = damping * (transition.T @ rank + dangling * teleport) + (1 - damping) * teleport
        if np.abs(updated - rank).sum() <= tolerance:
            return updated.astype(np.float32), iteration
        rank = updated
    return rank.astype(np.float32), max_iter


def _community_summary(labels, user_ids, users):
    rows = []
    for label in sorted(set(labels.tolist())):
        members = np.flatnonzero(labels == label)
        genders = defaultdict(int)
        ages = defaultdict(int)
        for index in members:
            user = users[int(user_ids[index])]
            genders[str(user["gender"])] += 1
            ages[str(user["age_code"])] += 1
        rows.append({"community": int(label), "users": len(members),
                     "top_gender": max(genders, key=genders.get), "top_age": max(ages, key=ages.get)})
    return rows


def run_graph(dataset, config: GraphConfig, directory, progress, iteration2=None):
    directory = Path(directory)
    with threadpool_limits(limits=2):
        progress("graph.load", "读取训练分区并构建用户、电影、类型实体")
        dataset.verify()
        users = {row["user_id"]: row for row in dataset.entities("users")}
        movies = {row["movie_id"]: row for row in dataset.entities("movies")}
        user_ids = np.asarray(sorted(users), dtype=np.int32)
        movie_ids = np.asarray(sorted(movies), dtype=np.int32)
        user_lookup = {int(value): index for index, value in enumerate(user_ids)}
        movie_lookup = {int(value): index for index, value in enumerate(movie_ids)}
        rows, cols, values = [], [], []
        for rating in dataset.ratings("train"):
            rows.append(user_lookup[rating["user_id"]])
            cols.append(movie_lookup[rating["movie_id"]])
            values.append(rating["rating"])
        ratings = sparse.csr_matrix((np.asarray(values, dtype=np.float32), (rows, cols)),
                                    shape=(len(user_ids), len(movie_ids)))
        likes = ratings.copy()
        likes.data = (likes.data >= 4).astype(np.float32)
        likes.eliminate_zeros()
        genres = sorted({genre for movie in movies.values() for genre in movie["genres"]})
        genre_lookup = {name: index for index, name in enumerate(genres)}
        movie_genres = sparse.csr_matrix((np.ones(sum(len(movie["genres"]) for movie in movies.values()), dtype=np.float32),
            ([movie_lookup[movie_id] for movie_id, movie in movies.items() for _ in movie["genres"]],
             [genre_lookup[genre] for movie in movies.values() for genre in movie["genres"]])),
            shape=(len(movie_ids), len(genres)))

        progress("graph.recommendation", "拟合 UUCF 与 IICF 稀疏近邻并评价验证分区")
        user_neighbors, user_similarities = _nearest(likes, config.neighbors)
        item_neighbors, item_similarities = _nearest(likes.T.tocsr(), config.neighbors)
        model = {"user_ids": user_ids, "movie_ids": movie_ids, "user_lookup": user_lookup,
                 "movie_lookup": movie_lookup, "users": users, "movies": movies, "genres": genres,
                 "ratings": ratings, "likes": likes, "movie_genres": movie_genres,
                 "user_neighbors": user_neighbors, "user_similarities": user_similarities,
                 "item_neighbors": item_neighbors, "item_similarities": item_similarities}
        validation = list(dataset.ratings("validation"))
        recommendation = _ranking_metrics(model, validation, config.recommendation_algorithms, config.recommendation_k)
        test = list(dataset.ratings("test"))
        final_metrics = _ranking_metrics(model, test, config.recommendation_algorithms, config.recommendation_k)
        for algorithm, metrics in recommendation.items():
            metrics["partition"] = "validation"
            metrics["test"] = final_metrics[algorithm] | {"partition": "test"}

        progress("graph.community", "在用户相似图上运行模块度优化与凝聚层次聚类")
        history = np.diff(ratings.indptr)
        eligible = np.flatnonzero(history >= config.min_history)
        eligible_user_ids = user_ids[eligible]
        community_neighbors, community_similarities = _nearest(ratings[eligible], config.community_neighbors)
        community_graph = _sym_graph(community_neighbors, community_similarities, len(eligible))
        community = {}
        labels_by_algorithm = {}
        if "modularity" in config.community_algorithms:
            started = time.perf_counter()
            labels = _modularity_labels(community_graph, config.max_iter, config.seed)
            full_labels = np.full(len(user_ids), -1, dtype=np.int32)
            full_labels[eligible] = labels
            labels_by_algorithm["modularity"] = full_labels
            community["modularity"] = {"communities": len(set(labels.tolist())),
                "modularity": _modularity(community_graph, labels), "seconds": time.perf_counter() - started,
                "eligible_users": len(eligible), "excluded_users": len(user_ids) - len(eligible),
                "groups": _community_summary(labels, eligible_user_ids, users)}
        if "agglomerative" in config.community_algorithms:
            started = time.perf_counter()
            profiles = likes[eligible] @ movie_genres
            profiles = profiles.toarray().astype(np.float32)
            norms = np.linalg.norm(profiles, axis=1, keepdims=True)
            profiles = np.divide(profiles, norms, out=np.zeros_like(profiles), where=norms != 0)
            labels = Birch(n_clusters=config.agglomerative_clusters, threshold=0.25,
                           branching_factor=50).fit_predict(profiles).astype(np.int32)
            full_labels = np.full(len(user_ids), -1, dtype=np.int32)
            full_labels[eligible] = labels
            labels_by_algorithm["agglomerative"] = full_labels
            community["agglomerative"] = {"communities": len(set(labels.tolist())),
                "modularity_on_user_projection": _modularity(community_graph, labels),
                "implementation": "BIRCH 凝聚式层次聚类（CF 树压缩后全局聚类）",
                "parameters": {"clusters": config.agglomerative_clusters, "threshold": 0.25,
                               "branching_factor": 50},
                "eligible_users": len(eligible), "excluded_users": len(user_ids) - len(eligible),
                "seconds": time.perf_counter() - started, "groups": _community_summary(labels, eligible_user_ids, users)}

        progress("graph.links", "计算电影相似图的 PageRank 与主题敏感 PageRank")
        item_graph = _sym_graph(item_neighbors, item_similarities, len(movie_ids))
        link = {}
        pagerank, iterations = _pagerank(item_graph, config.damping, config.max_iter, config.tolerance)
        model["pagerank"] = pagerank
        link["pagerank"] = {"iterations": iterations, "sum": float(pagerank.sum())}
        topics = {}
        if "topic_pagerank" in config.link_algorithms:
            for genre, genre_index in genre_lookup.items():
                personalization = movie_genres[:, genre_index].toarray().ravel()
                rank, topic_iterations = _pagerank(item_graph, config.damping, config.max_iter,
                                                    config.tolerance, personalization)
                topics[genre] = rank
            model["topic_pagerank"] = topics
            link["topic_pagerank"] = {"topics": len(topics), "topic_names": genres,
                                      "iterations_max": topic_iterations}
        model["communities"] = labels_by_algorithm
        model["item_graph"] = item_graph
        model["community_graph"] = community_graph
        joblib.dump(model, directory / "graph-model.joblib", compress=3)

        with (directory / "communities.jsonl").open("w", encoding="utf-8") as stream:
            for index, user_id in enumerate(user_ids):
                stream.write(json.dumps({"user_id": int(user_id), "communities": {
                    name: int(labels[index]) for name, labels in labels_by_algorithm.items()}}, ensure_ascii=False) + "\n")
        with (directory / "rankings.jsonl").open("w", encoding="utf-8") as stream:
            for index, movie_id in enumerate(movie_ids):
                stream.write(json.dumps({"movie_id": int(movie_id), "title": movies[int(movie_id)]["title"],
                    "pagerank": float(pagerank[index]), "topic_pagerank": {
                        genre: float(rank[index]) for genre, rank in topics.items()}}, ensure_ascii=False) + "\n")

        graph_summary = {"schema_version": "3", "dataset_ref": dataset.manifest["ref"],
            "training_cutoff": dataset.config.split.train_end, "validation_cutoff": dataset.config.split.validation_end,
            "fact_graph": {"nodes": {"users": len(user_ids), "movies": len(movie_ids), "genres": len(genres)},
                           "edges": {"ratings": int(ratings.nnz), "movie_genres": int(movie_genres.nnz)}},
            "derived_graphs": {"user_similarity_edges": int(community_graph.nnz // 2),
                               "movie_similarity_edges": int(item_graph.nnz // 2)},
            "provenance": {"facts": "迭代一清洗数据的 train 分区", "derived": "迭代三配置与算法输出",
                           "iteration2_artifact_ref": iteration2},
            "configuration": config.model_dump(mode="json")}
        report = {"schema_version": "3", **graph_summary, "recommendation": recommendation,
                  "community": community, "link_analysis": link,
                  "software": {"python": platform.python_version(), "numpy": np.__version__,
                               "scipy": scipy.__version__, "scikit_learn": sklearn.__version__,
                               "joblib": joblib.__version__},
                  "limitations": ["图构建、相似度与社区发现只使用训练分区；验证分区只评价推荐参数，测试分区保留给最终验收。",
                                  "协同过滤分数是相似偏好证据，不表示用户一定会观看或喜欢。",
                                  "社区是用户相似投影上的算法分组，不代表真实社会关系或因果群体。",
                                  "PageRank 衡量电影相似图中的结构中心性，主题 PageRank 的偏置来自电影类型标签。"]}
        save_json(directory / "graph-summary.json", graph_summary)
        save_json(directory / "report.json", report)
        return report

