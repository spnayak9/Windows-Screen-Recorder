import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QScrollArea
    from screen_studio.app import demo_project
    from screen_studio.ui import ProjectBrowserWidget, RecordingSettingsDialog, ScreenStudioWindow
except ImportError:  # pragma: no cover - allows headless test environments
    Qt = None
    QApplication = None
    QScrollArea = None
    ScreenStudioWindow = None
    ProjectBrowserWidget = None
    RecordingSettingsDialog = None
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

    def test_recording_settings_dialog_is_responsive_and_scrollable(self):
        window = ScreenStudioWindow(demo_project())
        dialog = RecordingSettingsDialog(window, window)
        try:
            dialog.resize(520, 420)
            dialog.show()
            self.app.processEvents()
            scroll = dialog.findChild(QScrollArea, "recordingSettingsScroll")
            self.assertIsNotNone(scroll)
            self.assertTrue(scroll.widgetResizable())
            self.assertEqual(scroll.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        finally:
            dialog.close()
            window.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
