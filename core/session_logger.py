"""
core/session_logger.py
──────────────────────
Logs all packets and state transitions to a timestamped CSV session file.
Also supports replay: load a session file and feed it back through the same
plotting code path as live mode.
"""

from __future__ import annotations

import csv
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from core.data_source import Sample, LinkHealth


class SessionLogger:
    _SESSIONS_DIR = Path("sessions")

    def __init__(self, channel_ids: List[str]):
        self._channel_ids = channel_ids
        self._session_path: Optional[Path] = None
        self._csv_writer: Optional[csv.DictWriter] = None
        self._csv_file = None
        self._state_log: List[dict] = []
        self._session_start: Optional[float] = None

    # ── Session lifecycle ─────────────────────────────────────────

    def start_session(self, motor_designation: str = "PLACEHOLDER") -> Path:
        self._SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"session_{ts}_{motor_designation.replace(' ', '_')}.csv"
        self._session_path = self._SESSIONS_DIR / fname
        self._session_start = time.time()

        self._csv_file = open(self._session_path, "w", newline="")
        fieldnames = (
            ["seq", "timestamp", "elapsed_s"]
            + self._channel_ids
            + ["rssi", "snr", "packet_loss_pct"]
        )
        self._csv_writer = csv.DictWriter(self._csv_file, fieldnames=fieldnames)
        self._csv_writer.writeheader()
        return self._session_path

    def close_session(self, state_log: List[dict]) -> None:
        if self._csv_file:
            self._csv_file.close()
            self._csv_file = None

        if self._session_path:
            log_path = self._session_path.with_suffix(".statelog.json")
            with open(log_path, "w") as f:
                json.dump(state_log, f, indent=2)

    # ── Data logging ──────────────────────────────────────────────

    def log_row(
        self,
        seq: int,
        samples: dict,          # {channel_id: float}
        link: LinkHealth,
    ) -> None:
        if self._csv_writer is None:
            return
        elapsed = time.time() - (self._session_start or time.time())
        row = {
            "seq": seq,
            "timestamp": time.time(),
            "elapsed_s": round(elapsed, 4),
            "rssi": link.rssi,
            "snr": link.snr,
            "packet_loss_pct": round(link.packet_loss_pct, 2),
        }
        for cid in self._channel_ids:
            row[cid] = round(samples.get(cid, float("nan")), 4)
        self._csv_writer.writerow(row)
        self._csv_file.flush()

    # ── Replay ────────────────────────────────────────────────────

    @staticmethod
    def load_session(path: Path) -> List[dict]:
        """Load a session CSV and return rows as list of dicts."""
        rows = []
        with open(path, newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append({k: _coerce(v) for k, v in row.items()})
        return rows


def _coerce(v: str):
    try:
        return float(v)
    except (ValueError, TypeError):
        return v
