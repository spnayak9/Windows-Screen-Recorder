import tempfile
import unittest
from pathlib import Path

from screen_studio.app import demo_project
from screen_studio.render_plan import build_render_plan, write_render_plan


class RenderPlanTests(unittest.TestCase):
    def test_plan_contains_shared_layers(self):
        plan = build_render_plan(demo_project())
        self.assertIn("clips", plan)
        self.assertIn("camera_regions", plan)
        self.assertIn("cursor_samples", plan)
        self.assertGreater(len(plan["camera_regions"]), 0)

    def test_plan_writes_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_render_plan(demo_project(), Path(directory) / "plan.json")
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
