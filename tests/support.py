from pathlib import Path
import json
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from runs.http import serve


OLD = [{'keys': ['A'], 'prompt': '预备'}, {'keys': ['A', 'B', 'C'], 'prompt': '推景'}]
NEW = [{'keys': ['B', 'Z'], 'prompt': '收幕'}, {'keys': ['Z'], 'prompt': '清场'}]


def key(event_id, value):
    return {'event_id': event_id, 'kind': 'key', 'key': value}


def end(event_id='end'):
    return {'event_id': event_id, 'kind': 'end'}


def call(number, prompt, edition, *events):
    return {'call_no': number, 'prompt': prompt, 'edition_id': edition, 'event_ids': list(events)}


def calls_from(result):
    return [call for receipt in result['receipts'] for call in receipt['calls']]


class HttpCase(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.db = Path(temp) / 'rehearsal.sqlite3'
        self.server = None
        self.addCleanup(self.stop)
        self.restart()

    def restart(self):
        self.stop()
        self.server = serve(self.db, 0)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01},
                             daemon=True)
        self.thread.start()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.server = None

    def request(self, route, payload=None, expected=200):
        url = f'http://127.0.0.1:{self.server.server_port}{route}'
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        request = Request(url, data=data, headers={'Content-Type': 'application/json'})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            self.assertEqual(response.status, expected, body)
        return body

    def freeze(self, definitions):
        return self.request('/freeze', {'definitions': definitions})['edition_id']

    def start(self, run_id='run', definitions=OLD):
        edition = self.freeze(definitions)
        self.assertEqual(self.request('/open', {'run_id': run_id, 'edition_id': edition}),
                         {'run_id': run_id, 'current_edition_id': edition})
        return edition

    def keys(self, *events, run_id='run', expected=200):
        return self.request('/keys', {'run_id': run_id, 'events': events}, expected)

    def change(self, target, run_id='run', request_id='change', expected=200):
        return self.request('/change', {'run_id': run_id, 'request_id': request_id,
                                        'target_edition_id': target}, expected)

    def status(self, run_id='run', request_id='change', expected=200):
        return self.request('/status?' + urlencode({'run_id': run_id, 'request_id': request_id}),
                            expected=expected)

    def seal(self, run_id='run', request_id='seal', expected=200):
        return self.request('/seal', {'run_id': run_id, 'request_id': request_id}, expected)

    def book(self, book_id, expected=200):
        return self.request('/book?' + urlencode({'book_id': book_id}), expected=expected)
