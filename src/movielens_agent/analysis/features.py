"""Strictly past-only event features and training-period user profiles."""
from itertools import groupby
import math
import numpy as np


class EventFeatures:
    def __init__(self, users, movies, training):
        self.users, self.movies = users, movies
        self.genres = sorted({genre for _, movie, _, _ in training for genre in movies[int(movie)]["genres"]})
        self.categories = sorted({(key, str(users[int(user)][key])) for user, _, _, _ in training
                                  for key in ("gender", "age_code", "occupation_code")})
        self.names = ["user_log_count", "user_mean", "user_high_fraction", "movie_log_count",
                      "movie_mean", "movie_high_fraction", "user_genre_mean", "past_global_mean"]
        self.names += ["movie_genre:" + genre for genre in self.genres]
        self.names += [key + ":" + value for key, value in self.categories]
        self.user_stats, self.movie_stats, self.genre_stats = {}, {}, {}
        self.total = [0, 0.0, 0]

    @staticmethod
    def mean(stats):
        return stats[1] / stats[0] if stats[0] else 3.0

    def row(self, user, movie):
        user, movie = int(user), int(movie)
        us = self.user_stats.get(user, [0, 0, 0])
        ms = self.movie_stats.get(movie, [0, 0, 0])
        movie_genres = self.movies[movie]["genres"]
        affinity = [self.mean(self.genre_stats.get((user, genre), [0, 0, 0])) for genre in movie_genres]
        values = [math.log1p(us[0]), self.mean(us), us[2] / us[0] if us[0] else 0.5,
                  math.log1p(ms[0]), self.mean(ms), ms[2] / ms[0] if ms[0] else 0.5,
                  float(np.mean(affinity)) if affinity else 3.0, self.mean(self.total)]
        values += [float(genre in movie_genres) for genre in self.genres]
        values += [float(str(self.users[user][key]) == value) for key, value in self.categories]
        return values

    def update(self, user, movie, rating):
        user, movie, rating = int(user), int(movie), int(rating)
        stats = [self.user_stats.setdefault(user, [0, 0.0, 0]),
                 self.movie_stats.setdefault(movie, [0, 0.0, 0]), self.total]
        stats += [self.genre_stats.setdefault((user, genre), [0, 0.0, 0]) for genre in self.movies[movie]["genres"]]
        for values in stats:
            values[0] += 1
            values[1] += rating
            values[2] += int(rating >= 4)

    def matrix(self, events, *, training=False):
        result = np.empty((len(events), len(self.names)), dtype=np.float32)
        # Every event at the same timestamp sees the same preceding history.
        for _, indices in groupby(range(len(events)), key=lambda i: events[i, 3]):
            indices = list(indices)
            for index in indices:
                user, movie, _, _ = events[index]
                result[index] = self.row(user, movie)
            if training:
                for index in indices:
                    user, movie, rating, _ = events[index]
                    self.update(user, movie, rating)
        return result

    def profiles(self, min_history):
        ids = sorted(user for user, stats in self.user_stats.items() if stats[0] >= min_history)
        names = ["genre_fraction:" + genre for genre in self.genres]
        names += ["genre_mean:" + genre for genre in self.genres] + ["log_activity", "mean_rating"]
        values = []
        for user in ids:
            us = self.user_stats[user]
            row = [self.genre_stats.get((user, genre), [0])[0] / us[0] for genre in self.genres]
            row += [self.mean(self.genre_stats.get((user, genre), [0, 0, 0])) for genre in self.genres]
            row += [math.log1p(us[0]), self.mean(us)]
            values.append(row)
        return ids, np.asarray(values, dtype=np.float32), names


def load_events(dataset, split):
    events = np.asarray([(r["user_id"], r["movie_id"], r["rating"], r["timestamp"])
                         for r in dataset.ratings(split)], dtype=np.int64).reshape(-1, 4)
    return events[np.argsort(events[:, 3], kind="stable")]
