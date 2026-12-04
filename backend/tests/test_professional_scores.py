import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_professional_scores.db")

from app.config import settings
from app.services.ai_service import _dimension_payload, _normalize_dimensions


class ProfessionalScoreTests(unittest.TestCase):
    def test_all_six_dimensions_are_created(self):
        details = _dimension_payload(
            7.0,
            "Because the data is imbalanced, I would use recall and test it with a real-world fraud example.",
            "correct",
        )
        expected = {"technical", "communication", "confidence", "reasoning", "examples", "problem_solving"}
        self.assertEqual(set(details["scores"]), expected)
        self.assertEqual(set(details["explanations"]), expected)
        self.assertTrue(all(0 <= value <= 10 for value in details["scores"].values()))

    def test_model_values_are_clamped_and_missing_values_fall_back(self):
        details = _normalize_dimensions(
            {"dimension_scores": {"technical": 15, "communication": -2}},
            6.0,
            "A short but valid answer with an example.",
            "partial",
        )
        self.assertEqual(details["scores"]["technical"], 10.0)
        self.assertEqual(details["scores"]["communication"], 0.0)
        self.assertIn("reasoning", details["scores"])

    def test_professional_round_labels_are_present(self):
        self.assertEqual(len(settings.ROUNDS), 4)
        self.assertIn("Professional Introduction", settings.ROUND_LABELS["ml_basics"])
        self.assertIn("Core Machine Learning Competency", settings.ROUND_LABELS["data_and_evaluation"])
        self.assertIn("Algorithms, Reasoning", settings.ROUND_LABELS["algorithms_and_application"])
        self.assertIn("Real-World Problem Solving", settings.ROUND_LABELS["project_and_workplace"])


if __name__ == "__main__":
    unittest.main()
