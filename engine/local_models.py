"""On-demand local model discovery and a synthetic Chat Completions vision test.

No Grass session, credentials or device access. The loopback service itself must
be trusted/configured for local inference (e.g. no transparent remote routing).
"""
import asyncio
import base64
import io
import json
import random
import re

import httpx
from PIL import Image

_OLLAMA = 'http://127.0.0.1:11434'
_STUDIO = 'http://127.0.0.1:1234'
_LIST_LIMIT = 512 * 1024
_CHAT_LIMIT = 32 * 1024
_MAX_MODELS = 64
_MAX_SHOW = 16
_PROBE_SECONDS = 1.5
_CHECK_SECONDS = 45
_FAILURES = (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, RecursionError)


def _origin(url):
    # Match the whole input before parsing; never resolve even 'localhost'.
    if not isinstance(url, str) or len(url) > 128:
        return None
    match = re.fullmatch(r'http://(127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})'
                         r'(?:/v1(?:/chat/completions)?)?/?', url, re.I | re.ASCII)
    if not match or int(match[2]) > 65535:
        return None
    host = '[::1]' if match[1] == '[::1]' else '127.0.0.1'
    return f'http://{host}:{match[2]}'


def _valid_model(model):
    return (isinstance(model, str) and 0 < len(model) <= 256 and model.isprintable()
            and model == model.strip() and not any(c in model for c in '?&#\\')
            and '://' not in model and not re.search(r'(^|[:/@._-])cloud($|[:/@._-])', model, re.I))


def _remote(info):
    return any(info.get(k) for k in ('remote_host', 'remote_model', 'remote', 'is_remote', 'cloud'))


def _vision(info):
    caps = info.get('capabilities')
    return ((isinstance(caps, list) and 'vision' in caps) or
            (isinstance(caps, dict) and caps.get('vision') is True))


def _client(timeout):
    return httpx.AsyncClient(trust_env=False, follow_redirects=False,
                             timeout=httpx.Timeout(timeout, connect=1.0))


async def _json(client, url, body=None, *, limit=_LIST_LIMIT, seconds=_PROBE_SECONDS):
    # Explicit requests don't inherit cookies from earlier responses. Bound both
    # elapsed time (even for trickle responses) and bytes before parsing JSON.
    request = httpx.Request('GET' if body is None else 'POST', url, json=body,
                            headers={'Accept-Encoding': 'identity', 'Accept': 'application/json'})
    async with asyncio.timeout(seconds):
        response = await client.send(request, stream=True)
        try:
            response.raise_for_status()
            if response.headers.get('content-encoding', 'identity').lower() != 'identity':
                raise ValueError('unexpected encoding')
            if int(response.headers.get('content-length', '0')) > limit:
                raise ValueError('oversized response')
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > limit:
                    raise ValueError('oversized response')
                data.extend(chunk)
        finally:
            await response.aclose()
    result = json.loads(data.decode('utf-8'))
    if not isinstance(result, dict) or result.get('error'):
        raise ValueError('invalid response')
    return result


def _rows(data, key):
    rows = data.get(key)
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and not _remote(row):
                yield row


def _entry(origin, service, model, info):
    return dict(url=origin + '/v1', model=model, name=f'{service} · {model}', vision=_vision(info))


async def _ollama(client):
    data = await _json(client, _OLLAMA + '/api/tags')
    found = {}
    for row in _rows(data, 'models'):
        model = row.get('model') or row.get('name')
        if _valid_model(model):
            found[model] = _entry(_OLLAMA, 'Ollama', model, row)
            if len(found) >= _MAX_MODELS:
                break

    async def inspect(model):
        try:
            info = await _json(client, _OLLAMA + '/api/show', {'model': model})
        except _FAILURES:
            return  # Older servers may not expose capabilities. Keep pending.
        caps = info.get('capabilities')
        if _remote(info) or (isinstance(caps, list) and 'embedding' in caps and 'completion' not in caps):
            del found[model]
        elif 'capabilities' in info:
            found[model]['vision'] = _vision(info)

    # Only read metadata. Don't load every model just to populate the picker.
    pending = list(found)[:_MAX_SHOW]
    try:
        async with asyncio.timeout(3):
            for i in range(0, len(pending), 4):
                await asyncio.gather(*(inspect(m) for m in pending[i:i + 4]))
    except TimeoutError:
        pass
    return list(found.values())


