import atexit
import json
import socket
import sys
import threading
import time
from pathlib import Path

import gi
import yaml

gi.require_version("Gst", "1.0")
from gi.repository import Gst

CONFIG = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[2] / "cameras.yml"
RECEIVER_TIMEOUT = 3.0  # stop the pipeline if no control packet for this long
RUNNING = set()  # live pipelines, stopped at exit so shutdown doesn't hang

# gop-size=fps: an IDR every second, so damage from lost packets heals within 1 s.
# vbv-buffer-size = one frame's bits: NVENC then holds every frame, IDRs included,
# to the same size, so the bitrate stays flat (no keyframe bursts on the radio).
PIPELINE = (
    "{source} ! videorate drop-only=true ! videoconvert ! videoscale ! "
    "video/x-raw,format=NV12,width={width},height={height},framerate={fps}/1 ! "
    "cudaupload ! nvcudah264enc rate-control=cbr bitrate={bitrate} vbv-buffer-size={vbv} "
    "gop-size={fps} preset=p1 tune=ultra-low-latency zero-reorder-delay=true ! "
    "rtph264pay mtu=1200 config-interval=-1 aggregate-mode=zero-latency ! "
    "udpsink host={host} port={port} sync=false async=false"
)


def source_for(device):
    if device == "test":  # synthetic camera, for testing without hardware
        return "videotestsrc is-live=true pattern=ball"
    if isinstance(device, int):
        device = f"/dev/video{device}"
    # Many webcams halve their fps in dim light for longer exposure; keep the fps fixed.
    return f"v4l2src device={device} extra-controls=c,exposure_dynamic_framerate=0"


def start(cam, p, receiver):
    pipeline = Gst.parse_launch(PIPELINE.format(
        source=source_for(cam["device"]), vbv=max(1, p["bitrate"] // p["fps"]),
        host=receiver[0], port=receiver[1], **p,
    ))
    pipeline.set_state(Gst.State.PLAYING)
    RUNNING.add(pipeline)
    return pipeline


def stop(pipeline):
    if pipeline is not None:
        pipeline.set_state(Gst.State.NULL)  # releases the camera
        RUNNING.discard(pipeline)


def serve(cam, profiles):
    name = cam["name"]
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", cam["port"]))
    sock.settimeout(0.2)
    print(f"[{name}] waiting for a receiver on udp/{cam['port']}", flush=True)

    pipeline, receiver, profile, last_heard = None, None, cam["profile"], 0.0
    while True:
        # Control packets: JSON {"profile": str}. Untrusted, so validate.
        try:
            data, addr = sock.recvfrom(2048)
            msg = json.loads(data)
        except (TimeoutError, ValueError, OSError):
            msg = None
        if isinstance(msg, dict) and msg.get("profile") in profiles:
            last_heard = time.monotonic()
            if addr != receiver or msg["profile"] != profile:
                receiver, profile = addr, msg["profile"]
                print(f"[{name}] streaming {profile} to {addr}", flush=True)
                stop(pipeline)  # resolution/fps changes need a fresh pipeline
                pipeline = start(cam, profiles[profile], receiver)

        if pipeline is None:
            continue
        error = pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if error or time.monotonic() - last_heard > RECEIVER_TIMEOUT:
            if error:
                print(f"[{name}] error: {error.parse_error()[0].message}", flush=True)
            else:
                print(f"[{name}] receiver gone, stopping", flush=True)
            stop(pipeline)
            pipeline, receiver = None, None  # next control packet restarts it


if __name__ == "__main__":
    Gst.init(None)
    atexit.register(lambda: [stop(p) for p in list(RUNNING)])
    cfg = yaml.safe_load(CONFIG.read_text())
    threads = [
        threading.Thread(target=serve, args=(cam, cfg["profiles"]), daemon=True)
        for cam in cfg["cameras"]
    ]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        for t in threads:
            t.join(0.5)
