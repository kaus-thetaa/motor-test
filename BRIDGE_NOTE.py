"""
BRIDGE DESIGN NOTE — C++↔Python (for future hardware integration)
==================================================================

Current status: GUI runs entirely in Python against SimulatedSource.
The C++ layer is not yet implemented — it slots in as a drop-in
replacement for SimulatedSource without any GUI changes.

Chosen approach: SOCKET BRIDGE (Option B)
─────────────────────────────────────────
The C++ ingestion layer will run as a separate process and communicate
with the Python GUI over a local TCP socket (or Unix domain socket on
Linux/macOS).

Why socket over pybind11 extension (Option A):
  - Simpler to develop and debug: C++ process can be killed/restarted
    independently of the GUI without crashing the whole application.
  - Easier cross-platform build: no CMake/setuptools extension dance,
    no ABI compatibility headaches between Python versions.
  - GIL is not a concern: C++ runs fully independently; Python receives
    data only when it polls the socket, which it does on a QTimer tick
    at 20 Hz — well within budget for our sensor rates.
  - The performance bottleneck is the LoRa link itself (~10-100 Hz),
    not the IPC layer; socket overhead is negligible.
  - Future hybrid motor GSE can swap in its own C++ process with a
    different packet format and the Python GUI only needs a new
    SocketSource adapter.

Architecture:
  ┌──────────────────────────────────────────┐
  │  C++ ingestion process (cpp/ingest/)     │
  │  ── opens serial port to RYLR998         │
  │  ── parses AT+RCV= responses             │
  │  ── timestamps with host clock           │
  │  ── writes JSON or binary frames to      │
  │     local TCP socket (127.0.0.1:5760)    │
  │  ── maintains ring buffer; handles       │
  │     dropped/out-of-order packets         │
  └──────────────────────────────────────────┘
              ↕  TCP localhost
  ┌──────────────────────────────────────────┐
  │  Python GUI (this repo)                  │
  │  ── SocketSource(DataSource) polls       │
  │     socket at 20 Hz on QTimer            │
  │  ── same interface as SimulatedSource    │
  │  ── GUI, plots, state machine unchanged  │
  └──────────────────────────────────────────┘

To plug in real hardware:
  1. Build the C++ ingest process (cpp/ingest/main.cpp — not yet written,
     planned for next sprint).
  2. Implement SocketSource in core/socket_source.py (stub below).
  3. In main.py, replace SimulatedSource with SocketSource.
  4. Run: ./ingest --port /dev/ttyUSB0 & python main.py

SocketSource stub (core/socket_source.py):

    import socket, json, threading
    from collections import deque
    from core.data_source import DataSource, Sample, LinkHealth

    class SocketSource(DataSource):
        def __init__(self, host="127.0.0.1", port=5760, channel_configs=None):
            self._addr = (host, port)
            self._buffers = {c["id"]: deque(maxlen=10000) for c in channel_configs}
            self._link = LinkHealth()
            self._running = False

        def start(self):
            self._running = True
            threading.Thread(target=self._recv_loop, daemon=True).start()

        def _recv_loop(self):
            with socket.create_connection(self._addr) as sock:
                buf = ""
                while self._running:
                    data = sock.recv(4096).decode()
                    buf += data
                    while "\\n" in buf:
                        line, buf = buf.split("\\n", 1)
                        frame = json.loads(line)
                        # parse frame → Sample objects → push to _buffers

        # ... rest of interface as per DataSource ABC

C++ ingest layer responsibilities (future sprint):
  - Open serial port, configure RYLR998 via AT commands
  - Parse AT+RCV=<addr>,<len>,<payload>,<rssi>,<snr> responses
  - Validate packet checksum; track seq number gaps for loss rate
  - Timestamp each sample with host clock at arrival
  - Write JSON newline-delimited frames to socket:
      {"seq":N,"ts":1234567890.123,"ch":{"thrust":1234.5,"chamber_pressure":890.1,...},
       "rssi":-78.0,"snr":9.2}
"""
