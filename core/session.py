from __future__ import annotations
import csv, time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.serial_reader import Packet


class Session:
    MAX_PLOT = 20_000

    def __init__(self, output_dir: str, channel_ids: List[str], motor: str = "TEST"):
        self._dir        = Path(output_dir)
        self._ch_ids     = channel_ids
        self._motor      = motor
        self._bufs: Dict[str, deque] = {c: deque(maxlen=self.MAX_PLOT) for c in channel_ids}
        self._state_log: List[dict]  = []
        self._csv_path: Optional[Path] = None
        self._csv_file   = None
        self._csv_writer = None
        self._row_count  = 0
        self._last_pkt   = time.time()
        self._pkt_count  = 0
        self._last_rssi: Optional[float] = None
        self._last_snr:  Optional[float] = None

    def start(self) -> Path:
        self._dir.mkdir(parents=True, exist_ok=True)
        ts    = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._csv_path = self._dir / f"session_{ts}_{self._motor}.csv"
        self._csv_file = open(self._csv_path, "w", newline="", encoding="utf-8")
        fields = ["host_time", "seq", "timestamp_ms"] + self._ch_ids + ["rssi", "snr"]
        self._csv_writer = csv.DictWriter(self._csv_file, fieldnames=fields)
        self._csv_writer.writeheader()
        self._csv_file.flush()
        self._row_count = 0
        return self._csv_path

    def close(self):
        if self._csv_file:
            self._csv_file.write("\n# STATE LOG\n")
            for e in self._state_log:
                self._csv_file.write(f"# {e}\n")
            self._csv_file.close()
            self._csv_file = None

    def ingest(self, packets: List[Packet]):
        for pkt in packets:
            self._last_pkt   = pkt.host_time
            self._pkt_count += 1
            if pkt.rssi is not None: self._last_rssi = pkt.rssi
            if pkt.snr  is not None: self._last_snr  = pkt.snr

            if self._csv_writer:
                row: Dict = {
                    "host_time":    round(pkt.host_time, 4),
                    "seq":          pkt.seq,
                    "timestamp_ms": pkt.timestamp_ms,
                    "rssi": round(pkt.rssi, 1) if pkt.rssi is not None else "",
                    "snr":  round(pkt.snr,  1) if pkt.snr  is not None else "",
                }
                for cid in self._ch_ids:
                    row[cid] = round(pkt.fields.get(cid, float("nan")), 3)
                self._csv_writer.writerow(row)
                self._row_count += 1
                if self._row_count % 10 == 0:
                    self._csv_file.flush()

            for cid in self._ch_ids:
                if cid in pkt.fields:
                    self._bufs[cid].append((pkt.host_time, pkt.fields[cid]))

    def get_plot_data(self, cid: str, window_s: float = 30.0) -> Tuple[List, List]:
        buf = self._bufs.get(cid, deque())
        if not buf:
            return [], []
        now    = time.time()
        cutoff = now - window_s
        ts, vs = [], []
        for t, v in buf:
            if t >= cutoff:
                ts.append(t - now)
                vs.append(v)
        return ts, vs

    def get_latest_value(self, cid: str) -> Optional[float]:
        buf = self._bufs.get(cid, deque())
        return buf[-1][1] if buf else None

    def link_age_s(self) -> float:
        return time.time() - self._last_pkt

    def link_status(self) -> str:
        age = self.link_age_s()
        if age < 1.5:  return "NOMINAL"
        if age < 4.0:  return "WARNING"
        return "LOST"

    def log_state(self, frm: str, to: str, trigger: str):
        self._state_log.append({
            "time": datetime.now().isoformat(),
            "from": frm, "to": to, "trigger": trigger,
        })

    @property
    def csv_path(self)          -> Optional[Path]: return self._csv_path
    @property
    def row_count(self)         -> int:            return self._row_count
    @property
    def packets_received(self)  -> int:            return self._pkt_count
    @property
    def last_rssi(self)         -> Optional[float]: return self._last_rssi
    @property
    def last_snr(self)          -> Optional[float]: return self._last_snr
