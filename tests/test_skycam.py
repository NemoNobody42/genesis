import os
import tempfile
from pathlib import Path
import unittest
import cv2
import numpy as np
from test_boundary import load, KEYS


class Skycam(unittest.TestCase):
    def test_quiet_streak_and_repeated_frame(self):
        with tempfile.TemporaryDirectory() as d:
            worker = load(
                "worker",
                d,
                {
                    "SLOT": "0",
                    "KEY": KEYS["0"],
                    "MODEL": "fake",
                    "MODEL_URL": "http://fixture:8000/v1",
                },
            )
            try:
                folder = Path(d, "sky")
                folder.mkdir()
                frame = np.zeros((480, 640, 3), dtype=np.uint8)
                for i in range(3):
                    if i == 1:
                        cv2.line(frame, (50, 250), (310, 180), (255, 255, 255), 3)
                    path = folder / f"{i}.png"
                    self.assertTrue(cv2.imwrite(str(path), frame))
                    os.utime(path, (1700000000 + i,) * 2)
                    image = worker.scan()
                    if i == 1:
                        self.assertTrue(image.startswith("data:image/jpeg;base64,"))
                    else:
                        self.assertIsNone(image)
                    self.assertIsNone(worker.scan())
            finally:
                worker.db.close()
