"""Six reproducible algorithms; test labels are read after model selection."""
import json
import platform
import time
from pathlib import Path

import joblib
import numpy as np
import scipy
import sklearn
from sklearn.cluster import KMeans, DBSCAN
from sklearn.decomposition import PCA, TruncatedSVD
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, precision_score, recall_score,
                             f1_score, roc_auc_score, confusion_matrix, silhouette_score,
                             davies_bouldin_score, calinski_harabasz_score, adjusted_rand_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC
from sklearn.tree import DecisionTreeClassifier
from threadpoolctl import threadpool_limits

from .config import AnalysisConfig
from .features import EventFeatures, load_events
from ..governance.config import canonical


def save_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def classification_metrics(model, matrix, labels):
    if not len(labels):
        return {"status": "not_evaluable", "reason": "分区为空", "rows": 0}
    prediction = model.predict(matrix)
    score = (model.predict_proba(matrix)[:, list(model.classes_).index(1)]
             if hasattr(model, "predict_proba") else model.decision_function(matrix))
    both = len(np.unique(labels)) == 2
    return {"status": "computed", "rows": len(labels), "positive_fraction": float(np.mean(labels)),
            "accuracy": float(accuracy_score(labels, prediction)),
            "balanced_accuracy": float(balanced_accuracy_score(labels, prediction)) if both else None,
            "precision": float(precision_score(labels, prediction, zero_division=0)),
            "recall": float(recall_score(labels, prediction, zero_division=0)),
            "f1": float(f1_score(labels, prediction, zero_division=0)),
            "roc_auc": float(roc_auc_score(labels, score)) if both else None,
            "roc_auc_note": None if both else "评价分区仅一个类别，AUC 不适用",
            "confusion_matrix_labels": [0, 1], "confusion_matrix": confusion_matrix(labels, prediction, labels=[0, 1]).tolist()}


def cluster_metrics(matrix, labels, config):
    mask = labels >= 0
    clean, groups = matrix[mask], labels[mask]
    count = len(np.unique(groups))
    value = {"rows": len(labels), "clusters": count, "noise_rows": int(np.sum(~mask)),
             "noise_fraction": float(np.mean(~mask)), "silhouette": None,
             "davies_bouldin": None, "calinski_harabasz": None,
             "silhouette_sample_limit": config.silhouette_sample,
             "evaluation_population": "仅非噪声点；同一任务固定随机种子"}
    if not 2 <= count < len(clean):
        return value | {"status": "not_evaluable", "reason": "非噪声簇不足两类，或每点独立成簇"}
    # Sampling the evaluation population explicitly avoids undefined scores when
    # a random silhouette subsample happens to contain only one small cluster.
    rng = np.random.default_rng(config.seed)
    indices = rng.choice(len(clean), min(len(clean), config.silhouette_sample), replace=False)
    sample, sample_labels = clean[indices], groups[indices]
    if 2 <= len(np.unique(sample_labels)) < len(sample):
        value["silhouette"] = float(silhouette_score(sample, sample_labels))
    value.update(status="computed", silhouette_sample_rows=len(sample),
                 davies_bouldin=float(davies_bouldin_score(clean, groups)),
                 calinski_harabasz=float(calinski_harabasz_score(clean, groups)))
    return value


def group_summaries(ids, labels, features):
    result = []
    for group in sorted(np.unique(labels)):
        members = [user for user, label in zip(ids, labels) if label == group]
        genre_values = []
        for genre in features.genres:
            fraction = np.mean([features.genre_stats.get((user, genre), [0])[0] /
                                features.user_stats[user][0] for user in members])
            genre_values.append((genre, float(fraction)))
        top = sorted(genre_values, key=lambda row: (-row[1], row[0]))[:3]
        top_names = {genre for genre, _ in top}
        representative = sorted((movie for movie in features.movies.values() if top_names.intersection(movie["genres"])
                                 and movie["movie_id"] in features.movie_stats),
                                key=lambda movie: (-features.movie_stats[movie["movie_id"]][0], movie["movie_id"]))[:3]
        result.append({"cluster": int(group), "noise": bool(group == -1), "users": len(members),
                       "top_genres": [{"genre": genre, "mean_user_fraction": fraction} for genre, fraction in top],
                       "mean_history": float(np.mean([features.user_stats[user][0] for user in members])),
                       "representative_movies": [{"movie_id": movie["movie_id"], "title": movie["title"]} for movie in representative],
                       "interpretation": "训练期偏好统计；代表电影来自训练期流行电影，不表示因果或推荐效果"})
    return result


