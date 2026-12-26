import tempfile
import unittest
from pathlib import Path

from screen_studio.library import create_project, filter_projects, scan_projects


class LibraryTests(unittest.TestCase):
    def test_create_and_scan_project_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            project, path = create_project(directory, "Walkthrough")
            cards = scan_projects(directory)
            self.assertEqual(path.name, f"{project.project_id}.screenstudio")
            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0].name, "Walkthrough")
            self.assertEqual(filter_projects(cards, "walk")[0].project_id, project.project_id)


if __name__ == "__main__":
    unittest.main()
