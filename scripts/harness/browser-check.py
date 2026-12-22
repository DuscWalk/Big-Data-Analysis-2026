"""Cloud-only UI acceptance. Real HTTP app; a test-only worker with no provider access."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler


def fixture_server(fd, workspace):
    import uvicorn
    from movielens_agent.agent.settings import Settings
    from movielens_agent.api import harness
    from movielens_agent.api.app import create_app

    archive = json.loads(Path('src/movielens_agent/web/harness-archive.json').read_text())

    def fixture(run, case, mode, modes, key):
        # This handler exists only in the short-lived test process. No CLI or API call.
        pair = archive[case]
        first = modes[0]
        folder = run / f'{case}-{first}'
        folder.mkdir()
        events = pair[first]['trace'][:3]
        (folder / 'trace.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in events))
        until = time.monotonic() + 45
        while not (workspace / 'finish').exists():
            if time.monotonic() > until:
                raise TimeoutError('UI did not release the fixture')
            time.sleep(.1)
        return {'reports': pair['reports'], **{m: pair[m] for m in modes}}

    harness.execute = fixture
    app = create_app(Settings(catalog=workspace / 'browser.sqlite3'))
    uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False)).run(
        sockets=[socket.socket(fileno=fd)])


def exercise(url, workspace):
    from playwright.sync_api import sync_playwright, expect

    archive = json.loads(Path('src/movielens_agent/web/harness-archive.json').read_text())
    pair22 = archive['2.2']
    std22_tok = pair22['standard']['result']['usage']['total_tokens']
    ptc22_tok = pair22['ptc']['result']['usage']['total_tokens']
    save22 = f'{100 * (1 - ptc22_tok / std22_tok):.2f}%'
    ptc22_bytes = f"{pair22['ptc']['result']['returned_bytes']:,}"
    std22_str = f'{std22_tok:,}'
    all_std = sum(p['standard']['result']['usage']['total_tokens'] for p in archive.values())
    all_ptc = sum(p['ptc']['result']['usage']['total_tokens'] for p in archive.values())
    all_save = f'{100 * (1 - all_ptc / all_std):.2f}%'

    errors, posts, archive_loads = [], [], []
    with sync_playwright() as playwright:
        options = {'executable_path': os.environ['HARNESS_BROWSER']} if os.getenv('HARNESS_BROWSER') else {}
        browser = playwright.chromium.launch(headless=True, **options)
        page = browser.new_page(viewport={'width': 1366, 'height': 850})
        page.set_default_timeout(12000)
        page.on('pageerror', lambda error: errors.append(str(error)))

        def inspect(request):
            if request.url.endswith('/harness/runs') and request.method == 'POST':
                posts.append(request.post_data_json['case'])
            if request.url.endswith('/harness-archive.json'):
                archive_loads.append(request.url)

        page.on('request', inspect)
        page.goto(url + '/')
        page.locator('a.harness-link').click()
        expect(page.locator('#live-tab')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('#run')).to_be_enabled()
        expect(page.locator('#lab')).to_be_hidden()
        expect(page.locator('#progress .lane')).to_have_count(2)
        expect(page.locator('#pdf')).to_be_visible()
        page.locator('#run').click()
        page.locator('#cancel').click()
        assert not posts and not archive_loads, 'Launch/cancel must not submit or load the archive'
        page.locator('#run').click()
        page.locator('#code').fill('only-a-test-operator')
        page.locator('#submit').click()
        expect(page.locator('#progress .standard pre')).to_contain_text('evaluate', timeout=12000)
        page.reload()
        expect(page.locator('#progress .standard pre')).to_contain_text('evaluate', timeout=12000)
        assert posts == ['2.2'] and not archive_loads, 'Reload must only query the existing task'
        page.locator('#history-tab').click()
        expect(page.locator('#headline')).to_contain_text(save22)
        page.locator('[data-case="3.2"]').click()
        expect(page.locator('#drill')).to_contain_text('聚为 2 簇')
        page.locator('#live-tab').click()
        expect(page.locator('#run')).to_be_disabled()
        expect(page.locator('#experiment')).to_contain_text('十类降维')
        (workspace / 'finish').touch()
        expect(page.locator('#source')).to_contain_text('已完成', timeout=12000)
        expect(page.locator('#all')).to_be_hidden()
        expect(page.locator('#lanes .ptc pre')).to_contain_text('await evaluate')
        page.locator('#table button', has_text='喜剧').click()
        expect(page.locator('#drill')).to_contain_text('79.98%')
        page.locator('#next').click()
        expect(page.locator('#lanes .standard')).to_contain_text('动作')
        page.locator('#next').click()
        expect(page.locator('#lanes .ptc')).to_contain_text(ptc22_bytes)
        page.locator('#next').click()
        expect(page.locator('#lanes .standard')).to_contain_text(std22_str)
        with page.expect_download() as download:
            page.locator('#csv').click()
        assert download.value.suggested_filename == '十类降维-现场结果.csv'
        page.locator('#history-tab').click()
        expect(page.locator('#overview')).to_contain_text(all_save)
        page.set_viewport_size({'width': 390, 'height': 844})
        for case in ['2.1', '2.2', '3.1', '3.2']:
            page.locator(f'[data-case="{case}"]').click()
            expect(page.locator('#table tbody tr')).to_have_count(10 if case.endswith('.2') else 1)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), case
        assert posts == ['2.2'] and len(archive_loads) == 1
        assert not errors, errors
        browser.close()
    print('Browser checks passed: live UI with fixture worker, refresh, archive, drilldown, CSV, mobile.')


def main():
    if os.environ.get('USER') != 'movielens':
        raise SystemExit('Use the cloud application account.')
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        workspace = Path(tmp)
        sock.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        env = {k: os.environ[k] for k in ('HOME', 'PATH', 'LANG', 'USER') if k in os.environ}
        (workspace / 'input').mkdir()
        (workspace / 'input/profiles.npz').touch()
        (workspace / 'input/split.json').touch()
        (workspace / '35.pdf').symlink_to(Path('demo/35.pdf').resolve())
        env.update(PYTHONPATH='src', HARNESS_RUN_CODE='only-a-test-operator', HARNESS_API_KEY='not-a-key',
                   HARNESS_DEMO_ROOT=tmp, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
        app = subprocess.Popen(['.venv/bin/python', __file__, 'fixture', str(sock.fileno()), tmp],
                               env=env, pass_fds=(sock.fileno(),))
        try:
            client = build_opener(ProxyHandler({}))
            for _ in range(100):
                if app.poll() is not None:
                    raise RuntimeError('Fixture app exited before startup')
                try:
                    with client.open(url + '/api/v1/harness', timeout=1) as response:
                        caps = json.load(response)
                        assert caps.get('live') and caps.get('pdf')
                    break
                except OSError:
                    time.sleep(.2)
            else:
                raise RuntimeError('No fixture app response')
            exercise(url, workspace)
        finally:
            (workspace / 'finish').touch()
            app.terminate()
            try:
                app.wait(timeout=10)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()


if __name__ == '__main__':
    if sys.argv[1:2] == ['fixture']:
        fixture_server(int(sys.argv[2]), Path(sys.argv[3]))
    else:
        main()
