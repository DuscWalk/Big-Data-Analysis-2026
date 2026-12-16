"""One training-period feature store, two independent single-genre tools."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
from scipy.spatial.distance import cdist
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_samples, silhouette_score
from threadpoolctl import threadpool_limits

from ..contracts import ArtifactRef
from ..storage.cleaned import CleanedDataset

GENRES = ('Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Drama', 'Horror',
          'Romance', 'Sci-Fi', 'Thriller')
PARTS = ('fit', 'validation', 'test')
DIMS = (2, 4, 6, 8, 10, 12)
PARAMS = dict(init='k-means++', random_state=42, n_init=20, max_iter=300,
              tol=1e-4, algorithm='lloyd')
REFERENCE = Path('docs/iterations/01-governance/handoff/dataset-reference.json')


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class Profiles:
    genres: list[str]
    users: np.ndarray
    counts: np.ndarray
    values: np.ndarray
    partition: np.ndarray

    def indices(self, genre):
        eligible = self.counts[:, self.genres.index(genre)] >= 5
        return [np.flatnonzero(eligible & (self.partition == p)) for p in range(3)]


def profiles(dataset):
    movies = {r['movie_id']: r['genres'] for r in dataset.entities('movies')}
    genres = sorted({g for gs in movies.values() for g in gs})
    if len(genres) != 18 or not set(GENRES).issubset(genres):
        raise ValueError('Expected 18 MovieLens genres')
    columns = {m: [genres.index(g) for g in gs] for m, gs in movies.items()}
    users = np.array(sorted(r['user_id'] for r in dataset.entities('users')))
    index = {uid: i for i, uid in enumerate(users)}
    totals = np.zeros(len(users), dtype=int)
    counts = np.zeros((len(users), len(genres)), dtype=int)
    for rating in dataset.ratings('train'):
        i = index[rating['user_id']]
        totals[i] += 1
        if rating['rating'] >= 4:
            for j in columns[rating['movie_id']]:
                counts[i, j] += 1
    keep = (totals >= 20) & (counts.sum(axis=1) > 0)
    counts, users = counts[keep], users[keep]
    values = counts / counts.sum(axis=1, keepdims=True)
    n = len(users)
    order = np.random.default_rng(42).permutation(n)
    partition = np.zeros(n, dtype=np.int8)
    partition[order[64*n//100:80*n//100]] = 1
    partition[order[80*n//100:]] = 2
    return Profiles(genres, users, counts, values, partition)


def prepare(directory, manifest=None):
    ref = json.loads(REFERENCE.read_text())
    task = ref['producer_task_id']
    dataset = CleanedDataset(manifest or Path('var/runs') / task / 'published/dataset-manifest.json',
                             expected_ref=ArtifactRef(**ref['ref']), expected_task_id=task)
    dataset.verify()
    data = profiles(dataset)
    directory.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(directory / 'profiles.npz', **vars(data))
    dump(directory / 'split.json', {
        'source': ref['ref'], 'train_end': dataset.config.split.train_end,
        'train_ratings': dataset.summary['splits']['train'], 'genres': data.genres,
        'seed': 42, 'rng': 'numpy.default_rng/PCG64', 'profiles_sha256': sha(directory / 'profiles.npz'),
        **{p: data.users[data.partition == i].tolist() for i, p in enumerate(PARTS)}})
    return data


def load(directory):
    split = json.loads((directory / 'split.json').read_text())
    path = directory / 'profiles.npz'
    if split['profiles_sha256'] != sha(path) or split['source'] != json.loads(REFERENCE.read_text())['ref']:
        raise ValueError('Unexpected profile digest or dataset version')
    with np.load(path, allow_pickle=False) as raw:
        data = Profiles(raw['genres'].tolist(), raw['users'], raw['counts'], raw['values'], raw['partition'])
    if any(data.users[data.partition == i].tolist() != split[p] for i, p in enumerate(PARTS)):
        raise ValueError('Global user partition does not match the split list')
    return data


def sample_indices(n):
    m = min(n, 32)
    return [i * (n - 1) // max(1, m - 1) for i in range(m)]


def neighbors(library, queries, users):
    # The library is sorted by user ID. Stable sorting preserves the tie rule.
    return users[np.argsort(cdist(queries, library), axis=1, kind='stable')[:, :10]]


def retained(original, reduced):
    return (original[:, :, None] == reduced[:, None, :]).any(axis=2).sum(axis=1)


def rmse(model, matrix):
    return float(np.sqrt(np.mean((model.inverse_transform(model.transform(matrix)) - matrix)**2)))


def pca(data, parts, directory):
    fit, validation, test = parts
    if len(fit) < max(DIMS):
        raise ValueError('Fewer than 12 fit users for PCA')
    train, val, final = (data.values[i] for i in parts)
    library = data.users[fit]
    base = neighbors(train, val, library)
    candidates, selected = [], None
    for d in DIMS:
        model = PCA(n_components=d, svd_solver='full').fit(train)
        reduced = neighbors(model.transform(train), model.transform(val), library)
        variance = float(model.explained_variance_ratio_.sum())
        retention = float(retained(base, reduced).mean() / 10)
        if not np.isfinite(variance):
            raise ValueError('Zero profile variance: PCA is undefined')
        candidates.append(dict(d=d, variance=variance, retention=retention, rmse=rmse(model, val)))
        if selected is None and variance >= .8 and retention >= .8:
            selected = model
    original = neighbors(train, final, library)
    if selected is None:
        dim, reduced, error = 18, original.copy(), 0.0
    else:
        dim = selected.n_components
        reduced = neighbors(selected.transform(train), selected.transform(final), library)
        error = rmse(selected, final)
    joblib.dump({'dimension': dim, 'projection': selected}, directory / 'model.joblib')
    kept = retained(original, reduced)
    np.savez_compressed(directory / 'neighbors.npz', users=data.users[test], original=original,
                        reduced=reduced, kept=kept)
    audit = [dict(user=int(data.users[test[i]]), kept=int(kept[i]), fallback=bool(kept[i] < 8),
                  original=original[i].tolist(), reduced=reduced[i].tolist()) for i in sample_indices(len(test))]
    worst = min(audit, key=lambda r: (r['kept'], r['user']))
    rate = float(kept.mean()/10)
    summary = dict(d=dim, compression=1-dim/18, test_retention=rate, test_rmse=error,
                   status='通过' if rate >= .8 else '需复核', fallback=sum(r['fallback'] for r in audit),
                   sampled=len(audit), worst_user=worst['user'], worst_kept=worst['kept'])
    return dict(summary=summary, candidates=candidates, audit=audit)


def choose_k(scores):
    best = max(scores.values())
    return min(k for k, v in scores.items() if best - v <= 1e-12)


def kmeans(data, parts, directory):
    fit, validation, test = parts
    train, val, final = (data.values[i] for i in parts)
    candidates, models, scores = [], {}, {}
    for k in range(2, 7):
        if len(train) < k:
            candidates.append(dict(k=k, reason='insufficient fit users'))
            continue
        model = KMeans(n_clusters=k, **PARAMS).fit(train)
        labels = model.predict(val)
        if len(np.unique(model.labels_)) < k:
            candidates.append(dict(k=k, reason='fewer distinct fit clusters than k'))
            continue
        if not 1 < len(np.unique(labels)) < len(val):
            candidates.append(dict(k=k, reason='validation silhouette undefined'))
            continue
        scores[k] = float(silhouette_score(val, labels))
        candidates.append(dict(k=k, validation=scores[k]))
        models[k] = model
    if not scores:
        raise ValueError('No valid validation silhouette')
    k = choose_k(scores)
    model = models[k]
    labels = model.predict(final)
    if not 1 < len(np.unique(labels)) < len(final):
        raise ValueError('Test silhouette undefined')
    sil = silhouette_samples(final, labels)
    distance = np.linalg.norm(final - model.cluster_centers_[labels], axis=1)
    joblib.dump(model, directory / 'model.joblib')
    np.savez_compressed(directory / 'assignments.npz', users=data.users[np.concatenate(parts)],
                        labels=np.concatenate([model.labels_, model.predict(val), labels]),
                        test_silhouette=sil, test_distance=distance)
    clusters = []
    for c, center in enumerate(model.cluster_centers_):
        top = sorted(zip(data.genres, center.tolist()), key=lambda item: (-item[1], item[0]))[:3]
        clusters.append(dict(cluster=c, count=int(sum(labels == c)), share=float(np.mean(labels == c)),
                             top3=dict(top)))
    audit = [dict(user=int(data.users[test[i]]), cluster=int(labels[i]), distance=float(distance[i]),
                  silhouette=float(sil[i]), check=bool(sil[i] < 0)) for i in sample_indices(len(test))]
    worst = min(audit, key=lambda r: (r['silhouette'], r['user']))
    summary = dict(k=k, validation_silhouette=scores[k], test_silhouette=float(sil.mean()),
                   test_msd=float(np.mean(distance**2)), check=sum(r['check'] for r in audit),
                   sampled=len(audit), worst_user=worst['user'], worst_silhouette=worst['silhouette'])
    return dict(summary=summary, candidates=candidates, clusters=clusters, audit=audit)


def evaluate(task, genre, data, directory):
    """The only business tool. Always recompute one genre, never load a previous result."""
    if genre not in GENRES or task not in ('pca', 'kmeans'):
        raise ValueError('Expected one supported task and genre')
    directory.mkdir(parents=True, exist_ok=False)
    parts = data.indices(genre)
    common = dict(genre=genre, **dict(zip(PARTS, map(len, parts))))
    try:
        if not all(map(len, parts)):
            raise ValueError('Empty fit, validation or test population')
        with threadpool_limits(limits=1):
            result = (pca if task == 'pca' else kmeans)(data, parts, directory)
    except ValueError as error:
        result = dict(summary={'status': '异常', 'reason': str(error)})
    result['summary'] = common | result['summary']
    dump(directory / 'report.json', result)
    return result
