import tempfile
import unittest
from pathlib import Path

from screen_studio.models import Clip, CursorSample, Project


class ProjectTests(unittest.TestCase):
    def test_atomic_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.screenstudio"
            project = Project(duration_us=1234, clips=[Clip("a", 0, 1234)], cursor=[CursorSample(5, 0.2, 0.3)])
            project.save_atomic(path)
            loaded = Project.load(path)
            self.assertEqual(loaded.duration_us, 1234)
            self.assertEqual(loaded.cursor[0].u, 0.2)

    def test_rejects_wrong_format(self):
        with self.assertRaises(ValueError):
            Project.from_dict({"format": "other", "schema": 1})


if __name__ == "__main__":
    unittest.main()
