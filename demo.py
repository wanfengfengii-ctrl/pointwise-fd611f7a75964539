import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from runs.http import serve


OLD_DEFINITIONS = [{'keys': ['A'], 'prompt': '预备'}, {'keys': ['A', 'B', 'C'], 'prompt': '推景'}]
NEW_DEFINITIONS = [{'keys': ['B', 'Z'], 'prompt': '收幕'}, {'keys': ['Z'], 'prompt': '清场'}]
PREFIX = [{'event_id': 'kA', 'kind': 'key', 'key': 'A'}, {'event_id': 'kB', 'kind': 'key', 'key': 'B'}]
LAST = {'event_id': 'kZ', 'kind': 'key', 'key': 'Z'}


def _request(server, route, payload=None):
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    url = f'http://127.0.0.1:{server.server_port}{route}'
    request = Request(url, data=data, headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def _rehearse(server):
    run_id = 'evening'
    preview = _request(server, '/preview', {'definitions': OLD_DEFINITIONS, 'events': [
        {'event_id': 'pA', 'key': 'A'}, {'event_id': 'pB', 'key': 'B'}, {'event_id': 'pC', 'key': 'C'},
    ]})
    assert preview == {'entries': [{'kind': 'call', 'prompt': '推景', 'event_ids': ['pA', 'pB', 'pC']}]}, preview
    old = _request(server, '/freeze', {'definitions': OLD_DEFINITIONS})['edition_id']
    new = _request(server, '/freeze', {'definitions': NEW_DEFINITIONS})['edition_id']
    opened = _request(server, '/open', {'run_id': run_id, 'edition_id': old})
    assert opened == {'run_id': run_id, 'current_edition_id': old}, opened
    prefix = _request(server, '/keys', {'run_id': run_id, 'events': PREFIX})
    assert [entry['calls'] for entry in prefix['receipts']] == [[], []], prefix
    change = {'run_id': run_id, 'request_id': 'c1', 'target_edition_id': new}
    issued = _request(server, '/change', change)
    status_route = '/status?' + urlencode({'run_id': run_id, 'request_id': 'c1'})
    pending = _request(server, status_route)
    assert issued == pending, (issued, pending)
    result = _request(server, '/keys', {'run_id': run_id, 'events': [LAST]})
    applied = _request(server, status_route)
    expected_calls = [
        {'call_no': 1, 'prompt': '预备', 'edition_id': old, 'event_ids': ['kA']},
        {'call_no': 2, 'prompt': '收幕', 'edition_id': new, 'event_ids': ['kB', 'kZ']},
    ]
    expected = {'before': ['pending', None], 'after': ['applied', 'kA', new], 'calls': expected_calls}
    actual = {
        'before': [pending['state'], pending['boundary_event_id']],
        'after': [applied['state'], applied['boundary_event_id'], applied['target_edition_id']],
        'calls': result['receipts'][0]['calls'],
    }
    assert actual == expected, actual
    marker = {'kind': 'end', 'event_id': 'scene-end'}
    closed_segment = _request(server, '/keys', {'run_id': run_id, 'events': [marker]})
    assert closed_segment['receipts'][0]['calls'] == [], closed_segment
    sealed = _request(server, '/seal', {'run_id': run_id, 'request_id': 'close'})
    book = _request(server, '/book?' + urlencode({'book_id': sealed['book_id']}))
    assert book['entries'] == expected_calls, book
    return {
        'case_id': 'v5',
        'input': {'old': OLD_DEFINITIONS, 'new': NEW_DEFINITIONS, 'events_before_change': PREFIX,
                  'change': change, 'events_after_change': [LAST, marker]},
        'expected': expected,
        'actual': actual,
        'downstream_expected': expected_calls,
        'downstream_actual': book['entries'],
        'code_paths': ['calling/matcher.py', 'calling/dispatch.py', 'runs/cutover.py', 'close/sealing.py'],
        'oracle': '手算。Z 排除旧表 ABC，旧表只能消费 A。余下的 BZ 命中新表长串。场册按两笔实叫原序封存。',
    }


def main():
    with TemporaryDirectory() as temp, serve(Path(temp) / 'demo.sqlite3', 0) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        try:
            scenario = _rehearse(server)
        finally:
            server.shutdown()
            thread.join()
    print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
