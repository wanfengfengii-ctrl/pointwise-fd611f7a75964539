"""Regression coverage for the pilot cross-station join feature.

The executable two-station drill lives in ``join_cases.py`` (documented in
CROSS_CUES.md); these cases run its three HTTP scenarios inside the standard
unittest suite so ``python3 -B check_project.py`` also exercises POST /join
with two real local services and separate SQLite databases.
"""
import unittest

import join_cases


class JoinDrillTests(unittest.TestCase):
    def test_completion_receipt_replay_and_books(self):
        join_cases.completion()

    def test_local_key_consumed_on_source_refuses_join(self):
        join_cases.local_first('source')

    def test_local_key_consumed_on_target_refuses_join(self):
        join_cases.local_first('target')


if __name__ == '__main__':
    unittest.main()
