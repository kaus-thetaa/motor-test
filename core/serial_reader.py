from __future__ import annotations
import math, queue, random, threading, time
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass
class Packet:
    seq: int
    timestamp_ms: int
    host_time: float
    fields: Dict[str, float]
    rssi: Optional[float] = None
    snr:  Optional[float] = None
    valid: bool = True


class SerialReader:
    """Reads CSV packets from a real serial port (microcontroller or RYLR998)."""

    def __init__(self, port: str, baud: int, field_names: List[str], use_checksum: bool = True):
        self._port_cfg   = port
        self._baud       = baud
        self._fields     = field_names
        self._use_chk    = use_checksum
        self._q: queue.Queue[Packet] = queue.Queue(maxsize=2000)
        self._raw_q: queue.Queue[str] = queue.Queue(maxsize=500)   # raw lines for monitor
        self._running    = False
        self._port_name  = "—"
        self._connected  = False
        self._rx         = 0
        self._bad        = 0
        self._ser        = None   # live serial.Serial instance, set in _run

    def start(self):
        self._running = True
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._running = False

    @property
    def port_name(self)  -> str:  return self._port_name
    @property
    def is_connected(self) -> bool: return self._connected

    def get_latest(self, max_packets: int = 200) -> List[Packet]:
        out = []
        try:
            for _ in range(max_packets):
                out.append(self._q.get_nowait())
        except queue.Empty:
            pass
        return out

    def get_raw_lines(self, max_lines: int = 100) -> List[str]:
        """Drain raw received lines for the serial monitor."""
        out = []
        try:
            for _ in range(max_lines):
                out.append(self._raw_q.get_nowait())
        except queue.Empty:
            pass
        return out

    def send_command(self, cmd: str):
        """Send a command string to the ESP32 (e.g. 'ARM', 'FIRE', 'SAFE', 'RESET')."""
        if self._ser and self._ser.is_open:
            try:
                self._ser.write((cmd.strip() + "\n").encode("ascii"))
            except Exception:
                pass   # swallow write errors — connection loss is handled by _run

    def _run(self):
        import serial, serial.tools.list_ports
        while self._running:
            port = self._resolve_port()
            if not port:
                time.sleep(2.0)
                continue
            self._port_name = port
            try:
                with serial.Serial(port, self._baud, timeout=2.0) as ser:
                    self._ser = ser
                    self._connected = True
                    buf = ""
                    while self._running:
                        raw = ser.read(ser.in_waiting or 1)
                        if not raw:
                            continue
                        buf += raw.decode("ascii", errors="ignore")
                        while "\n" in buf:
                            line, buf = buf.split("\n", 1)
                            stripped = line.strip()
                            if not stripped:
                                continue
                            # Push every line to raw monitor queue
                            try:
                                self._raw_q.put_nowait(stripped)
                            except queue.Full:
                                try: self._raw_q.get_nowait()
                                except queue.Empty: pass
                                self._raw_q.put_nowait(stripped)
                            pkt = self._parse(stripped)
                            if pkt:
                                self._rx += 1
                                try:
                                    self._q.put_nowait(pkt)
                                except queue.Full:
                                    self._q.get_nowait()
                                    self._q.put_nowait(pkt)
                            else:
                                self._bad += 1
            except Exception as e:
                self._connected  = False
                self._ser        = None
                self._port_name  = f"ERR: {e}"
                time.sleep(2.0)

    def _resolve_port(self) -> Optional[str]:
        import serial.tools.list_ports
        if self._port_cfg != "AUTO":
            return self._port_cfg
        for p in serial.tools.list_ports.comports():
            desc = (p.description or "").lower()
            if any(k in desc for k in ("arduino","ch340","cp210","ftdi","usb serial","acm")):
                return p.device
        ports = serial.tools.list_ports.comports()
        return ports[0].device if ports else None

    def _parse(self, line: str) -> Optional[Packet]:
        if not line:
            return None
        parts = line.split(",")
        min_len = 2 + len(self._fields) - 2 + (1 if self._use_chk else 0)
        if len(parts) < min_len:
            return None
        try:
            if self._use_chk:
                chk_recv = int(parts[-1])
                payload  = ",".join(parts[:-1])
                chk_calc = 0
                for c in payload:
                    chk_calc ^= ord(c)
                if chk_recv != chk_calc:
                    return None
                data = parts[:-1]
            else:
                data = parts

            seq   = int(data[0])
            ts_ms = int(data[1])
            vals  = [float(x) for x in data[2:2 + len(self._fields) - 2]]
            field_map = {}
            for i, fname in enumerate(self._fields[2:]):
                field_map[fname] = vals[i]

            return Packet(seq=seq, timestamp_ms=ts_ms,
                          host_time=time.time(), fields=field_map, valid=True)
        except (ValueError, IndexError):
            return None


