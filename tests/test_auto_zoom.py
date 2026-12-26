import unittest

from screen_studio.auto_zoom import suggest_zoom_regions
from screen_studio.models import CursorSample


class AutoZoomTests(unittest.TestCase):
    def test_nearby_clicks_merge(self):
        samples = [CursorSample(2_000_000, 0.4, 0.4, "click"), CursorSample(2_500_000, 0.42, 0.41, "click")]
        regions = suggest_zoom_regions(samples, 5_000_000)
        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0].mode, "auto")

    def test_no_clicks_produces_no_regions(self):
        self.assertEqual(suggest_zoom_regions([CursorSample(1, 0.5, 0.5)], 2_000_000), [])

    def test_long_dwell_can_create_one_readable_region(self):
        samples = [
            CursorSample(0, 0.4, 0.4),
            CursorSample(500_000, 0.405, 0.405),
            CursorSample(1_000_000, 0.402, 0.403),
            CursorSample(1_400_000, 0.4, 0.4),
        ]
        regions = suggest_zoom_regions(samples, 3_000_000)
        self.assertEqual(len(regions), 1)
        self.assertAlmostEqual(regions[0].u, 0.4, places=2)

    def test_double_click_is_the_focus_anchor_with_recordly_style_lead(self):
        samples = [
            CursorSample(2_000_000, 0.4, 0.4, "click"),
            CursorSample(2_300_000, 0.42, 0.41, "double-click"),
        ]
        region = suggest_zoom_regions(samples, 5_000_000)[0]
        self.assertEqual((region.u, region.v), (0.42, 0.41))
        self.assertEqual(region.start_us, 1_000_000)


if __name__ == "__main__":
    unittest.main()