def fit_clusters(matrix, ids, features, config, prefix, directory, methods=("kmeans", "dbscan")):
    results, labels_by_name = {}, {}
    for name, model in (("kmeans", KMeans(n_clusters=config.k, n_init=10, random_state=config.seed)),
                        ("dbscan", DBSCAN(eps=config.eps, min_samples=config.min_samples, n_jobs=1))):
        if name not in methods:
            continue
        started = time.perf_counter()
        labels = model.fit_predict(matrix)
        duration = time.perf_counter() - started
        labels_by_name[name] = labels
        joblib.dump(model, directory / f"{prefix}-{name}.joblib")
        results[name] = {"parameters": model.get_params(), "fit_seconds": duration,
                         "metrics": cluster_metrics(matrix, labels, config),
                         "groups": group_summaries(ids, labels, features)}
    return results, labels_by_name


def run_analysis(dataset, config: AnalysisConfig, directory, progress):
    """Write into an unpublished directory. Caller atomically registers outputs."""
    directory = Path(directory)
    with threadpool_limits(limits=2):
        return _run(dataset, config, directory, progress)


def _run(dataset, config, directory, progress):
    classifiers = set(config.algorithms) & {"decision_tree", "svm"}
    reducers = set(config.algorithms) & {"pca", "svd"}
    clusterers = set(config.algorithms) & {"kmeans", "dbscan"}
    if reducers:
        clusterers.add(config.comparison_clusterer)
    progress("analysis.features", "校验清洗输入，构建严格早于评分事件的特征")
    dataset.verify()
    users = {r["user_id"]: r for r in dataset.entities("users")}
    movies = {r["movie_id"]: r for r in dataset.entities("movies")}
    training = load_events(dataset, "train")
    if len(training) < 10 or classifiers and len(np.unique(training[:, 2] >= 4)) != 2:
        raise ValueError("训练期数据不足，或分类标签只有一类，无法完成两种分类器训练。")
    if any(int(user) not in users or int(movie) not in movies for user, movie, _, _ in training):
        raise ValueError("清洗评分含未知用户或电影。")
    features = EventFeatures(users, movies, training)
    train_x = None
    if classifiers:
        train_x = features.matrix(training, training=True)
    else:
        for user, movie, rating, _ in training:
            features.update(user, movie, rating)
    train_y = (training[:, 2] >= 4).astype(np.int8)
    validation = load_events(dataset, "validation") if classifiers else np.empty((0, 4), dtype=np.int64)
    if classifiers and (not len(validation) or len(np.unique(validation[:, 2] >= 4)) != 2):
        raise ValueError("验证期缺失或仅有一类，不能选择分类参数；测试期不会用于调参。")
    val_x, val_y = features.matrix(validation), (validation[:, 2] >= 4).astype(np.int8)
    report = {"schema_version": "2", "dataset_ref": dataset.manifest["ref"],
              "config_refs": dataset.summary["config_refs"], "configuration": config.model_dump(mode="json"),
              "time_boundaries": dataset.config.split.model_dump(mode="json"),
              "splits": dataset.summary["splits"], "feature_names": features.names,
              "algorithm_basis": {"classification_source": "26Fall-008-分类1010+1014.pdf",
                  "pages": {"data_split": [14], "algorithm_list": [15, 24, 37, 62], "decision_tree": [38, 45, 46, 47, 59]},
                  "decision_tree": "熵/信息增益准则的二叉阈值树；并非完整 ID3 或 C4.5 实现",
                  "svm": "课件列出的 SVM；工程实现选择标准化后的线性软间隔模型，C 由验证集选择",
                  "clustering_and_reduction": "按用户授权自主选用常规算法，未声称来自缺失的聚类/降维课件"},
              "software": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
                           "scikit_learn": sklearn.__version__, "joblib": joblib.__version__},
              "classification": {}, "clustering": {}, "reduction": {},
              "limitations": ["预测对象为已发生评分条件下 rating>=4，不是观影概率，也不证明推荐效果。",
                              "历史特征只使用严格更早的训练期事件；同秒评分互不可见。验证和测试历史均冻结于 T1。",
                              "标准化和画像仅在训练期拟合；分类参数按验证 F1 选择，测试只在选定后评价。",
                              "决策树概率未校准；线性 SVM 返回决策分数，不解释为概率。",
                              "聚类与降维描述训练期用户，不使用测试标签；内部指标不能证明真实群体或业务效果。",
                              "PCA 使用中心化标准画像，截断 SVD 使用未中心化的缩放画像；保留方差衡量线性投影信息，不能理解为业务信息保留。",
                              "DBSCAN 噪声点不纳入簇质量指标；噪声率单独报告。不同表示的距离空间不同，指标不可直接判定算法优劣。",
                              "资源开销为本机实测用时、数组字节及文件大小；不是进程峰值内存。"]}
    if classifiers:
        progress("analysis.classification", "训练所选分类器，在验证期选择参数：" + ", ".join(sorted(classifiers)))
    selected = {}
    for name, candidates in (("decision_tree", [6, 12]), ("svm", [0.1, 1.0])):
        if name not in classifiers:
            continue
        trials, models = [], []
        for parameter in candidates:
            model = (DecisionTreeClassifier(criterion="entropy", max_depth=parameter, min_samples_leaf=20, random_state=config.seed)
                     if name == "decision_tree" else make_pipeline(StandardScaler(),
                         LinearSVC(C=parameter, dual=False, max_iter=10000, random_state=config.seed)))
            started = time.perf_counter()
            model.fit(train_x, train_y)
            seconds = time.perf_counter() - started
            metrics = classification_metrics(model, val_x, val_y)
            trials.append({"parameter": parameter, "validation": metrics, "fit_seconds": seconds})
            models.append(model)
        best = max(range(len(trials)), key=lambda index: trials[index]["validation"]["f1"])
        selected[name] = models[best]
        parameters = (models[best].get_params() if name == "decision_tree" else models[best][-1].get_params())
        report["classification"][name] = {"parameters": parameters, "selection_metric": "validation.f1",
            "tie_break": "候选列表中先出现者", "candidates": trials, "selected_parameter": candidates[best],
            "validation": trials[best]["validation"], "fit_seconds": trials[best]["fit_seconds"],
            "score_kind": "uncalibrated_probability" if name == "decision_tree" else "decision_score"}
        joblib.dump(models[best], directory / f"{name}.joblib")
    # Both algorithm configurations are frozen before the test partition is loaded.
    del train_x, training, train_y, val_x
    if classifiers:
        progress("analysis.test", "方案已固定，读取测试期并进行最终分类评价")
    testing = load_events(dataset, "test") if classifiers else np.empty((0, 4), dtype=np.int64)
    test_x, test_y = features.matrix(testing), (testing[:, 2] >= 4).astype(np.int8)
    for name, model in selected.items():
        started = time.perf_counter()
        report["classification"][name]["test"] = classification_metrics(model, test_x, test_y)
        report["classification"][name]["test_seconds"] = time.perf_counter() - started
    del test_x
    joblib.dump(features, directory / "features.joblib")
    if not clusterers and not reducers:
        report["artifact_sizes"] = {path.name: path.stat().st_size for path in directory.iterdir() if path.is_file()}
        return report
    progress("analysis.clustering", "只用训练期历史构建用户画像，拟合两种聚类")
    ids, profile, profile_names = features.profiles(config.min_history)
    if ("kmeans" in clusterers and len(ids) <= config.k) or len(ids) < 4:
        raise ValueError("具有足够训练历史的用户不足，请降低 k 或 min_history。")
    scaler = StandardScaler()
    matrix = scaler.fit_transform(profile)
    joblib.dump(scaler, directory / "profile-scaler.joblib")
    report["profiles"] = {"eligible_users": len(ids), "excluded_users": len(users) - len(ids),
                          "min_history": config.min_history, "dimensions": len(profile_names), "features": profile_names,
                          "array_bytes": int(profile.nbytes)}
    base, base_labels = fit_clusters(matrix, ids, features, config, "original", directory, sorted(clusterers))
    report["clustering"] = base
    coordinates, reduction_labels, reduction_inputs = {}, {}, {}
    if reducers:
        progress("analysis.reduction", "拟合所选降维算法，测量信息保留与聚类变化：" + ", ".join(sorted(reducers)))
    max_dim = min(matrix.shape[0] - 1, matrix.shape[1] - 1)
    if config.dimensions and config.dimensions > max_dim:
        raise ValueError(f"目标维数超过可用上限 {max_dim}。")
    for name in ("pca", "svd"):
        if name not in reducers:
            continue
        started = time.perf_counter()
        # PCA centers the standardized profiles. Truncated SVD retains the
        # mean direction of the uncentered scaled profiles, as in LSA. Running
        # both on the same centered matrix would repeat the same projection.
        reduction_input = matrix if name == "pca" else (profile / scaler.scale_).astype(np.float32)
        reduction_inputs[name + "_input"] = reduction_input
        fit_dim = max_dim if config.variance_threshold else (config.dimensions or 2)
        model = (PCA(n_components=fit_dim, svd_solver="full", random_state=config.seed) if name == "pca"
                 else TruncatedSVD(n_components=fit_dim, random_state=config.seed))
        transformed = model.fit_transform(reduction_input)
        cumulative = np.cumsum(model.explained_variance_ratio_)
        if not np.all(np.isfinite(cumulative)):
            raise ValueError("画像没有可评价的方差，无法完成降维。")
        dimension = fit_dim
        if config.variance_threshold:
            if cumulative[-1] < config.variance_threshold:
                raise ValueError(f"{name} 在允许维数内未达到信息保留阈值。")
            dimension = max(2, int(np.searchsorted(cumulative, config.variance_threshold)) + 1)
            # Refit the selected dimension so persisted model.transform matches
            # the published coordinates exactly.
            model.set_params(n_components=dimension)
            transformed = model.fit_transform(reduction_input)
            if float(np.sum(model.explained_variance_ratio_)) < config.variance_threshold:
                raise ValueError(f"{name} 最终拟合未达到所请求的信息保留阈值。")
        duration = time.perf_counter() - started
        reconstructed = model.inverse_transform(transformed)
        joblib.dump(model, directory / f"{name}.joblib")
        comparison, labels = fit_clusters(transformed, ids, features, config, name, directory, [config.comparison_clusterer])
        for cluster_name in comparison:
            comparison[cluster_name]["adjusted_rand_vs_original"] = float(adjusted_rand_score(
                base_labels[cluster_name], labels[cluster_name]))
        report["reduction"][name] = {"original_dimensions": matrix.shape[1], "dimensions": dimension,
            "explained_variance_ratio": model.explained_variance_ratio_.tolist(),
            "information_retained": float(np.sum(model.explained_variance_ratio_)),
            "information_definition": "标准化训练画像的解释方差比例之和",
            "reconstruction_mse": float(np.mean((reduction_input - reconstructed) ** 2)),
            "input_centering": "centered" if name == "pca" else "uncentered",
            "fit_seconds": duration, "input_array_bytes": int(matrix.nbytes),
            "output_array_bytes": int(transformed.nbytes), "parameters": model.get_params(),
            "clustering": comparison,
            "principal_directions": [{"component": i + 1, "features": [
                {"name": profile_names[j], "weight": float(model.components_[i, j])}
                for j in np.argsort(-np.abs(model.components_[i]))[:5]]} for i in range(min(3, dimension))]}
        coordinates[name], reduction_labels[name] = transformed, labels
    with (directory / "users.jsonl").open("w", encoding="utf-8") as stream:
        for i, user in enumerate(ids):
            stream.write(canonical({"user_id": user, "training_events": features.user_stats[user][0],
                "profile": profile[i].tolist(), "clusters": {name: int(labels[i]) for name, labels in base_labels.items()},
                "coordinates": {name: matrix[i].tolist() for name, matrix in coordinates.items()},
                "reduced_clusters": {name: {alg: int(labels[i]) for alg, labels in groups.items()}
                                     for name, groups in reduction_labels.items()}}) + "\n")
    np.savez_compressed(directory / "profiles.npz", user_ids=np.asarray(ids), profiles=profile,
                        standardized=matrix, **coordinates, **reduction_inputs)
    report["artifact_sizes"] = {path.name: path.stat().st_size for path in directory.iterdir() if path.is_file()}
    return report
