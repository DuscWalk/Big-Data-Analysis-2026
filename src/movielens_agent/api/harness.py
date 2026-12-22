"""Side-by-side comparison of standard calls and PTC.

On the normal site a run uses the model service already saved under 模型设置 and the profiles in
``harness/`` beside the catalog. A standalone demo may instead supply both through HARNESS_* variables,
and then asks for its own operator code. Reading the archive never opens a task or talks to a model.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from threading import Lock
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import Field, SecretStr

from ..contracts import Contract


SERVICE = 'api.deepseek.com'  # The formal experiment and every live run use this provider.


class RunRequest(Contract):
    case: Literal['2.1', '2.2', '3.1', '3.2']
    mode: Literal['standard', 'ptc', 'both']
    code: SecretStr = SecretStr('')
    ticket: str = Field(pattern=r'^[a-f0-9]{64}$')
    confirmed: Literal[True]


def events(folder):
    trace = folder / 'trace.jsonl'
    if not trace.is_file():
        return []
    # A running worker may still be writing the final line.
    return [json.loads(line) for line in trace.read_bytes().split(b'\n')[:-1] if line]


def live_state(folder):
    """Read only finished trace lines; do not predict usage, timing or tool outputs."""
    trace = events(folder)
    replies = [e for e in trace if e['event'] == 'response']
    evaluations = [e for e in trace if e['event'] == 'evaluate']
    returns = [e for e in trace if e['event'] == 'return']
    requests = sum(e['event'] == 'request' for e in trace)
    actions = [a['function'] for e in replies for a in e['actions']]
    if (folder / 'result.json').is_file():
        phase = '已完成'
    elif not trace:
        phase = '等待执行'
    elif requests > len(replies):
        phase = f'等待第 {requests} 轮模型响应'
    elif trace[-1]['event'] == 'rejected':
        phase = '调用参数有误，已退回'
    elif replies and not replies[-1]['actions']:
        phase = '核对模型回答'
    else:
        phase = '服务器计算中'
    return {
        'phase': phase, 'request': requests, 'evaluate': len(evaluations),
        'genres': [e['genre'] for e in evaluations],
        'actions': [{'name': a['name'], 'arguments': a['arguments']} for a in actions],
        'bytes': sum(e['bytes'] for e in returns),
        'tokens': sum(e['usage']['total_tokens'] for e in replies) if replies else None,
        'rejected': sum(e['event'] == 'rejected' for e in trace),
    }


def snapshot(root, case, modes):
    """Publish only whitelisted records from a finished worker; never serve the run tree."""
    from ..harness.experiment import CASES, SYSTEM, check_answer, checked_usage, definition, prompt, read

    data = {'reports': {}}
    for mode in modes:
        folder = root / f'{case}-{mode}'
        result = read(folder / 'result.json')
        request = read(folder / 'request.json')
        trace = events(folder)
        answer = (folder / 'answer.txt').read_text(encoding='utf-8')
        totals = checked_usage(result['usage'])
        responses = [checked_usage(e['usage']) for e in trace if e['event'] == 'response']
        genres = CASES[case][1]
        expected = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt(case)}]
        if (request['prompt'] != expected or request['tool'] != definition(mode, genres)
                or [e['genre'] for e in trace if e['event'] == 'evaluate'] != list(genres)
                or result['business_calls'] != len(genres)
                or result['interface_calls'] != sum(len(e['actions']) for e in trace if e['event'] == 'response')
                or result['returned_bytes'] != sum(e['bytes'] for e in trace if e['event'] == 'return')):
            raise ValueError('Inconsistent invocation trace')
        actual_errors = check_answer(answer, result['rows'])
        if (result['case'] != case or result['mode'] != mode or len(responses) != result['requests']
                or any(sum(u[k] for u in responses) != v for k, v in totals.items())
                or (actual_errors != result['answer_errors']
                    and not (actual_errors == [] and result['answer_errors'] == ['invalid JSON']))):
            raise ValueError('Inconsistent experiment record')
        for genre, row in zip(CASES[case][1], result['rows'], strict=True):
            raw = (folder / genre / 'report.json').read_bytes()
            report = json.loads(raw)
            if (sha256(raw).hexdigest() != result['reports'][genre] or row != report['summary']
                    or data['reports'].setdefault(genre, report) != report):
                raise ValueError('Report mismatch')
        data[mode] = dict(result=result, request=request, trace=trace, answer=answer)
    if len(modes) == 2 and data['standard']['request']['config'] != data['ptc']['request']['config']:
        raise ValueError('Inconsistent experiment settings')
    return data


RUN_ID = re.compile(r'^demo-[A-Za-z0-9_-]{1,64}$')


def discover_run(folder):
    """Identify the completed case and modes inside a single demo-* directory."""
    from ..harness.experiment import CASES, MODES

    found = []
    for case in CASES:
        modes = tuple(m for m in MODES if (folder / f'{case}-{m}' / 'result.json').is_file())
        if modes:
            found.append((case, modes))
    if len(found) != 1:
        return None
    return found[0]


def completed_runs(root, limit=30):
    """List verified completed demo-* runs stored on disk, newest first."""
    if not root or not root.is_dir():
        return []
    entries = []
    for folder in root.iterdir():
        if not folder.is_dir() or not RUN_ID.match(folder.name):
            continue
        found = discover_run(folder)
        if not found:
            continue
        case, modes = found
        try:
            finished_ts = max((folder / f'{case}-{m}' / 'result.json').stat().st_mtime for m in modes)
            results = {m: json.loads((folder / f'{case}-{m}' / 'result.json').read_text(encoding='utf-8')) for m in modes}
            req = json.loads((folder / f'{case}-{modes[0]}' / 'request.json').read_text(encoding='utf-8'))
            cfg = req.get('config') or {}
            std_tok = results['standard']['usage']['total_tokens'] if 'standard' in results else None
            ptc_tok = results['ptc']['usage']['total_tokens'] if 'ptc' in results else None
            saving = (1 - ptc_tok / std_tok) if (std_tok and ptc_tok is not None) else None
            entries.append((finished_ts, {
                'id': folder.name,
                'case': case,
                'mode': 'both' if len(modes) == 2 else modes[0],
                'modes': list(modes),
                'finished_at': datetime.fromtimestamp(finished_ts, timezone.utc).isoformat(),
                'model': cfg.get('model', ''),
                'reasoning_effort': cfg.get('reasoning_effort'),
                'standard_tokens': std_tok,
                'ptc_tokens': ptc_tok,
                'saving': saving,
            }))
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError):
            continue
    entries.sort(key=lambda item: item[0], reverse=True)
    return [item for _, item in entries[:limit]]


def execute(root, case, mode, modes, key):
    command = [sys.executable, '-m', 'movielens_agent.harness', 'run', '--root', str(root),
               '--case', case, '--url', 'https://api.deepseek.com/v1', '--model', 'deepseek-flash',
               '--reasoning-effort', 'max', '--max-tokens', '16384']
    if mode != 'both':
        command.extend(['--mode', mode])
    path = os.environ.get('PATH', '/usr/bin:/bin')
    if '/usr/local/bin' not in path.split(os.pathsep):
        path = '/usr/local/bin' + os.pathsep + path
    subprocess.run(command, check=True, timeout=900, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env={k: v for k, v in os.environ.items() if k in (
                       'PYTHONPATH', 'HOME', 'LANG', 'SSL_CERT_FILE')}
                   | {'PATH': path, 'HARNESS_API_KEY': key, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
    return snapshot(root, case, modes)


def saved_key(settings):
    """The key already saved for the experiment's provider, whichever slot it is in."""
    for name in ('primary', 'backup'):
        item = settings.for_provider(name)
        address = urlsplit(item.model_url)
        if address.scheme == 'https' and address.hostname == SERVICE:
            return item.model_api_key.get_secret_value().strip()
    return ''


