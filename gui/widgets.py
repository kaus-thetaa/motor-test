from __future__ import annotations
import math, random
from PyQt6.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt6.QtGui import (QPainter, QPen, QColor, QFont, QFontMetrics,
                          QLinearGradient, QRadialGradient, QPainterPath)
from PyQt6.QtWidgets import QWidget, QSizePolicy

C = {
    "surface": "#141418", "border": "#2A2A32",
    "text": "#E8E8F0",    "dim": "#6B6B80",
    "blue": "#4FC3F7",    "green": "#66BB6A",
    "red": "#EF5350",     "warn": "#FFA726",
}

def _qc(h: str) -> QColor:
    return QColor(h)


class AnalogGauge(QWidget):
    def __init__(self, label="", unit="", min_val=0, max_val=100,
                 warn=None, crit=None, color="#E8A040", parent=None):
        super().__init__(parent)
        self._label = label; self._unit = unit
        self._min = min_val; self._max = max_val
        self._warn = warn;   self._crit = crit
        self._color = color; self._target = float(min_val); self._disp = float(min_val)
        self.setFixedSize(128, 128)
        t = QTimer(self); t.timeout.connect(self._smooth); t.start(20)

    def set_value(self, v: float):
        self._target = max(self._min, min(self._max, v))

    def _smooth(self):
        self._disp += (self._target - self._disp) * 0.22
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        r = min(w, h) / 2 - 10

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qc(C["surface"]))
        p.drawEllipse(QPointF(cx, cy), r + 8, r + 8)

        frac = max(0.0, min(1.0, (self._disp - self._min) / max(1e-9, self._max - self._min)))

        # Track
        pen = QPen(_qc(C["border"]), 6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), int(225 * 16), int(-270 * 16))

        # Value arc
        if self._crit and self._disp >= self._crit:   arc_c = C["red"]
        elif self._warn and self._disp >= self._warn:  arc_c = C["warn"]
        else:                                           arc_c = self._color
        pen2 = QPen(_qc(arc_c), 6)
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), int(225 * 16), int(-270 * frac * 16))

        # Needle
        angle = math.radians(225 - frac * 270)
        nl = r * 0.60
        nx, ny = cx + nl * math.cos(angle), cy - nl * math.sin(angle)
        p.setPen(QPen(_qc(arc_c), 2))
        p.drawLine(QPointF(cx, cy), QPointF(nx, ny))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(_qc(arc_c))
        p.drawEllipse(QPointF(cx, cy), 4, 4)

        # Value
        p.setPen(_qc(C["text"]))
        f1 = QFont("Consolas", 11, QFont.Weight.Bold); p.setFont(f1)
        fm = QFontMetrics(f1); vs = f"{self._disp:.0f}"
        p.drawText(QPointF(cx - fm.horizontalAdvance(vs) / 2, cy + r * 0.38), vs)

        # Unit
        p.setPen(_qc(C["dim"]))
        f2 = QFont("Segoe UI", 7); p.setFont(f2); fm2 = QFontMetrics(f2)
        p.drawText(QPointF(cx - fm2.horizontalAdvance(self._unit) / 2, cy + r * 0.38 + 13), self._unit)

        # Label
        f3 = QFont("Segoe UI", 7, QFont.Weight.Medium); p.setFont(f3); fm3 = QFontMetrics(f3)
        lbl = self._label.upper()
        p.drawText(QPointF(cx - fm3.horizontalAdvance(lbl) / 2, cy + r + 5), lbl)


class BurnProgress(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(48)
        self._pct = 0.0; self._elapsed = 0.0; self._expected = 20.0

    def set(self, pct: float, elapsed: float, expected: float):
        self._pct = pct; self._elapsed = elapsed; self._expected = expected
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        bh, by = 8, h // 2 - 4

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qc(C["border"]))
        p.drawRoundedRect(0, by, w, bh, 4, 4)

        if self._pct > 0:
            p.setBrush(_qc(C["green"] if self._pct >= 1.0 else C["blue"]))
            p.drawRoundedRect(0, by, int(w * min(1.0, self._pct)), bh, 4, 4)

        f = QFont("Consolas", 9); p.setFont(f); fm = QFontMetrics(f)
        p.setPen(_qc(C["dim"]))
        p.drawText(QPointF(2, by - 4), f"{self._elapsed:.1f}s")
        es = f"/ {self._expected:.0f}s"
        p.drawText(QPointF(w - fm.horizontalAdvance(es) - 2, by - 4), es)
        p.setPen(_qc(C["text"]))
        ps = f"{int(self._pct * 100)}%"
        p.drawText(QPointF((w - fm.horizontalAdvance(ps)) / 2, by + bh + 13), ps)


class FlameWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._intensity = 0.0; self._phase = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        t = QTimer(self); t.timeout.connect(self._tick); t.start(40)

    def set_intensity(self, v: float):
        self._intensity = max(0.0, min(1.0, v))

    def _tick(self):
        if self._intensity > 0.01:
            self._phase += 0.18 + random.uniform(0, 0.08)
        self.update()

    def paintEvent(self, _):
        if self._intensity < 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx = w // 2; tip = 6
        bw = int(40 * self._intensity + 8)
        fh = int(h * 0.88 * self._intensity)
        f1 = math.sin(self._phase) * 3 * self._intensity
        f2 = math.sin(self._phase * 1.8) * 2 * self._intensity

        g = QRadialGradient(QPointF(cx + f1, tip + fh * 0.3), bw * 2.2)
        gc = QColor(232, 140, 30, int(70 * self._intensity))
        g.setColorAt(0, gc); g.setColorAt(1, QColor(232, 100, 20, 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(g)
        p.drawEllipse(QPointF(cx + f1, tip + fh * 0.4), bw * 1.8, fh * 0.55)

        path = QPainterPath()
        path.moveTo(cx + f1, tip)
        path.cubicTo(cx + bw + f2, tip + fh * 0.4, cx + bw / 2, tip + fh * 0.7, cx + bw / 2, tip + fh)
        path.lineTo(cx - bw / 2, tip + fh)
        path.cubicTo(cx - bw / 2, tip + fh * 0.7, cx - bw - f2, tip + fh * 0.4, cx + f1, tip)
        path.closeSubpath()

        fg = QLinearGradient(QPointF(cx, tip), QPointF(cx, tip + fh))
        fg.setColorAt(0.0,  QColor(255, 245, 180, int(220 * self._intensity)))
        fg.setColorAt(0.3,  QColor(255, 150, 30,  int(200 * self._intensity)))
        fg.setColorAt(0.7,  QColor(220, 60,  10,  int(160 * self._intensity)))
        fg.setColorAt(1.0,  QColor(100, 20,  0,   0))
        p.setBrush(fg); p.drawPath(path)
