from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from experiment import ARMS, CHANGES, history, PASS


class Contracts(unittest.TestCase):
    def test_success_sets_predicted_from_events(self):
        # A separate prediction per policy and task. Compare at every mask,
        # not just the totals published in the paper.
        replay_errors = dict(query={0, 1, 2}, head={2}, path={3}, cached={4}, pin=set())
        live_errors = dict(query=set(), head={0, 1}, path={0, 1, 2, 3},
                           cached={0, 1, 2, 4}, pin={0, 1, 2})
        common = 0
        for mask in range(64):
            on = {i for i in range(6) if mask & (1 << i)}
            current = {}
            with TemporaryDirectory() as root:
                earlier = history(Path(root), [CHANGES[i] for i in on], current)
            for arm in ARMS:
                with self.subTest(mask=mask, arm=arm):
                    self.assertEqual(set(earlier[arm]) <= PASS, not bool(on & replay_errors[arm]))
                    self.assertEqual(set(current[arm]) <= PASS, not bool(on & live_errors[arm]))
                    self.assertEqual(earlier[arm][4], "integrity" if 5 in on else "ok")
            common += set(current["pin"]) <= PASS
        self.assertEqual(common, 8)
