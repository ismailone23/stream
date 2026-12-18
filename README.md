### The pyprojct.toml is the replacement of the requirements.txt so

To install dependencies first initialize venv then run

```bash
pip install .

pip install -e ".[dev]"
```

### Requirements (Linux)

Video runs through GStreamer (NVENC encode, NVDEC decode, RTP over UDP).
GStreamer's Python bindings come from the system, so the venv must see system packages:

```bash
sudo apt install python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad
python3 -m venv --system-site-packages .venv
```

### Run

Cameras, their names, ports and quality profiles live in `cameras.yml` (shared by both sides).

```bash
python sender/src/main.py      # on the machine with the cameras
python receiver/src/app.py     # on the viewer; both accept a custom yml path as argv[1]
```

Video goes over UDP/RTP, one port per camera (open it in the sender's firewall).
Pick a quality profile per camera from the drop-down in the receiver window.

### Code layout

Each side has one main class that wires things up and service classes that do the work:

| File | Class | Role |
|---|---|---|
| `sender/src/main.py` | `SenderApp` | loads `cameras.yml`, runs one `CameraStreamer` per camera |
| `sender/src/camera_streamer.py` | `CameraStreamer` | control socket; starts/stops the encoder for the receiver |
| `sender/src/encoder.py` | `EncoderPipeline` | GStreamer: camera → NVENC → RTP/UDP |
| `receiver/src/app.py` | `ReceiverApp` | loads `cameras.yml`, Qt app, window, one `CameraReceiver` per camera |
| `receiver/src/camera_receiver.py` | `CameraReceiver` | heartbeat/profile, stats, frames to the window |
| `receiver/src/decoder.py` | `DecoderPipeline` | GStreamer: RTP/UDP → NVDEC → `QImage` |
| `receiver/src/window.py` | `CameraDashboard` | the camera grid UI |
