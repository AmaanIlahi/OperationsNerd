"""Serial, loopback-only Pre7 service. Run through run.sh from a local Mac."""
from http.server import HTTPServer, BaseHTTPRequestHandler
import hmac
import json
import os
import re

from .frozen import LOCK, MINISTRAL, read_token, route, verify

ADDRESS = ('127.0.0.1', 11448)


class Server(HTTPServer):
    def handle_error(self, request, client_address):
        # Do not log invalid requests, model inputs, credentials or responses.
        pass


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, payload, status=200):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return ('Origin' not in self.headers and
                self.headers.get_all('Host') == ['%s:%s' % self.server.server_address])

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        if self.path == '/api/tags':
            return self.reply({'models': [{'name': MINISTRAL}]})
        if self.path != '/api/pre7':
            return self.send_error(404)
        info = {'variant': 'pre7', 'lock': LOCK}
        challenge = self.headers.get('X-Pre7-Challenge')
        if challenge is not None:
            if not re.fullmatch('[0-9a-f]{64}', challenge):
                return self.send_error(400)
            info['proof'] = hmac.digest(self.server.token.encode(),
                                        f'pre7:{LOCK}:{challenge}'.encode(), 'sha256').hex()
        self.reply(info)

    def do_POST(self):
        if (not self.allowed() or self.path != '/api/chat'
                or self.headers.get_content_type() != 'application/json'
                or not hmac.compare_digest(self.headers.get('Authorization', '').encode(),
                                           b'Bearer ' + self.server.token.encode())):
            return self.send_error(403)
        try:
            sizes = self.headers.get_all('Content-Length', [])
            if len(sizes) != 1 or 'Transfer-Encoding' in self.headers or not 0 < int(sizes[0]) <= 65536:
                return self.send_error(413)
            body = json.loads(self.rfile.read(int(sizes[0])))
            if body['model'] != MINISTRAL or body['messages'][0]['role'] != 'system':
                raise ValueError('Unexpected model request')
            task = route(body)
            result = self.server.decoder(task, body)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RuntimeError):
            return self.send_error(400)
        self.reply(result)


def main():
    from .decoder import Decoder

    verify()
    with Server(ADDRESS, Handler) as server:
        server.token = read_token()
        server.decoder = Decoder()
        print(f'Pre7 ready on 127.0.0.1:11448, pid {os.getpid()}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
