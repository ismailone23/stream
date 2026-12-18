import json
import socket
import threading
import time

from decoder import DecoderPipeline


class CameraReceiver(threading.Thread):
    """One camera: asks the sender for video, decodes it and feeds the dashboard."""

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
        self.decoder = DecoderPipeline(self.sock, self.net["jitter_latency_ms"])

        self.sent_profile, self.last_ctrl, self.last_video = None, 0.0, 0.0
        self.stat_t, self.frames, self.lost_before, self.size = time.monotonic(), 0, 0, (0, 0)

    def run(self):
        self.decoder.start()
        while True:
            now = time.monotonic()
            self.send_heartbeat(now)
            self.report_stats(now)
            self.check_errors()
            self.show_next_frame(now)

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
        lost = self.decoder.lost_packets()
        self.dashboard.stats.emit(
            self.index, f"{self.size[0]}x{self.size[1]}  {self.frames / elapsed:.0f} fps  "
                        f"{self.decoder.bytes * 8 / 1000 / elapsed:.0f} kbps  "
                        f"lost {lost - self.lost_before} pkts"
        )
        self.stat_t, self.frames, self.lost_before, self.decoder.bytes = now, 0, lost, 0
        if now - self.last_video > 2:
            self.dashboard.status.emit(self.index, f"No video from {self.label}")

    def check_errors(self):
        error = self.decoder.error()
        if error:
            self.dashboard.status.emit(self.index, f"Pipeline error: {error}")
            self.decoder.restart()

    def show_next_frame(self, now):
        image = self.decoder.pull_frame(timeout_ms=100)
        if image is None:
            return
        self.dashboard.frame_ready.emit(self.index, image)
        self.size, self.frames, self.last_video = (image.width(), image.height()), self.frames + 1, now
