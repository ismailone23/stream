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
