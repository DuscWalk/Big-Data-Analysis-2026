"""Sandboxed TypeScript runtime for Programmatic Tool Calling (PTC).

Compiles and executes model-generated TypeScript inside an isolated Node.js child
process using V8's `node:vm` (with `codeGeneration: { strings: false, wasm: false }`),
Node 22's native `--permission` sandbox and built-in SWC `stripTypeScriptTypes`,
an empty environment (no secrets), and a strict NDJSON stdio bridge for `evaluate(genre)`.
"""
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import queue
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

MAX_SOURCE_CHARS = 16384
MAX_RESULT_BYTES = 512 * 1024
RUNNER = Path(__file__).resolve().with_name('ptc_runner.cjs')


def _find_node() -> str:
    found = shutil.which('node')
    if found:
        return found
    for candidate in ('/usr/local/bin/node', '/usr/bin/node'):
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError('Node.js runtime is required for PTC TypeScript execution')


@lru_cache(maxsize=4)
def _node_major(node_bin: str) -> int:
    out = subprocess.check_output([node_bin, '-p', 'process.versions.node.split(".")[0]'],
                                  text=True, timeout=5)
    return int(out.strip())


def _node_cmd(mode_flag: str) -> list[str]:
    node_bin = _find_node()
    major = _node_major(node_bin)
    runner = str(RUNNER)
    cmd = [node_bin, '--max-old-space-size=96']
    if major >= 22:
        # Native Node 22 permission model: allow reading ONLY the runner script itself;
        # block all other filesystem read/write, child_process, and worker threads.
        cmd.extend(['--permission', f'--allow-fs-read={runner}'])
    cmd.extend([runner, mode_flag])
    return cmd


@dataclass(frozen=True)
class Program:
    source: str
    allowed: tuple[str, ...]

    @classmethod
    def parse(cls, source, allowed):
        if not isinstance(source, str) or not source.strip():
            raise ValueError('Expected a non-empty TypeScript function body')
        if len(source) > MAX_SOURCE_CHARS:
            raise ValueError(f'TypeScript program exceeds {MAX_SOURCE_CHARS} character limit')
        with TemporaryDirectory(prefix='ptc-check-') as tmp:
            proc = subprocess.run(
                _node_cmd('--check'),
                input=json.dumps({'source': source}, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=10,
                cwd=tmp,
                env={},
            )
        if proc.returncode != 0 or not proc.stdout.strip():
            detail = (proc.stderr or proc.stdout or 'TypeScript compilation failed').strip()
            raise ValueError(f'TypeScript compile error: {detail[:300]}')
        reply = json.loads(proc.stdout.splitlines()[-1])
        if not reply.get('ok'):
            raise ValueError(f"TypeScript syntax error: {reply.get('error', 'invalid syntax')}")
        return cls(source=source, allowed=tuple(allowed))

    def run(self, evaluate, *, timeout_seconds: float = 180.0, step_timeout_ms: int = 5000):
        """Execute the TypeScript program in an isolated sandbox and bridge `evaluate(genre)`."""
        max_calls = max(len(self.allowed) * 2, 16)
        call_count = 0
        with TemporaryDirectory(prefix='ptc-run-') as tmp:
            proc = subprocess.Popen(
                _node_cmd('--run'),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                bufsize=1,
                cwd=tmp,
                env={},
            )
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            lines: queue.Queue[str | None] = queue.Queue()

            def _reader():
                try:
                    for raw in proc.stdout:
                        lines.put(raw)
                finally:
                    lines.put(None)

            reader = threading.Thread(target=_reader, daemon=True)
            reader.start()

            deadline = time.monotonic() + timeout_seconds
            try:
                start_msg = {
                    'type': 'start',
                    'source': self.source,
                    'step_timeout_ms': step_timeout_ms,
                }
                proc.stdin.write(json.dumps(start_msg, ensure_ascii=False) + '\n')
                proc.stdin.flush()

                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ValueError('TypeScript program timed out')
                    try:
                        raw = lines.get(timeout=min(remaining, 1.0))
                    except queue.Empty:
                        if proc.poll() is not None:
                            err = proc.stderr.read().strip()
                            raise ValueError(f'TypeScript sandbox exited unexpectedly: {err[:300]}')
                        continue
                    if raw is None:
                        err = proc.stderr.read().strip()
                        raise ValueError(f'TypeScript sandbox closed without returning: {err[:300]}')
                    if not raw.strip():
                        continue
                    msg = json.loads(raw)
                    kind = msg.get('type')
                    if kind == 'call':
                        call_count += 1
                        call_id = msg.get('id')
                        genre = msg.get('genre')
                        if call_count > max_calls:
                            reply = {'type': 'result', 'id': call_id, 'ok': False,
                                     'error': 'Tool call budget exceeded'}
                        else:
                            try:
                                result = evaluate(genre)
                                reply = {
                                    'type': 'result',
                                    'id': call_id,
                                    'ok': True,
                                    'value_json': json.dumps(result, ensure_ascii=False, allow_nan=False),
                                }
                            except Exception as exc:
                                reply = {'type': 'result', 'id': call_id, 'ok': False, 'error': str(exc)}
                        proc.stdin.write(json.dumps(reply, ensure_ascii=False) + '\n')
                        proc.stdin.flush()
                    elif kind == 'done':
                        if not msg.get('ok'):
                            raise ValueError(f"TypeScript runtime error: {msg.get('error', 'unknown error')}")
                        value_json = msg.get('value_json', '')
                        if len(value_json.encode('utf-8')) > MAX_RESULT_BYTES:
                            raise ValueError(f'TypeScript return value exceeds {MAX_RESULT_BYTES} bytes')
                        return json.loads(value_json)
                    else:
                        raise ValueError(f'Unexpected sandbox message: {kind}')
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                if proc.poll() is None:
                    proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                reader.join(timeout=2)
                for stream in (proc.stdout, proc.stderr):
                    try:
                        stream.close()
                    except OSError:
                        pass
