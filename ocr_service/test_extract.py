from __future__ import annotations

import unittest

from ocr_service.app import _extract


class _OcrResult:
    json = {
        "res": {
            "rec_texts": ["Pipe segment ref.: Sewer Main 73568", "5.3 m"],
            "rec_scores": [0.99, 0.98],
            "rec_boxes": [[0, 0, 10, 10], [0, 10, 10, 20]],
        }
    }


class ExtractResultTests(unittest.TestCase):
    def test_paddleocr_37_single_result_mapping(self) -> None:
        texts, scores, boxes = _extract(_OcrResult())

        self.assertEqual(texts, ["Pipe segment ref.: Sewer Main 73568", "5.3 m"])
        self.assertEqual(scores, [0.99, 0.98])
        self.assertEqual(boxes[1], [0, 10, 10, 20])


if __name__ == "__main__":
    unittest.main()
