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

gi.require_version("Gst", "1.0")
from gi.repository import Gst

CONFIG = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[2] / "cameras.yml"


class CameraStreamer(threading.Thread):
    """One camera: waits for a receiver's control packets and streams video back to it."""

    # gop-size: an IDR every keyframe_interval, so damage from lost packets heals by then.
    # vbv-buffer-size = one frame's bits: NVENC then holds every frame, IDRs included,
    # to the same size, so the bitrate stays flat (no keyframe bursts on the radio).
    PIPELINE = (
        "{source} ! videorate drop-only=true ! videoconvert ! videoscale ! "
        "video/x-raw,format=NV12,width={width},height={height},framerate={fps}/1 ! "
        "cudaupload ! nvcudah264enc rate-control=cbr bitrate={bitrate} vbv-buffer-size={vbv} "
        "gop-size={gop} preset={preset} tune={tune} zero-reorder-delay=true ! "
        "rtph264pay mtu={mtu} config-interval=-1 aggregate-mode=zero-latency ! "
        "udpsink host={host} port={port} sync=false async=false"
    )
    running: ClassVar[set] = set()  # live pipelines of all cameras, stopped at exit so shutdown doesn't hang

    def __init__(self, cam, cfg):
        super().__init__(daemon=True)
        self.cam, self.cfg = cam, cfg
        self.name = cam["name"]
        self.profile = cam["profile"]
        self.pipeline = None
        self.receiver = None  # (ip, port) we stream to, learned from control packets
        self.last_heard = 0.0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", cam["port"]))
        self.sock.settimeout(0.2)

    def log(self, text):
        print(f"[{self.name}] {text}", flush=True)

    def run(self):
        self.log(f"waiting for a receiver on udp/{self.cam['port']}")
        while True:
            self.poll_control()
            self.check_pipeline()

    def poll_control(self):
        """Control packets: JSON {"profile": str}. Untrusted, so validate."""
        try:
            data, addr = self.sock.recvfrom(2048)
            msg = json.loads(data)
        except (TimeoutError, ValueError, OSError):
            return
        if not isinstance(msg, dict) or msg.get("profile") not in self.cfg["profiles"]:
            return
        self.last_heard = time.monotonic()
        if addr != self.receiver or msg["profile"] != self.profile:
            self.receiver, self.profile = addr, msg["profile"]
            self.log(f"streaming {self.profile} to {addr}")
            self.stop()  # resolution/fps changes need a fresh pipeline
            self.start_pipeline()

    def check_pipeline(self):
        if self.pipeline is None:
            return
        error = self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        timed_out = time.monotonic() - self.last_heard > self.cfg["network"]["receiver_timeout"]
        if error or timed_out:
            self.log(f"error: {error.parse_error()[0].message}" if error
                     else "receiver gone, stopping")
            self.stop()
            self.receiver = None  # next control packet restarts it

    def source(self):
        device = self.cam["device"]
        if device == "test":  # synthetic camera, for testing without hardware
            return "videotestsrc is-live=true pattern=ball"
        if isinstance(device, int):
            device = f"/dev/video{device}"
        controls = "".join(f",{k}={v}" for k, v in (self.cam.get("controls") or {}).items())
        return f'v4l2src device={device} extra-controls="c{controls}"'

    def start_pipeline(self):
        p, enc = self.cfg["profiles"][self.profile], self.cfg["encoder"]
        self.pipeline = Gst.parse_launch(self.PIPELINE.format(
            source=self.source(), vbv=max(1, p["bitrate"] // p["fps"]),
            gop=max(1, round(p["fps"] * enc["keyframe_interval"])),
            preset=enc["preset"], tune=enc["tune"], mtu=self.cfg["network"]["mtu"],
            host=self.receiver[0], port=self.receiver[1], **p,
        ))
        self.pipeline.set_state(Gst.State.PLAYING)
        self.running.add(self.pipeline)

    def stop(self):
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.NULL)  # releases the camera
            self.running.discard(self.pipeline)
            self.pipeline = None

    @classmethod
    def stop_all(cls):
        for pipeline in list(cls.running):
            pipeline.set_state(Gst.State.NULL)


if __name__ == "__main__":
    Gst.init(None)
    atexit.register(CameraStreamer.stop_all)
    cfg = yaml.safe_load(CONFIG.read_text())
    streamers = [CameraStreamer(cam, cfg) for cam in cfg["cameras"]]
    for s in streamers:
        s.start()
    while any(s.is_alive() for s in streamers):  # join with timeout so Ctrl+C works
        for s in streamers:
            s.join(0.5)
