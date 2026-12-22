"""Replay integrity and gated live launch; never make a paid request in tests."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from movielens_agent.agent.preferences import ModelPreferences
from movielens_agent.agent.settings import Settings
from movielens_agent.api.harness import install_harness, live_state, saved_key, snapshot
from movielens_agent.harness.tools import dump
from movielens_agent.harness.experiment import CASES, MODES, check_answer, prompt

WEB = Path(__file__).resolve().parents[1] / 'src/movielens_agent/web'


class HarnessWebTests(unittest.TestCase):
    def client(self):
        app = FastAPI()
        install_harness(app, WEB)
        return TestClient(app)

    def test_replay(self):
        with patch.dict(os.environ, {}, clear=True):
            client = self.client()
        self.assertIn('/harness', (WEB / 'index.html').read_text())
        page = client.get('/harness').text
        self.assertIn('调用轨迹', page)
        self.assertIn('id="live-tab" aria-pressed="true"', page)
        self.assertIn('id="recent-tab" aria-pressed="false"', page)
        self.assertIn('id="history-tab" aria-pressed="false"', page)
        self.assertIn('实验提示词与工具定义', page)
        self.assertFalse(client.get('/api/v1/harness').json()['live'])
        archive = json.loads((WEB / 'harness-archive.json').read_text())
        self.assertEqual(set(archive), set(CASES))
        for case, pair in archive.items():
            self.assertEqual(pair['standard']['result']['reports'], pair['ptc']['result']['reports'])
            for mode in MODES:
                data = pair[mode]
                result = data['result']
                self.assertEqual(data['request']['prompt'][1]['content'], prompt(case))
                self.assertEqual([pair['reports'][g]['summary'] for g in CASES[case][1]], result['rows'])
                self.assertEqual(check_answer(json.dumps(data['answer']), result['rows']), [])
                self.assertEqual(sum(e['usage']['total_tokens'] for e in data['trace'] if e['event'] == 'response'),
                                 result['usage']['total_tokens'])
                self.assertEqual(sum(e['bytes'] for e in data['trace'] if e['event'] == 'return'), result['returned_bytes'])

    def test_snapshot_checks_live_reports_and_usage(self):
        pair = json.loads((WEB / 'harness-archive.json').read_text())['2.1']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in MODES:
                folder = root / f'2.1-{mode}'
                (folder / 'Action').mkdir(parents=True)
                dump(folder / 'Action/report.json', pair['reports']['Action'])
                for name in ['request', 'result']:
                    dump(folder / (name + '.json'), pair[mode][name])
                dump(folder / 'answer.txt', pair[mode]['answer'])
                (folder / 'trace.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in pair[mode]['trace']))
            view = snapshot(root, '2.1', MODES)
            self.assertEqual(view['reports'], pair['reports'])
            self.assertEqual(snapshot(root, '2.1', ('ptc',))['ptc'], view['ptc'])
            altered = pair['standard']['result'] | {'returned_bytes': 0}
            dump(root / '2.1-standard/result.json', altered)
            with self.assertRaises(ValueError):
                snapshot(root, '2.1', MODES)
            dump(root / '2.1-ptc/Action/report.json', {})
            with self.assertRaises(ValueError):
                snapshot(root, '2.1', ('ptc',))

    def test_running_status_uses_complete_events_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertIsNone(live_state(folder)['tokens'])
            trace = folder / 'trace.jsonl'
            action = {'function': {'name': 'evaluate', 'arguments': '{"genre":"Action"}'}}
            items = [{'event': 'request'}, {'event': 'response', 'actions': [action],
                     'usage': {'total_tokens': 121}}, {'event': 'evaluate', 'genre': 'Action'},
                     {'event': 'return', 'bytes': 257}, {'event': 'request'}]
            trace.write_bytes((''.join(json.dumps(e) + '\n' for e in items) + '{"event":').encode())
            info = live_state(folder)
            self.assertEqual(info['phase'], '等待第 2 轮模型响应')
            self.assertEqual(info['tokens'], 121)
            self.assertEqual(info['bytes'], 257)
            self.assertEqual(info['genres'], ['Action'])
            self.assertEqual(info['actions'], [action['function']])

    def test_operator_code_must_not_be_the_model_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'input'
            directory.mkdir()
            for name in ['profiles.npz', 'split.json']:
                (directory / name).touch()
            with patch.dict(os.environ, HARNESS_DEMO_ROOT=tmp, HARNESS_API_KEY='fixture-do-not-use',
                            HARNESS_RUN_CODE='fixture-do-not-use'):
                self.assertFalse(self.client().get('/api/v1/harness').json()['live'])

    def test_normal_site_needs_no_operator_code(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            def client(url):
                app = FastAPI()
                install_harness(app, WEB, ModelPreferences(Settings(catalog=Path(tmp) / 'catalog.sqlite3',
                    backup_url=url, backup_name='chat-model', backup_api_key='fixture-key')))
                return TestClient(app)

            self.assertEqual(client('https://api.deepseek.com/v1').get('/api/v1/harness').json()['missing'], 'data')
            directory = Path(tmp) / 'harness/input'
            directory.mkdir(parents=True)
            for name in ['profiles.npz', 'split.json']:
                (directory / name).touch()
            # A key for some other service is never sent to the experiment's provider.
            self.assertEqual(client('https://example.org/v1').get('/api/v1/harness').json()['missing'], 'key')
            self.assertEqual(saved_key(Settings(model_url='http://api.deepseek.com/v1', model_api_key='fixture-key')), '')
            site = client('https://api.deepseek.com/v1')
            self.assertEqual(site.get('/api/v1/harness').json(), {'live': True, 'missing': None, 'code': False, 'pdf': False})
            body = dict(case='2.2', mode='both', confirmed=True)
            with patch('movielens_agent.api.harness.ThreadPoolExecutor.submit') as submit:
                submit.return_value.done.return_value = True
                for index in range(20):
                    self.assertEqual(site.post('/api/v1/harness/runs', json=body | {'ticket': f'{index:064x}'}).status_code, 202)
                self.assertEqual(submit.call_args.args[-1], 'fixture-key')
                self.assertEqual(site.post('/api/v1/harness/runs', json=body | {'ticket': 'f' * 64}).status_code, 429)
                self.assertEqual(site.post('/api/v1/harness/runs', json=body | {'ticket': 'e' * 64, 'confirmed': False}).status_code, 422)

    def test_launch_is_private_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'input'
            directory.mkdir()
            for name in ['profiles.npz', 'split.json']:
                (directory / name).touch()
            code = 'fake-demo-operator'
            with patch.dict(os.environ, HARNESS_DEMO_ROOT=tmp, HARNESS_API_KEY='fixture', HARNESS_RUN_CODE=code):
                client = self.client()
            url = '/api/v1/harness/runs'
            body = dict(case='2.2', mode='both', ticket='b'*64, code=code, confirmed=True)
            with patch('movielens_agent.api.harness.ThreadPoolExecutor.submit') as submit:
                self.assertEqual(client.post(url, json=body | {'code': 'bad'}).status_code, 403)
                submit.return_value.done.return_value = False
                for _ in range(2):
                    self.assertEqual(client.post(url, json=body).status_code, 202)
                self.assertEqual(client.post(url, json=body | {'ticket': 'c'*64}).status_code, 409)
                submit.assert_called_once()
                self.assertEqual(client.get(url + '/current').status_code, 404)
                response = client.get(url + '/current', headers={'X-Harness-Ticket': body['ticket']})
                self.assertEqual(response.json()['status'], 'running')
                self.assertNotIn(code, response.text)

    def test_recent_runs_list_and_detail_whitelist(self):
        pair = json.loads((WEB / 'harness-archive.json').read_text())['2.1']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / 'demo-check01'
            for mode in MODES:
                folder = run_dir / f'2.1-{mode}'
                (folder / 'Action').mkdir(parents=True)
                dump(folder / 'Action/report.json', pair['reports']['Action'])
                for name in ['request', 'result']:
                    dump(folder / (name + '.json'), pair[mode][name])
                dump(folder / 'answer.txt', pair[mode]['answer'])
                (folder / 'trace.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in pair[mode]['trace']))
            with patch.dict(os.environ, HARNESS_DEMO_ROOT=tmp, HARNESS_API_KEY='fixture', HARNESS_RUN_CODE='fake-demo-operator'):
                client = self.client()
            listed = client.get('/api/v1/harness/runs')
            self.assertEqual(listed.status_code, 200)
            items = listed.json()['items']
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]['id'], 'demo-check01')
            self.assertEqual(items[0]['case'], '2.1')
            detail = client.get('/api/v1/harness/runs/demo-check01')
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.json()['data']['reports'], pair['reports'])
            self.assertEqual(client.get('/api/v1/harness/runs/not-a-demo').status_code, 404)
            self.assertEqual(client.get('/api/v1/harness/runs/demo-..').status_code, 404)
