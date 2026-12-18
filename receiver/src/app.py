import atexit
import json
import socket
import sys
import threading
import time
from pathlib import Path

import gi
import yaml
from PySide6 import QtGui, QtWidgets

gi.require_version("Gst", "1.0")
from gi.repository import Gio, Gst
from window import CameraDashboard

CONFIG = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[2] / "cameras.yml"
RUNNING = []  # pipelines, stopped at exit: a live one calling into Python hangs shutdown

# Lost packets are not waited for: the jitterbuffer gives up after `latency` ms,
# the decoder conceals the damage, and the sender's next keyframe cleans it up.
PIPELINE = (
    'udpsrc name=src caps="application/x-rtp,media=video,clock-rate=90000,'
    'encoding-name=H264,payload=96" ! '
    "rtpjitterbuffer name=jb latency={latency} drop-on-latency=true ! "
    "rtph264depay ! h264parse ! nvh264dec ! videoconvert ! video/x-raw,format=RGBx ! "
    "appsink name=sink max-buffers=1 drop=true sync=false"
)


def receive(i, cam, cfg, dashboard):
    host, port, net = cfg["host"], cam["port"], cfg["network"]
    # One socket: control goes out of it, and the sender replies with video to it.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, net["receive_buffer"])
    sock.bind(("0.0.0.0", 0))
    sender = (socket.gethostbyname(host), port)

    pipeline = Gst.parse_launch(PIPELINE.format(latency=net["jitter_latency_ms"]))
    pipeline.get_by_name("src").set_property("socket", Gio.Socket.new_from_fd(sock.fileno()))
    sink, jb = pipeline.get_by_name("sink"), pipeline.get_by_name("jb")
    received = [0]  # bytes, counted in the streaming thread
    pipeline.get_by_name("src").get_static_pad("src").add_probe(
        Gst.PadProbeType.BUFFER,
        lambda _pad, info: received.__setitem__(0, received[0] + info.get_buffer().get_size())
        or Gst.PadProbeReturn.OK,
    )
    pipeline.set_state(Gst.State.PLAYING)
    RUNNING.append(pipeline)

    sent_profile, last_ctrl, last_video = None, 0.0, 0.0
    stat_t, stat_frames, lost_before, size = time.monotonic(), 0, 0, (0, 0)
    while True:
        now = time.monotonic()
        profile = dashboard.selected[i]
        if now - last_ctrl > net["heartbeat"] or profile != sent_profile:
            try:
                sock.sendto(json.dumps({"profile": profile}).encode(), sender)
            except OSError as e:
                dashboard.status.emit(i, f"Cannot reach sender: {e}")
            sent_profile, last_ctrl = profile, now
        if now - stat_t >= 1:
            lost = jb.get_property("stats").get_value("num-lost")
            dashboard.stats.emit(
                i, f"{size[0]}x{size[1]}  {stat_frames / (now - stat_t):.0f} fps  "
                   f"{received[0] * 8 / 1000 / (now - stat_t):.0f} kbps  "
                   f"lost {lost - lost_before} pkts"
            )
            stat_t, stat_frames, lost_before, received[0] = now, 0, lost, 0
            if now - last_video > 2:
                dashboard.status.emit(i, f"No video from {host}:{port}")

        error = pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if error:
            dashboard.status.emit(i, f"Pipeline error: {error.parse_error()[0].message}")
            pipeline.set_state(Gst.State.NULL)
            pipeline.set_state(Gst.State.PLAYING)

        sample = sink.emit("try-pull-sample", 100 * Gst.MSECOND)
        if sample is None:
            continue
        caps = sample.get_caps().get_structure(0)
        w, h = caps.get_value("width"), caps.get_value("height")
        buf = sample.get_buffer()
        data = buf.extract_dup(0, buf.get_size())
        image = QtGui.QImage(data, w, h, len(data) // h, QtGui.QImage.Format_RGBX8888).copy()
        dashboard.frame_ready.emit(i, image)
        size, stat_frames, last_video = (w, h), stat_frames + 1, now


if __name__ == "__main__":
    Gst.init(None)
    atexit.register(lambda: [p.set_state(Gst.State.NULL) for p in RUNNING])
    cfg = yaml.safe_load(CONFIG.read_text())
    app = QtWidgets.QApplication([])

    widget = CameraDashboard(cfg["cameras"], list(cfg["profiles"]))
    widget.resize(cfg["window"]["width"], cfg["window"]["height"])
    widget.show()

    for i, cam in enumerate(cfg["cameras"]):
        threading.Thread(
            target=receive, args=(i, cam, cfg, widget), daemon=True
        ).start()

    sys.exit(app.exec())
