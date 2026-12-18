from typing import ClassVar

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst


class EncoderPipeline:
    """GStreamer pipeline: camera -> NVENC H.264 -> RTP packets -> UDP to one receiver."""

    TEMPLATE = (
        "{source} ! videorate drop-only=true ! videoconvert ! videoscale ! "
        "video/x-raw,format=NV12,width={width},height={height},framerate={fps}/1 ! "
        "cudaupload ! nvcudah264enc rate-control=cbr bitrate={bitrate} vbv-buffer-size={vbv} "
        "gop-size={gop} preset={preset} tune={tune} zero-reorder-delay=true ! "
        "rtph264pay mtu={mtu} config-interval=-1 aggregate-mode=zero-latency ! "
        "udpsink host={host} port={port} sync=false async=false"
    )
    running: ClassVar[set] = set()  # live pipelines, stopped at exit so shutdown doesn't hang

    def __init__(self, cam, cfg, profile, receiver):
        p, enc = cfg["profiles"][profile], cfg["encoder"]
        self.pipeline = Gst.parse_launch(self.TEMPLATE.format(
            source=self.source(cam), vbv=max(1, p["bitrate"] // p["fps"]),
            gop=max(1, round(p["fps"] * enc["keyframe_interval"])),
            preset=enc["preset"], tune=enc["tune"], mtu=cfg["network"]["mtu"],
            host=receiver[0], port=receiver[1], **p,
        ))

    @staticmethod
    def source(cam):
        device = cam["device"]
        if device == "test":  # synthetic camera, for testing without hardware
            return "videotestsrc is-live=true pattern=ball"
        if isinstance(device, int):
            device = f"/dev/video{device}"
        controls = "".join(f",{k}={v}" for k, v in (cam.get("controls") or {}).items())
        return f'v4l2src device={device} extra-controls="c{controls}"'

    def start(self):
        self.pipeline.set_state(Gst.State.PLAYING)
        self.running.add(self)

    def stop(self):
        self.pipeline.set_state(Gst.State.NULL)  # releases the camera
        self.running.discard(self)

    def error(self):
        """The pipeline's error message, if it has failed since the last call."""
        msg = self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        return msg.parse_error()[0].message if msg else None

    @classmethod
    def stop_all(cls):
        for pipeline in list(cls.running):
            pipeline.stop()
