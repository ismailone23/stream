"""Sender -> UDP/RTP -> receiver over localhost, with the synthetic camera. Needs an NVIDIA GPU."""
import atexit
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import yaml

root = Path(__file__).parents[1]
sys.path[:0] = [str(root / "receiver" / "src"), str(root / "sender" / "src")]
import camera_receiver
import camera_streamer
import decoder
import encoder

PROFILES = {
    "small": {"width": 320, "height": 240, "fps": 10, "bitrate": 150},
    "big": {"width": 640, "height": 480, "fps": 20, "bitrate": 1000},
}


def test_streams_and_switches_profile():
    encoder.Gst.init(None)
    atexit.register(encoder.EncoderPipeline.stop_all)
    atexit.register(decoder.DecoderPipeline.stop_all)
    cfg = yaml.safe_load((root / "cameras.yml").read_text())  # also checks the real config
    cam = {"name": "test", "device": "test", "port": 18888, "profile": "small"}
    cfg.update(host="127.0.0.1", profiles=PROFILES, cameras=[cam])
    camera_streamer.CameraStreamer(cam, cfg).start()

    sizes = []
    dash = SimpleNamespace(
        selected=["small"],
        frame_ready=SimpleNamespace(emit=lambda i, img: sizes.append((img.width(), img.height()))),
        stats=SimpleNamespace(emit=lambda i, s: None),
        status=SimpleNamespace(emit=lambda i, s: None),
    )
    camera_receiver.CameraReceiver(0, cam, cfg, dash).start()

    assert wait_for(lambda: sizes.count((320, 240)) >= 10)
    dash.selected[0] = "big"
    assert wait_for(lambda: sizes.count((640, 480)) >= 20)


def wait_for(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True
