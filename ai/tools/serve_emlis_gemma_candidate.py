"""Private, loopback-only Gemma migration rehearsal. No default deployment.

The caller still speaks the three v1 CMEE wire aliases. The authenticated
backend and X-Emlis-Backend identify the actual model. Never relabel stored
generations as a different checkpoint. No cloud fallback or implicit retry.
"""
import http.client
import json
import logging
from pathlib import Path
import sys
import time

# Also supports python -I (no user site, current directory or PYTHONPATH).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve_emlis_natural_reply as wire
import emlis_gemma_map as analysis

MODEL = 'gemma-4-26B-A4B-it-Q4_0'
HOST = '127.0.0.1'
BACKEND_PORT = 18731
PORT = 18732
SLOTS = 4
CONTEXT = 16384
MAX_RESPONSE = 1024 * 1024


def relation_hint(material):
    """Only the non-merge comparison writer. Never change saved evidence."""
    if (material.get('author_phase') != 'RELATIONS' or 'merge_wire_version' in material
            or material.get('primary_structure_reading') or len(material.get('candidate_nodes', [])) < 2):
        return ""
    message = ('\n最後に各記録で「どんな場面で、実際にどうしたか」を見比べてください。'
               '同じ対象や状況で本人の対応が分かれたときは、両方の根拠がそろう組ごとにedgesで対照を示してください。'
               'labelには両方の場面と行動を本人が使った言葉で短く書き、見出しや内部番号を繰り返しません。'
               '関係が読み取れない組に線は引きません。')
    return message


def _remaining(end):
    remaining = end - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('generation_deadline')
    return remaining


class Gemma:
    def __init__(self, key):
        self._key = key

    def call(self, path, deadline, payload=None):
        conn = http.client.HTTPConnection(HOST, BACKEND_PORT, timeout=_remaining(deadline))
        try:
            data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
            conn.request('GET' if data is None else 'POST', path, data, {
                'Authorization': 'Bearer ' + self._key, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError('backend_unavailable')
            raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError('backend_response_too_large')
            _remaining(deadline)
            return json.loads(raw)
        finally:
            conn.close()

    def ready(self):
        try:
            end = time.monotonic() + 2
            if self.call('/health', end).get('status') != 'ok':
                return False
            item, = self.call('/v1/models', end)['data']
            return item['id'] == MODEL
        except Exception:
            return False

    def __call__(self, messages, end, *, profile='if', output_tokens=None):
        limit = output_tokens if profile == 'event_plan' else 4096 if profile == 'if' else 2048
        if type(limit) is not int or not 1 <= limit <= 4096:
            raise ValueError('bad_token_limit')
        # Forward only role/content. Client-supplied grammar, logprobs, adapters,
        # files, sampling options, tools, URLs and cache settings cannot pass.
        clean = [dict(role=m['role'], content=m['content']) for m in messages]
        if any(m['role'] not in ('system', 'user', 'assistant') or
               type(m['content']) is not str for m in clean):
            raise ValueError('invalid_messages')
        data = dict(model=MODEL, messages=clean, stream=False, temperature=0, top_k=1,
                    repeat_penalty=1.0, seed=13, max_tokens=limit, cache_prompt=False,
                    chat_template_kwargs={'enable_thinking': False})
        if profile == 'piece':
            data['json_schema'] = wire.piece_output_schema(clean)
        elif profile in ('event_plan', 'if'):
            is_map = profile == 'event_plan'
            body = dict(messages=clean, model=wire.OCCURRENCE_V24_9B_MODEL if is_map else wire.QWEN_9B_ANALYSIS_ALIAS)
            data['grammar'] = (analysis.map_grammar if is_map else analysis.if_grammar)(body)
            if is_map:
                suffix = relation_hint(json.loads(clean[1]['content']))
                if suffix:
                    data['messages'] = [dict(clean[0], content=clean[0]['content'] + suffix), clean[1]]
        elif profile != 'natural':
            raise ValueError('unsupported_profile')
        result = self.call('/v1/chat/completions', end, data)
        choice, = result['choices']
        message = choice['message']
        text = message['content']
        usage = result['usage']
        count = usage['completion_tokens']
        prompt = usage['prompt_tokens']
        if (result['model'] != MODEL or choice['finish_reason'] != 'stop'
                or message['role'] != 'assistant' or type(text) is not str or not text.strip()
                or message.get('tool_calls') or message.get('reasoning_content')
                or type(count) is not int or not 1 <= count <= limit
                or type(prompt) is not int or not 1 <= prompt <= CONTEXT - count):
            raise ValueError('incomplete_backend_result')
        if profile in ('event_plan', 'if'):
            analysis.validate_completion(body, text)
        if profile == 'piece':
            obj = json.loads(text)
            fields = obj['field_blocks']
            required = data['json_schema']['properties']['field_blocks']['required']
            if (set(obj) != {'field_blocks'} or type(fields) is not dict or set(fields) != set(required)
                    or any(type(v) is not str or not v.strip() for v in fields.values())):
                raise ValueError('piece_fields_invalid')
        _remaining(end)
        if profile == 'event_plan':
            return text, 'stop', {'completion_tokens': count}
        return text, 'stop'


def handler(backend, natural, analysis_key):
    if (any(not isinstance(k, str) or not k.isascii() or len(k) < 24 or
            any(c.isspace() for c in k) for k in (natural, analysis_key, backend._key))
            or len({natural, analysis_key, backend._key}) != 3):
        raise ValueError('separate_credentials_required')
    base = wire.make_handler(backend, api_key=analysis_key, model_name=wire.QWEN_9B_ANALYSIS_ALIAS,
        natural_reply={'api_key': natural, 'model_name': wire.QWEN_9B_NATURAL_ALIAS},
        event_plan_model=wire.OCCURRENCE_V24_9B_MODEL, correction_target_context=True,
        max_new_tokens=4096, request_seconds=210, max_request_bytes=262144,
        parallel_slots=SLOTS, deadline=float('inf'), max_requests=0)

    class Candidate(base):
        def end_headers(self):
            self.send_header('X-Emlis-Backend', MODEL)
            super().end_headers()

        def do_GET(self):
            if self.path == '/healthz' and not backend.ready():
                return self.reply(503, {'status': 'unavailable'})
            return super().do_GET()

    return Candidate


class PrivateServer(wire._ServingHTTPServer):
    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(5)
        return sock, address

    def handle_error(self, request, client_address):
        # Never include request headers, model input, generated text or traceback.
        wire.generation_stage('transport_failed')


def main():
    logging.disable(logging.CRITICAL)
    def key(name):
        p = Path(name + '.key')
        if p.is_symlink() or not p.is_file() or p.stat().st_mode & 0o077:
            raise ValueError('private_key_file_required')
        return p.read_text().strip()
    backend = Gemma(key('llama'))
    serve = handler(backend, key('natural'), key('analysis'))
    if not backend.ready():
        raise SystemExit('candidate_backend_not_ready')
    with PrivateServer((HOST, PORT), serve) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
