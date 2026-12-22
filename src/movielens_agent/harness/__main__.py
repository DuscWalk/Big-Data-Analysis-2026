"""Run on the experiment host: python -m movielens_agent.harness --help."""
import argparse
import getpass
import os
import sys
from pathlib import Path

from ..agent.model import CompatibleModel, ModelError
from ..agent.settings import Settings
from .experiment import CASES, MODES, run_case, verify
from .tools import load, prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'run', 'verify'])
    parser.add_argument('--root', type=Path, required=True, help='New, private experiment directory')
    parser.add_argument('--manifest', type=Path, help='Iteration 1 dataset-manifest.json (prepare only)')
    parser.add_argument('--model', help='Exact model name of the selected provider; required for run')
    parser.add_argument('--url', default='https://www.aidjapi.top/v1', help='OpenAI-compatible API base URL')
    parser.add_argument('--reasoning-effort', default=None, help='Optional reasoning_effort level (e.g. max)')
    parser.add_argument('--max-tokens', type=int, default=4096, help='Per-request max_tokens budget')
    parser.add_argument('--case', choices=CASES)
    parser.add_argument('--mode', choices=MODES)
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == 'prepare':
        data = prepare(args.root/'input', args.manifest)
        print('Eligible users:', len(data.users))
        return
    if args.command == 'verify':
        load(args.root/'input')
        for pair in verify(args.root):
            print(pair['case'], f"{pair['saving']:.2%}", 'answer mismatches:',
                  [len(pair[m]['answer_errors']) for m in MODES])
        return
    if not args.model:
        parser.error('Pass --model explicitly')
    data = load(args.root/'input')
    key = os.environ.get('HARNESS_API_KEY')
    if not key:
        key = getpass.getpass('API key (not saved): ') if sys.stdin.isatty() else sys.stdin.readline()
    if not key.strip():
        parser.error('Missing API key')
    settings = Settings(model_url=args.url, model_provider='primary',
                        model_name=args.model, model_api_key=key.strip(), max_tokens=args.max_tokens,
                        reasoning_effort=args.reasoning_effort, model_timeout=180, max_calls=12)
    client = CompatibleModel(settings)
    for case in ([args.case] if args.case else CASES):
        for mode in ([args.mode] if args.mode else MODES):
            folder = args.root/f'{case}-{mode}'
            if (folder/'result.json').is_file():
                print('Already recorded:', folder)
                continue
            if folder.exists():
                parser.error(f'Incomplete run at {folder}; archive before a new attempt')
            print('Starting', case, mode, flush=True)
            try:
                result = run_case(args.root, case, mode, data, client)
            except ModelError as exc:
                raise SystemExit(f'{exc.code}: {exc}') from None
            print(result['usage'], 'answer mismatches:', len(result['answer_errors']), flush=True)


if __name__ == '__main__':
    main()
