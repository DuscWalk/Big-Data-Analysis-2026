"""Paired, resumable by case (never by reusing another case's tool outputs)."""
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import platform
import time

import numpy as np
import scipy
import sklearn

from .program import Program
from .tools import GENRES, PARAMS, dump, evaluate, sha

CASES = {'2.1': ('pca', GENRES[:1]), '2.2': ('pca', GENRES),
         '3.1': ('kmeans', GENRES[:1]), '3.2': ('kmeans', GENRES)}
MODES = ('standard', 'ptc')
USAGE = ('prompt_tokens', 'completion_tokens', 'total_tokens')
SYSTEM = ('你是数据分析助手。仅调用本轮提供的接口。若提供 evaluate，按指定顺序直接发起每类一次的独立调用，'
          '尽量在一条消息中发出所有调用；若提供 run_typescript，提交一段 TypeScript 异步函数体程序来编排所有调用并汇总摘要，一次提交。'
          '收到所有结果后只输出 JSON 数组，逐行原样复制每类 summary 对象（如已收到摘要数组则直接复述）。'
          '只使用实际结果，保留异常及原因，不要 Markdown、解释或额外字段。')
FIELDS = {
    'pca': 'd,compression,test_retention,test_rmse,status,fallback,sampled,worst_user,worst_kept',
    'kmeans': 'k,validation_silhouette,test_silhouette,test_msd,check,sampled,worst_user,worst_silhouette',
}


def prompt(case):
    task, genres = CASES[case]
    subject = ('PCA 降维、近邻保留与回退核查' if task == 'pca' else 'K-Means 分群、偏好与边界用户核查')
    return (f'任务 {case}：完成 {subject}。依次分析 {json.dumps(genres)}。'
            '每个类型恰好独立评估一次，不遗漏、不复用，保存完整报告和核查明细。'
            f'每类一行汇总：genre,fit,validation,test,{FIELDS[task]}。')


def definition(mode, genres):
    if mode == 'standard':
        name, key = 'evaluate', 'genre'
        schema = {'type': 'string', 'enum': list(genres)}
        desc = '传入单个电影类型。执行当前任务的全部步骤，保存并返回完整报告，含 summary、候选比较和抽查明细。'
    elif mode == 'ptc':
        name, key = 'run_typescript', 'source'
        schema = {'type': 'string'}
        desc = ('在隔离的 TypeScript 沙箱中执行一段异步函数体代码（直接写函数体语句并用 return 返回最终 JSON 结果，'
                '不要写 export 或外层函数包装；支持 TypeScript 类型标注、interface/type、循环、条件、解构、数组方法和辅助函数）。'
                '环境已注入全局异步函数 evaluate(genre: string): Promise<{ summary: Record<string, unknown>, '
                'candidates: unknown[], audit: unknown[], clusters?: unknown[] }>。'
                '每次调用 await evaluate(genre) 独立评估单个电影类型、落盘保存完整报告与明细并返回完整报告对象；'
                '请在程序中循环调用、筛选并汇总所需字段，只 return 摘要回传给模型。')
    else:
        raise ValueError('Unknown mode')
    return {'type': 'function', 'function': {'name': name, 'description': desc, 'parameters': {
        'type': 'object', 'properties': {key: schema}, 'required': [key], 'additionalProperties': False}}}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def is_json(text):
    try:
        json.loads(text)
    except (TypeError, ValueError):
        return False
    return True


def checked_usage(raw):
    if not all(type(raw.get(k)) is int and raw[k] >= 0 for k in USAGE):
        raise ValueError('Missing API token usage; no estimates allowed')
    if not raw['prompt_tokens'] or raw['total_tokens'] != raw['prompt_tokens'] + raw['completion_tokens']:
        raise ValueError('Inconsistent API usage')
    return {k: raw[k] for k in USAGE}


def parse_answer_rows(text):
    if not isinstance(text, str):
        raise ValueError('not string')
    body = text.strip()
    if body.startswith('```'):
        lines = body.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith('```'):
            body = '\n'.join(lines[1:-1]).strip()
    try:
        return json.loads(body)
    except ValueError:
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        if not lines:
            raise
        items = [json.loads(line) for line in lines]
        if all(isinstance(item, dict) for item in items):
            return items
        raise


