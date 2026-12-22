import unittest

from screen_studio.models import Clip, Project
from screen_studio.timeline import TimelineModel


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.project = Project(duration_us=10_000_000, clips=[Clip("a", 0, 10_000_000, 0, 10_000_000)])
        self.timeline = TimelineModel(self.project)

    def test_split_preserves_source_mapping(self):
        left, right = self.timeline.split(0, 4_000_000)
        self.assertEqual(left.source_out_us, 4_000_000)
        self.assertEqual(right.source_in_us, 4_000_000)
        self.assertEqual(len(self.project.clips), 2)

    def test_undo_redo(self):
        self.timeline.trim(0, 1_000_000, 8_000_000)
        self.assertTrue(self.timeline.undo())
        self.assertEqual(self.project.clips[0].timeline_in_us, 0)
        self.assertTrue(self.timeline.redo())
        self.assertEqual(self.project.clips[0].timeline_in_us, 1_000_000)


if __name__ == "__main__":
    unittest.main()
