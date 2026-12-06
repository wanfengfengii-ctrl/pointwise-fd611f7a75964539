from tests.support import HttpCase, NEW, call, calls_from, end, key


class CloseTests(HttpCase):
    def test_seal_after_segment_end(self):
        old = self.start()
        new = self.freeze(NEW)
        self.keys(key('a', 'A'), key('b', 'B'))
        pending = self.change(new)
        self.assertEqual(pending['state'], 'pending')
        self.assertEqual(self.seal(expected=409)['error'], 'not_ready')
        self.assertEqual(self.book(1, expected=404)['error'], 'unknown_book')
        result = self.keys(end('scene-end'))
        expected = [call(1, '预备', old, 'a')]
        self.assertEqual(calls_from(result), expected)
        self.assertEqual(result['receipts'][0]['unrecognized'],
                         [{'event_id': 'b', 'key': 'B', 'edition_id': new}])
        self.assertEqual(self.status(), {**pending, 'state': 'applied', 'boundary_event_id': 'a'})
        sealed = self.seal()
        snapshot = {'book_id': sealed['book_id'], 'run_id': 'run', 'request_id': 'seal', 'entries': expected}
        self.assertEqual(self.book(sealed['book_id']), snapshot)
        self.restart()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(self.book(sealed['book_id']), snapshot)
        self.assertEqual(self.keys(end('scene-end')), result)

    def test_unresolved_without_change_blocks_seal(self):
        old = self.start()
        self.keys(key('a', 'A'), key('b', 'B'))
        self.assertEqual(self.seal(expected=409)['error'], 'not_ready')
        result = self.keys(end())
        self.assertEqual(calls_from(result), [call(1, '预备', old, 'a')])
        self.assertEqual(result['receipts'][0]['unrecognized'],
                         [{'event_id': 'b', 'key': 'B', 'edition_id': old}])
        self.assertEqual(self.book(self.seal()['book_id'])['entries'], [call(1, '预备', old, 'a')])

    def test_book_order_follows_actual_calls_not_event_names(self):
        old = self.start()
        new = self.freeze(NEW)
        first = self.keys(key('e9', 'A'), key('e8', 'B'), key('e7', 'C'))
        self.keys(key('e2', 'A'), key('e1', 'B'))
        self.change(new)
        second = self.keys(end('e0'))
        expected = [call(1, '推景', old, 'e9', 'e8', 'e7'), call(2, '预备', old, 'e2')]
        self.assertEqual(calls_from(first) + calls_from(second), expected)
        book_id = self.seal()['book_id']
        before = self.book(book_id)
        self.assertEqual(before['entries'], expected)
        self.restart()
        self.assertEqual(self.book(book_id), before)

    def test_sealed_replay_and_new_events(self):
        edition = self.start(definitions=NEW)
        received = self.keys(key('z', 'Z'))
        self.assertEqual(calls_from(received), [call(1, '清场', edition, 'z')])
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(self.keys(key('z', 'Z')), received)
        self.assertEqual(self.keys(key('z', 'B'), expected=409)['error'], 'event_conflict')
        self.assertEqual(self.keys(key('new', 'Z'), expected=409)['error'], 'run_sealed')
        self.assertEqual(self.seal(request_id='second', expected=409)['error'], 'run_sealed')
        self.assertEqual(self.book(sealed['book_id'])['entries'], calls_from(received))
        self.assertEqual(self.book(sealed['book_id'] + 1, expected=404)['error'], 'unknown_book')
