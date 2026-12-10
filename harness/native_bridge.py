"""Private host Unix socket: typed SDK tools can only dispatch into the guest."""
from __future__ import annotations

from contextvars import copy_context
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import time

from .progress import emit

SCHEMA_PATH = Path(__file__).with_name('native_tools.schema.json')
PLUGIN_PATH = Path(__file__).with_name('native_tools.mjs')
TOOL_SCHEMAS = {item['name']: item for item in json.loads(SCHEMA_PATH.read_text())}


class NativeBudgetExceeded(RuntimeError):
    pass


def validate_arguments(name: str, args: dict) -> None:
    if name not in TOOL_SCHEMAS:
        raise ValueError('Unknown native tool')
    if not isinstance(args, dict):
        raise ValueError('Tool arguments must be an object')
    schema = TOOL_SCHEMAS[name]['parameters']
    missing, unknown = set(schema['required']) - args.keys(), args.keys() - schema['properties'].keys()
    if missing:
        raise ValueError('Missing arguments: ' + ', '.join(sorted(missing)))
    if unknown:
        raise ValueError('Unknown arguments: ' + ', '.join(sorted(unknown)))
    for key, value in args.items():
        expected = schema['properties'][key]['type']
        if (expected == 'string' and not isinstance(value, str)) or (expected == 'integer' and type(value) is not int):
            raise ValueError(f'{key} must be {expected}')


class NativeToolBridge:
    def __init__(self, tools, *, required_outputs: tuple[str, ...], evaluate, max_calls: int,
                 deadline: float, secret: str = ''):
        self.tools, self.required_outputs, self.evaluate = tools, required_outputs, evaluate
        self.max_calls, self.deadline, self.secret = max_calls, deadline, secret
        self.calls, self.submissions, self.steps = [], [], 0
        self.accepted = None
        self.exhausted, self.closing = False, False
        self.lock, self.context = threading.Lock(), copy_context()

    def _redact(self, value):
        text = json.dumps(value, ensure_ascii=False)
        if self.secret:
            text = text.replace(self.secret, '[REDACTED]')
        return json.loads(text)

    def call(self, name: str, args, call_id: str = '') -> dict:
        with self.lock:
            step = len(self.calls) + 1
            if self.closing:
                return {'ok': False, 'error': 'Tool bridge is shutting down'}
            if self.accepted is not None:
                return {'ok': False, 'error': 'Submission already accepted; end this turn without further tools'}
            if time.monotonic() >= self.deadline or step > self.max_calls:
                self.exhausted = True
                return {'ok': False, 'error': 'Native tool/deadline budget exhausted; end the turn'}
            emit('action_start', step=step, action=name, args=args, thought='', call_id=call_id)
            self.calls.append({'step': step, 'action': name, 'call_id': call_id})
            try:
                validate_arguments(name, args)
                self.tools.command_timeout = min(self.tools.command_timeout, max(0.01, self.deadline-time.monotonic()))
                if name == 'submit':
                    self.tools.sync()
                    missing = [p for p in self.required_outputs
                               if not (self.tools.root / p).is_file() or (self.tools.root / p).is_symlink()
                               or (self.tools.root / p).stat().st_size == 0]
                    if missing:
                        result = {'ok': False, 'error': 'Missing required outputs: ' + ', '.join(missing)}
                    else:
                        report = self.evaluate()
                        self.submissions.append(report)
                        accepted = report['status'] in {'verified', 'needs_review'}
                        result = {'ok': accepted, 'accepted': accepted, 'evaluation': report}
                        if accepted:
                            self.accepted = report
                        elif report['status'] == 'infrastructure_error':
                            self.exhausted = True
                else:
                    result = self.tools.execute(name, args)
            except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
                result = {'ok': False, 'error': f'{type(error).__name__}: {error}'}
            result = self._redact(result)
            self.calls[-1]['ok'] = bool(result.get('ok'))
            emit('action_result', step=step, action=name, observation=result, call_id=call_id)
            return result

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix='fwa-native-')
        self.socket_path = Path(self.temp.name) / 'tools.sock'
        bridge = self
        class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True
            block_on_close = False
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                try:
                    if self.path != '/call':
                        raise ValueError('Unknown bridge route')
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= 2 * 1024 * 1024:
                        raise ValueError('Invalid request size')
                    frame = json.loads(self.rfile.read(length))
                    if not isinstance(frame, dict) or set(frame) != {'name', 'arguments', 'call_id'}:
                        raise ValueError('Invalid bridge frame')
                    result = bridge.context.copy().run(bridge.call, frame['name'], frame['arguments'], frame['call_id'])
                except (ValueError, KeyError, TypeError) as error:
                    result = {'ok': False, 'error': str(error)}
                body = json.dumps(bridge._redact(result), ensure_ascii=False).encode()
                try:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
        self.server = Server(str(self.socket_path), Handler)
        os.chmod(self.socket_path, 0o600)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.closing = True
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()
