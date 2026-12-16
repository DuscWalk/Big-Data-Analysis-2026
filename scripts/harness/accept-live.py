"""One explicitly requested, billable web acceptance. Never invoked by staging or CI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    if (sys.argv[1:] != ['--confirm-billable'] or os.environ.get('USER') != 'movielens'
            or not Path('accepted').is_file()):
        raise SystemExit('Requires an accepted cloud release and explicit billing confirmation.')
    from playwright.sync_api import expect, sync_playwright

    secret = sys.stdin.readline(4097).strip()
    if not secret or len(secret) >= 4096:
        raise SystemExit('Missing model configuration.')
    # The supervisor receives the API key, the browser receives only a one-session operator code.
    with sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True, **(
            {'executable_path': os.environ['HARNESS_BROWSER']} if os.environ.get('HARNESS_BROWSER') else {}))
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors, submissions, finished = [], [], []
        page.on('pageerror', lambda exc: errors.append(type(exc).__name__))

        def observe(response):
            if response.url.endswith('/harness/runs') and response.request.method == 'POST':
                submissions.append(response.status)
            if response.url.endswith('/runs/current') and response.ok:
                state = response.json()
                if state.get('status') in ('completed', 'failed'):
                    finished.append(state)

        page.on('response', observe)
        server = subprocess.Popen([sys.executable, 'scripts/harness/session-cloud.py'],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            server.stdin.write(secret + '\n')
            server.stdin.flush()
            del secret
            ready = server.stdout.readline().strip().split()
            if len(ready) != 2 or ready[0] != 'READY':
                raise SystemExit('The cloud session is not available.')
            page.goto('http://127.0.0.1:8774/harness')
            expect(page.locator('#run')).to_be_enabled(timeout=15000)
            expect(page.locator('#live-tab')).to_have_attribute('aria-pressed', 'true')
            page.locator('[data-case="2.1"]').click()
            page.locator('#mode').select_option('both')
            page.locator('#run').click()
            page.locator('#code').fill(ready[1])
            page.locator('#submit').click()
            deadline = time.monotonic() + 930
            while not finished and time.monotonic() < deadline:
                page.wait_for_timeout(1000)
                if submissions and submissions != [202]:
                    raise SystemExit('Unexpected submission status; not retrying.')
                if errors or server.poll() is not None:
                    raise SystemExit('Browser or session error; not retrying.')
            if not finished or finished[0]['status'] != 'completed':
                raise SystemExit('Live run not completed; inspect the cloud run directory. No retry.')
            expect(page.locator('#source')).to_contain_text('已完成')
            expect(page.locator('#all')).to_be_hidden()
            expect(page.locator('#lanes .ptc pre')).to_contain_text('await evaluate')
            expect(page.locator('#table tbody tr')).to_have_count(1)
            state = finished[0]
            assert state['case'] == '2.1' and state['mode'] == 'both' and submissions == [202]
            results = {m: state['data'][m]['result'] for m in ('standard', 'ptc')}
            assert results['standard']['reports'] == results['ptc']['reports']
            assert all(r['business_calls'] == 1 and not r['answer_errors'] for r in results.values())
            assert not errors
            out = Path('demo') / f'acceptance-{time.time_ns()}'
            out.mkdir(mode=0o700)
            page.screenshot(path=str(out / 'live.png'), full_page=True)
            summary = {m: {k: r[k] for k in ['usage', 'requests', 'interface_calls', 'business_calls',
                                               'returned_bytes', 'answer_errors']} for m, r in results.items()}
            (out / 'usage.json').write_text(json.dumps(summary, indent=2) + '\n')
            print('Live browser acceptance 2.1:', json.dumps(summary), 'Evidence:', out)
        finally:
            browser.close()
            server.stdin.close()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.terminate()
                server.wait(timeout=10)


if __name__ == '__main__':
    main()