def check_answer(text, expected):
    # An incorrect model answer is an experimental observation, not a reason to edit a row.
    try:
        actual = parse_answer_rows(text)
    except (ValueError, TypeError):
        return ['invalid JSON']
    if not isinstance(actual, list) or len(actual) != len(expected):
        return ['wrong row count']
    errors = []
    for row, truth in zip(actual, expected):
        if not isinstance(row, dict) or row.keys() != truth.keys():
            errors.append(truth['genre'] + ': fields')
            continue
        for field, value in truth.items():
            got = row[field]
            if isinstance(value, float):
                same = type(got) in (int, float) and math.isclose(got, value, rel_tol=0, abs_tol=1e-6)
            else:
                same = type(got) is type(value) and got == value
            if not same:
                errors.append(f"{truth['genre']}: {field}")
    return errors


def metadata(directory, model):
    meta = {'model': model.settings.model_name, 'temperature': 0, 'max_tokens': model.settings.max_tokens,
            'split_sha256': sha(directory / 'input/split.json'),
            'python': platform.python_version(), 'numpy': np.__version__, 'scipy': scipy.__version__,
            'sklearn': sklearn.__version__, 'kmeans': PARAMS, 'ptc_runtime': 'node-vm-ts-sandbox',
            'code': {p.name: sha(p) for p in sorted(Path(__file__).parent.iterdir())
                     if p.suffix in ('.py', '.cjs')}}
    if getattr(model.settings, 'reasoning_effort', None):
        meta['reasoning_effort'] = model.settings.reasoning_effort
    return meta


