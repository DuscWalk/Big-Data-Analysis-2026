"""Foreground SSH demo supervisor. No key is written to disk or passed in argv."""
import json
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener


def main():
    if os.environ.get('USER') != 'movielens' or not Path('accepted').is_file():
        raise SystemExit('Use an accepted cloud release as movielens.')
    os.umask(0o077)
    # A second terminal must not take ownership of an existing demo.
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        check.bind(('127.0.0.1', 8774))
    key = sys.stdin.readline(4097).strip()
    if not key or len(key) >= 4096:
        raise SystemExit('Missing server-side model configuration.')
    code = secrets.token_hex(8)
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LANG', 'SSL_CERT_FILE') if k in os.environ}
    env.update(HARNESS_API_KEY=key, HARNESS_RUN_CODE=code, HARNESS_DEMO_ROOT=str(Path('demo').resolve()),
               PYTHONNOUSERSITE='1')
    child = subprocess.Popen(['bash', 'scripts/harness/serve-cloud.sh'], env=env,
                             stdin=subprocess.DEVNULL, start_new_session=True)
    client = build_opener(ProxyHandler({}))
    def shutdown(signum, frame):
        raise SystemExit(128 + signum)

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, shutdown)
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and child.poll() is None:
            try:
                with client.open('http://127.0.0.1:8774/api/v1/harness', timeout=2) as reply:
                    status = json.load(reply)
            except (OSError, ValueError):
                time.sleep(.4)
                continue
            if not (status.get('live') and status.get('pdf')):
                raise SystemExit('Incomplete cloud configuration.')
            break
        else:
            raise SystemExit('Cloud service did not become ready.')
        # This line goes solely to the operator's foreground SSH terminal.
        print('READY ' + code, flush=True)
        while child.poll() is None:
            if select.select([sys.stdin], [], [], 2)[0] and not sys.stdin.readline():
                return
        raise SystemExit('The cloud application stopped.')
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


if __name__ == '__main__':
    main()
