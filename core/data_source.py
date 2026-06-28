"""
core/data_source.py
───────────────────
Abstract base + simulated data source.

In production this is replaced (or supplemented) by the C++ ingestion layer
feeding through a socket or pybind11 extension.  The GUI never knows the
difference — it only calls get_latest_samples() and get_link_health().

PLACEHOLDER: SimulatedSource generates a physically-plausible static-fire
profile so the GUI and state machine can be reviewed without hardware.
"""

from __future__ import annotations

import math
import random
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional


# ─── Data types ────────────────────────────────────────────────────────────────

@dataclass
class Sample:
    channel_id: str
    timestamp: float          # UNIX epoch seconds, host clock
    value: float
    seq: int = 0


@dataclass
class LinkHealth:
    rssi: Optional[float] = None          # dBm, None if unavailable
    snr: Optional[float] = None           # dB
    packet_loss_pct: float = 0.0          # rolling window
    last_packet_age_s: float = 0.0        # seconds since last good packet
    packets_received: int = 0
    packets_expected: int = 0
    status: str = "NO_DATA"               # NO_DATA | NOMINAL | WARNING | LOST


# ─── Abstract interface ────────────────────────────────────────────────────────

class DataSource(ABC):
    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def get_latest_samples(self, channel_id: str, n: int = 500) -> List[Sample]:
        """Return the most recent n samples for a channel, oldest-first."""
        ...

    @abstractmethod
    def get_link_health(self) -> LinkHealth: ...

    @abstractmethod
    def get_all_channel_ids(self) -> List[str]: ...


# ─── Simulated source ──────────────────────────────────────────────────────────

class SimulatedSource(DataSource):
    """
    Generates synthetic static-fire data.

    Phases:
      idle       – noise floor, pre-ignition
      ignition   – brief spike as propellant catches
      burn       – bell-curve thrust + proportional chamber pressure
      tail-off   – exponential decay
      post        – back to noise floor

    Driven by an external 'fire' signal via notify_fire().
    """

    _BURN_DURATION = 20.0     # seconds — extended for visibility
    _IGNITION_DELAY = 0.5

    def __init__(self, channel_configs: List[dict], max_samples: int = 5000):
        self._channels = {c["id"]: c for c in channel_configs}
        self._buffers: Dict[str, deque] = {
            cid: deque(maxlen=max_samples) for cid in self._channels
        }
        self._seq = 0
        self._running = False
        self._fire_time: Optional[float] = None
        self._last_packet_time: float = time.time()
        self._packets_received = 0
        self._packets_expected = 0
        self._thread = None

    # ── Control ──────────────────────────────────────────────────

    def start(self) -> None:
        import threading
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def notify_fire(self) -> None:
        """Called by state machine when FIRE is triggered."""
        self._fire_time = time.time()

    def reset(self) -> None:
        self._fire_time = None
        for buf in self._buffers.values():
            buf.clear()
        self._seq = 0

    # ── Data access ──────────────────────────────────────────────

    def get_latest_samples(self, channel_id: str, n: int = 500) -> List[Sample]:
        buf = self._buffers.get(channel_id)
        if buf is None:
            return []
        items = list(buf)
        return items[-n:]

    def get_link_health(self) -> LinkHealth:
        age = time.time() - self._last_packet_time
        loss = 0.0
        if self._packets_expected > 0:
            loss = max(0.0, 1.0 - self._packets_received / self._packets_expected) * 100

        if age < 1.5:
            status = "NOMINAL"
        elif age < 4.0:
            status = "WARNING"
        else:
            status = "LOST"

        return LinkHealth(
            rssi=random.uniform(-85, -70),
            snr=random.uniform(7, 12),
            packet_loss_pct=loss,
            last_packet_age_s=age,
            packets_received=self._packets_received,
            packets_expected=self._packets_expected,
            status=status,
        )

    def get_all_channel_ids(self) -> List[str]:
        return list(self._channels.keys())

    # ── Simulation loop ──────────────────────────────────────────

    def _run(self) -> None:
        import time as _time
        dt = 0.01   # 100 Hz
        while self._running:
            t_now = _time.time()
            self._seq += 1
            self._packets_expected += 1

            # Simulate occasional packet loss (~3%)
            if random.random() < 0.03:
                _time.sleep(dt)
                continue

            self._packets_received += 1
            self._last_packet_time = t_now

            phase, t_burn = self._get_phase(t_now)

            for cid, cfg in self._channels.items():
                value = self._generate(cid, cfg, phase, t_burn)
                self._buffers[cid].append(Sample(
                    channel_id=cid,
                    timestamp=t_now,
                    value=value,
                    seq=self._seq,
                ))

            _time.sleep(dt)

    def _get_phase(self, t_now: float):
        if self._fire_time is None:
            return "idle", 0.0
        elapsed = t_now - self._fire_time
        if elapsed < self._IGNITION_DELAY:
            return "ignition", elapsed
        t_burn = elapsed - self._IGNITION_DELAY
        if t_burn < self._BURN_DURATION:
            return "burn", t_burn
        if t_burn < self._BURN_DURATION + 8.0:
            return "tailoff", t_burn - self._BURN_DURATION

    def _generate(self, cid: str, cfg: dict, phase: str, t_burn: float) -> float:
        noise = lambda scale=1.0: random.gauss(0, scale)

        if cid == "thrust":
            max_thrust = cfg.get("range_max", 3000) * 0.85
            return self._thrust_profile(phase, t_burn, max_thrust) + noise(5)

        if cid == "chamber_pressure":
            max_p = cfg.get("range_max", 1500) * 0.80
            thrust_frac = self._thrust_profile(phase, t_burn, 1.0)
            return max_p * thrust_frac + noise(3)

        if cid.startswith("temp"):
            base = 25.0
            if phase in ("burn", "tailoff", "post"):
                peak = cfg.get("warning_threshold", 300) * 0.7
                frac = min(1.0, t_burn / self._BURN_DURATION)
                cool_frac = max(0.0, 1.0 - (t_burn - self._BURN_DURATION) / 30.0) if phase in ("tailoff", "post") else 1.0
                return base + peak * frac * cool_frac + noise(1)
            return base + noise(0.5)

        # Generic fallback
        return noise(0.1)

    @staticmethod
    def _thrust_profile(phase: str, t: float, peak: float) -> float:
        """Bell-ish solid motor thrust curve."""
        bd = SimulatedSource._BURN_DURATION
        if phase == "idle":
            return 0.0
        if phase == "ignition":
            return peak * (t / 0.3) * 0.3
        if phase == "burn":
            # Gaussian bell with slight progressive grain regression shape
            frac = t / bd
            val = math.exp(-((frac - 0.4) ** 2) / 0.15) * 0.9 + 0.1
            return peak * min(val, 1.0)
        if phase == "tailoff":
            return peak * 0.15 * math.exp(-t * 0.8)
        return 0.0
