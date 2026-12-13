import unittest

from api.index import restore_original_path


class VercelRoutingTests(unittest.TestCase):
    def test_preserves_query_parameters_when_restoring_rewritten_path(self):
        self.assertEqual(
            restore_original_path(
                "/api/index?_route=%2Fapi%2Fstate&roundId=42"
            ),
            "/api/state?roundId=42",
        )


if __name__ == "__main__":
    unittest.main()
