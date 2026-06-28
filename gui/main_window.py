"""
gui/main_window.py  — GSE Ground Station
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, pyqtSlot, QPointF
from PyQt6.QtGui import (
    QColor, QFont, QPainter, QPen, QBrush, QRadialGradient,
    QLinearGradient, QKeySequence, QShortcut, QIcon, QPixmap
)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QMessageBox, QSizePolicy, QFrame,
    QDialog, QDialogButtonBox, QProgressBar, QGridLayout,
    QScrollArea, QFileDialog, QSplitter, QGroupBox
)

sys.path.insert(0, str(Path(__file__).parent.parent))
from core.config_loader import load_config, get_channels
from core.data_source import SimulatedSource, DataSource
from core.state_machine import StateMachine, State
from core.session_logger import SessionLogger
from gui.widgets import (
    AnalogGauge, BurnProgressBar, LinkHealthWidget,
    HoldButton, StateBanner, NumericDisplay, FlameWidget
)

# ── Palette ─────────────────────────────────────────────────────────────────
PAL = {
    "bg":           "#0D0D0F",
    "surface":      "#141418",
    "surface2":     "#1C1C22",
    "border":       "#2A2A32",
    "text":         "#E8E8F0",
    "text_dim":     "#6B6B80",
    "amber":        "#E8A040",
    "amber_dim":    "#7A4F10",
    "blue":         "#4FC3F7",
    "blue_dim":     "#1A4A60",
    "green":        "#66BB6A",
    "red":          "#EF5350",
    "red_bright":   "#FF1744",
    "warn":         "#FFA726",
    "crit":         "#EF5350",
}

STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {PAL['bg']};
    color: {PAL['text']};
    font-family: 'Inter', 'Segoe UI', sans-serif;
    font-size: 13px;
}}
QLabel {{ background: transparent; }}
QFrame#card {{
    background-color: {PAL['surface']};
    border: 1px solid {PAL['border']};
    border-radius: 6px;
}}
QPushButton {{
    background-color: {PAL['surface2']};
    color: {PAL['text']};
    border: 1px solid {PAL['border']};
    border-radius: 4px;
    padding: 6px 14px;
    font-size: 12px;
}}
QPushButton:hover {{ background-color: #222230; border-color: {PAL['amber_dim']}; }}
QPushButton:disabled {{ color: {PAL['text_dim']}; border-color: {PAL['border']}; }}
QSplitter::handle {{ background: {PAL['border']}; width: 1px; }}
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.channels = get_channels(self.cfg)
        self.channel_map = {c["id"]: c for c in self.channels}
        self.sm = StateMachine(
            expected_burn_s=self.cfg["meta"].get("expected_burn_duration_s", 5.0)
        )
        self.source: DataSource = SimulatedSource(self.channels, max_samples=50_000)
        self.logger = SessionLogger([c["id"] for c in self.channels])

        self._plots: Dict[str, pg.PlotWidget] = {}
        self._curves: Dict[str, pg.PlotDataItem] = {}
        self._num_displays: Dict[str, NumericDisplay] = {}
        self._burn_check_timer: Optional[QTimer] = None
        self._plot_text_items: Dict = {}

        self._setup_ui()
        self._setup_shortcuts()
        self._setup_state_callbacks()

        self.source.start()
        self.logger.start_session(self.cfg["meta"].get("motor_designation", "PLACEHOLDER"))

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._tick)
        self._refresh_timer.start(50)

    # ─── UI ─────────────────────────────────────────────────────────

    def _setup_ui(self):
        self.setWindowTitle("Ground Station — Static Fire Control")
        self.setMinimumSize(1280, 760)
        self.setStyleSheet(STYLESHEET)

        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.setCentralWidget(root)

        root_layout.addWidget(self._build_header())

        self._state_banner = StateBanner(self)
        root_layout.addWidget(self._state_banner)
        self._state_banner.setVisible(False)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        root_layout.addWidget(splitter, stretch=1)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setSizes([900, 340])
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)

        root_layout.addWidget(self._build_sequence_bar())

    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setFixedHeight(52)
        header.setObjectName("header")
        header.setStyleSheet(f"""
            #header {{
                background-color: {PAL['surface']};
                border-bottom: 1px solid {PAL['border']};
            }}
        """)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(0)

        # Title — no team name
        wm = QLabel("GROUND STATION  <span style='color:{PAL[\"text_dim\"]};font-weight:300;font-size:12px;'>STATIC FIRE GSE</span>")
        wm.setTextFormat(Qt.TextFormat.RichText)
        wm.setStyleSheet(f"font-size:14px; font-weight:700; letter-spacing:3px; color:{PAL['text']};")
        layout.addWidget(wm)

        layout.addStretch()

        self._session_label = QLabel("SESSION: LIVE")
        self._session_label.setStyleSheet(f"color:{PAL['text_dim']}; font-size:11px; letter-spacing:1px;")
        layout.addWidget(self._session_label)

        layout.addSpacing(24)

        self._link_widget = LinkHealthWidget()
        layout.addWidget(self._link_widget)

        layout.addSpacing(24)

        # SAFE / ABORT button — always in header
        self._abort_btn = QPushButton("■  SAFE / ABORT")
        self._abort_btn.setFixedHeight(34)
        self._abort_btn.setStyleSheet(self._safe_btn_style(False))
        self._abort_btn.clicked.connect(self._do_abort)
        self._abort_btn.setEnabled(False)
        layout.addWidget(self._abort_btn)

        return header

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 6, 0)
        layout.setSpacing(8)

        for ch in self.channels:
            if ch.get("plot_priority", 99) <= 2:
                layout.addWidget(self._make_plot(ch))

        self._flame = FlameWidget()
        self._flame.setFixedHeight(100)
        layout.addWidget(self._flame)

        return panel

    def _build_right_panel(self) -> QWidget:
        panel = QWidget()
        panel.setFixedWidth(320)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 12, 12, 0)
        layout.setSpacing(8)

        bp_card = self._make_card("BURN PROGRESS")
        bp_inner = QVBoxLayout()
        bp_inner.setContentsMargins(8, 4, 8, 8)
        self._burn_progress = BurnProgressBar()
        bp_inner.addWidget(self._burn_progress)
        bp_card.layout().addLayout(bp_inner)
        layout.addWidget(bp_card)

        gauge_card = self._make_card("LIVE GAUGES")
        gauge_grid = QHBoxLayout()
        gauge_grid.setContentsMargins(4, 4, 4, 8)
        self._gauges: Dict[str, AnalogGauge] = {}
        for ch in self.channels[:2]:
            g = AnalogGauge(
                label=ch["label"], unit=ch["unit"],
                min_val=ch["range_min"], max_val=ch["range_max"],
                warn=ch.get("warning_threshold"),
                crit=ch.get("critical_threshold"),
                color=ch["plot_color"],
            )
            self._gauges[ch["id"]] = g
            gauge_grid.addWidget(g)
        gauge_card.layout().addLayout(gauge_grid)
        layout.addWidget(gauge_card)

        for ch in self.channels:
            if ch.get("plot_priority", 99) >= 3:
                sec_card = self._make_card(ch["label"].upper())
                sec_inner = QVBoxLayout()
                sec_inner.setContentsMargins(4, 0, 4, 4)
                sec_inner.addWidget(self._make_plot(ch, compact=True))
                sec_card.layout().addLayout(sec_inner)
                layout.addWidget(sec_card)

        lh_card = self._make_card("LINK HEALTH")
        lh_inner = QVBoxLayout()
        lh_inner.setContentsMargins(8, 4, 8, 8)
        lh_inner.addWidget(self._build_link_detail())
        lh_card.layout().addLayout(lh_inner)
        layout.addWidget(lh_card)

        layout.addStretch()
        return panel

    def _build_sequence_bar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(76)
        bar.setStyleSheet(f"""
            background-color: {PAL['surface']};
            border-top: 1px solid {PAL['border']};
        """)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(24, 10, 24, 10)
        layout.setSpacing(20)

        # State readout — left
        self._state_label = QLabel("●  SAFE / DISARMED")
        self._state_label.setStyleSheet(f"color:{PAL['text_dim']}; font-size:13px; font-weight:600; letter-spacing:2px;")
        layout.addWidget(self._state_label)

        layout.addStretch()

        # ── SAFE button (secondary disarm in control bar) ───────────
        self._safe_bar_btn = QPushButton("SAFE")
        self._safe_bar_btn.setFixedSize(100, 52)
        self._safe_bar_btn.setStyleSheet(self._safe_bar_btn_style(False))
        self._safe_bar_btn.clicked.connect(self._do_abort)
        self._safe_bar_btn.setEnabled(False)
        layout.addWidget(self._safe_bar_btn)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: {PAL['border']};")
        layout.addWidget(sep)

        # ── ARM toggle ──────────────────────────────────────────────
        self._arm_btn = QPushButton("ARM")
        self._arm_btn.setCheckable(True)
        self._arm_btn.setFixedSize(120, 52)
        self._arm_btn.setStyleSheet(self._arm_btn_style(False))
        self._arm_btn.clicked.connect(self._on_arm_toggle)
        layout.addWidget(self._arm_btn)

        # Arrow label
        arrow = QLabel("→")
        arrow.setStyleSheet(f"color:{PAL['text_dim']}; font-size:18px;")
        layout.addWidget(arrow)

        # ── LAUNCH hold button ──────────────────────────────────────
        self._launch_btn = HoldButton(label="LAUNCH", hold_ms=1500, color=PAL["blue"])
        self._launch_btn.setFixedSize(200, 52)
        self._launch_btn.setEnabled(False)
        self._launch_btn.held.connect(self._do_launch)
        layout.addWidget(self._launch_btn)

        # ── RESET (COMPLETE state only) ─────────────────────────────
        self._reset_btn = QPushButton("RESET FOR NEXT TEST")
        self._reset_btn.setFixedSize(180, 52)
        self._reset_btn.setVisible(False)
        self._reset_btn.clicked.connect(self._do_reset)
        layout.addWidget(self._reset_btn)

        return bar

    def _build_link_detail(self) -> QWidget:
        w = QWidget()
        layout = QGridLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        def _row(label, attr):
            lbl = QLabel(label)
            lbl.setStyleSheet(f"color:{PAL['text_dim']}; font-size:11px;")
            val = QLabel("—")
            val.setStyleSheet(f"color:{PAL['text']}; font-family:monospace; font-size:12px;")
            setattr(self, attr, val)
            return lbl, val

        rows = [
            _row("RSSI", "_rssi_lbl"), _row("SNR", "_snr_lbl"),
            _row("LOSS", "_loss_lbl"), _row("LAST PKT", "_age_lbl"),
            _row("PACKETS", "_pkts_lbl"),
        ]
        for i, (lbl, val) in enumerate(rows):
            layout.addWidget(lbl, i, 0)
            layout.addWidget(val, i, 1)
        return w

    # ─── Plot factory ────────────────────────────────────────────────

    def _make_plot(self, ch: dict, compact: bool = False) -> pg.PlotWidget:
        pg.setConfigOptions(antialias=True)
        pw = pg.PlotWidget()
        pw.setBackground(PAL["surface"])
        pw.getAxis("left").setPen(pg.mkPen(PAL["border"]))
        pw.getAxis("bottom").setPen(pg.mkPen(PAL["border"]))
        pw.getAxis("left").setTextPen(pg.mkPen(PAL["text_dim"]))
        pw.getAxis("bottom").setTextPen(pg.mkPen(PAL["text_dim"]))
        pw.showGrid(x=True, y=True, alpha=0.12)
        pw.setLabel("left", ch["label"], units=ch["unit"],
                    **{"color": PAL["text_dim"], "font-size": "10px"})

        if not ch.get("autoscale", True):
            pw.setYRange(ch["range_min"], ch["range_max"], padding=0.02)

        if ch.get("warning_threshold"):
            pw.addItem(pg.InfiniteLine(pos=ch["warning_threshold"], angle=0,
                pen=pg.mkPen(PAL["warn"], width=1, style=Qt.PenStyle.DashLine)))
        if ch.get("critical_threshold"):
            pw.addItem(pg.InfiniteLine(pos=ch["critical_threshold"], angle=0,
                pen=pg.mkPen(PAL["crit"], width=1, style=Qt.PenStyle.DashLine)))

        curve = pw.plot(pen=pg.mkPen(ch["plot_color"], width=2 if not compact else 1.5))
        self._curves[ch["id"]] = curve

        text_item = pg.TextItem(text="—", color=ch["plot_color"], anchor=(1, 0))
        text_item.setFont(QFont("Consolas", 14 if not compact else 11, QFont.Weight.Bold))
        pw.addItem(text_item)
        self._plot_text_items[ch["id"]] = (pw, text_item)

        pw.setFixedHeight(110 if compact else 200)
        pw.setFrameShape(QFrame.Shape.NoFrame)
        self._plots[ch["id"]] = pw
        return pw

    def _make_card(self, title: str) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(10, 6, 10, 6)
        inner.setSpacing(4)
        tlbl = QLabel(title)
        tlbl.setStyleSheet(f"color:{PAL['text_dim']}; font-size:10px; letter-spacing:1.5px; font-weight:600;")
        inner.addWidget(tlbl)
        return card

    # ─── State machine ───────────────────────────────────────────────

    def _setup_state_callbacks(self):
        self.sm.on_state_change(self._on_state_change)

    @pyqtSlot()
    def _on_arm_toggle(self):
        if self._arm_btn.isChecked():
            dlg = _ArmConfirmDialog(self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.sm.arm()
            else:
                self._arm_btn.setChecked(False)
        else:
            self._do_abort()

    @pyqtSlot()
    def _do_launch(self):
        if self.sm.state != State.ARMED:
            return
        self.sm.launch()
        if isinstance(self.source, SimulatedSource):
            self.source.notify_fire()
        burn_s = self.cfg["meta"].get("expected_burn_duration_s", 5.0)
        self._burn_check_timer = QTimer(self)
        self._burn_check_timer.setSingleShot(True)
        self._burn_check_timer.timeout.connect(self._auto_complete)
        self._burn_check_timer.start(int((burn_s + 2.5) * 1000))

    @pyqtSlot()
    def _do_abort(self):
        if self.sm.state == State.DISARMED:
            return
        self.sm.abort()

    @pyqtSlot()
    def _auto_complete(self):
        if self.sm.state == State.BURN:
            self.sm.complete()

    @pyqtSlot()
    def _do_reset(self):
        self.sm.reset()
        if isinstance(self.source, SimulatedSource):
            self.source.reset()

    def _on_state_change(self, from_state: State, to_state: State):
        QTimer.singleShot(0, lambda: self._apply_state_ui(to_state))

    def _apply_state_ui(self, state: State):
        if state == State.DISARMED:
            self._arm_btn.setChecked(False)
            self._arm_btn.setEnabled(True)
            self._arm_btn.setStyleSheet(self._arm_btn_style(False))
            self._launch_btn.setEnabled(False)
            self._abort_btn.setEnabled(False)
            self._abort_btn.setStyleSheet(self._safe_btn_style(False))
            self._safe_bar_btn.setEnabled(False)
            self._safe_bar_btn.setStyleSheet(self._safe_bar_btn_style(False))
            self._reset_btn.setVisible(False)
            self._state_label.setText("●  SAFE / DISARMED")
            self._state_label.setStyleSheet(f"color:{PAL['text_dim']}; font-size:13px; font-weight:600; letter-spacing:2px;")
            self._state_banner.setVisible(False)
            self._setMainBg(PAL["bg"])

        elif state == State.ARMED:
            self._arm_btn.setChecked(True)
            self._arm_btn.setEnabled(True)
            self._arm_btn.setStyleSheet(self._arm_btn_style(True))
            self._launch_btn.setEnabled(True)
            self._abort_btn.setEnabled(True)
            self._abort_btn.setStyleSheet(self._safe_btn_style(True))
            self._safe_bar_btn.setEnabled(True)
            self._safe_bar_btn.setStyleSheet(self._safe_bar_btn_style(True))
            self._reset_btn.setVisible(False)
            self._state_label.setText("⬡  ARMED — LAUNCH ENABLED")
            self._state_label.setStyleSheet(f"color:{PAL['amber']}; font-size:13px; font-weight:700; letter-spacing:2px;")
            self._state_banner.show_armed()
            self._state_banner.setVisible(True)
            self._setMainBg("#141208")

        elif state == State.BURN:
            self._arm_btn.setEnabled(False)
            self._launch_btn.setEnabled(False)
            self._abort_btn.setEnabled(True)
            self._abort_btn.setStyleSheet(self._safe_btn_style(True))
            self._safe_bar_btn.setEnabled(True)
            self._safe_bar_btn.setStyleSheet(self._safe_bar_btn_style(True))
            self._reset_btn.setVisible(False)
            self._state_label.setText("🔥  BURN IN PROGRESS")
            self._state_label.setStyleSheet(f"color:{PAL['blue']}; font-size:13px; font-weight:700; letter-spacing:2px;")
            self._state_banner.show_burn()
            self._state_banner.setVisible(True)
            self._setMainBg("#080D14")

        elif state == State.COMPLETE:
            self._arm_btn.setChecked(False)
            self._arm_btn.setEnabled(False)
            self._launch_btn.setEnabled(False)
            self._abort_btn.setEnabled(False)
            self._abort_btn.setStyleSheet(self._safe_btn_style(False))
            self._safe_bar_btn.setEnabled(False)
            self._safe_bar_btn.setStyleSheet(self._safe_bar_btn_style(False))
            self._reset_btn.setVisible(True)
            self._state_label.setText("✓  BURN COMPLETE — SAFE")
            self._state_label.setStyleSheet(f"color:{PAL['green']}; font-size:13px; font-weight:700; letter-spacing:2px;")
            self._state_banner.show_complete()
            self._state_banner.setVisible(True)
            self._setMainBg(PAL["bg"])

    def _setMainBg(self, color: str):
        self.centralWidget().setStyleSheet(f"background-color: {color};")

    # ─── Shortcuts ────────────────────────────────────────────────────

    def _setup_shortcuts(self):
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.activated.connect(self._do_abort)

    # ─── Tick ────────────────────────────────────────────────────────

    def _tick(self):
        self._update_plots()
        self._update_link_health()
        self._update_gauges()
        self._update_burn_progress()
        self._update_flame()

    def _update_plots(self):
        WINDOW_S = 30.0   # show last 30 seconds on X axis
        now = time.time()

        for ch in self.channels:
            cid = ch["id"]
            samples = self.source.get_latest_samples(cid, n=3000)
            if not samples:
                continue

            ts = np.array([s.timestamp for s in samples])
            vs = np.array([s.value for s in samples])
            t_rel = ts - now
            mask = t_rel >= -WINDOW_S
            t_plot = t_rel[mask]
            v_plot = vs[mask]

            if cid in self._curves:
                self._curves[cid].setData(t_plot, v_plot)

            if cid in self._plot_text_items:
                pw, text_item = self._plot_text_items[cid]
                vr = pw.viewRect()
                if len(v_plot):
                    last_val = v_plot[-1]
                    text_item.setText(f"{last_val:.1f} {ch['unit']}")
                    text_item.setPos(vr.right(), vr.top())
                    crit = ch.get("critical_threshold")
                    warn = ch.get("warning_threshold")
                    if crit and last_val >= crit:
                        text_item.setColor(PAL["crit"])
                    elif warn and last_val >= warn:
                        text_item.setColor(PAL["warn"])
                    else:
                        text_item.setColor(ch["plot_color"])

    def _update_link_health(self):
        lh = self.source.get_link_health()
        self._link_widget.update_health(lh)
        self._rssi_lbl.setText(f"{lh.rssi:.0f} dBm" if lh.rssi is not None else "—")
        self._snr_lbl.setText(f"{lh.snr:.1f} dB" if lh.snr is not None else "—")
        self._loss_lbl.setText(f"{lh.packet_loss_pct:.1f}%")
        self._age_lbl.setText(f"{lh.last_packet_age_s:.2f} s")
        self._pkts_lbl.setText(f"{lh.packets_received}")
        c = PAL["text"] if lh.last_packet_age_s < 1.5 else (PAL["warn"] if lh.last_packet_age_s < 4.0 else PAL["crit"])
        self._age_lbl.setStyleSheet(f"color:{c}; font-family:monospace; font-size:12px;")

    def _update_gauges(self):
        for cid, gauge in self._gauges.items():
            samples = self.source.get_latest_samples(cid, n=1)
            if samples:
                gauge.set_value(samples[-1].value)

    def _update_burn_progress(self):
        expected = self.cfg["meta"].get("expected_burn_duration_s", 5.0)
        if self.sm.state == State.BURN:
            self._burn_progress.set_progress(self.sm.burn_progress, self.sm.burn_elapsed, expected)
        elif self.sm.state == State.COMPLETE:
            self._burn_progress.set_progress(1.0, self.sm.burn_elapsed, expected)
        else:
            self._burn_progress.set_progress(0.0, 0.0, expected)

    def _update_flame(self):
        thrust_ch = next((c for c in self.channels if c["id"] == "thrust"), None)
        if not thrust_ch:
            self._flame.set_intensity(0.0)
            return
        samples = self.source.get_latest_samples("thrust", n=1)
        if samples:
            self._flame.set_intensity(max(0.0, min(1.0, samples[-1].value / thrust_ch["range_max"])))
        else:
            self._flame.set_intensity(0.0)

    # ─── Button styles ────────────────────────────────────────────────

    @staticmethod
    def _arm_btn_style(armed: bool) -> str:
        if armed:
            return f"""
                QPushButton {{
                    background-color: #3A2800;
                    color: {PAL['amber']};
                    border: 2px solid {PAL['amber']};
                    border-radius: 4px;
                    font-size: 13px; font-weight: 700; letter-spacing: 2px;
                }}
                QPushButton:hover {{ background-color: #4A3400; }}
            """
        return f"""
            QPushButton {{
                background-color: {PAL['surface2']};
                color: {PAL['amber_dim']};
                border: 1.5px solid {PAL['amber_dim']};
                border-radius: 4px;
                font-size: 13px; font-weight: 600; letter-spacing: 2px;
            }}
            QPushButton:hover {{
                background-color: #201800;
                border-color: {PAL['amber']}; color: {PAL['amber']};
            }}
        """

    @staticmethod
    def _safe_btn_style(active: bool) -> str:
        """Header SAFE/ABORT button."""
        if active:
            return f"""
                QPushButton {{
                    background-color: #3A0A0A;
                    color: {PAL['red_bright']};
                    border: 1.5px solid {PAL['red']};
                    border-radius: 4px;
                    font-size: 12px; font-weight: 700; letter-spacing: 1px;
                    padding: 0 16px;
                }}
                QPushButton:hover {{
                    background-color: #5A1010; border-color: {PAL['red_bright']};
                }}
            """
        return f"""
            QPushButton {{
                background-color: #1A0808;
                color: #553030;
                border: 1px solid #3A1010;
                border-radius: 4px;
                font-size: 12px; font-weight: 700; letter-spacing: 1px;
                padding: 0 16px;
            }}
        """

    @staticmethod
    def _safe_bar_btn_style(active: bool) -> str:
        """Bottom-bar SAFE button."""
        if active:
            return f"""
                QPushButton {{
                    background-color: #3A0A0A;
                    color: {PAL['red_bright']};
                    border: 2px solid {PAL['red']};
                    border-radius: 4px;
                    font-size: 13px; font-weight: 700; letter-spacing: 2px;
                }}
                QPushButton:hover {{
                    background-color: #5A1010; border-color: {PAL['red_bright']};
                }}
            """
        return f"""
            QPushButton {{
                background-color: #1A0808;
                color: #553030;
                border: 1px solid #3A1010;
                border-radius: 4px;
                font-size: 13px; font-weight: 700; letter-spacing: 2px;
            }}
        """

    def closeEvent(self, event):
        self._refresh_timer.stop()
        self.source.stop()
        self.logger.close_session(self.sm.export_log())
        event.accept()


# ─── ARM Confirm Dialog ───────────────────────────────────────────────────────

class _ArmConfirmDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Confirm ARM")
        self.setModal(True)
        self.setStyleSheet(STYLESHEET + f"""
            QDialog {{
                background-color: {PAL['surface']};
                border: 1px solid {PAL['amber']};
            }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("ARM SYSTEM?")
        title.setStyleSheet(f"color:{PAL['amber']}; font-size:16px; font-weight:700; letter-spacing:3px;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        msg = QLabel(
            "This will enable the LAUNCH control.\n\n"
            "Verify the area is clear before proceeding.\n"
            "Press SAFE or ESC at any time to disarm."
        )
        msg.setStyleSheet(f"color:{PAL['text']}; font-size:13px;")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(msg)

        btns = QHBoxLayout()

        cancel = QPushButton("CANCEL")
        cancel.setDefault(True)   # Enter hits Cancel, NOT Confirm
        cancel.clicked.connect(self.reject)
        cancel.setStyleSheet(f"""
            QPushButton {{
                background-color: {PAL['surface2']};
                color: {PAL['text_dim']};
                border: 1px solid {PAL['border']};
                border-radius: 4px; padding: 8px 20px;
            }}
        """)

        confirm = QPushButton("CONFIRM ARM")
        confirm.setDefault(False)
        confirm.setAutoDefault(False)
        confirm.clicked.connect(self.accept)
        confirm.setStyleSheet(f"""
            QPushButton {{
                background-color: #3A2800;
                color: {PAL['amber']};
                border: 2px solid {PAL['amber']};
                border-radius: 4px; padding: 8px 20px;
                font-weight: 700; letter-spacing: 1px;
            }}
            QPushButton:hover {{ background-color: #4A3400; }}
        """)

        btns.addWidget(cancel)
        btns.addWidget(confirm)
        layout.addLayout(btns)
        self.setFixedSize(380, 230)
