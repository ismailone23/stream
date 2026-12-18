import atexit
import sys
from pathlib import Path

import gi
import yaml

gi.require_version("Gst", "1.0")
from camera_streamer import CameraStreamer
from encoder import EncoderPipeline
from gi.repository import Gst


class SenderApp:

    def __init__(self, config_path):
        Gst.init(None)
        atexit.register(EncoderPipeline.stop_all)
        self.cfg = yaml.safe_load(Path(config_path).read_text())
        self.streamers = [CameraStreamer(cam, self.cfg) for cam in self.cfg["cameras"]]

    def run(self):
        for streamer in self.streamers:
            streamer.start()
        try:
            while any(s.is_alive() for s in self.streamers):  # join with timeout so Ctrl+C works
                for streamer in self.streamers:
                    streamer.join(0.5)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    default = Path(__file__).parents[2] / "cameras.yml"
    SenderApp(sys.argv[1] if len(sys.argv) > 1 else default).run()
