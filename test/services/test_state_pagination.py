"""Pagination contract tests for RedisState.get_all_tasks (hemres review 2026-12-26).

The GET /tasks endpoint must return the requested page window and the true
total, matching MemoryState semantics, regardless of how the SCAN cursor
happens to batch the keyspace (redis only treats `count` as a hint).
Pre-fix window arithmetic (`keys[start-total : end-total]` on each batch)
returned [] for page 1 and 2 when the server batched at page_size.
"""

import unittest

from app.services import state as sm


class FakeRedis:
    """Minimal SCAN/HGETALL stand-in with a configurable batch size."""

    def __init__(self, n, batch):
        self.keys = [f"t{i}".encode() for i in range(n)]
        self.batch = batch

    def scan(self, cursor, count=10):
        c = int(cursor)
        batch = self.keys[c : c + self.batch]
        nxt = c + self.batch if c + self.batch < len(self.keys) else 0
        return nxt, batch

    def hgetall(self, key):
        return {b"task_id": key, b"state": b"1", b"progress": b"100"}


def _state(n, batch):
    st = sm.RedisState.__new__(sm.RedisState)  # skip redis import
    st._redis = FakeRedis(n, batch)
    return st


class TestRedisStatePagination(unittest.TestCase):
    def _check_windows(self, batch):
        st = _state(25, batch)
        p1, total = st.get_all_tasks(1, 10)
        p2, _ = st.get_all_tasks(2, 10)
        p3, _ = st.get_all_tasks(3, 10)
        p4, _ = st.get_all_tasks(4, 10)
        self.assertEqual(total, 25)
        self.assertEqual({t["task_id"] for t in p1}, {f"t{i}" for i in range(0, 10)})
        self.assertEqual({t["task_id"] for t in p2}, {f"t{i}" for i in range(10, 20)})
        self.assertEqual({t["task_id"] for t in p3}, {f"t{i}" for i in range(20, 25)})
        self.assertEqual(p4, [])  # page past the end

    def test_windows_when_batches_equal_page_size(self):
        self._check_windows(batch=10)

    def test_windows_when_batches_are_larger(self):
        self._check_windows(batch=100)

    def test_windows_when_batches_are_smaller(self):
        self._check_windows(batch=3)

    def test_empty_keyspace(self):
        st = _state(0, 10)
        tasks, total = st.get_all_tasks(1, 10)
        self.assertEqual((tasks, total), ([], 0))

    def test_values_round_trip_decoded(self):
        st = _state(1, 10)
        tasks, total = st.get_all_tasks(1, 10)
        self.assertEqual(tasks[0]["state"], 1)
        self.assertEqual(tasks[0]["progress"], 100)


if __name__ == "__main__":
    unittest.main()