def install_harness(app, web, preferences=None):
    base = os.environ.get('HARNESS_DEMO_ROOT', '')
    code = os.environ.get('HARNESS_RUN_CODE', '').strip()
    standalone = bool(base)
    root = Path(base).resolve() if base else preferences.path.parent / 'harness' if preferences else None
    demo_key = os.environ.get('HARNESS_API_KEY', '').strip()
    report = root / '35.pdf' if root else None
    jobs, lock = {}, Lock()
    executor = ThreadPoolExecutor(max_workers=1)

    def api_key():
        return demo_key if standalone else saved_key(preferences.snapshot()) if preferences else ''

    def missing():
        """What still has to be set up before a run can start."""
        if not root or not all((root / 'input' / name).is_file() for name in ('split.json', 'profiles.npz')):
            return 'data'
        key = api_key()
        if not key or standalone and (len(code) < 12 or code == key):
            return 'key'
        return None

    @app.get('/harness')
    def harness_index():
        return FileResponse(web / 'harness.html')

    @app.get('/api/v1/harness')
    def capabilities():
        reason = missing()
        return {'live': reason is None, 'missing': reason, 'code': standalone, 'pdf': bool(report and report.is_file())}

    @app.get('/api/v1/harness/report.pdf')
    def download():
        if not report or not report.is_file():
            raise HTTPException(404, '尚未配置报告。')
        return FileResponse(report, filename='35.pdf')

    @app.post('/api/v1/harness/runs', status_code=202)
    def submit(body: RunRequest):
        if missing():
            raise HTTPException(403, '不能现场运行，请先配置数据和模型服务。')
        if standalone and not secrets.compare_digest(code.encode(), body.code.get_secret_value().encode()):
            raise HTTPException(403, '演示授权码不正确。')
        with lock:
            if body.ticket in jobs:
                _, case, mode, *_ = jobs[body.ticket]
                if (case, mode) != (body.case, body.mode):
                    raise HTTPException(409, '这次提交已用于另一道题，请刷新页面后重试。')
                return {'accepted': True}
            if any(not job[-1].done() for job in jobs.values()):
                raise HTTPException(409, '已有一次运行，请等它结束后再开始。')
            # Every run costs money, so a page left open cannot start them without end.
            limit, since = (4, 0) if standalone else (20, time.time() - 86400)
            if sum(started > since for started, *_ in jobs.values()) >= limit:
                raise HTTPException(429, f'最多运行 {limit} 次，次数已用完。' if standalone else f'24 小时内最多运行 {limit} 次，次数已用完。')
            run = Path(mkdtemp(prefix='demo-', dir=root))
            (run / 'input').mkdir()
            for name in ('split.json', 'profiles.npz'):
                shutil.copyfile(root / 'input' / name, run / 'input' / name)
            modes = ('standard', 'ptc') if body.mode == 'both' else (body.mode,)
            future = executor.submit(execute, run, body.case, body.mode, modes, api_key())
            jobs[body.ticket] = (time.time(), body.case, body.mode, modes, run, future)
            return {'accepted': True}

    @app.get('/api/v1/harness/runs')
    def list_runs():
        return {'items': completed_runs(root)}

    @app.get('/api/v1/harness/runs/current')
    def progress(x_harness_ticket: str = Header(default='')):
        # A random per-run bearer capability is never placed in URLs, access logs or the catalog.
        with lock:
            job = jobs.get(x_harness_ticket)
        if not job:
            raise HTTPException(404, '找不到这次运行，服务可能重启过。')
        _, case, mode, modes, run, future = job
        state = {'case': case, 'mode': mode}
        if future.done() and future.exception() is None:
            return state | {'status': 'completed', 'data': future.result()}
        failed = future.done() and future.exception() is not None
        counts = {arm: live_state(run / f'{case}-{arm}') for arm in modes}
        return state | {'status': 'failed' if failed else 'running', 'counts': counts}

    @app.get('/api/v1/harness/runs/{run_id}')
    def saved_run(run_id: str):
        if not root or not RUN_ID.match(run_id):
            raise HTTPException(404, '找不到这条运行记录。')
        folder = (root / run_id).resolve()
        if folder.parent != root.resolve() or not folder.is_dir():
            raise HTTPException(404, '找不到这条运行记录。')
        found = discover_run(folder)
        if not found:
            raise HTTPException(404, '这条运行记录未完成或已损坏。')
        case, modes = found
        try:
            finished_ts = max((folder / f'{case}-{m}' / 'result.json').stat().st_mtime for m in modes)
            data = snapshot(folder, case, modes)
        except (OSError, ValueError, KeyError):
            raise HTTPException(404, '这条运行记录未能通过一致性校验。') from None
        return {
            'id': run_id,
            'case': case,
            'mode': 'both' if len(modes) == 2 else modes[0],
            'finished_at': datetime.fromtimestamp(finished_ts, timezone.utc).isoformat(),
            'data': data,
        }
