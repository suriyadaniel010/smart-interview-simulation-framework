import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_integrity_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

from app.services import integrity_service


class IntegrityChallengeTests(unittest.TestCase):
    def test_random_challenge_is_signed_and_decodable(self):
        challenge = integrity_service.create_voice_challenge("user-1")
        self.assertTrue(challenge["challenge_id"])
        self.assertGreater(len(challenge["phrase"].split()), 5)
        decoded = integrity_service._decode_challenge(challenge["challenge_id"], "user-1")
        self.assertEqual(decoded["phrase"], challenge["phrase"])

    def test_challenge_rejects_wrong_candidate(self):
        challenge = integrity_service.create_voice_challenge("user-1")
        with self.assertRaises(ValueError):
            integrity_service._decode_challenge(challenge["challenge_id"], "user-2")

    def test_matching_live_sample_is_verified(self):
        challenge = integrity_service.create_voice_challenge("user-1")
        baseline = SimpleNamespace(
            mean_energy=25.0,
            dominant_frequency=180.0,
            spectral_centroid=1900.0,
            pitch_variance=120.0,
        )
        sample = {
            "mean_energy": 24.0,
            "dominant_frequency": 185.0,
            "spectral_centroid": 1850.0,
            "pitch_variance": 125.0,
            "duration_seconds": 6.0,
            "clipping_ratio": 0.0,
            "silence_ratio": 0.1,
        }
        result = integrity_service.verify_voice_sample(
            "user-1", challenge["challenge_id"], challenge["phrase"], sample, baseline
        )
        self.assertEqual(result["status"], "verified")
        self.assertGreater(result["combined_confidence"], 0.68)

    def test_wrong_phrase_is_rejected_even_with_matching_acoustics(self):
        challenge = integrity_service.create_voice_challenge("user-1")
        baseline = SimpleNamespace(
            mean_energy=25.0,
            dominant_frequency=180.0,
            spectral_centroid=1900.0,
            pitch_variance=120.0,
        )
        sample = {
            "mean_energy": 25.0,
            "dominant_frequency": 180.0,
            "spectral_centroid": 1900.0,
            "pitch_variance": 120.0,
            "duration_seconds": 6.0,
            "clipping_ratio": 0.0,
            "silence_ratio": 0.1,
        }
        result = integrity_service.verify_voice_sample(
            "user-1", challenge["challenge_id"], "this is a different sentence", sample, baseline
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["action"], "retry_challenge")


if __name__ == "__main__":
    unittest.main()
