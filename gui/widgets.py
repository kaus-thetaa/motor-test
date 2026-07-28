from __future__ import annotations
import math, random, time
from collections import deque
from datetime import datetime
from PyQt6.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt6.QtGui import (QPainter, QPen, QColor, QFont, QFontMetrics,
                          QLinearGradient, QRadialGradient, QPainterPath)
from PyQt6.QtWidgets import (QWidget, QSizePolicy, QVBoxLayout, QHBoxLayout,
                              QLabel, QPushButton, QScrollArea, QFrame,
                              QApplication)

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


# ── Serial Monitor ────────────────────────────────────────────────────────────

class SerialMonitor(QWidget):
    """
    Collapsible serial monitor panel.
    Call log_rx(line)  for data received from ESP32.
    Call log_tx(cmd)   for commands sent to ESP32.
    Call log_err(msg)  for internal errors.
    Call log_info(msg) for app-level events (state changes, session start, etc).
    Keeps last 2 minutes of lines. Auto-scrolls unless user has scrolled up.
    """

    KEEP_S    = 120          # 2 minutes
    MAX_LINES = 2000         # hard cap
    COLLAPSED_H = 32
    EXPANDED_H  = 220

    # (type, color, prefix)
    _STYLE = {
        "rx":   ("#4FC3F7", "RX"),    # blue  — data from ESP32
        "tx":   ("#E8A040", "TX"),    # amber — commands sent
        "err":  ("#EF5350", "ERR"),   # red   — errors
        "info": ("#6B6B80", "INF"),   # dim   — app events
        "ok":   ("#66BB6A", "OK"),    # green — STATUS:* from ESP32
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lines: deque = deque(maxlen=self.MAX_LINES)
        self._paused  = False
        self._expanded = True
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Title bar ──
        bar = QFrame()
        bar.setFixedHeight(32)
        bar.setStyleSheet("background:#0D0D0F; border-top:1px solid #2A2A32;")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 0, 8, 0)
        bl.setSpacing(8)

        self._toggle_btn = QPushButton("v  SERIAL MONITOR")
        self._toggle_btn.setStyleSheet(
            "QPushButton{background:transparent;color:#6B6B80;"
            "border:none;font-size:11px;font-weight:700;letter-spacing:1.5px;"
            "text-align:left;padding:0;}"
            "QPushButton:hover{color:#E8E8F0;}"
        )
        self._toggle_btn.clicked.connect(self._toggle)
        bl.addWidget(self._toggle_btn)
        bl.addStretch()

        self._line_count_lbl = QLabel("0 lines")
        self._line_count_lbl.setStyleSheet("color:#6B6B80;font-size:10px;")
        bl.addWidget(self._line_count_lbl)

        bl.addSpacing(8)

        pause_btn = QPushButton("PAUSE")
        pause_btn.setCheckable(True)
        pause_btn.setFixedSize(56, 20)
        pause_btn.setStyleSheet(
            "QPushButton{background:#1C1C22;color:#6B6B80;border:1px solid #2A2A32;"
            "border-radius:3px;font-size:10px;font-weight:600;}"
            "QPushButton:checked{background:#2A1A00;color:#E8A040;border-color:#7A4F10;}"
            "QPushButton:hover{border-color:#E8A040;}"
        )
        pause_btn.toggled.connect(lambda v: setattr(self, "_paused", v))
        bl.addWidget(pause_btn)

        clear_btn = QPushButton("CLEAR")
        clear_btn.setFixedSize(52, 20)
        clear_btn.setStyleSheet(
            "QPushButton{background:#1C1C22;color:#6B6B80;border:1px solid #2A2A32;"
            "border-radius:3px;font-size:10px;font-weight:600;}"
            "QPushButton:hover{color:#EF5350;border-color:#EF5350;}"
        )
        clear_btn.clicked.connect(self._clear)
        bl.addWidget(clear_btn)

        copy_btn = QPushButton("COPY")
        copy_btn.setFixedSize(50, 20)
        copy_btn.setStyleSheet(
            "QPushButton{background:#1C1C22;color:#6B6B80;border:1px solid #2A2A32;"
            "border-radius:3px;font-size:10px;font-weight:600;}"
            "QPushButton:hover{color:#66BB6A;border-color:#66BB6A;}"
        )
        copy_btn.clicked.connect(self._copy)
        bl.addWidget(copy_btn)

        root.addWidget(bar)

        # ── Log area ──
        self._log_area = QScrollArea()
        self._log_area.setWidgetResizable(True)
        self._log_area.setStyleSheet(
            "QScrollArea{background:#0A0A0C;border:none;}"
            "QScrollBar:vertical{background:#141418;width:8px;border:none;}"
            "QScrollBar::handle:vertical{background:#2A2A32;border-radius:4px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
        )

        self._log_container = QWidget()
        self._log_container.setStyleSheet("background:#0A0A0C;")
        self._log_layout = QVBoxLayout(self._log_container)
        self._log_layout.setContentsMargins(8, 4, 8, 4)
        self._log_layout.setSpacing(1)
        self._log_layout.addStretch()

        self._log_area.setWidget(self._log_container)
        root.addWidget(self._log_area)

        self.setFixedHeight(self.EXPANDED_H)

        # Detect if user scrolled up (pause auto-scroll)
        sb = self._log_area.verticalScrollBar()
        sb.valueChanged.connect(self._on_scroll)
        self._user_scrolled = False

    def _on_scroll(self, val):
        sb = self._log_area.verticalScrollBar()
        self._user_scrolled = val < sb.maximum() - 10

    def _toggle(self):
        self._expanded = not self._expanded
        if self._expanded:
            self.setFixedHeight(self.EXPANDED_H)
            self._toggle_btn.setText("v  SERIAL MONITOR")
        else:
            self.setFixedHeight(self.COLLAPSED_H)
            self._toggle_btn.setText(">  SERIAL MONITOR")

    def _clear(self):
        self._lines.clear()
        for i in reversed(range(self._log_layout.count())):
            item = self._log_layout.itemAt(i)
            if item and item.widget():
                item.widget().deleteLater()
        self._log_layout.addStretch()
        self._line_count_lbl.setText("0 lines")

    def _copy(self):
        text = "\n".join(f"{l['ts']}  [{l['kind'].upper():3}]  {l['text']}" for l in self._lines)
        QApplication.clipboard().setText(text)

    def _prune_old(self):
        cutoff = time.time() - self.KEEP_S
        while self._lines and self._lines[0]["time"] < cutoff:
            self._lines.popleft()

    def _add_line(self, kind: str, text: str):
        if self._paused:
            return
        self._prune_old()
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        entry = {"kind": kind, "text": text, "ts": ts, "time": time.time()}
        self._lines.append(entry)

        color, prefix = self._STYLE.get(kind, ("#E8E8F0", "???"))

        lbl = QLabel(f'<span style="color:#3A3A4A;">{ts}</span>'
                     f'&nbsp;<span style="color:{color};font-weight:700;">[{prefix}]</span>'
                     f'&nbsp;<span style="color:{color};">{self._escape(text)}</span>')
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setFont(QFont("Consolas", 10))
        lbl.setWordWrap(True)
        lbl.setStyleSheet("background:transparent; padding:1px 0;")

        # Insert before the trailing stretch
        idx = self._log_layout.count() - 1
        self._log_layout.insertWidget(idx, lbl)

        self._line_count_lbl.setText(f"{len(self._lines)} lines")

        # Auto-scroll to bottom unless user scrolled up
        if not self._user_scrolled:
            QTimer.singleShot(10, self._scroll_bottom)

    def _scroll_bottom(self):
        sb = self._log_area.verticalScrollBar()
        sb.setValue(sb.maximum())
        self._user_scrolled = False

    @staticmethod
    def _escape(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # ── Public API ────────────────────────────────────────────────────────────

    def log_rx(self, line: str):
        """Line received from ESP32."""
        if line.startswith("STATUS:") or line.startswith("PONG"):
            self._add_line("ok", line)
        elif line.startswith("ERR:"):
            self._add_line("err", line)
        else:
            self._add_line("rx", line)

    def log_tx(self, cmd: str):
        """Command sent to ESP32."""
        self._add_line("tx", cmd)

    def log_err(self, msg: str):
        """Internal error."""
        self._add_line("err", msg)

    def log_info(self, msg: str):
        """App-level event."""
        self._add_line("info", msg)
