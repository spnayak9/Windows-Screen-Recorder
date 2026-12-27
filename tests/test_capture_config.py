import tempfile
import unittest
from pathlib import Path

from screen_studio.capture import CaptureRequest, NativeCaptureAdapter


class _NativeRequest:
    def __init__(self):
        self.output_file = ""
        self.camera_id = ""
        self.camera_width = 0
        self.camera_height = 0
        self.camera_fps = 0
        self.microphone_sample_rate = 0
        self.microphone_channels = 0
        self.microphone_bits = 0
        self.microphone_format = ""
        self.camera_format = ""
        self.camera_decoder_mode = ""
        self.camera_rotation = 0
        self.camera_flip_horizontal = False
        self.camera_flip_vertical = False


class _NativeEngine:
    def __init__(self):
        self.request = None

    def start(self, request):
        self.request = request
        return True


class _NativeModule:
    CaptureRequest = _NativeRequest

    def __init__(self):
        self.engine = _NativeEngine()

    def CaptureEngine(self):
        return self.engine


class CaptureConfigurationTests(unittest.TestCase):
    def test_native_request_carries_audio_camera_and_decoder_configuration(self):
        module = _NativeModule()
        adapter = NativeCaptureAdapter(module)
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(
                Path(directory),
                source_kind="monitor",
                video_format="mp4_h264",
                decoder_mode="software",
                microphone_sample_rate=44100,
                microphone_channels=1,
                microphone_bits=24,
                microphone_format="wav_pcm",
                camera_width=1280,
                camera_height=720,
                camera_fps=30,
                camera_format="mjpeg",
                camera_decoder_mode="software",
                camera_rotation=90,
                camera_flip_horizontal=True,
                camera_flip_vertical=True,
            )
            adapter.start(request)

        native = module.engine.request
        self.assertEqual(native.video_format, "mp4_h264")
        self.assertEqual(native.decoder_mode, "software")
        self.assertEqual(native.microphone_sample_rate, 44100)
        self.assertEqual(native.microphone_channels, 1)
        self.assertEqual(native.microphone_bits, 24)
        self.assertEqual(native.camera_format, "mjpeg")
        self.assertEqual(native.camera_decoder_mode, "software")
        self.assertEqual(native.camera_rotation, 90)
        self.assertTrue(native.camera_flip_horizontal)
        self.assertTrue(native.camera_flip_vertical)


if __name__ == "__main__":
    unittest.main()
