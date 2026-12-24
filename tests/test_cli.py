import tempfile
import unittest
from pathlib import Path

from screen_studio.app import main


class CliTests(unittest.TestCase):
    def test_demo_command_creates_project_and_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.assertEqual(main(["--demo", "--output", str(output)]), 0)
            self.assertTrue((output / "demo.screenstudio").exists())
            self.assertTrue((output / "demo.render-plan.json").exists())

    def test_export_plan_command(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            main(["--demo", "--output", str(output)])
            destination = output / "second-plan.json"
            self.assertEqual(main(["--project", str(output / "demo.screenstudio"), "--export-plan", "--output", str(destination)]), 0)
            self.assertTrue(destination.exists())


if __name__ == "__main__":
    unittest.main()