async def _studio(client, origin):
    try:
        data = await _json(client, origin + '/api/v1/models')
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code not in (404, 405):
            raise
        data = {}  # Older LM Studio exposes only the OpenAI-compatible list.
    if 'models' not in data:
        data = await _json(client, origin + '/v1/models')
    found = {}
    for row in _rows(data, 'models' if 'models' in data else 'data'):
        if row.get('type', 'llm') not in ('llm', 'vlm'):
            continue
        model = row.get('key') or row.get('id')
        if not _valid_model(model):
            continue
        # Loaded instances may use a custom Chat Completions identifier.
        instances = row.get('loaded_instances')
        ids = (item.get('id') for item in _rows(row, 'loaded_instances')) if instances else (model,)
        for ident in ids:
            if _valid_model(ident):
                found[ident] = _entry(origin, 'LM Studio', ident, row)
                if len(found) >= _MAX_MODELS:
                    return list(found.values())
    return list(found.values())


async def discover() -> list[dict]:
    """Probe on explicit request only. False means unverified, not necessarily text-only."""
    async def probe(coro):
        try:
            return await coro
        except _FAILURES:
            return []

    async with _client(_PROBE_SECONDS) as client:
        ollama, studio = await asyncio.gather(probe(_ollama(client)), probe(_studio(client, _STUDIO)))
    return sorted(ollama + studio, key=lambda item: not item['vision'])


_COLORS = {'red': (255, 0, 0), 'green': (0, 200, 0), 'blue': (0, 0, 255),
           'yellow': (255, 255, 0), 'purple': (128, 0, 160), 'black': (0, 0, 0),
           'white': (255, 255, 255)}


def _challenge():
    # Neither the text nor any image metadata contains the expected sequence.
    answer = random.sample(list(_COLORS), 5)
    image = Image.new('RGB', (320, 160))
    for i, color in enumerate(answer):
        image.paste(_COLORS[color], (64 * i, 0, 64 * (i + 1), 160))
    buf = io.BytesIO()
    image.save(buf, 'PNG')
    uri = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')
    prompt = ('Name the five equal vertical stripes from left to right, including any white or black '
              'stripes. Reply with only five space-separated English color names. '
              'Allowed colors: ' + ', '.join(_COLORS) + '.')
    return [{'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': uri}}], answer


async def check(url: str, model: str) -> tuple[bool, str]:
    """Send only a freshly generated image, never a user frame or chat history."""
    origin = _origin(url)
    if not origin or not _valid_model(model):
        return False, '请使用本机回环 HTTP 地址、有效端口和本地模型名。'
    try:
        async with _client(_CHECK_SECONDS) as client:
            # Don't send the challenge to known remote aliases behind a local API.
            if origin.endswith(':11434'):
                info = await _json(client, origin + '/api/show', {'model': model})
                if not info or _remote(info):
                    return False, '无法确认是本地 Ollama 模型。'
            elif origin.endswith(':1234'):
                if not any(item['model'] == model for item in await _studio(client, origin)):
                    return False, '未找到该本地 LM Studio 模型。'
            content, expected = _challenge()
            body = {'model': model, 'stream': False, 'temperature': 0, 'max_tokens': 64,
                    'messages': [{'role': 'user', 'content': content}]}
            result = await _json(client, origin + '/v1/chat/completions', body,
                                 limit=_CHAT_LIMIT, seconds=_CHECK_SECONDS)
    except (TimeoutError, httpx.TimeoutException):
        return False, '本地模型响应超时，请确认模型已加载。'
    except _FAILURES:
        return False, '本地请求失败，请确认服务已启动且支持图文对话。'
    try:
        text = result['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        text = None
    if isinstance(text, str) and re.split(r'[\s,，]+', text.strip().lower().rstrip('.。')) == expected:
        return True, '模型正确识别了合成图的颜色顺序。'
    return False, '模型未正确识别合成图，视觉能力待验证。'
