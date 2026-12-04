import unittest
from app.services.integrity_service import _text_similarity

class FinalEnterpriseFlowTests(unittest.TestCase):
    def test_phrase_matching_is_order_aware(self):
        expected='Reliable models require careful testing and honest evidence.'
        self.assertEqual(_text_similarity(expected, expected.lower()), 1.0)
        self.assertLess(_text_similarity(expected, 'honest testing models evidence careful reliable require'), 0.82)

    def test_small_speech_recognition_variation_is_tolerated(self):
        expected='Seven blue lanterns glow beside the quiet river.'
        spoken='seven blue lanterns glow beside quiet river'
        self.assertGreaterEqual(_text_similarity(expected, spoken), 0.82)

if __name__ == '__main__': unittest.main()
