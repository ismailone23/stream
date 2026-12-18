import json
import socket
import threading
import time

from encoder import EncoderPipeline


class CameraStreamer(threading.Thread):
    """One camera: waits for a receiver's control packets and streams video back to it."""

    def __init__(self, cam, cfg):
        super().__init__(daemon=True)
        self.cam, self.cfg = cam, cfg
        self.name = cam["name"]
        self.profile = cam["profile"]
        self.encoder = None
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
            self.check_encoder()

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
            self.stop_encoder()  # resolution/fps changes need a fresh pipeline
            self.encoder = EncoderPipeline(self.cam, self.cfg, self.profile, self.receiver)
            self.encoder.start()

    def check_encoder(self):
        if self.encoder is None:
            return
        error = self.encoder.error()
        if error or time.monotonic() - self.last_heard > self.cfg["network"]["receiver_timeout"]:
            self.log(f"error: {error}" if error else "receiver gone, stopping")
            self.stop_encoder()
            self.receiver = None  # next control packet restarts it

    def stop_encoder(self):
        if self.encoder is not None:
            self.encoder.stop()
            self.encoder = None
