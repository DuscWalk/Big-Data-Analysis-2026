"""Lightweight queries over a fitted graph model; safe to import in the API."""
import math

import numpy as np


def _recommend(model, user_index, algorithm, k):
    seen = model["ratings"][user_index].indices
    scores = np.zeros(len(model["movie_ids"]), dtype=np.float32)
    if algorithm == "uucf":
        neighbors = model["user_neighbors"][user_index]
        weights = model["user_similarities"][user_index]
        if weights.sum() > 0:
            scores = np.asarray(model["likes"][neighbors].T.dot(weights)).ravel() / weights.sum()
    else:
        liked = model["likes"][user_index].indices
        for item in liked:
            neighbors = model["item_neighbors"][item]
            scores[neighbors] += model["item_similarities"][item]
        if len(liked):
            scores /= math.sqrt(len(liked))
    scores[seen] = -np.inf
    available = np.flatnonzero(np.isfinite(scores) & (scores > 0))
    if not len(available):
        return []
    chosen = available[np.argsort(-scores[available], kind="stable")[:k]]
    return [(int(index), float(scores[index])) for index in chosen]


def recommend(model, user_id, algorithm, k):
    index = model["user_lookup"].get(int(user_id))
    if index is None:
        raise KeyError("unknown user")
    rows = _recommend(model, index, algorithm, k)
    evidence = []
    for movie_index, score in rows:
        movie_id = int(model["movie_ids"][movie_index])
        movie = model["movies"][movie_id]
        evidence.append({"movie_id": movie_id, "title": movie["title"], "genres": movie["genres"],
                         "score": score, "reason": "训练期相似用户的高分偏好" if algorithm == "uucf" else "与训练期高分电影相似"})
    return evidence


def recommendation_with_evidence(model, user_id, algorithm, k):
    user_index = model["user_lookup"].get(int(user_id))
    if user_index is None:
        raise KeyError("unknown user")
    rating_row = model["ratings"][user_index]
    history = sorted(zip(rating_row.indices.tolist(), rating_row.data.tolist()),
                     key=lambda item: (-item[1], int(model["movie_ids"][item[0]])))
    highlights = []
    genre_counts = {}
    for movie_index, rating in history:
        movie_id = int(model["movie_ids"][movie_index])
        movie = model["movies"][movie_id]
        if rating >= 4:
            for genre in movie["genres"]:
                genre_counts[genre] = genre_counts.get(genre, 0) + 1
        if len(highlights) < 6:
            highlights.append({"movie_id": movie_id, "title": movie["title"],
                               "rating": float(rating), "genres": movie["genres"]})
    top_genres = [{"genre": genre, "high_rating_movies": count}
                  for genre, count in sorted(genre_counts.items(), key=lambda item: (-item[1], item[0]))[:5]]
    liked = set(model["likes"][user_index].indices.tolist())
    items = recommend(model, user_id, algorithm, k)
    user_weights = model["user_similarities"][user_index]
    user_weight_sum = float(user_weights.sum())
    for item in items:
        movie_index = model["movie_lookup"][item["movie_id"]]
        item["matched_genres"] = sorted(set(item["genres"]) & set(genre_counts))
        contributions = []
        if algorithm == "uucf":
            for neighbor_index, similarity in zip(model["user_neighbors"][user_index], user_weights):
                if similarity > 0 and model["likes"][neighbor_index, movie_index] > 0:
                    contributions.append({"user_id": int(model["user_ids"][neighbor_index]),
                                          "similarity": float(similarity),
                                          "score_contribution": float(similarity / user_weight_sum) if user_weight_sum else 0.0})
            contributions.sort(key=lambda value: (-value["score_contribution"], value["user_id"]))
            item["contributors"] = contributions[:3]
            item["reason"] = (f"{len(contributions)} 位近邻用户在训练期给出高分"
                              + (f"；最高贡献来自用户 {contributions[0]['user_id']}" if contributions else ""))
        else:
            for source_index in liked:
                positions = np.flatnonzero(model["item_neighbors"][source_index] == movie_index)
                if not len(positions):
                    continue
                similarity = float(model["item_similarities"][source_index, positions[0]])
                source_id = int(model["movie_ids"][source_index])
                source = model["movies"][source_id]
                contributions.append({"movie_id": source_id, "title": source["title"],
                                      "similarity": similarity,
                                      "matched_genres": sorted(set(source["genres"]) & set(item["genres"])),
                                      "score_contribution": float(similarity / math.sqrt(len(liked))) if liked else 0.0})
            contributions.sort(key=lambda value: (-value["score_contribution"], value["movie_id"]))
            item["contributors"] = contributions[:3]
            item["reason"] = (f"与 {len(contributions)} 部训练期高分电影相似"
                              + (f"；最接近《{contributions[0]['title']}》" if contributions else ""))
    profile = {"training_ratings": int(rating_row.nnz),
               "mean_rating": float(rating_row.data.mean()) if rating_row.nnz else None,
               "high_rating_movies": len(liked), "top_genres": top_genres,
               "history_highlights": highlights,
               "demographics": {key: model["users"][user_id][key]
                                for key in ("gender", "age_code", "occupation_code")}}
    return items, profile


def top_ranked(model, algorithm, limit, genre=None):
    if algorithm == "pagerank":
        scores = model["pagerank"]
    else:
        if not genre or genre not in model.get("topic_pagerank", {}):
            raise KeyError("unknown genre")
        scores = model["topic_pagerank"][genre]
    indices = np.argsort(-scores, kind="stable")[:limit]
    return [{"movie_id": int(model["movie_ids"][index]),
             "title": model["movies"][int(model["movie_ids"][index])]["title"],
             "genres": model["movies"][int(model["movie_ids"][index])]["genres"],
             "score": float(scores[index])} for index in indices]
