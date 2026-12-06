from tests.support import HttpCase, OLD, call, calls_from, end, key


class TableTests(HttpCase):
    def test_preview_then_freeze(self):
        events = [{'event_id': f'p{symbol}', 'key': symbol} for symbol in 'ABC']
        result = self.request('/preview', {'definitions': OLD, 'events': events})
        self.assertEqual(result, {'entries': [
            {'kind': 'call', 'prompt': '推景', 'event_ids': ['pA', 'pB', 'pC']},
        ]})
        self.assertEqual(self.request('/open', {'run_id': 'run', 'edition_id': 1}, 404)['error'],
                         'unknown_edition')
        edition = self.start()
        self.assertEqual(edition, 1)
        self.assertEqual(calls_from(self.keys(key('a', 'A'), end())), [call(1, '预备', edition, 'a')])
        sealed = self.seal()
        self.assertEqual(self.book(sealed['book_id'])['entries'], [call(1, '预备', edition, 'a')])

    def test_finite_preview_and_empty_preview(self):
        for events, entries in [
            ([{'event_id': 'trial', 'key': 'A'}],
             [{'kind': 'call', 'prompt': '预备', 'event_ids': ['trial']}]),
            ([{'event_id': 'x', 'key': 'X'}, {'event_id': 'a', 'key': 'A'}],
             [{'kind': 'unrecognized', 'event_id': 'x', 'key': 'X'},
              {'kind': 'call', 'prompt': '预备', 'event_ids': ['a']}]),
            ([], []),
        ]:
            with self.subTest(events=events):
                self.assertEqual(self.request('/preview', {'definitions': OLD, 'events': events}),
                                 {'entries': entries})

    def test_duplicate_key_sequence_rejected(self):
        duplicate = [{'keys': ['A'], 'prompt': '预备'}, {'keys': ['A'], 'prompt': '推景'}]
        self.assertEqual(self.request('/freeze', {'definitions': duplicate}, 400)['error'],
                         'invalid_table')
        self.assertEqual(self.request('/preview', {'definitions': duplicate, 'events': []}, 400)['error'],
                         'invalid_table')
        self.assertEqual(self.freeze(OLD), 1)

    def test_empty_key_sequence_rejected(self):
        invalid = [{'keys': [], 'prompt': '预备'}]
        self.assertEqual(self.request('/freeze', {'definitions': invalid}, 400)['error'],
                         'invalid_table')
        self.assertEqual(self.request('/preview', {'definitions': invalid, 'events': []}, 400)['error'],
                         'invalid_table')

    def test_frozen_editions_are_independent(self):
        definitions = [{'keys': ['A'], 'prompt': '预备'}]
        old = self.freeze(definitions)
        definitions[0]['prompt'] = '安静'
        new = self.freeze(definitions)
        self.assertNotEqual(old, new)
        for run, version, text in [('old', old, '预备'), ('new', new, '安静')]:
            self.request('/open', {'run_id': run, 'edition_id': version})
            self.assertEqual(calls_from(self.keys(key('a', 'A'), run_id=run)),
                             [call(1, text, version, 'a')])

    def test_open_rejects_unknown_edition_and_used_run(self):
        self.assertEqual(self.request('/open', {'run_id': 'run', 'edition_id': 88}, 404)['error'],
                         'unknown_edition')
        edition = self.start()
        self.assertEqual(self.request('/open', {'run_id': 'run', 'edition_id': edition}, 409)['error'],
                         'run_exists')