def run_case(root, case, mode, data, model):
    task, genres = CASES[case]
    folder = root / f'{case}-{mode}'
    folder.mkdir(parents=True, exist_ok=False)
    spec = definition(mode, genres)
    messages = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt(case)}]
    config = metadata(root, model)
    dump(folder / 'request.json', {'config': config, 'prompt': messages, 'tool': spec})
    events, rows, calls, reports = [], [], [], {}
    returned = 0

    def log(event, **values):
        item = dict(at=datetime.now(timezone.utc).isoformat(), event=event, **values)
        with (folder / 'trace.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(encode(item)+'\n')
        events.append(item)

    def single(genre):
        if len(rows) == len(genres) or genres[len(rows)] != genre:
            raise ValueError('Unexpected business call')
        path = folder / genre
        start = time.monotonic()
        result = evaluate(task, genre, data, path)
        reports[genre] = sha(path / 'report.json')
        log('evaluate', genre=genre, ordinal=len(rows)+1, digest=reports[genre],
            seconds=round(time.monotonic()-start, 4))
        rows.append(result['summary'])
        return result

    for round_id in range(1, len(genres)+4):
        payload = model.payload(messages, [spec])
        # The existing interactive client forces sequential requests. Here the provider may
        # emit ten separate calls in one message. Both arms use identical decoding options.
        payload.pop('parallel_tool_calls', None)
        log('request', round=round_id)
        response = model.complete(payload)
        usage = checked_usage(response['usage'])
        message = response['message']
        actions = message.get('tool_calls', [])
        log('response', round=round_id, usage=usage, actions=actions, finish=response['finish_reason'])
        calls.append(usage)
        messages.append(message)
        if not actions:
            if len(rows) != len(genres):
                raise ValueError('Model stopped before completing requested genres')
            answer = message['content']
            (folder / 'answer.txt').write_text(answer, encoding='utf-8')
            errors = check_answer(answer, rows)
            totals = {k: sum(u[k] for u in calls) for k in USAGE}
            result = dict(case=case, mode=mode, usage=totals, requests=len(calls), business_calls=len(rows),
                          interface_calls=sum(len(e['actions']) for e in events if e['event']=='response'),
                          returned_bytes=returned, answer_errors=errors, reports=reports, rows=rows)
            dump(folder / 'result.json', result)
            return result
        try:
            if any(a['function']['name'] != spec['function']['name'] for a in actions):
                raise ValueError('Wrong interface')
            args = [json.loads(a['function']['arguments']) for a in actions]
            if mode == 'standard':
                expected = [{'genre': g} for g in genres[len(rows):len(rows)+len(args)]]
                if args != expected:
                    raise ValueError('Only the next genre(s), in order, once per call')
            else:
                if rows or len(args) != 1 or not isinstance(args[0], dict) or set(args[0]) != {'source'}:
                    raise ValueError('Submit exactly one TypeScript program')
                source = args[0]['source']
                program = Program.parse(source, genres)
        except (ValueError, TypeError) as exc:
            # Schema failures are recoverable only before dispatch. Never replay a computation.
            log('rejected', reason=str(exc))
            outputs = [{'error': str(exc), 'remaining': list(genres[len(rows):])} for _ in actions]
        else:
            if mode == 'standard':
                outputs = [single(a['genre']) for a in args]
                log('dispatch', count=len(actions))
            else:
                prog_path = folder / 'program.ts'
                try:
                    value = program.run(single)
                    if len(rows) == 0:
                        raise ValueError('TypeScript program returned without calling evaluate(genre)')
                    if len(rows) != len(genres):
                        raise ValueError(f'TypeScript program evaluated {len(rows)}/{len(genres)} requested genres')
                except ValueError as exc:
                    if len(rows) == 0:
                        log('rejected', reason=str(exc))
                        outputs = [{'error': str(exc), 'remaining': list(genres)}]
                    else:
                        raise
                else:
                    prog_path.write_text(source, encoding='utf-8')
                    outputs = [value]
                    log('dispatch', count=len(rows))
        for action, output in zip(actions, outputs, strict=True):
            body = encode(output)
            size = len(body.encode('utf-8'))
            returned += size
            log('return', call_id=action['id'], bytes=size)
            messages.append({'role': 'tool', 'tool_call_id': action['id'], 'content': body})
    raise ValueError('Model request budget exhausted')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def verify(root):
    comparisons, results = [], {}
    config = None
    for case, (task, genres) in CASES.items():
        pair = []
        for mode in MODES:
            folder = root / f'{case}-{mode}'
            run, request = read(folder/'result.json'), read(folder/'request.json')
            if config is None:
                config = request['config']
            if (config != request['config'] or config['split_sha256'] != sha(root/'input/split.json') or
                request['prompt'] != [{'role':'system', 'content':SYSTEM}, {'role':'user', 'content':prompt(case)}]
                or request['tool'] != definition(mode, genres) or (run['case'], run['mode']) != (case, mode)):
                raise ValueError('Mismatched experimental controls')
            log = [json.loads(x) for x in (folder/'trace.jsonl').read_text().splitlines()]
            actions = [e for e in log if e['event']=='evaluate']
            uses = [checked_usage(e['usage']) for e in log if e['event']=='response']
            if ([e['genre'] for e in actions] != list(genres) or run['business_calls'] != len(genres)
                or len(uses) != run['requests'] or len(uses) != sum(e['event']=='request' for e in log)
                or run['usage'] != {k: sum(u[k] for u in uses) for k in USAGE}
                or run['returned_bytes'] != sum(e['bytes'] for e in log if e['event']=='return')):
                raise ValueError(f'Invalid trace for {case} {mode}')
            if mode == 'ptc':
                source = (folder/'program.ts').read_text(encoding='utf-8')
                Program.parse(source, genres)
                if not any(a['function']['name'] == 'run_typescript' and
                           json.loads(a['function']['arguments']) == {'source': source}
                           for e in log if e['event'] == 'response' and e.get('actions')
                           for a in e['actions'] if is_json(a['function']['arguments'])):
                    raise ValueError('Program was not present in model trace')
            for event, row in zip(actions, run['rows'], strict=True):
                genre = event['genre']
                report = folder/genre/'report.json'
                if (sha(report) != event['digest'] or event['digest'] != run['reports'][genre]
                    or read(report)['summary'] != row or row['genre'] != genre):
                    raise ValueError('Report changed')
                if 'reason' not in row:
                    extra = 'neighbors.npz' if task == 'pca' else 'assignments.npz'
                    if not all((folder/genre/f).is_file() for f in ('model.joblib', extra)):
                        raise ValueError('Model or evidence missing')
            if check_answer((folder/'answer.txt').read_text(), run['rows']) != run['answer_errors']:
                raise ValueError('Answer changed')
            results[case, mode] = run
            pair.append(run)
        standard, ptc = pair
        if standard['reports'] != ptc['reports']:
            raise ValueError(f'{case}: reports differ across modes')
        if len(genres) > 1 and results[case[0]+'.1', 'standard']['reports']['Action'] != standard['reports']['Action']:
            raise ValueError('Action differs between the specialist and batch cases')
        comparisons.append(dict(case=case, saving=1-ptc['usage']['total_tokens']/standard['usage']['total_tokens'],
                                standard=standard, ptc=ptc))
        with (root/f'{case}.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            fields = dict.fromkeys(k for row in standard['rows'] for k in row)
            writer = csv.DictWriter(stream, fieldnames=list(fields))
            writer.writeheader()
            writer.writerows(standard['rows'])
    dump(root/'comparison.json', {'config':config, 'pairs': comparisons})
    return comparisons
