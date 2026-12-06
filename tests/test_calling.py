from tests.support import HttpCase, call, calls_from, end, key


class CallingTests(HttpCase):
    def test_single_table_longer_match(self):
        edition = self.start()
        self.assertEqual(self.keys(key('a', 'A'))['receipts'], [
            {'event_id': 'a', 'position': 1, 'calls': [], 'unrecognized': []},
        ])
        self.assertEqual(self.keys(key('b', 'B'))['receipts'], [
            {'event_id': 'b', 'position': 2, 'calls': [], 'unrecognized': []},
        ])
        self.assertEqual(calls_from(self.keys(key('c', 'C'))), [call(1, '推景', edition, 'a', 'b', 'c')])

    def test_batch_shapes_preserve_receipts_and_provenance(self):
        edition = self.start('split')
        self.request('/open', {'run_id': 'joined', 'edition_id': edition})
        events = (key('9', 'A'), key('7', 'B'), key('2', 'C'), key('1', 'A'), end('mark'), key('0', 'X'))
        separate = [receipt for event in events for receipt in self.keys(event, run_id='split')['receipts']]
        grouped = self.keys(*events, run_id='joined')['receipts']
        self.assertEqual(grouped, separate)
        self.assertEqual([receipt['position'] for receipt in grouped], list(range(1, 7)))
        expected = [call(1, '推景', edition, '9', '7', '2'), call(2, '预备', edition, '1')]
        self.assertEqual([item for receipt in grouped for item in receipt['calls']], expected)
        self.assertEqual(grouped[-1]['unrecognized'], [{'event_id': '0', 'key': 'X', 'edition_id': edition}])
        for run in ('split', 'joined'):
            self.assertEqual(self.book(self.seal(run)['book_id'])['entries'], expected)

    def test_no_match_uses_one_key_and_reconsiders_suffix(self):
        edition = self.start(definitions=[{'keys': ['A', 'B', 'C'], 'prompt': '推景'},
                                          {'keys': ['B', 'Z'], 'prompt': '收幕'}])
        received = self.keys(key('a', 'A'), key('b', 'B'), key('z', 'Z'))
        self.assertEqual(received['receipts'][-1]['unrecognized'],
                         [{'event_id': 'a', 'key': 'A', 'edition_id': edition}])
        self.assertEqual(calls_from(received), [call(1, '收幕', edition, 'b', 'z')])

    def test_segment_marks_do_not_join_strings_across_segments(self):
        edition = self.start()
        result = self.keys(end('empty'), key('a', 'A'), end('cut'), key('b', 'B'), key('c', 'C'))
        self.assertEqual(result['receipts'][0]['calls'], [])
        self.assertEqual(calls_from(result), [call(1, '预备', edition, 'a')])
        self.assertEqual([record['event_id'] for receipt in result['receipts']
                          for record in receipt['unrecognized']], ['b', 'c'])
