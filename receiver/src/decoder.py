from typing import ClassVar

import gi
from PySide6 import QtGui

gi.require_version("Gst", "1.0")
from gi.repository import Gio, Gst


class DecoderPipeline:
    """GStreamer pipeline: RTP packets on a UDP socket -> NVDEC H.264 -> QImage frames."""

    # Lost packets are not waited for: the jitterbuffer gives up after `latency` ms,
    # the decoder conceals the damage, and the sender's next keyframe cleans it up.
    TEMPLATE = (
        'udpsrc name=src caps="application/x-rtp,media=video,clock-rate=90000,'
        'encoding-name=H264,payload=96" ! '
        "rtpjitterbuffer name=jb latency={latency} drop-on-latency=true ! "
        "rtph264depay ! h264parse ! nvh264dec ! videoconvert ! video/x-raw,format=RGBx ! "
        "appsink name=sink max-buffers=1 drop=true sync=false"
    )
    running: ClassVar[list] = []  # stopped at exit: a live one calling into Python hangs shutdown

    def __init__(self, sock, latency_ms):
        self.pipeline = Gst.parse_launch(self.TEMPLATE.format(latency=latency_ms))
        src = self.pipeline.get_by_name("src")
        src.set_property("socket", Gio.Socket.new_from_fd(sock.fileno()))
        src.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self._count_bytes)
        self.sink = self.pipeline.get_by_name("sink")
        self.jitterbuffer = self.pipeline.get_by_name("jb")
        self.bytes = 0  # received since the caller last reset it

    def _count_bytes(self, _pad, info):
        self.bytes += info.get_buffer().get_size()  # runs in GStreamer's streaming thread
        return Gst.PadProbeReturn.OK

    def start(self):
        self.pipeline.set_state(Gst.State.PLAYING)
        self.running.append(self)

    def restart(self):
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline.set_state(Gst.State.PLAYING)

    def error(self):
        """The pipeline's error message, if it has failed since the last call."""
        msg = self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
        return msg.parse_error()[0].message if msg else None

    def lost_packets(self):
        """Total packets the jitterbuffer gave up on since start."""
        return self.jitterbuffer.get_property("stats").get_value("num-lost")

    def pull_frame(self, timeout_ms):
        """Next decoded frame as a QImage, or None if none arrived within the timeout."""
        sample = self.sink.emit("try-pull-sample", timeout_ms * Gst.MSECOND)
        if sample is None:
            return None
        caps = sample.get_caps().get_structure(0)
        w, h = caps.get_value("width"), caps.get_value("height")
        buf = sample.get_buffer()
        data = buf.extract_dup(0, buf.get_size())
        return QtGui.QImage(data, w, h, len(data) // h, QtGui.QImage.Format_RGBX8888).copy()

    @classmethod
    def stop_all(cls):
        for decoder in cls.running:
            decoder.pipeline.set_state(Gst.State.NULL)
