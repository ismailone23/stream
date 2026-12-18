import atexit
import sys
from pathlib import Path

import gi
import yaml
from PySide6 import QtWidgets

gi.require_version("Gst", "1.0")
from camera_receiver import CameraReceiver
from decoder import DecoderPipeline
from gi.repository import Gst
from window import CameraDashboard


class ReceiverApp:
    """Loads the config, opens the dashboard and runs one CameraReceiver per camera."""

    def __init__(self, config_path):
        Gst.init(None)
        atexit.register(DecoderPipeline.stop_all)
        self.cfg = yaml.safe_load(Path(config_path).read_text())
        self.qt = QtWidgets.QApplication([])
        self.window = CameraDashboard(self.cfg["cameras"], list(self.cfg["profiles"]))
        self.window.resize(self.cfg["window"]["width"], self.cfg["window"]["height"])
        self.receivers = [
            CameraReceiver(i, cam, self.cfg, self.window)
            for i, cam in enumerate(self.cfg["cameras"])
        ]

    def run(self):
        self.window.show()
        for receiver in self.receivers:
            receiver.start()
        return self.qt.exec()


if __name__ == "__main__":
    default = Path(__file__).parents[2] / "cameras.yml"
    sys.exit(ReceiverApp(sys.argv[1] if len(sys.argv) > 1 else default).run())
