"""Tests for candidate extraction."""

from __future__ import annotations

import unittest

from indexlab.analyze import candidate_columns


class CandidateTests(unittest.TestCase):
    def test_alias_is_resolved_to_table(self) -> None:
        workload = [{"id": "q", "sql": "SELECT * FROM orders o WHERE o.customer_id = 4"}]
        found = {(item.table, item.column) for item in candidate_columns(workload)}
        self.assertIn(("orders", "customer_id"), found)

    def test_join_columns_become_candidates(self) -> None:
        workload = [{"id": "q", "sql": "SELECT * FROM orders o JOIN customers c ON o.customer_id = c.id"}]
        found = {(item.table, item.column) for item in candidate_columns(workload)}
        self.assertIn(("orders", "customer_id"), found)
        self.assertIn(("customers", "id"), found)

    def test_order_by_is_a_candidate(self) -> None:
        workload = [{"id": "q", "sql": "SELECT id FROM orders ORDER BY created_at DESC LIMIT 5"}]
        found = {(item.table, item.column) for item in candidate_columns(workload)}
        self.assertIn(("orders", "created_at"), found)

    def test_no_duplicates(self) -> None:
        workload = [
            {"id": "a", "sql": "SELECT * FROM orders WHERE customer_id = 1"},
            {"id": "b", "sql": "SELECT * FROM orders WHERE customer_id = 2"},
        ]
        keys = [(item.table, item.column) for item in candidate_columns(workload)]
        self.assertEqual(len(keys), len(set(keys)))


if __name__ == "__main__":
    unittest.main()
