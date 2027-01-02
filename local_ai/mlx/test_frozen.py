"""Offline package, grammar and lifecycle checks. No model, listener, or GPU."""
import hmac
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from local_ai.mlx import frozen
from local_ai.mlx.decoder import Decoder
from local_ai.mlx.serve import ADDRESS, Handler


def grammar(**fields):
    return {'type': 'object',
            'properties': {k: {'type': 'string', 'enum': v} for k, v in fields.items()},
            'required': list(fields), 'additionalProperties': False,
            'x-guidance': {'whitespace_pattern': ''}}


def request(name, schema, script='parcel-decisions'):
    # Exercise the actual JS prompt bytes, without a copy of their content.
    text = (frozen.PACKAGE.parent / 'server' / (script + '.mjs')).read_text()
    prompt = re.search(r'const ' + name + r" =\s*([`'])(.*?)\1;", text, re.S)[2]
    return {'messages': [{'role': 'system', 'content': prompt}], 'format': schema}


class FrozenTests(TestCase):
    def test_export(self):
        frozen.check_files(frozen.WEIGHTS, frozen.SPEC['weights'])
        for line in (frozen.PACKAGE / 'runtime.sha256').read_text().splitlines():
            expected, name = line.split('  ')
            self.assertEqual(frozen.sha(frozen.PACKAGE / name), expected, name)

    def test_missing_changed_or_linked_input(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            path = folder / 'output.npz'
            expected = {path.name: frozen.SPEC['weights'][path.name]}
            with self.assertRaises(ValueError):
                frozen.check_files(folder, expected)
            path.write_bytes((frozen.WEIGHTS / 'relation.npz').read_bytes())
            with self.assertRaises(ValueError):
                frozen.check_files(folder, expected)
            path.unlink()
            path.symlink_to(frozen.WEIGHTS / path.name)
            with self.assertRaises(ValueError):
                frozen.check_files(folder, expected)

    def test_private_token(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'token'
            path.write_text('a' * 64)
            path.chmod(0o600)
            self.assertEqual(frozen.read_token(path), 'a' * 64)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                frozen.read_token(path)

    def test_exact_grammars(self):
        for status, rank in [(['all'], ['none']), (['all', 'late', 'on_time'], ['none', 'highest', 'lowest'])]:
            fields = grammar(coverage=['available', 'unknown name', 'missing data'], status=status, rank=rank)
            self.assertEqual(frozen.route(request('coveragePrompt', fields)), 'coverage')
        self.assertEqual(frozen.route(request('relationPrompt', grammar(
            relation=['independent', 'amendment', 'uncertain']))), 'stock')
        review = request('relationReview', grammar(
            relation=['continuation', 'independent', 'ambiguous']), 'parcel-phase33')
        self.assertEqual(frozen.route(review), 'relation')
        review['messages'][0]['content'] += ' '
        with self.assertRaises(ValueError):
            frozen.route(review)
        self.assertEqual(frozen.route(request('actionPrompt', grammar(action=['help']))), 'stock')
        with self.assertRaises(ValueError):
            frozen.route(request('actionPrompt', fields))
        output = request('outputPrompt', grammar(output=[
            'guide', 'unavailable', 'late hours and fraction of transit time', 'count',
            'freight charge', 'carrier performance', 'weight', 'volume', 'transit duration']))
        self.assertEqual(frozen.route(output), 'output')
        with self.assertRaises(ValueError):
            frozen.route(json.loads(json.dumps(output, sort_keys=True)))
        output['format']['properties']['output']['enum'].reverse()
        with self.assertRaises(ValueError):
            frozen.route(output)

    def test_isolation_on_success_and_failure(self):
        engine = Decoder.__new__(Decoder)
        engine.net = SimpleNamespace(lm_head='stock')
        engine.original = 'stock'
        engine.heads = {'output': 'output', 'relation': 'relation'}
        engine.activate = lambda flag: setattr(engine, 'coverage', flag)
        for task in ('stock', 'coverage', 'output', 'relation', 'stock'):
            def check(fail):
                self.assertEqual(engine.coverage, task == 'coverage')
                self.assertEqual(engine.net.lm_head, engine.heads.get(task, 'stock'))
                if fail:
                    raise RuntimeError('Generation interrupted')
            engine.generate = check
            engine(task, False)
            with self.assertRaises(RuntimeError):
                engine(task, True)
            self.assertFalse(engine.coverage)
            self.assertEqual(engine.net.lm_head, 'stock')


class HttpTests(TestCase):
    def setUp(self):
        self.server = SimpleNamespace(server_address=ADDRESS, token='a' * 64,
                                      decoder=Mock(return_value={'done_reason': 'stop'}))

    def call(self, path, headers, body=None):
        method = 'POST' if body else 'GET'
        data = json.dumps(body).encode() if body else b''
        wire = [f'{method} {path} HTTP/1.0', 'Host: 127.0.0.1:11448', 'Content-Type: application/json',
                f'Content-Length: {len(data)}', *headers, '', '']
        packet = io.BytesIO('\r\n'.join(wire).encode() + data)
        response = io.BytesIO()
        sock = SimpleNamespace(settimeout=lambda _: None, makefile=lambda mode, n: packet,
                               sendall=response.write)
        Handler(sock, ADDRESS, self.server)
        head, _, payload = response.getvalue().partition(b'\r\n\r\n')
        return int(head.split()[1]), payload

    def test_challenge(self):
        challenge = 'e' * 64
        status, raw = self.call('/api/pre7', ['X-Pre7-Challenge: ' + challenge])
        self.assertEqual(status, 200)
        msg = f'pre7:{frozen.LOCK}:{challenge}'.encode()
        self.assertEqual(json.loads(raw), {'variant': 'pre7', 'lock': frozen.LOCK,
            'proof': hmac.digest(self.server.token.encode(), msg, 'sha256').hex()})
        self.assertEqual(self.call('/api/pre7', ['X-Pre7-Challenge: invalid'])[0], 400)

    def test_bearer_and_origin(self):
        headers = ['Authorization: Bearer ' + self.server.token]
        body = dict(model=frozen.MINISTRAL, **request('actionPrompt', grammar(action=['help'])))
        for h in [[], ['Authorization: Bearer wrong'], [*headers, 'Origin: http://localhost']]:
            self.assertEqual(self.call('/api/chat', h, body)[0], 403)
        self.server.decoder.assert_not_called()
        self.assertEqual(self.call('/api/chat', headers, body)[0], 200)
        self.server.decoder.assert_called_once_with('stock', body)
