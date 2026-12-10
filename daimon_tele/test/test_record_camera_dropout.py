import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from daimon_tele.camera import CameraFrame, MockCameraSource
from daimon_tele.config import AppConfig
from daimon_tele.recorder import EpisodeRecorder, RecordingError
from daimon_tele.robot import MockRobot
from daimon_tele.timing import now_s


class CameraDropoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = AppConfig(output_dir=Path(tmp.name))
        self.camera = MockCameraSource(self.cfg.camera)
        self.tactile = Mock()
        self.rec = EpisodeRecorder(self.cfg, MockRobot(self.cfg.robot), self.camera, self.tactile)
        self.episode = self.rec.prepare_episode()
        image = np.zeros((64, 64, 3), np.uint8)
        for name in ("camera_f", "camera_l"):
            self.camera._frames[name] = CameraFrame(name, now_s(), image)

    def test_old_cached_image_cannot_start_episode(self):
        self.camera._frames["camera_l"].timestamp -= 600
        self.assertIsNone(self.camera.latest_fresh("camera_l"))
        start = now_s() - 0.01
        with patch("daimon_tele.recorder.now_s", side_effect=[start, start + 6]):
            with self.assertRaisesRegex(TimeoutError, "camera_l"):
                self.rec.start()
        self.assertFalse(self.rec.recording)
        self.assertFalse((self.episode / "sync_index.csv").exists())

    def test_one_camera_stops_after_first_group(self):
        self.tactile.latest.return_value = None
        frames = self.camera._frames
        with (
            patch.object(self.rec, "_wait_all_latest_data"),
            patch.object(
                self.camera,
                "latest_fresh",
                side_effect=[frames["camera_f"], frames["camera_l"], frames["camera_f"], None],
            ),
        ):
            self.rec.start()
            self.assertTrue(self.rec._stop.wait(2))
            with self.assertRaisesRegex(RecordingError, "camera_l"):
                self.rec.stop()
        self.assertTrue((self.episode / "recording_error.txt").is_file())
        for name in ("sync_index", "robot", "tactile_force"):
            with (self.episode / f"{name}.csv").open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 3)
        for name in frames:
            cap = cv2.VideoCapture(str(self.episode / "videos" / f"{name}.mp4"))
            try:
                self.assertTrue(cap.read()[0])
                self.assertFalse(cap.read()[0])
            finally:
                cap.release()


if __name__ == "__main__":
    unittest.main()
