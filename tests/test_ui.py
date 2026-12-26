import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QScrollArea
    from screen_studio.app import demo_project
    from screen_studio.ui import ProjectBrowserWidget, ScreenStudioWindow
except ImportError:  # pragma: no cover - allows headless test environments
    QApplication = None
    QScrollArea = None
    ScreenStudioWindow = None
    ProjectBrowserWidget = None
    demo_project = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class UserInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_first_launch_layout_is_interactable_and_scrollable(self):
        window = ScreenStudioWindow(demo_project())
        try:
            window.show()
            self.app.processEvents()
            self.assertTrue(window.isVisible())
            self.assertTrue(window.page_stack.currentWidget() is window.editor_page)
            self.assertGreaterEqual(window.minimumWidth(), 900)
            self.assertTrue(window.capture_button.isEnabled())
            self.assertTrue(window.stop_button.isEnabled() is False)
            self.assertEqual(len(window.findChildren(QScrollArea)), 1)
            self.assertGreaterEqual(window.findChildren(QScrollArea)[0].minimumWidth(), 380)
            self.assertTrue(window.project_files.isEnabled())
            self.assertTrue(window.settings_dialog.isHidden())
            self.assertTrue(window.hud.isHidden())
        finally:
            window.close()
            self.app.processEvents()

    def test_first_page_is_project_browser(self):
        window = ScreenStudioWindow()
        try:
            window.show()
            self.app.processEvents()
            self.assertIsInstance(window.page_stack.currentWidget(), ProjectBrowserWidget)
            self.assertTrue(window.browser.search.isEnabled())
        finally:
            window.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
