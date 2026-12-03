"""SSE framing, response assembly, and the human-readable chat output."""
import io
import json
import os
import sys
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError

from harness.chat import chat_completion, collect_completion, sse_data
from harness.interfaces import Budget, Endpoint, Settings


def event(delta=None, finish=None, **extra):
    chunk = {"id": "chat-1", "model": "qwen3.5:9b", "choices": [
        {"index": 0, "delta": delta or {}, "finish_reason": finish}], **extra}
    return "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"


class Response(io.BytesIO):
    def __init__(self, body, content_type="text/event-stream"):
        super().__init__(body.encode("utf-8"))
        self.headers = Message()
        self.headers["Content-Type"] = content_type


class ChatTests(unittest.TestCase):
    def test_joins_unicode_content_without_reasoning_or_extra_spaces(self):
        stream = (event({"reasoning": "Compute", "content": ""})
                  + event({"reasoning": " carefully.", "content": None})
                  + event({"content": "17 × 23 = "}) + event({"content": "391\n"})
                  + event(finish="stop") + 'data: [DONE]\n\n')
        displayed = []
        result = collect_completion(io.StringIO(stream), displayed.append)
        message = result['choices'][0]['message']
        self.assertEqual(message['content'], '17 × 23 = 391\n')
        self.assertEqual(message['reasoning_content'], 'Compute carefully.')
        self.assertEqual(''.join(displayed), message['content'])
        self.assertEqual(result['object'], 'chat.completion')

    def test_supports_comments_multiline_data_and_usage_only_chunk(self):
        stream = (': heartbeat\n\nevent: message\nid: 1\ndata: {"choices":\n'
                  'data: [{"index":0,"delta":{"content":"391"},"finish_reason":"stop"}]}\n\n'
                  'data: {"choices":[],"usage":{"total_tokens":10}}\n\ndata: [DONE]\n\n')
        result = collect_completion(io.StringIO(stream))
        self.assertEqual(result['choices'][0]['message']['content'], '391')
        self.assertEqual(result['usage']['total_tokens'], 10)

    def test_reasoning_content_alias_and_finish_without_done(self):
        result = collect_completion(io.StringIO(event({'reasoning_content': 'thinking'})
                                               + event({'content': '391'}, 'stop')))
        self.assertEqual(result['choices'][0]['message']['reasoning_content'], 'thinking')

    def test_tool_argument_fragments_remain_valid_json_strings(self):
        stream = (event({'tool_calls': [{'index': 0, 'id': 'call-1', 'type': 'function',
                                        'function': {'name': 'bash', 'arguments': '{"com'}}]})
                  + event({'tool_calls': [{'index': 0, 'function': {'arguments': 'mand":"pwd"}'}}]})
                  + event(finish='tool_calls') + 'data: [DONE]\n\n')
        tool = collect_completion(io.StringIO(stream))['choices'][0]['message']['tool_calls'][0]
        self.assertEqual(tool['function']['name'], 'bash')
        self.assertEqual(json.loads(tool['function']['arguments']), {'command': 'pwd'})

    def test_truncated_or_malformed_streams_fail_instead_of_succeeding(self):
        cases = ['data: {broken}\n\n', event({'content': 'partial'}),
                 'data: {"choices": []}', 'data: [DONE]\n\n',
                 'data: {"error":{"message":"model unavailable"}}\n\n']
        for stream in cases:
            with self.subTest(stream=stream), self.assertRaises(ValueError):
                collect_completion(io.StringIO(stream))

    def test_done_stops_before_any_trailing_data(self):
        stream = event({'content': '391'}, 'stop') + 'data: [DONE]\n\ndata: broken\n\n'
        self.assertEqual(collect_completion(io.StringIO(stream))['choices'][0]['message']['content'], '391')

    def test_request_uses_config_and_decodes_utf8_bom_and_crlf(self):
        settings = Settings(Endpoint('qwen3.5-9b', 'https://example.com/v1/',
                                     api_key_env='TEST_LLM_KEY', reasoning_effort='medium'),
                            Budget(max_output_tokens=2048))
        body = '\ufeff' + (event({'content': 'Tiếng Việt: 391'}, 'stop') + 'data: [DONE]\n\n').replace('\n', '\r\n')
        with patch.dict(os.environ, {'TEST_LLM_KEY': 'fake-key'}), patch('harness.chat.urlopen', return_value=Response(body)) as send:
            result = chat_completion(settings, '17 * 23?')
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, 'https://example.com/v1/chat/completions')
        payload = json.loads(request.data)
        self.assertEqual(payload['reasoning_effort'], 'medium')
        self.assertEqual(payload['max_tokens'], 2048)
        self.assertTrue(payload['stream'])
        self.assertEqual(result['choices'][0]['message']['content'], 'Tiếng Việt: 391')

    def test_http_errors_redact_the_key(self):
        settings = Settings(Endpoint('test', 'https://example.com/v1', api_key_env='TEST_LLM_KEY'))
        error = HTTPError('https://example.com', 403, 'Forbidden', {}, io.BytesIO(b'rejected fake-key'))
        with patch.dict(os.environ, {'TEST_LLM_KEY': 'fake-key'}), patch('harness.chat.urlopen', side_effect=error):
            with self.assertRaisesRegex(ValueError, r'LLM HTTP 403: rejected \[REDACTED\]'):
                chat_completion(settings, 'hello')

    def test_cli_prints_content_or_one_assembled_json(self):
        from harness.__main__ import main

        settings = Settings(Endpoint('test', 'https://example.com/v1'))
        body = event({'reasoning': 'private analysis'}) + event({'content': '391'}, 'stop') + 'data: [DONE]\n\n'
        for as_json in (False, True):
            args = ['harness', 'chat', '--prompt', '17 * 23?', '--max-tokens', '512', '--reasoning-effort', 'low'] + (['--json'] if as_json else [])
            output = io.StringIO()
            with patch.object(sys, 'argv', args), patch('harness.__main__.load_settings', return_value=settings), patch.dict(os.environ, {'WEBAPI_MODEL_API_KEY': 'fake-key'}), patch('harness.chat.urlopen', return_value=Response(body)) as send, patch('sys.stdout', output):
                self.assertEqual(main(), 0)
            payload = json.loads(send.call_args.args[0].data)
            self.assertEqual(payload['max_tokens'], 512)
            self.assertEqual(payload['reasoning_effort'], 'low')
            if as_json:
                self.assertEqual(json.loads(output.getvalue())['choices'][0]['message']['content'], '391')
            else:
                self.assertEqual(output.getvalue(), '391\n')

    def test_cli_rejects_reasoning_only_response_at_token_limit(self):
        from harness.__main__ import main

        settings = Settings(Endpoint('test', 'https://example.com/v1'))
        body = event({'reasoning': 'still thinking'}, 'length') + 'data: [DONE]\n\n'
        stderr = io.StringIO()
        with patch.object(sys, 'argv', ['harness', 'chat', '--prompt', 'hello']), patch('harness.__main__.load_settings', return_value=settings), patch.dict(os.environ, {'WEBAPI_MODEL_API_KEY': 'fake-key'}), patch('harness.chat.urlopen', return_value=Response(body)), patch('sys.stderr', stderr):
            with self.assertRaises(SystemExit) as error:
                main()
        self.assertEqual(error.exception.code, 2)
        self.assertIn('reached max_tokens', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
