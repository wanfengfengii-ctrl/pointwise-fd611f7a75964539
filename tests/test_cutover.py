from tests.support import HttpCase, NEW, call, calls_from, end, key


class CutoverTests(HttpCase):
    def test_idle_change(self):
        old = self.start()
        new = self.freeze(NEW)
        state = self.change(new)
        self.assertEqual(state, {'run_id': 'run', 'request_id': 'change', 'source_edition_id': old,
                                 'target_edition_id': new, 'state': 'applied', 'boundary_event_id': None})
        self.assertEqual(self.status(), state)
        self.assertEqual(calls_from(self.keys(key('z', 'Z'), end())), [call(1, '清场', new, 'z')])
        later = self.change(old, request_id='back')
        self.assertEqual(later['source_edition_id'], new)
        self.assertEqual(later['boundary_event_id'], 'z')
        self.assertEqual(calls_from(self.keys(key('a', 'A'), end('next'))), [call(2, '预备', old, 'a')])
        self.assertEqual(self.status(), state)

    def test_lookahead_reassigned(self):
        old = self.start()
        new = self.freeze(NEW)
        self.assertEqual(calls_from(self.keys(key('kA', 'A'), key('kB', 'B'))), [])
        pending = self.change(new)
        self.assertEqual(pending['state'], 'pending')
        self.assertIsNone(pending['boundary_event_id'])
        self.assertEqual(pending['source_edition_id'], old)
        self.assertEqual(self.status(), pending)
        self.assertEqual(calls_from(self.keys(key('kZ', 'Z'))),
                         [call(1, '预备', old, 'kA'), call(2, '收幕', new, 'kB', 'kZ')])
        self.assertEqual(self.status(), {**pending, 'state': 'applied', 'boundary_event_id': 'kA'})

    def test_old_longer_match_before_change(self):
        old = self.start()
        new = self.freeze(NEW)
        self.keys(key('kA', 'A'), key('kB', 'B'))
        pending = self.change(new)
        self.assertEqual(pending['state'], 'pending')
        self.assertEqual(self.status(), pending)
        self.assertEqual(calls_from(self.keys(key('kC', 'C'))),
                         [call(1, '推景', old, 'kA', 'kB', 'kC')])
        self.assertEqual(self.status(), {**pending, 'state': 'applied', 'boundary_event_id': 'kC'})
        self.assertEqual(calls_from(self.keys(key('kZ', 'Z'))), [call(2, '清场', new, 'kZ')])

    def test_unrecognized_key_can_be_change_boundary(self):
        old = self.start(definitions=[{'keys': ['A', 'B', 'C'], 'prompt': '推景'}])
        new = self.freeze(NEW)
        self.keys(key('a', 'A'), key('b', 'B'))
        pending = self.change(new)
        self.assertEqual(pending['state'], 'pending')
        result = self.keys(key('z', 'Z'))
        self.assertEqual(result['receipts'][0]['unrecognized'],
                         [{'event_id': 'a', 'key': 'A', 'edition_id': old}])
        self.assertEqual(calls_from(result), [call(1, '收幕', new, 'b', 'z')])
        self.assertEqual(self.status(), {**pending, 'state': 'applied', 'boundary_event_id': 'a'})

    def test_pending_request_is_unique_and_keeps_original_target(self):
        old = self.start()
        new = self.freeze(NEW)
        self.keys(key('a', 'A'))
        self.assertEqual(self.change(999, expected=404)['error'], 'unknown_edition')
        self.assertEqual(self.status(expected=404)['error'], 'unknown_change')
        pending = self.change(new)
        self.assertEqual(self.change(new), pending)
        self.assertEqual(self.change(old, expected=409)['error'], 'change_conflict')
        self.assertEqual(self.change(new, request_id='other', expected=409)['error'], 'change_pending')
        self.assertEqual(self.status(request_id='other', expected=404)['error'], 'unknown_change')
        self.assertEqual(self.status(), pending)