class SimulatedReader:
    """
    Generates realistic static-fire packets with no hardware needed.
    Same interface as SerialReader — GUI never knows the difference.
    Call notify_fire() when the state machine transitions to BURN.
    """

    _BURN_DUR    = 20.0
    _IGN_DELAY   = 0.5

    def __init__(self, field_names: List[str]):
        self._fields    = field_names
        self._q: queue.Queue[Packet] = queue.Queue(maxsize=2000)
        self._running   = False
        self._seq       = 0
        self._rx        = 0
        self._fire_time: Optional[float] = None

    def start(self):
        self._running = True
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._running = False

    def notify_fire(self):
        self._fire_time = time.time()

    def send_command(self, cmd: str):
        """No-op in simulation — commands are handled internally by notify_fire/reset."""
        pass

    def get_raw_lines(self, max_lines: int = 100) -> List[str]:
        """No raw lines in simulation mode."""
        return []

    def reset(self):
        self._fire_time = None
        while not self._q.empty():
            try: self._q.get_nowait()
            except queue.Empty: break

    @property
    def port_name(self)    -> str:  return "SIMULATED"
    @property
    def is_connected(self) -> bool: return True

    def get_latest(self, max_packets: int = 200) -> List[Packet]:
        out = []
        try:
            for _ in range(max_packets):
                out.append(self._q.get_nowait())
        except queue.Empty:
            pass
        return out

    def _run(self):
        while self._running:
            if random.random() < 0.03:   # ~3% packet loss
                time.sleep(0.05)
                continue
            self._seq += 1
            self._rx  += 1
            now = time.time()
            pkt = Packet(
                seq=self._seq, timestamp_ms=int(now * 1000),
                host_time=now, fields=self._generate(now),
                rssi=random.uniform(-85, -70),
                snr=random.uniform(7, 12), valid=True,
            )
            try:
                self._q.put_nowait(pkt)
            except queue.Full:
                try: self._q.get_nowait()
                except queue.Empty: pass
                self._q.put_nowait(pkt)
            time.sleep(0.05)

    def _generate(self, now: float) -> Dict[str, float]:
        phase, tb = self._phase(now)
        bell      = self._bell(phase, tb)
        pressure  = 1200.0 * bell + random.gauss(0, 3)
        thrust    = 2550.0 * bell + random.gauss(0, 5)
        frac      = min(1.0, tb / self._BURN_DUR) if phase in ("burn","tailoff","post") else 0.0
        cool      = 1.0 if phase == "burn" else max(0.0, 1.0 - tb / 30.0)
        temp      = 25.0 + 250.0 * frac * cool + random.gauss(0, 1)
        return {"pressure": pressure, "thrust": thrust, "temp": temp}

    def _phase(self, now: float):
        if self._fire_time is None:
            return "idle", 0.0
        elapsed = now - self._fire_time
        if elapsed < self._IGN_DELAY:
            return "ignition", elapsed
        tb = elapsed - self._IGN_DELAY
        if tb < self._BURN_DUR:
            return "burn", tb
        tt = tb - self._BURN_DUR
        if tt < 8.0:
            return "tailoff", tt
        return "post", 0.0

    @staticmethod
    def _bell(phase: str, t: float) -> float:
        bd = SimulatedReader._BURN_DUR
        if phase == "idle":      return 0.0
        if phase == "ignition":  return (t / 0.5) * 0.3
        if phase == "burn":
            f = t / bd
            return min(1.0, math.exp(-((f - 0.4) ** 2) / 0.18) * 0.9 + 0.1)
        if phase == "tailoff":   return 0.15 * math.exp(-t * 0.8)
        return 0.0
