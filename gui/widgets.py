"""
gui/widgets.py
──────────────
Custom Qt widgets for the ThrustMIT GSE.
All drawn with QPainter — no image assets required.
"""

from __future__ import annotations

import math
import time
from typing import Optional

from PyQt6.QtCore import (
    Qt, QTimer, QPointF, QRectF, pyqtSignal, QPropertyAnimation,
    QEasingCurve, pyqtProperty
)
from PyQt6.QtGui import (
    QColor, QPainter, QPen, QBrush, QRadialGradient, QConicalGradient,
    QLinearGradient, QFont, QPainterPath, QFontMetrics, QPolygonF
)
from PyQt6.QtWidgets import QWidget, QLabel, QVBoxLayout, QHBoxLayout, QSizePolicy


# Palette (duplicated here so widgets.py is self-contained)
_C = {
    "bg":       "#0D0D0F",
    "surface":  "#141418",
    "border":   "#2A2A32",
    "text":     "#E8E8F0",
    "text_dim": "#6B6B80",
    "amber":    "#E8A040",
    "blue":     "#4FC3F7",
    "green":    "#66BB6A",
    "red":      "#EF5350",
    "warn":     "#FFA726",
}


def _qc(hex_str: str) -> QColor:
    return QColor(hex_str)


# ─── AnalogGauge ──────────────────────────────────────────────────────────────

class AnalogGauge(QWidget):
    """
    Round analog gauge with a colored arc background and animated needle.
    Arc goes from 225° (min) to -45° (max), i.e. 270° sweep, classic gauge style.
    """
    def __init__(self, label="", unit="", min_val=0, max_val=100,
                 warn=None, crit=None, color="#E8A040", parent=None):
        super().__init__(parent)
        self._label = label
        self._unit = unit
        self._min = min_val
        self._max = max_val
        self._warn = warn
        self._crit = crit
        self._color = color
        self._value = min_val
        self._display_value = float(min_val)
        self.setFixedSize(130, 130)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._smooth_step)
        self._anim_timer.start(16)

    def set_value(self, v: float):
        self._value = max(self._min, min(self._max, v))

    def _smooth_step(self):
        diff = self._value - self._display_value
        self._display_value += diff * 0.25
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        r = min(w, h) / 2 - 8

        # Background circle
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qc(_C["surface"]))
        p.drawEllipse(QPointF(cx, cy), r + 6, r + 6)

        # Arc track (background)
        track_pen = QPen(_qc(_C["border"]), 5)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2),
                  int(225 * 16), int(-270 * 16))

        # Value arc
        frac = (self._display_value - self._min) / max(1e-9, self._max - self._min)
        frac = max(0.0, min(1.0, frac))
        sweep = -270 * frac

        # Color selection
        if self._crit and self._display_value >= self._crit:
            arc_color = _C["red"]
        elif self._warn and self._display_value >= self._warn:
            arc_color = _C["warn"]
        else:
            arc_color = self._color

        val_pen = QPen(_qc(arc_color), 5)
        val_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(val_pen)
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2),
                  int(225 * 16), int(sweep * 16))

        # Needle
        needle_angle_deg = 225 - frac * 270
        angle_rad = math.radians(needle_angle_deg)
        needle_len = r * 0.62
        nx = cx + needle_len * math.cos(angle_rad)
        ny = cy - needle_len * math.sin(angle_rad)

        p.setPen(QPen(_qc(arc_color), 2))
        p.drawLine(QPointF(cx, cy), QPointF(nx, ny))

        # Center dot
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qc(arc_color))
        p.drawEllipse(QPointF(cx, cy), 4, 4)

        # Value text
        p.setPen(_qc(_C["text"]))
        font = QFont("Consolas", 11, QFont.Weight.Bold)
        p.setFont(font)
        val_str = f"{self._display_value:.0f}"
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(val_str)
        p.drawText(QPointF(cx - tw / 2, cy + r * 0.35), val_str)

        # Unit
        p.setPen(_qc(_C["text_dim"]))
        font2 = QFont("Inter", 7)
        p.setFont(font2)
        fm2 = QFontMetrics(font2)
        uw = fm2.horizontalAdvance(self._unit)
        p.drawText(QPointF(cx - uw / 2, cy + r * 0.35 + 13), self._unit)

        # Label
        font3 = QFont("Inter", 7, QFont.Weight.Medium)
        p.setFont(font3)
        p.setPen(_qc(_C["text_dim"]))
        fm3 = QFontMetrics(font3)
        lw = fm3.horizontalAdvance(self._label.upper())
        p.drawText(QPointF(cx - lw / 2, cy + r + 4), self._label.upper())


