"""W8A5 fixtures, recomputed independently from the committed ROM (no numpy)."""
import json
import re
import unittest
from pathlib import Path
from model.certification import read_models, signed

ROOT = Path(__file__).resolve().parents[1]


def hexes(path, bits=None):
    values = [int(v, 16) for v in (ROOT/path).read_text().split()]
    return [signed(v, bits) for v in values] if bits else values


class W8A5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w8 = read_models((ROOT/'rtl/digits_model_rom.v').read_text())[0]
        text = (ROOT/'rtl/digits_bias_w8a5.v').read_text()
        found = {int(k): signed(int(v, 16), 32) for k, v in re.findall(r"4'd(\d+): bias = 32'h([0-9a-f]+)", text)}
        cls.bias = [found[c] for c in range(10)]
        cls.raw = hexes('model/w8a5/raw_pixels.hex')
        cls.study = json.loads((ROOT/'docs/data/w8a5_heldout/study.json').read_text())

    def test_fixture_images_are_the_frozen_split(self):
        self.assertEqual(len(self.raw), 1797*64)
        self.assertEqual(self.raw[:1437*64], hexes('model/agreement/raw_pixels.hex'))
        self.assertEqual(hexes('model/w8a5/labels.hex')[1437:], hexes('model/digits/labels.hex'))
        self.assertEqual(self.bias, self.study['w8a5']['bias'])

    def test_scores_predictions_and_int8_agreement(self):
        scores = hexes('model/w8a5/scores.hex', 32)
        predictions = hexes('model/w8a5/predictions.hex')
        int8 = hexes('model/agreement/reference_int8.hex') + hexes('model/digits/predictions_int8.hex')
        for n in range(1797):
            pixels = self.raw[n*64:(n+1)*64]
            expected = [self.bias[c] + sum((p-8)*w for p, w in zip(pixels, self.w8[c])) for c in range(10)]
            self.assertEqual(scores[n*10:(n+1)*10], expected, n)
            self.assertEqual(predictions[n], max(range(10), key=lambda c: (expected[c], -c)), n)
        # Exact agreement with the frozen INT8 decision on every image.
        self.assertEqual(predictions, int8)

    def test_score_width_covers_every_supported_input(self):
        bound = max(abs(self.bias[c]) + 8*sum(abs(w) for w in self.w8[c]) for c in range(10))
        self.assertEqual(bound, self.study['w8a5']['score_magnitude_bound'])
        self.assertLess(bound, 1 << 14)   # signed 15-bit beat/score range


if __name__ == '__main__':
    unittest.main()
