import atexit
import json
import socket
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

import gi
import yaml
from PySide6 import QtGui, QtWidgets

gi.require_version("Gst", "1.0")
from gi.repository import Gio, Gst
from window import CameraDashboard

CONFIG = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[2] / "cameras.yml"


class CameraReceiver(threading.Thread):
    """One camera: asks the sender for video, GPU-decodes it and feeds the dashboard."""

    # Lost packets are not waited for: the jitterbuffer gives up after `latency` ms,
    # the decoder conceals the damage, and the sender's next keyframe cleans it up.
    PIPELINE = (
        'udpsrc name=src caps="application/x-rtp,media=video,clock-rate=90000,'
        'encoding-name=H264,payload=96" ! '
        "rtpjitterbuffer name=jb latency={latency} drop-on-latency=true ! "
        "rtph264depay ! h264parse ! nvh264dec ! videoconvert ! video/x-raw,format=RGBx ! "
        "appsink name=sink max-buffers=1 drop=true sync=false"
    )
    running: ClassVar[list] = []  # pipelines, stopped at exit: a live one calling into Python hangs shutdown

    def __init__(self, index, cam, cfg, dashboard):
        super().__init__(daemon=True)
        self.index, self.dashboard = index, dashboard
        self.net = cfg["network"]
        self.label = f"{cfg['host']}:{cam['port']}"
        self.sender = (socket.gethostbyname(cfg["host"]), cam["port"])

        # One socket: control goes out of it, and the sender replies with video to it.
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, self.net["receive_buffer"])
        self.sock.bind(("0.0.0.0", 0))

        self.pipeline = Gst.parse_launch(self.PIPELINE.format(latency=self.net["jitter_latency_ms"]))
        src = self.pipeline.get_by_name("src")
        src.set_property("socket", Gio.Socket.new_from_fd(self.sock.fileno()))
        src.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self.count_bytes)
        self.sink = self.pipeline.get_by_name("sink")
        self.jitterbuffer = self.pipeline.get_by_name("jb")

        self.sent_profile, self.last_ctrl, self.last_video = None, 0.0, 0.0
        self.stat_t, self.frames, self.bytes, self.lost_before = time.monotonic(), 0, 0, 0
        self.size = (0, 0)

    def run(self):
        self.pipeline.set_state(Gst.State.PLAYING)
        self.running.append(self.pipeline)
        while True:
            now = time.monotonic()
            self.send_heartbeat(now)
            self.report_stats(now)
            self.check_errors()
            self.pull_frame(now)

    def count_bytes(self, _pad, info):
        self.bytes += info.get_buffer().get_size()  # runs in GStreamer's streaming thread
        return Gst.PadProbeReturn.OK

    def send_heartbeat(self, now):
        profile = self.dashboard.selected[self.index]
        if now - self.last_ctrl <= self.net["heartbeat"] and profile == self.sent_profile:
            return
        try:
            self.sock.sendto(json.dumps({"profile": profile}).encode(), self.sender)
        except OSError as e:
            self.dashboard.status.emit(self.index, f"Cannot reach sender: {e}")
        self.sent_profile, self.last_ctrl = profile, now

    def report_stats(self, now):
        elapsed = now - self.stat_t
        if elapsed < 1:
            return
        lost = self.jitterbuffer.get_property("stats").get_value("num-lost")
        self.dashboard.stats.emit(
            self.index, f"{self.size[0]}x{self.size[1]}  {self.frames / elapsed:.0f} fps  "
                        f"{self.bytes * 8 / 1000 / elapsed:.0f} kbps  "
                        f"lost {lost - self.lost_before} pkts"
        )
        self.stat_t, self.frames, self.bytes, self.lost_before = now, 0, 0, lost
        if now - self.last_video > 2:
            self.dashboard.status.emit(self.index, f"No video from {self.label}")

    def check_errors(self):
        error = self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if error:
            self.dashboard.status.emit(
                self.index, f"Pipeline error: {error.parse_error()[0].message}")
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline.set_state(Gst.State.PLAYING)

    def pull_frame(self, now):
        sample = self.sink.emit("try-pull-sample", 100 * Gst.MSECOND)
        if sample is None:
            return
        caps = sample.get_caps().get_structure(0)
        w, h = caps.get_value("width"), caps.get_value("height")
        buf = sample.get_buffer()
        data = buf.extract_dup(0, buf.get_size())
        image = QtGui.QImage(data, w, h, len(data) // h, QtGui.QImage.Format_RGBX8888).copy()
        self.dashboard.frame_ready.emit(self.index, image)
        self.size, self.frames, self.last_video = (w, h), self.frames + 1, now

    @classmethod
    def stop_all(cls):
        for pipeline in cls.running:
            pipeline.set_state(Gst.State.NULL)


if __name__ == "__main__":
    Gst.init(None)
    atexit.register(CameraReceiver.stop_all)
    cfg = yaml.safe_load(CONFIG.read_text())
    app = QtWidgets.QApplication([])

    widget = CameraDashboard(cfg["cameras"], list(cfg["profiles"]))
    widget.resize(cfg["window"]["width"], cfg["window"]["height"])
    widget.show()

    for i, cam in enumerate(cfg["cameras"]):
        CameraReceiver(i, cam, cfg, widget).start()

    sys.exit(app.exec())