# ─── HoldButton ──────────────────────────────────────────────────────────────

class HoldButton(QWidget):
    """
    Press-and-hold button.  Emits `held` signal only after held for hold_ms ms.
    Shows a progress fill while held.  Releasing early cancels.
    """
    held = pyqtSignal()

    def __init__(self, label="LAUNCH", hold_ms=1500, color="#4FC3F7", parent=None):
        super().__init__(parent)
        self._label = label
        self._hold_ms = hold_ms
        self._color = color
        self._progress = 0.0
        self._pressing = False
        self._press_start: Optional[float] = None
        self._enabled = True

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

        self.setMinimumHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setEnabled(self, v: bool):
        self._enabled = v
        if not v:
            self._pressing = False
            self._progress = 0.0
        self.update()

    def mousePressEvent(self, event):
        if not self._enabled:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressing = True
            self._press_start = time.time()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressing = False
            self._progress = 0.0
            self.update()

    def _tick(self):
        if not self._pressing or self._press_start is None:
            if self._progress > 0:
                self._progress = max(0, self._progress - 0.05)
                self.update()
            return
        elapsed = (time.time() - self._press_start) * 1000
        self._progress = min(1.0, elapsed / self._hold_ms)
        self.update()
        if self._progress >= 1.0:
            self._pressing = False
            self._press_start = None
            self._progress = 0.0
            self.held.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        r = 4

        if not self._enabled:
            # Disabled state
            p.setPen(QPen(_qc(_C["border"]), 1))
            p.setBrush(_qc(_C["surface"]))
            p.drawRoundedRect(0, 0, w, h, r, r)
            p.setPen(_qc(_C["text_dim"]))
            p.setFont(QFont("Inter", 11, QFont.Weight.Bold))
            fm = QFontMetrics(p.font())
            p.drawText(QPointF((w - fm.horizontalAdvance(self._label)) / 2,
                               h / 2 + fm.ascent() / 2 - 2), self._label)
            return

        # Background
        p.setPen(QPen(_qc(self._color).darker(180), 1.5))
        p.setBrush(_qc("#080D14"))
        p.drawRoundedRect(0, 0, w, h, r, r)

        # Progress fill
        if self._progress > 0:
            fill_w = int(w * self._progress)
            p.setPen(Qt.PenStyle.NoPen)
            c = _qc(self._color)
            c.setAlpha(60)
            p.setBrush(c)
            p.drawRoundedRect(0, 0, fill_w, h, r, r)

        # Border
        p.setPen(QPen(_qc(self._color), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(0, 0, w, h, r, r)

        # Label
        text = self._label if self._progress < 0.05 else f"HOLD  {int(self._progress * 100)}%"
        p.setPen(_qc(self._color))
        p.setFont(QFont("Inter", 11, QFont.Weight.Bold))
        fm = QFontMetrics(p.font())
        p.drawText(QPointF((w - fm.horizontalAdvance(text)) / 2,
                           h / 2 + fm.ascent() / 2 - 2), text)


# ─── BurnProgressBar ─────────────────────────────────────────────────────────

class BurnProgressBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._progress = 0.0
        self._elapsed = 0.0
        self._expected = 5.0
        self.setFixedHeight(52)

    def set_progress(self, progress: float, elapsed: float, expected: float):
        self._progress = progress
        self._elapsed = elapsed
        self._expected = expected
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        bar_h = 10
        bar_y = h // 2 - bar_h // 2

        # Track
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qc(_C["border"]))
        p.drawRoundedRect(0, bar_y, w, bar_h, 5, 5)

        # Fill
        if self._progress > 0:
            color = _qc(_C["blue"]) if self._progress < 1.0 else _qc(_C["green"])
            p.setBrush(color)
            fill_w = int(w * min(1.0, self._progress))
            p.drawRoundedRect(0, bar_y, fill_w, bar_h, 5, 5)

        # Time labels
        p.setPen(_qc(_C["text_dim"]))
        p.setFont(QFont("Consolas", 9))
        elapsed_str = f"{self._elapsed:.2f}s"
        expected_str = f"/ {self._expected:.1f}s"
        fm = QFontMetrics(p.font())
        p.drawText(QPointF(2, bar_y - 4), elapsed_str)
        p.setPen(_qc(_C["text_dim"]))
        ew = fm.horizontalAdvance(expected_str)
        p.drawText(QPointF(w - ew - 2, bar_y - 4), expected_str)

        # % label centered
        pct_str = f"{int(self._progress * 100)}%"
        pw = fm.horizontalAdvance(pct_str)
        p.setPen(_qc(_C["text"]))
        p.drawText(QPointF((w - pw) / 2, bar_y + bar_h + 14), pct_str)


# ─── StateBanner ─────────────────────────────────────────────────────────────

class StateBanner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(28)
        self._text = ""
        self._color = _C["amber"]
        self._blink = False
        self._blink_on = True
        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._toggle_blink)

    def show_armed(self):
        self._text = "  ⚠  SYSTEM ARMED — LAUNCH ENABLED  ⚠  "
        self._color = _C["amber"]
        self._blink = True
        self._blink_timer.start(600)
        self.update()

    def show_burn(self):
        self._text = "  🔥  MOTOR BURN IN PROGRESS  🔥  "
        self._color = _C["blue"]
        self._blink = False
        self._blink_timer.stop()
        self.update()

    def show_complete(self):
        self._text = "  ✓  BURN COMPLETE — SYSTEM SAFE  ✓  "
        self._color = _C["green"]
        self._blink = False
        self._blink_timer.stop()
        self.update()

    def _toggle_blink(self):
        self._blink_on = not self._blink_on
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = self.width(), self.height()

        alpha = 255 if not self._blink else (200 if self._blink_on else 60)
        bg = _qc(self._color)
        bg.setAlpha(30)
        p.fillRect(0, 0, w, h, bg)

        border_c = _qc(self._color)
        border_c.setAlpha(alpha)
        p.setPen(QPen(border_c, 1))
        p.drawLine(0, h - 1, w, h - 1)

        text_c = _qc(self._color)
        text_c.setAlpha(alpha)
        p.setPen(text_c)
        p.setFont(QFont("Inter", 10, QFont.Weight.Bold))
        p.drawText(
            QRectF(0, 0, w, h),
            Qt.AlignmentFlag.AlignCenter,
            self._text,
        )


