"""Offline contract tests. No network or course evidence is produced by these fixtures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from movielens_agent.harness.experiment import (
    CASES, MODES, check_answer, checked_usage, run_case, verify,
)
from movielens_agent.harness.program import Program
from movielens_agent.harness.tools import (
    GENRES, Profiles, choose_k, dump, evaluate, neighbors, profiles, retained, sample_indices,
)


def body(genres):
    return (f'const queue: string[] = {json.dumps(genres)}; const selected: Summary[] = []; '
            'for (const kind of queue) { const r = await evaluate(kind); selected.push(r.summary); } '
            'return selected;')


class TestIteration04(unittest.TestCase):
    def test_train_only_and_multi_label_counting(self):
        genres = list(GENRES) + [f'Other{i}' for i in range(8)]

        def entities(table):
            if table == 'users':
                return [{'user_id': i} for i in reversed(range(52))]
            return [{'movie_id': 0, 'genres': genres[:2]}, {'movie_id': 1, 'genres': genres[2:]},
                    {'movie_id': 2, 'genres': [genres[0]]}]

        def events(split):
            self.assertEqual(split, 'train')
            for i in range(52):
                for m in range(19 if i == 50 else 20):
                    yield {'user_id': i, 'rating': 4 if m < 6 and i != 51 else 3,
                           'movie_id': 0 if m < 5 else 2}

        data = profiles(SimpleNamespace(entities=entities, ratings=events))
        np.testing.assert_array_equal(data.users, np.arange(50))
        np.testing.assert_array_equal(np.bincount(data.partition), [32, 8, 10])
        self.assertEqual(data.counts[0, 0], 6)
        self.assertAlmostEqual(data.values[0, 0], 6/11)
        for a, b in zip(data.indices('Action'), data.indices('Adventure')):
            np.testing.assert_array_equal(a, b)
            self.assertTrue(np.all(np.diff(data.users[a]) > 0))

    def test_boundary_conditions(self):
        self.assertEqual(sample_indices(0), [])
        self.assertEqual(sample_indices(1), [0])
        self.assertEqual(sample_indices(33), [*range(31), 32])
        self.assertEqual(choose_k({3: .3, 2: .3-5e-13}), 2)
        self.assertEqual(choose_k({3: .3, 2: .3-2e-12}), 3)
        top = neighbors(np.zeros((12, 3)), np.zeros((1, 3)), np.arange(12))
        np.testing.assert_array_equal(top[0], np.arange(10))
        self.assertEqual(retained(top, top+3)[0], 7)

    def test_single_genre_evidence(self):
        rng = np.random.default_rng(42)
        counts = rng.integers(6, 46, (200, 18))
        data = Profiles(list(GENRES)+[f'Other{i}' for i in range(8)], np.arange(200), counts,
                        counts/counts.sum(axis=1, keepdims=True), np.repeat([0,1,2], [120,40,40]))
        with TemporaryDirectory() as tmp:
            for task in ('pca', 'kmeans'):
                folder = Path(tmp)/task
                result = evaluate(task, 'Action', data, folder)
                self.assertEqual(len(result['candidates']), 6 if task == 'pca' else 5)
                self.assertEqual(len(result['audit']), 32)
                self.assertEqual(result['audit'][-1]['user'], 199)
                self.assertTrue((folder/'model.joblib').is_file())
                if task == 'kmeans':
                    self.assertEqual(sum(c['count'] for c in result['clusters']), 40)
                    with np.load(folder/'assignments.npz') as d:
                        self.assertEqual(len(d['labels']), 200)
                        self.assertAlmostEqual(result['summary']['test_silhouette'], d['test_silhouette'].mean())
                else:
                    with np.load(folder/'neighbors.npz') as d:
                        self.assertEqual(d['original'].shape, (40, 10))
                        self.assertAlmostEqual(result['summary']['test_retention'], d['kept'].mean()/10)
            with self.assertRaises(ValueError):
                evaluate('pca', ['Action', 'Crime'], data, Path(tmp)/'bad')

    def test_program_validation_before_dispatch(self):
        source = body(GENRES)
        events = []

        def single(g):
            events.append(g)
            return {'summary': {'genre': g, 'score': len(g)}, 'audit': ['private']}

        result = Program.parse(source, GENRES).run(single)
        self.assertEqual(events, list(GENRES))
        self.assertEqual(result, [{'genre': g, 'score': len(g)} for g in GENRES])

        # Rich TypeScript: interface, type alias, comments, helper function, destructuring,
        # index loop, filtering/aggregation, and console.log.
        rich_ts = """
        // Full TypeScript syntax with interface, helper, destructuring and filtering
        interface SummaryRow { genre: string; score: number; }
        type OutputRow = SummaryRow & { doubled: number };
        const pick = (row: SummaryRow): OutputRow => ({ ...row, doubled: row.score * 2 });
        const targets: string[] = ["Action", "Comedy", "Drama"];
        let out: OutputRow[] = [];
        for (let i = 0; i < targets.length; i++) {
          const { summary } = await evaluate(targets[i]);
          console.log("evaluated", summary.genre);
          out.push(pick(summary as SummaryRow));
        }
        return out.filter((r) => r.score > 0);
        """
        events.clear()
        rich_result = Program.parse(rich_ts, ('Action', 'Comedy', 'Drama')).run(single)
        self.assertEqual(events, ['Action', 'Comedy', 'Drama'])
        self.assertEqual(rich_result, [
            {'genre': 'Action', 'score': 6, 'doubled': 12},
            {'genre': 'Comedy', 'score': 6, 'doubled': 12},
            {'genre': 'Drama', 'score': 5, 'doubled': 10},
        ])

        # Promise.all style orchestration works in deterministic call order.
        parallel_ts = """
        const list = ["Action", "Adventure"];
        const reports = await Promise.all(list.map(async (g: string) => {
          const r = await evaluate(g);
          return r.summary;
        }));
        return reports;
        """
        events.clear()
        par_result = Program.parse(parallel_ts, ('Action', 'Adventure')).run(single)
        self.assertEqual(events, ['Action', 'Adventure'])
        self.assertEqual(par_result, [
            {'genre': 'Action', 'score': 6},
            {'genre': 'Adventure', 'score': 9},
        ])

        # Invalid syntax is rejected at parse time before any side effect.
        for bad_syntax in ['', '   ', 'const x: string = ;', 'for (const x of [1] { return x; }']:
            with self.assertRaises(ValueError):
                Program.parse(bad_syntax, GENRES)

    def test_program_sandbox_security(self):
        def single(g):
            return {'summary': {'genre': g}, 'audit': []}

        # Host escape and dangerous APIs must be blocked or unavailable.
        blocked_programs = [
            'return eval("1 + 1");',
            'return (new Function("return 1"))();',
            'return (evaluate.constructor.constructor("return process"))();',
            'return typeof require !== "undefined" ? require("fs").readFileSync("/etc/passwd", "utf8") : (() => { throw new Error("blocked"); })();',
            'if (typeof process !== "undefined") return process.env; throw new Error("blocked");',
            'if (typeof fetch !== "undefined") return fetch("https://example.com"); throw new Error("blocked");',
            'while (true) {}',
        ]
        for code in blocked_programs:
            prog = Program.parse(code, ('Action',))
            with self.assertRaises(ValueError, msg=f'Should block: {code}'):
                prog.run(single, timeout_seconds=5.0, step_timeout_ms=300)

    def test_accounting_and_answer_accuracy(self):
        for wrong in [{}, {'prompt_tokens':10,'completion_tokens':20,'total_tokens':29}]:
            with self.assertRaises(ValueError):
                checked_usage(wrong)
        expected = [{'genre':'Action', 'k':2, 'score':.123456789}]
        self.assertEqual(check_answer('[{"genre":"Action","k":2,"score":0.123457}]', expected), [])
        self.assertTrue(check_answer('[{"genre":"Action","k":3,"score":0.123457}]', expected))

    def test_paired_protocol_and_tamper_detection(self):
        def fixture(task, genre, data, path):
            path.mkdir()
            report = {'summary': {'genre': genre, 'reason':'test-only'}, 'audit': ['detail']}
            dump(path/'report.json', report)
            return report

        with TemporaryDirectory() as temp, patch('movielens_agent.harness.experiment.evaluate', fixture):
            root = Path(temp)
            (root/'input').mkdir()
            dump(root/'input/split.json', {})
            for case, (_, genres) in CASES.items():
                for mode in MODES:
                    client = FixtureClient(self, genres, mode)
                    result = run_case(root, case, mode, None, client)
                    self.assertEqual(result['usage']['total_tokens'], 60)
                    self.assertEqual(result['business_calls'], len(genres))
                    self.assertEqual(result['interface_calls'], 1 if mode == 'ptc' else len(genres))
                    self.assertFalse(result['answer_errors'])
            self.assertEqual(len(verify(root)), 4)
            dump(root/'2.1-ptc/Action/report.json', {})
            with self.assertRaises(ValueError):
                verify(root)


class FixtureClient:
    settings = SimpleNamespace(model_name='offline-fixture', max_tokens=4096)

    def __init__(self, test, genres, mode):
        self.test, self.genres, self.mode = test, genres, mode

    def payload(self, messages, specs):
        return {'messages': messages, 'function': specs[0]['function']['name']}

    def complete(self, request):
        messages = request['messages']
        msg = {'role':'assistant','content':''}
        if len(messages) == 2:
            args = ([{'source':body(self.genres)}] if self.mode == 'ptc' else
                    [{'genre':g} for g in self.genres])
            msg['tool_calls'] = [{'id':str(i),'function':{'name':request['function'],
                                 'arguments':json.dumps(a)}} for i,a in enumerate(args)]
        else:
            feedback = [json.loads(x['content']) for x in messages if x['role']=='tool']
            self.test.assertEqual('detail' in str(feedback), self.mode=='standard')
            msg['content'] = json.dumps(feedback[0] if self.mode=='ptc' else [r['summary'] for r in feedback])
        return {'message':msg,'finish_reason':'stop',
                'usage':{'prompt_tokens':20,'completion_tokens':10,'total_tokens':30}}
