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
RUNNING = set()  # live pipelines, stopped at exit so shutdown doesn't hang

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


def source_for(cam):
    device = cam["device"]
    if device == "test":  # synthetic camera, for testing without hardware
        return "videotestsrc is-live=true pattern=ball"
    if isinstance(device, int):
        device = f"/dev/video{device}"
    controls = "".join(f",{k}={v}" for k, v in (cam.get("controls") or {}).items())
    return f'v4l2src device={device} extra-controls="c{controls}"'


def start(cam, cfg, p, receiver):
    enc = cfg["encoder"]
    pipeline = Gst.parse_launch(PIPELINE.format(
        source=source_for(cam), vbv=max(1, p["bitrate"] // p["fps"]),
        gop=max(1, round(p["fps"] * enc["keyframe_interval"])),
        preset=enc["preset"], tune=enc["tune"], mtu=cfg["network"]["mtu"],
        host=receiver[0], port=receiver[1], **p,
    ))
    pipeline.set_state(Gst.State.PLAYING)
    RUNNING.add(pipeline)
    return pipeline


def stop(pipeline):
    if pipeline is not None:
        pipeline.set_state(Gst.State.NULL)  # releases the camera
        RUNNING.discard(pipeline)


def serve(cam, cfg):
    name, profiles = cam["name"], cfg["profiles"]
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
                pipeline = start(cam, cfg, profiles[profile], receiver)

        if pipeline is None:
            continue
        error = pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if error or time.monotonic() - last_heard > cfg["network"]["receiver_timeout"]:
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
        threading.Thread(target=serve, args=(cam, cfg), daemon=True)
        for cam in cfg["cameras"]
    ]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        for t in threads:
            t.join(0.5)