# ─── LinkHealthWidget ────────────────────────────────────────────────────────

class LinkHealthWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._status = "NO_DATA"
        self._rssi = None
        self._age = 0.0
        self.setFixedSize(160, 32)

    def update_health(self, lh):
        self._status = lh.status
        self._rssi = lh.rssi
        self._age = lh.last_packet_age_s
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        color_map = {
            "NOMINAL": _C["green"],
            "WARNING": _C["warn"],
            "LOST":    _C["red"],
            "NO_DATA": _C["text_dim"],
        }
        color = color_map.get(self._status, _C["text_dim"])

        # Signal dot
        dot_c = _qc(color)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot_c)
        p.drawEllipse(QPointF(8, h / 2), 5, 5)

        # Text
        p.setPen(_qc(color))
        p.setFont(QFont("Consolas", 10))
        rssi_str = f"{self._rssi:.0f} dBm" if self._rssi else "—"
        label = f"LINK  {rssi_str}  {self._age:.1f}s"
        p.drawText(QPointF(20, h / 2 + 4), label)


# ─── FlameWidget ─────────────────────────────────────────────────────────────

class FlameWidget(QWidget):
    """
    Animated nozzle/flame accent driven by thrust intensity (0.0–1.0).
    Tasteful and minimal — just a glowing cone that brightens with thrust.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._intensity = 0.0
        self._phase = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._animate_tick)
        self._anim_timer.start(40)   # 25 fps for flame flicker

    def set_intensity(self, v: float):
        self._intensity = max(0.0, min(1.0, v))

    def _animate_tick(self):
        import random
        # Add slight random flicker when burning
        if self._intensity > 0.05:
            self._phase += 0.18 + random.uniform(0, 0.1)
        self.update()

    def paintEvent(self, event):
        if self._intensity < 0.01:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        cx = w // 2
        tip_y = 4
        base_w = int(50 * self._intensity + 10)
        flame_h = int(h * 0.85 * self._intensity)

        # Flicker offset
        flicker = math.sin(self._phase) * 4 * self._intensity
        flicker2 = math.sin(self._phase * 1.7) * 3 * self._intensity

        # Outer glow (radial gradient)
        grad = QRadialGradient(QPointF(cx + flicker, tip_y + flame_h * 0.3),
                               base_w * 2)
        c_outer = QColor(232, 100, 20, 0)
        c_inner = QColor(232, 140, 30, int(80 * self._intensity))
        grad.setColorAt(0, c_inner)
        grad.setColorAt(1, c_outer)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(QPointF(cx + flicker, tip_y + flame_h * 0.4),
                      base_w * 1.8, flame_h * 0.6)

        # Core flame shape
        path = QPainterPath()
        path.moveTo(cx + flicker, tip_y)
        path.cubicTo(
            cx + base_w + flicker2, tip_y + flame_h * 0.4,
            cx + base_w // 2, tip_y + flame_h * 0.7,
            cx + base_w // 2, tip_y + flame_h,
        )
        path.lineTo(cx - base_w // 2, tip_y + flame_h)
        path.cubicTo(
            cx - base_w // 2, tip_y + flame_h * 0.7,
            cx - base_w - flicker2, tip_y + flame_h * 0.4,
            cx + flicker, tip_y,
        )
        path.closeSubpath()

        flame_grad = QLinearGradient(QPointF(cx, tip_y), QPointF(cx, tip_y + flame_h))
        flame_grad.setColorAt(0.0, QColor(255, 240, 180, int(220 * self._intensity)))
        flame_grad.setColorAt(0.35, QColor(255, 140, 30, int(200 * self._intensity)))
        flame_grad.setColorAt(0.75, QColor(200, 60, 10, int(150 * self._intensity)))
        flame_grad.setColorAt(1.0, QColor(100, 20, 0, 0))

        p.setBrush(QBrush(flame_grad))
        p.drawPath(path)


# ─── NumericDisplay ────────────────────────────────────────────────────────────

class NumericDisplay(QWidget):
    """Large monospaced numeric readout with label and unit."""
    def __init__(self, label="", unit="", color="#E8E8F0", parent=None):
        super().__init__(parent)
        self._label = label
        self._unit = unit
        self._color = color
        self._value = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(0)

        self._lbl = QLabel(label.upper())
        self._lbl.setStyleSheet(f"color:{_C['text_dim']}; font-size:9px; letter-spacing:1px;")

        self._val_lbl = QLabel("—")
        self._val_lbl.setStyleSheet(
            f"color:{color}; font-family:Consolas,monospace; font-size:22px; font-weight:700;"
        )

        self._unit_lbl = QLabel(unit)
        self._unit_lbl.setStyleSheet(f"color:{_C['text_dim']}; font-size:9px;")

        layout.addWidget(self._lbl)
        layout.addWidget(self._val_lbl)
        layout.addWidget(self._unit_lbl)

    def set_value(self, v: float):
        self._val_lbl.setText(f"{v:.1f}")
