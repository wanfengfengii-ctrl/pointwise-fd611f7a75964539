from runs.service import initialize_store
from tests.support import HttpCase, NEW, call, calls_from, end, key


class ReopenTests(HttpCase):
    def test_reopen_and_retry(self):
        old = self.start(run_id='轮/次 1')
        new = self.freeze(NEW)
        run = '轮/次 1'
        first = self.keys(key('kA', 'A'), run_id=run)
        second = self.keys(key('kB', 'B'), run_id=run)
        pending = self.change(new, run_id=run, request_id='切/换 ?')
        self.assertEqual(pending['state'], 'pending')
        self.restart()
        self.assertEqual(self.status(run, '切/换 ?'), pending)
        self.assertEqual(self.change(new, run_id=run, request_id='切/换 ?'), pending)
        result = self.keys(key('kZ', 'Z'), run_id=run)
        expected_calls = [call(1, '预备', old, 'kA'), call(2, '收幕', new, 'kB', 'kZ')]
        self.assertEqual(calls_from(result), expected_calls)
        self.assertEqual(result['receipts'][0]['position'], 3)
        applied = {**pending, 'state': 'applied', 'boundary_event_id': 'kA'}
        self.restart()
        self.assertEqual(self.change(new, run_id=run, request_id='切/换 ?'), applied)
        self.assertEqual(self.change(old, run_id=run, request_id='切/换 ?', expected=409)['error'],
                         'change_conflict')
        self.assertEqual(self.keys(key('kZ', 'Z'), run_id=run), result)
        self.assertEqual(self.keys(key('kA', 'A'), run_id=run), first)
        self.assertEqual(self.keys(key('kB', 'B'), run_id=run), second)
        self.assertEqual(self.keys(key('kZ', 'C'), run_id=run, expected=409)['error'], 'event_conflict')
        self.assertEqual(self.keys(end('kZ'), run_id=run, expected=409)['error'], 'event_conflict')
        self.assertEqual(self.book(self.seal(run)['book_id'])['entries'], expected_calls)

    def test_bad_event_rolls_back_prior_progress_in_same_batch(self):
        old = self.start()
        new = self.freeze(NEW)
        self.keys(key('a', 'A'), key('b', 'B'))
        pending = self.change(new)
        self.assertEqual(self.keys(key('z', 'Z'), key('a', 'Q'), expected=409)['error'], 'event_conflict')
        self.restart()
        self.assertEqual(self.status(), pending)
        result = self.keys(key('z', 'Z'))
        self.assertEqual(calls_from(result), [call(1, '预备', old, 'a'), call(2, '收幕', new, 'b', 'z')])
        self.assertEqual(result['receipts'][0]['position'], 3)

    def test_reinitialize_preserves_user_edition_and_original_results(self):
        edition = self.start(definitions=[{'keys': ['USER'], 'prompt': '检查左幕'}])
        received = self.keys(key('user-key', 'USER'), end('user-end'))
        sealed = self.seal(request_id='user-seal')
        snapshot = self.book(sealed['book_id'])
        self.assertEqual(snapshot['entries'], [call(1, '检查左幕', edition, 'user-key')])
        self.stop()
        initialize_store(self.db)
        initialize_store(self.db)
        self.restart()
        self.assertEqual(self.seal(request_id='user-seal'), sealed)
        self.assertEqual(self.book(sealed['book_id']), snapshot)
        self.assertEqual(self.keys(key('user-key', 'USER'), end('user-end')), received)
        self.assertNotEqual(self.freeze(NEW), edition)
        self.request('/open', {'run_id': 'restaged', 'edition_id': edition})
        self.assertEqual(calls_from(self.keys(key('again', 'USER'), run_id='restaged')),
                         [call(1, '检查左幕', edition, 'again')])
