import unittest

from app import (
    LEGACY_SCORING_VERSION,
    CURRENT_SCORING_VERSION,
    outcome,
    qualifies_for_underdog_bonus,
    score_breakdown,
    score_points,
)


class ScoringTests(unittest.TestCase):
    def test_new_rule_sums_all_exact_score_criteria_to_ten(self):
        self.assertEqual(
            score_points((2, 1), (2, 1), CURRENT_SCORING_VERSION), 10
        )

    def test_correct_winner_and_goal_difference_award_points(self):
        self.assertEqual(score_points((3, 1), (2, 0)), 6)

    def test_draw_outcome_is_supported(self):
        self.assertEqual(outcome(1, 1), 0)
        self.assertEqual(score_points((0, 0), (2, 2)), 6)

    def test_wrong_outcome_can_still_match_both_goal_counts(self):
        self.assertEqual(score_points((2, 1), (1, 2)), 0)

    def test_scoring_breakdown_lists_only_awarded_criteria(self):
        self.assertEqual(
            score_breakdown((3, 1), (2, 0)),
            [
                ("Resultado correto", 3),
                ("Diferença de gols", 3),
            ],
        )
        self.assertEqual(
            score_breakdown((2, 1), (2, 1)),
            [
                ("Resultado correto", 3),
                ("Gols do mandante", 2),
                ("Gols do visitante", 2),
                ("Diferença de gols", 3),
            ],
        )

    def test_legacy_scoring_version_preserves_previous_points(self):
        self.assertEqual(score_points((2, 1), (2, 1), LEGACY_SCORING_VERSION), 10)
        self.assertEqual(score_points((3, 1), (2, 0), LEGACY_SCORING_VERSION), 4)
        self.assertEqual(
            score_breakdown((2, 1), (2, 1), LEGACY_SCORING_VERSION),
            [("Placar exato", 10)],
        )

    def test_underdog_bonus_requires_strictly_less_than_ten_percent(self):
        result = (2, 1)
        prediction = (1, 0)
        exactly_ten_percent = [(1, 0), *[(0, 2)] * 9]
        below_ten_percent = [(1, 0), *[(0, 2)] * 10]
        self.assertFalse(
            qualifies_for_underdog_bonus(
                prediction, result, exactly_ten_percent
            )
        )
        self.assertTrue(
            qualifies_for_underdog_bonus(prediction, result, below_ten_percent)
        )
        self.assertFalse(qualifies_for_underdog_bonus(prediction, result, []))
        self.assertFalse(
            qualifies_for_underdog_bonus((0, 1), result, below_ten_percent)
        )


if __name__ == "__main__":
    unittest.main()
