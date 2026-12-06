import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from runs.service import CueService, initialize_store
from runs.storage import BusinessError
from tables.validation import InvalidKeyTable


class RouteSpec:
    __slots__ = ('method', 'fields', 'optional')

    def __init__(self, method: str, fields: tuple[str, ...],
                 optional: tuple[str, ...] = ()):
        self.method = method
        self.fields = fields
        self.optional = optional


_POST_ROUTES = {
    '/preview': RouteSpec('preview', ('definitions', 'events')),
    '/freeze': RouteSpec('freeze', ('definitions',)),
    '/open': RouteSpec('open', ('run_id', 'edition_id'), ('join_enabled',)),
    '/keys': RouteSpec('keys', ('run_id', 'events')),
    '/change': RouteSpec('change', ('run_id', 'request_id', 'target_edition_id')),
    '/seal': RouteSpec('seal', ('run_id', 'request_id')),
    '/join': RouteSpec('join', ('request_id', 'source_run_id', 'source_event_id',
                                'target_run_id', 'target_event_id')),
    '/join/handoff': RouteSpec('join_handoff', (
        'request_id', 'source_run_id', 'source_event_id', 'source_key',
        'target_run_id', 'target_event_id')),
}

_GET_ROUTES = {
    '/status': RouteSpec('status', ('run_id', 'request_id')),
    '/book': RouteSpec('book', ('book_id',)),
    '/join': RouteSpec('join_query',
                      ('source_run_id', 'target_run_id', 'request_id')),
}


class CueRequestHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, response: dict) -> None:
        body = json.dumps(response, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or self.headers.get('Transfer-Encoding') is not None:
            raise BusinessError('invalid_request', 'expected one Content-Length for the JSON body')
        try:
            length = int(lengths[0])
            if length < 0:
                raise ValueError('negative length')
            return json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, OverflowError, RecursionError) as error:
            raise BusinessError('invalid_request', 'invalid UTF-8 JSON body') from error

    def _read_query(self, path: str, query: str) -> dict:
        try:
            values = parse_qs(query, keep_blank_values=True, strict_parsing=True, errors='strict')
            if any(len(items) != 1 for items in values.values()):
                raise ValueError('repeated query field')
            fields = {name: items[0] for name, items in values.items()}
            if path == '/book' and 'book_id' in fields:
                book_id = fields['book_id']
                if not book_id.isascii() or not book_id.isdecimal() or len(book_id) > 19:
                    raise ValueError('invalid book_id')
                fields['book_id'] = int(book_id)
            return fields
        except ValueError as error:
            raise BusinessError('invalid_request', 'invalid query parameters') from error

    def _route(self, *, post: bool) -> dict:
        try:
            url = urlsplit(self.path)
        except ValueError as error:
            raise BusinessError('invalid_request', 'invalid request target') from error
        routes = _POST_ROUTES if post else _GET_ROUTES
        spec = routes.get(url.path)
        if spec is None:
            raise BusinessError('unknown_route', 'no such endpoint for this HTTP method', 404)
        if post and url.query:
            raise BusinessError('invalid_request', 'send POST arguments in the JSON body')
        payload = self._read_body() if post else self._read_query(url.path, url.query)
        allowed = set(spec.fields) | set(spec.optional)
        if (not isinstance(payload, dict) or set(payload) - allowed
                or not set(spec.fields) <= set(payload)):
            raise BusinessError(
                'invalid_request',
                'expected fields ' + ', '.join(spec.fields)
                + ((' with optional ' + ', '.join(spec.optional)) if spec.optional else ''))
        method = getattr(self.server.cue_service, spec.method)
        return method(**payload)

    def _handle(self, *, post: bool) -> None:
        try:
            response = self._route(post=post)
        except InvalidKeyTable as error:
            self._send_json(400, {'error': 'invalid_table', 'message': str(error)})
        except BusinessError as error:
            self._send_json(error.status, {'error': error.code, 'message': str(error)})
        else:
            self._send_json(200, response)

    def do_POST(self) -> None:
        self._handle(post=True)

    def do_GET(self) -> None:
        self._handle(post=False)


def serve(path: str | Path, port: int = 8765) -> ThreadingHTTPServer:
    initialize_store(path)
    server = ThreadingHTTPServer(('127.0.0.1', port), CueRequestHandler)
    server.cue_service = CueService(path)
    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Loopback rehearsal cue service')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--init-only', action='store_true')
    args = parser.parse_args(argv)
    if args.init_only:
        initialize_store(args.db)
        return 0
    with serve(args.db, args.port) as server:
        print(f'Listening at http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
