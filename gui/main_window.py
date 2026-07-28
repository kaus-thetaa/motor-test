from __future__ import annotations
import shutil, sys, time
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QFont, QKeySequence, QShortcut, QPainter,
                          QPen, QColor, QFontMetrics)
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QDialog, QGridLayout, QSplitter,
    QFileDialog, QMessageBox, QComboBox,
)

sys.path.insert(0, str(Path(__file__).parent.parent))
from core import config_loader
from core.serial_reader import SerialReader, SimulatedReader
from core.session import Session
from core.state_machine import StateMachine, State
from gui.widgets import AnalogGauge, BurnProgress, FlameWidget, SerialMonitor

# ── Palette ───────────────────────────────────────────────────────────────────
C = {
    "bg":       "#0D0D0F",
    "surface":  "#141418",
    "surface2": "#1C1C22",
    "border":   "#2A2A32",
    "text":     "#E8E8F0",
    "dim":      "#6B6B80",
    "amber":    "#E8A040",
    "amber_d":  "#7A4F10",
    "blue":     "#4FC3F7",
    "green":    "#66BB6A",
    "red":      "#EF5350",
    "red_b":    "#FF1744",
    "warn":     "#FFA726",
}

SS = f"""
QMainWindow, QWidget {{
    background:{C['bg']}; color:{C['text']};
    font-family:'Segoe UI','Inter',sans-serif; font-size:13px;
}}
QLabel {{ background:transparent; }}
QFrame#card {{
    background:{C['surface']}; border:1px solid {C['border']}; border-radius:6px;
}}
QPushButton {{
    background:{C['surface2']}; color:{C['text']};
    border:1px solid {C['border']}; border-radius:4px;
    padding:6px 14px; font-size:12px;
}}
QPushButton:hover  {{ background:#222230; border-color:{C['amber_d']}; }}
QPushButton:disabled {{ color:{C['dim']}; border-color:{C['border']}; }}
QComboBox {{
    background:{C['surface2']}; color:{C['text']};
    border:1px solid {C['border']}; border-radius:4px; padding:4px 8px;
}}
QComboBox::drop-down {{ border:none; }}
QSplitter::handle {{ background:{C['border']}; width:1px; }}
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg     = config_loader.load()
        self.chs     = config_loader.channels(self.cfg)
        self.ch_ids  = [c["id"] for c in self.chs]

        field_names = self.cfg["packet"]["fields"]
        use_chk     = self.cfg["packet"].get("checksum", True)
        serial_cfg  = self.cfg.get("serial", {})

        self._sim_mode = True
        self.reader: SimulatedReader = SimulatedReader(field_names)

        self.session = Session(
            output_dir=self.cfg.get("session", {}).get("output_dir", "sessions"),
            channel_ids=self.ch_ids,
            motor=self.cfg["meta"].get("motor_designation", "TEST"),
        )
        self.sm = StateMachine(
            expected_burn_s=self.cfg["meta"].get("expected_burn_duration_s", 20.0)
        )
        self.sm.on_change(self._on_state_change)

        self._curves:     Dict[str, pg.PlotDataItem] = {}
        self._val_labels: Dict[str, QLabel]          = {}
        self._gauges:     Dict[str, AnalogGauge]     = {}
        self._burn_timer: Optional[QTimer]           = None

        self._setup_ui()
        self._setup_shortcuts()

        self.reader.start()
        self.session.start()
        self._serial_mon.log_info("GSE started — simulation mode active")
        self._serial_mon.log_info(f"Session CSV: {self.session.csv_path.name if self.session.csv_path else 'pending'}")

        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(40)   # 25 Hz

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self):
        self.setWindowTitle("GSE — Static Fire Ground Station")
        self.setMinimumSize(1180, 700)
        self.setStyleSheet(SS)

        root = QWidget()
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(0)
        self.setCentralWidget(root)

        rl.addWidget(self._build_header())

        self._banner = QLabel("")
        self._banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._banner.setFixedHeight(0)
        rl.addWidget(self._banner)

        sp = QSplitter(Qt.Orientation.Horizontal)
        sp.setHandleWidth(1)
        sp.addWidget(self._build_left())
        sp.addWidget(self._build_right())
        sp.setSizes([840, 300])
        sp.setCollapsible(0, False); sp.setCollapsible(1, False)
        rl.addWidget(sp, stretch=1)

        self._serial_mon = SerialMonitor()
        rl.addWidget(self._serial_mon)

        rl.addWidget(self._build_ctrl())

    # ── Header ────────────────────────────────────────────────────────────────

    def _build_header(self) -> QWidget:
        w = QWidget(); w.setFixedHeight(52)
        w.setStyleSheet(f"background:{C['surface']};border-bottom:1px solid {C['border']};")
        l = QHBoxLayout(w); l.setContentsMargins(18, 0, 18, 0); l.setSpacing(10)

        title = QLabel(
            "GROUND STATION  "
            f"<span style='color:{C['dim']};font-weight:300;font-size:11px;'>"
            "STATIC FIRE GSE</span>"
        )
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setStyleSheet("font-size:14px;font-weight:700;letter-spacing:3px;")
        l.addWidget(title)
        l.addStretch()

        # SIM badge
        self._sim_badge = QLabel("● SIM MODE")
        self._sim_badge.setStyleSheet(
            f"color:{C['blue']};font-size:11px;font-weight:700;letter-spacing:1.5px;"
            f"border:1px solid {C['blue']};border-radius:3px;padding:2px 8px;"
        )
        l.addWidget(self._sim_badge)
        l.addSpacing(4)

        # Port selector
        l.addWidget(self._lbl("PORT:"))
        self._port_combo = QComboBox(); self._port_combo.setFixedWidth(140)
        self._port_combo.addItem("AUTO"); self._refresh_ports()
        l.addWidget(self._port_combo)

        # SIM / LIVE toggle
        self._mode_btn = QPushButton("SWITCH TO LIVE")
        self._mode_btn.setFixedHeight(30)
        self._mode_btn.setStyleSheet(
            f"QPushButton{{background:{C['surface2']};color:{C['dim']};"
            f"border:1px solid {C['border']};border-radius:4px;"
            f"font-size:11px;font-weight:600;letter-spacing:1px;padding:0 12px;}}"
            f"QPushButton:hover{{background:#1A1A28;border-color:{C['amber_d']};color:{C['text']};}}"
        )
        self._mode_btn.clicked.connect(self._toggle_mode)
        l.addWidget(self._mode_btn)
        l.addSpacing(10)

        # Connection dot
        self._conn_dot = QLabel("●")
        self._conn_dot.setStyleSheet(f"color:{C['blue']};font-size:16px;")
        l.addWidget(self._conn_dot)
        self._conn_lbl = QLabel("SIMULATED")
        self._conn_lbl.setStyleSheet(f"color:{C['dim']};font-size:11px;letter-spacing:1px;")
        l.addWidget(self._conn_lbl)
        l.addSpacing(14)

        self._csv_status = QLabel("")
        self._csv_status.setStyleSheet(f"color:{C['dim']};font-size:11px;")
        l.addWidget(self._csv_status)
        l.addSpacing(8)

        # Export CSV — green, always visible
        self._export_btn = QPushButton("⬇  EXPORT CSV")
        self._export_btn.setFixedHeight(32)
        self._export_btn.setStyleSheet(
            f"QPushButton{{background:#0A1A0A;color:{C['green']};"
            f"border:1.5px solid {C['green']};border-radius:4px;"
            f"font-size:12px;font-weight:700;letter-spacing:1px;padding:0 14px;}}"
            f"QPushButton:hover{{background:#122212;}}"
        )
        self._export_btn.clicked.connect(self._export_csv)
        l.addWidget(self._export_btn)
        l.addSpacing(10)

        self._safe_hdr = QPushButton("■  SAFE")
        self._safe_hdr.setFixedHeight(32)
        self._safe_hdr.setStyleSheet(self._safe_style(False))
        self._safe_hdr.clicked.connect(self._do_safe)
        l.addWidget(self._safe_hdr)
        return w

    # ── Left panel ────────────────────────────────────────────────────────────

    def _build_left(self) -> QWidget:
        panel = QWidget()
        l = QVBoxLayout(panel); l.setContentsMargins(12, 12, 6, 0); l.setSpacing(8)
        for ch in self.chs:
            if ch.get("plot_priority", 99) <= 2:
                l.addWidget(self._make_plot_card(ch))
        self._flame = FlameWidget(); self._flame.setFixedHeight(88)
        fc = QFrame(); fc.setObjectName("card")
        fl = QVBoxLayout(fc); fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self._flame)
        l.addWidget(fc)
        return panel

    def _make_plot_card(self, ch: dict) -> QFrame:
        card = QFrame(); card.setObjectName("card")
        cl = QVBoxLayout(card); cl.setContentsMargins(10, 8, 10, 8); cl.setSpacing(2)
        hl = QHBoxLayout()
        lbl = QLabel(ch["label"].upper())
        lbl.setStyleSheet(f"color:{C['dim']};font-size:10px;letter-spacing:1.5px;font-weight:600;")
        hl.addWidget(lbl); hl.addStretch()
        val = QLabel("—")
        val.setStyleSheet(
            f"color:{ch['plot_color']};font-family:Consolas,monospace;font-size:26px;font-weight:700;"
        )
        hl.addWidget(val)
        ul = QLabel(ch["unit"])
        ul.setStyleSheet(f"color:{C['dim']};font-size:11px;padding-left:4px;padding-top:9px;")
        hl.addWidget(ul)
        cl.addLayout(hl)
        self._val_labels[ch["id"]] = val
        cl.addWidget(self._make_pg(ch))
        card.setMinimumHeight(195)
        return card

    def _make_pg(self, ch: dict, compact: bool = False) -> pg.PlotWidget:
        pg.setConfigOptions(antialias=True)
        pw = pg.PlotWidget(); pw.setBackground(C["surface"])
        for ax in ("left", "bottom"):
            pw.getAxis(ax).setPen(pg.mkPen(C["border"]))
            pw.getAxis(ax).setTextPen(pg.mkPen(C["dim"]))
        pw.showGrid(x=True, y=True, alpha=0.10)
        pw.setLabel("left", ch["label"], units=ch["unit"],
                    **{"color": C["dim"], "font-size": "10px"})
        pw.setLabel("bottom", "time (s)", **{"color": C["dim"], "font-size": "9px"})
        if not ch.get("autoscale", True):
            pw.setYRange(ch["range_min"], ch["range_max"], padding=0.02)
        if ch.get("warning_threshold"):
            pw.addItem(pg.InfiniteLine(pos=ch["warning_threshold"], angle=0,
                pen=pg.mkPen(C["warn"], width=1, style=Qt.PenStyle.DashLine)))
        if ch.get("critical_threshold"):
            pw.addItem(pg.InfiniteLine(pos=ch["critical_threshold"], angle=0,
                pen=pg.mkPen(C["red"], width=1, style=Qt.PenStyle.DashLine)))
        self._curves[ch["id"]] = pw.plot(pen=pg.mkPen(ch["plot_color"], width=2))
        if compact: pw.setFixedHeight(90)
        pw.setFrameShape(QFrame.Shape.NoFrame)
        return pw

    # ── Right sidebar ─────────────────────────────────────────────────────────

    def _build_right(self) -> QWidget:
        panel = QWidget(); panel.setFixedWidth(300)
        l = QVBoxLayout(panel); l.setContentsMargins(4, 12, 12, 0); l.setSpacing(8)

        # Burn progress
        bp = self._card("BURN PROGRESS")
        self._burn_prog = BurnProgress()
        bp.layout().addWidget(self._burn_prog)
        l.addWidget(bp)

        # Analog gauges
        gc = self._card("LIVE GAUGES")
        gr = QHBoxLayout(); gr.setSpacing(8); gr.setContentsMargins(4, 4, 4, 4)
        for ch in self.chs[:2]:
            g = AnalogGauge(label=ch["label"], unit=ch["unit"],
                            min_val=ch["range_min"], max_val=ch["range_max"],
                            warn=ch.get("warning_threshold"),
                            crit=ch.get("critical_threshold"),
                            color=ch["plot_color"])
            self._gauges[ch["id"]] = g
            gr.addWidget(g)
        gc.layout().addLayout(gr)
        l.addWidget(gc)

        # Secondary compact plots
        for ch in self.chs:
            if ch.get("plot_priority", 99) >= 3:
                sc = self._card(ch["label"].upper())
                vr = QHBoxLayout(); vr.setSpacing(4)
                vl = QLabel("—")
                vl.setStyleSheet(
                    f"color:{ch['plot_color']};font-family:Consolas,monospace;"
                    f"font-size:18px;font-weight:700;"
                )
                ul = QLabel(ch["unit"])
                ul.setStyleSheet(f"color:{C['dim']};font-size:10px;padding-top:4px;")
                vr.addWidget(vl); vr.addWidget(ul); vr.addStretch()
                sc.layout().addLayout(vr)
                self._val_labels[ch["id"]] = vl
                sc.layout().addWidget(self._make_pg(ch, compact=True))
                l.addWidget(sc)

        # Link / session info
        ic = self._card("LINK  ·  SESSION")
        ig = QGridLayout(); ig.setSpacing(3); ig.setContentsMargins(0, 0, 0, 4)
        for i, (k, attr) in enumerate([
            ("PORT",    "_lh_port"),   ("STATUS",  "_lh_status"),
            ("PACKETS", "_lh_pkts"),   ("LAST PKT","_lh_age"),
            ("CSV FILE","_lh_file"),   ("ROWS",    "_lh_rows"),
        ]):
            kl = QLabel(k); kl.setStyleSheet(f"color:{C['dim']};font-size:11px;")
            vl = QLabel("—"); vl.setStyleSheet(f"color:{C['text']};font-family:monospace;font-size:11px;")
            vl.setWordWrap(True); setattr(self, attr, vl)
            ig.addWidget(kl, i, 0); ig.addWidget(vl, i, 1)
        ic.layout().addLayout(ig)
        ex = QPushButton("⬇  EXPORT CSV")
        ex.setStyleSheet(
            f"QPushButton{{background:#0A1A0A;color:{C['green']};"
            f"border:1px solid {C['green']};border-radius:4px;"
            f"font-size:11px;font-weight:700;padding:6px;}}"
            f"QPushButton:hover{{background:#122212;}}"
        )
        ex.clicked.connect(self._export_csv)
        ic.layout().addWidget(ex)
        l.addWidget(ic)

        l.addStretch()
        return panel

    def _card(self, title: str) -> QFrame:
        card = QFrame(); card.setObjectName("card")
        il = QVBoxLayout(card); il.setContentsMargins(10, 8, 10, 8); il.setSpacing(4)
        tl = QLabel(title)
        tl.setStyleSheet(f"color:{C['dim']};font-size:10px;letter-spacing:1.5px;font-weight:600;")
        il.addWidget(tl)
        return card

    def _lbl(self, text: str) -> QLabel:
        l = QLabel(text); l.setStyleSheet(f"color:{C['dim']};font-size:11px;")
        return l

    # ── Control bar ───────────────────────────────────────────────────────────

    def _build_ctrl(self) -> QWidget:
        bar = QWidget(); bar.setFixedHeight(74)
        bar.setStyleSheet(f"background:{C['surface']};border-top:1px solid {C['border']};")
        l = QHBoxLayout(bar); l.setContentsMargins(20, 10, 20, 10); l.setSpacing(14)

        self._state_lbl = QLabel("[ SAFE ]  DISARMED")
        self._state_lbl.setStyleSheet(
            f"color:{C['dim']};font-size:13px;font-weight:600;letter-spacing:2px;"
        )
        l.addWidget(self._state_lbl); l.addStretch()

        self._safe_btn = QPushButton("SAFE")
        self._safe_btn.setFixedSize(90, 52)
        self._safe_btn.setStyleSheet(self._safe_style(False))
        self._safe_btn.clicked.connect(self._do_safe)
        self._safe_btn.setEnabled(False)
        l.addWidget(self._safe_btn)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color:{C['border']};"); l.addWidget(sep)

        self._arm_btn = QPushButton("ARM")
        self._arm_btn.setCheckable(True)
        self._arm_btn.setFixedSize(110, 52)
        self._arm_btn.setStyleSheet(self._arm_style(False))
        self._arm_btn.clicked.connect(self._on_arm_click)
        l.addWidget(self._arm_btn)

        arr = QLabel("→"); arr.setStyleSheet(f"color:{C['dim']};font-size:18px;")
        l.addWidget(arr)

        self._launch_btn = _HoldButton("LAUNCH  (hold 1.5s)", 1500, C["blue"])
        self._launch_btn.setFixedSize(210, 52)
        self._launch_btn.setEnabled(False)
        self._launch_btn.held.connect(self._do_launch)
        l.addWidget(self._launch_btn)

        self._reset_btn = QPushButton("RESET")
        self._reset_btn.setFixedSize(100, 52)
        self._reset_btn.setVisible(False)
        self._reset_btn.clicked.connect(self._do_reset)
        l.addWidget(self._reset_btn)
        return bar

    # ── Mode switching ────────────────────────────────────────────────────────

    def _refresh_ports(self):
        try:
            import serial.tools.list_ports
            for p in serial.tools.list_ports.comports():
                self._port_combo.addItem(p.device)
        except ImportError:
            pass

    def _toggle_mode(self):
        self._sim_mode = not self._sim_mode
        field_names = self.cfg["packet"]["fields"]
        use_chk     = self.cfg["packet"].get("checksum", True)
        baud        = self.cfg.get("serial", {}).get("baud", 115200)

        self.reader.stop(); time.sleep(0.15)

        if self._sim_mode:
            self.reader = SimulatedReader(field_names)
            self._sim_badge.setText("SIM MODE")
            self._sim_badge.setStyleSheet(
                f"color:{C['blue']};font-size:11px;font-weight:700;letter-spacing:1.5px;"
                f"border:1px solid {C['blue']};border-radius:3px;padding:2px 8px;"
            )
            self._mode_btn.setText("SWITCH TO LIVE")
            self._conn_dot.setStyleSheet(f"color:{C['blue']};font-size:16px;")
            self._conn_lbl.setText("SIMULATED")
            self._serial_mon.log_info("Switched to SIMULATION mode")
        else:
            port = self._port_combo.currentText()
            try:
                import serial
                self.reader = SerialReader(
                    port=port, baud=baud,
                    field_names=field_names, use_checksum=use_chk,
                )
                self._sim_badge.setText("LIVE")
                self._sim_badge.setStyleSheet(
                    f"color:{C['green']};font-size:11px;font-weight:700;letter-spacing:1.5px;"
                    f"border:1px solid {C['green']};border-radius:3px;padding:2px 8px;"
                )
                self._mode_btn.setText("SWITCH TO SIM")
                self._conn_lbl.setText(port)
                self._serial_mon.log_info(f"Switched to LIVE mode — port {port} @ {baud} baud")
            except ImportError:
                self.reader = SimulatedReader(field_names)
                self._sim_mode = True
                self._serial_mon.log_err("pyserial not installed — staying in simulation")
                QMessageBox.warning(self, "pyserial missing",
                    "pyserial not installed.\nRun: pip install pyserial\n\nStaying in simulation.")

        self.reader.start()

    # ── Export CSV ────────────────────────────────────────────────────────────

    def _export_csv(self):
        src = self.session.csv_path
        if not src or not src.exists():
            QMessageBox.warning(self, "No Data", "Nothing recorded yet.")
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", src.name, "CSV files (*.csv);;All files (*)"
        )
        if not dest:
            return
        shutil.copy2(src, dest)
        QMessageBox.information(self, "Exported",
            f"Saved to:\n{dest}\n\n{self.session.row_count:,} rows.")

    # ── State machine ─────────────────────────────────────────────────────────

    def _on_arm_click(self):
        if self._arm_btn.isChecked():
            if _ArmDialog(self).exec() == QDialog.DialogCode.Accepted:
                self.sm.arm()
                self.reader.send_command("ARM")
                self._serial_mon.log_tx("ARM")
                self._serial_mon.log_info("State: SAFE -> ARMED")
            else:
                self._arm_btn.setChecked(False)
        else:
            self._do_safe()

    def _do_safe(self):
        if self._burn_timer:
            self._burn_timer.stop()
        self.reader.send_command("SAFE")
        self._serial_mon.log_tx("SAFE")
        self._serial_mon.log_info("State -> SAFE / DISARMED")
        self.sm.safe()

    def _do_launch(self):
        if self.sm.state != State.ARMED:
            return
        self.sm.launch()
        self.reader.send_command("FIRE")
        self._serial_mon.log_tx("FIRE")
        self._serial_mon.log_info("State: ARMED -> BURN")
        if isinstance(self.reader, SimulatedReader):
            self.reader.notify_fire()
        burn_s = self.cfg["meta"].get("expected_burn_duration_s", 20.0)
        self._burn_timer = QTimer(self)
        self._burn_timer.setSingleShot(True)
        self._burn_timer.timeout.connect(
            lambda: self.sm.complete() if self.sm.state == State.BURN else None
        )
        self._burn_timer.start(int((burn_s + 3.0) * 1000))

    def _do_reset(self):
        self.sm.reset()
        self.reader.send_command("RESET")
        self._serial_mon.log_tx("RESET")
        self._serial_mon.log_info("Session reset — new CSV started")
        if isinstance(self.reader, SimulatedReader):
            self.reader.reset()
        self.session.close()
        self.session.start()

    def _on_state_change(self, frm: State, to: State):
        self.session.log_state(frm.name, to.name, "ui")
        QTimer.singleShot(0, lambda: self._apply_state(to))

    def _apply_state(self, s: State):
        safe_on = s in (State.ARMED, State.BURN)
        self._safe_btn.setEnabled(safe_on)
        self._safe_btn.setStyleSheet(self._safe_style(safe_on))
        self._safe_hdr.setStyleSheet(self._safe_style(safe_on))
        self._arm_btn.setEnabled(s in (State.SAFE, State.ARMED))
        self._arm_btn.setChecked(s == State.ARMED)
        self._arm_btn.setStyleSheet(self._arm_style(s == State.ARMED))
        self._launch_btn.setEnabled(s == State.ARMED)
        self._reset_btn.setVisible(s == State.COMPLETE)

        cfg = {
            State.SAFE:     ("[ SAFE ]  DISARMED",          C["dim"],   "", ""),
            State.ARMED:    ("[ ARMED ]  LAUNCH ENABLED",   C["amber"],
                             "SYSTEM ARMED — LAUNCH ENABLED", C["amber"]),
            State.BURN:     ("[ BURN ]  IN PROGRESS",       C["blue"],
                             "MOTOR BURN IN PROGRESS",        C["blue"]),
            State.COMPLETE: ("[ COMPLETE ]  BURN SAFE",     C["green"],
                             "BURN COMPLETE — SYSTEM SAFE",   C["green"]),
        }
        txt, col, banner_txt, banner_col = cfg[s]
        self._state_lbl.setText(txt)
        self._state_lbl.setStyleSheet(
            f"color:{col};font-size:13px;"
            f"font-weight:{'700' if s != State.SAFE else '600'};letter-spacing:2px;"
        )
        self._set_banner(banner_txt, banner_col)

    def _set_banner(self, text: str, color: str):
        if not text:
            self._banner.setFixedHeight(0); self._banner.setText("")
        else:
            self._banner.setFixedHeight(26); self._banner.setText(text)
            self._banner.setStyleSheet(
                f"font-size:11px;font-weight:700;letter-spacing:2px;color:{color};"
                f"background:rgba(0,0,0,0.4);border-bottom:1px solid {color};"
            )

    # ── Tick ──────────────────────────────────────────────────────────────────

    def _on_tick(self):
        pkts = self.reader.get_latest(200)
        self.session.ingest(pkts)
        # Drain raw lines into serial monitor
        for line in self.reader.get_raw_lines(100):
            self._serial_mon.log_rx(line)
        self._update_plots()
        self._update_gauges()
        self._update_flame()
        self._update_burn_progress()
        self._update_sidebar()

    def _update_plots(self):
        for ch in self.chs:
            cid = ch["id"]
            ts, vs = self.session.get_plot_data(cid, window_s=30.0)
            if not ts:
                continue
            self._curves[cid].setData(np.array(ts), np.array(vs))
            last = vs[-1]
            lbl  = self._val_labels.get(cid)
            if lbl:
                lbl.setText(f"{last:.1f}")
                crit = ch.get("critical_threshold")
                warn = ch.get("warning_threshold")
                sz   = "26px" if ch.get("plot_priority", 99) <= 2 else "18px"
                base = f"font-family:Consolas,monospace;font-weight:700;font-size:{sz};"
                if crit and last >= crit:    lbl.setStyleSheet(f"color:{C['red']};{base}")
                elif warn and last >= warn:  lbl.setStyleSheet(f"color:{C['warn']};{base}")
                else:                        lbl.setStyleSheet(f"color:{ch['plot_color']};{base}")

    def _update_gauges(self):
        for cid, g in self._gauges.items():
            v = self.session.get_latest_value(cid)
            if v is not None:
                g.set_value(v)

    def _update_flame(self):
        ch = next((c for c in self.chs if c["id"] == "thrust"), None)
        if not ch:
            self._flame.set_intensity(0)
            return
        v = self.session.get_latest_value("thrust")
        self._flame.set_intensity((v / ch["range_max"]) if v else 0)

    def _update_burn_progress(self):
        exp = self.cfg["meta"].get("expected_burn_duration_s", 20.0)
        if self.sm.state == State.BURN:
            self._burn_prog.set(self.sm.burn_progress, self.sm.burn_elapsed, exp)
        elif self.sm.state == State.COMPLETE:
            self._burn_prog.set(1.0, self.sm.burn_elapsed, exp)
        else:
            self._burn_prog.set(0.0, 0.0, exp)

    def _update_sidebar(self):
        age    = self.session.link_age_s()
        status = self.session.link_status()
        sc = {"NOMINAL": C["green"], "WARNING": C["warn"], "LOST": C["red"]}.get(status, C["dim"])

        self._lh_port.setText(self.reader.port_name)
        self._lh_status.setText(status)
        self._lh_status.setStyleSheet(f"color:{sc};font-family:monospace;font-size:11px;")
        self._conn_dot.setStyleSheet(f"color:{sc};font-size:16px;")
        self._conn_lbl.setStyleSheet(f"color:{sc};font-size:11px;letter-spacing:1px;")
        self._lh_pkts.setText(f"{self.session.packets_received:,}")
        self._lh_age.setText(f"{age:.2f} s")
        self._lh_age.setStyleSheet(f"color:{sc};font-family:monospace;font-size:11px;")
        rssi = self.session.last_rssi
        snr  = self.session.last_snr
        rows = self.session.row_count
        self._lh_rows.setText(f"{rows:,}")
        self._lh_rows.setStyleSheet(
            f"color:{C['green'] if rows > 0 else C['dim']};font-family:monospace;font-size:11px;"
        )
        p = self.session.csv_path
        if p:
            self._lh_file.setText(p.name)
            self._csv_status.setText(f"● {rows:,} rows")

    # ── Shortcuts ─────────────────────────────────────────────────────────────

    def _setup_shortcuts(self):
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self).activated.connect(self._do_safe)

    # ── Button styles ─────────────────────────────────────────────────────────

    @staticmethod
    def _safe_style(active: bool) -> str:
        if active:
            return (f"QPushButton{{background:#3A0A0A;color:{C['red_b']};"
                    f"border:2px solid {C['red']};border-radius:4px;"
                    f"font-size:13px;font-weight:700;letter-spacing:2px;}}"
                    f"QPushButton:hover{{background:#5A1010;}}")
        return (f"QPushButton{{background:#1A0808;color:#553030;"
                f"border:1px solid #3A1010;border-radius:4px;"
                f"font-size:13px;font-weight:700;letter-spacing:2px;}}")

    @staticmethod
    def _arm_style(armed: bool) -> str:
        if armed:
            return (f"QPushButton{{background:#3A2800;color:{C['amber']};"
                    f"border:2px solid {C['amber']};border-radius:4px;"
                    f"font-size:13px;font-weight:700;letter-spacing:2px;}}"
                    f"QPushButton:hover{{background:#4A3400;}}")
        return (f"QPushButton{{background:{C['surface2']};color:{C['amber_d']};"
                f"border:1.5px solid {C['amber_d']};border-radius:4px;"
                f"font-size:13px;font-weight:600;letter-spacing:2px;}}"
                f"QPushButton:hover{{background:#201800;border-color:{C['amber']};color:{C['amber']};}}")

    def closeEvent(self, e):
        self._tick.stop(); self.reader.stop(); self.session.close(); e.accept()


# ── Hold-to-launch button ─────────────────────────────────────────────────────

class _HoldButton(QWidget):
    held = pyqtSignal()

    def __init__(self, label="LAUNCH", hold_ms=1500, color="#4FC3F7", parent=None):
        super().__init__(parent)
        self._label = label; self._hold_ms = hold_ms; self._color = color
        self._progress = 0.0; self._pressing = False
        self._press_start: Optional[float] = None; self._enabled = False
        t = QTimer(self); t.timeout.connect(self._step); t.start(16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setEnabled(self, v: bool):
        self._enabled = v
        if not v: self._pressing = False; self._progress = 0.0
        self.update()

    def mousePressEvent(self, e):
        if self._enabled and e.button() == Qt.MouseButton.LeftButton:
            self._pressing = True; self._press_start = time.time()

    def mouseReleaseEvent(self, e):
        self._pressing = False; self._progress = 0.0; self.update()

    def _step(self):
        if not self._pressing:
            if self._progress > 0:
                self._progress = max(0, self._progress - 0.04)
                self.update()
            return
        self._progress = min(1.0, (time.time() - self._press_start) * 1000 / self._hold_ms)
        self.update()
        if self._progress >= 1.0:
            self._pressing = False; self._progress = 0.0; self.held.emit()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, r = self.width(), self.height(), 4
        if not self._enabled:
            p.setPen(QPen(QColor(C["border"]), 1)); p.setBrush(QColor(C["surface"]))
            p.drawRoundedRect(0, 0, w, h, r, r)
            p.setPen(QColor(C["dim"]))
            p.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
            fm = QFontMetrics(p.font())
            p.drawText(int((w - fm.horizontalAdvance(self._label)) / 2),
                       int(h / 2 + fm.ascent() / 2 - 2), self._label)
            return
        p.setPen(QPen(QColor(self._color).darker(200), 1.5))
        p.setBrush(QColor("#080D14")); p.drawRoundedRect(0, 0, w, h, r, r)
        if self._progress > 0:
            fc = QColor(self._color); fc.setAlpha(50)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(fc)
            p.drawRoundedRect(0, 0, int(w * self._progress), h, r, r)
        p.setPen(QPen(QColor(self._color), 1.5)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(0, 0, w, h, r, r)
        lbl = self._label if self._progress < 0.05 else f"HOLD  {int(self._progress * 100)}%"
        p.setPen(QColor(self._color)); p.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        fm = QFontMetrics(p.font())
        p.drawText(int((w - fm.horizontalAdvance(lbl)) / 2),
                   int(h / 2 + fm.ascent() / 2 - 2), lbl)


# ── ARM confirm dialog ────────────────────────────────────────────────────────

class _ArmDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Confirm ARM"); self.setModal(True)
        self.setStyleSheet(SS); self.setFixedSize(360, 210)
        l = QVBoxLayout(self); l.setContentsMargins(24, 20, 24, 20); l.setSpacing(14)
        title = QLabel("ARM SYSTEM?")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"color:{C['amber']};font-size:16px;font-weight:700;letter-spacing:3px;"
        )
        l.addWidget(title)
        msg = QLabel("Enables the LAUNCH control.\nVerify area is clear.\nESC or SAFE to disarm at any time.")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg.setStyleSheet(f"color:{C['text']};font-size:13px;")
        l.addWidget(msg)
        bl = QHBoxLayout()
        cancel = QPushButton("CANCEL")
        cancel.setDefault(True); cancel.clicked.connect(self.reject)
        confirm = QPushButton("CONFIRM ARM")
        confirm.setDefault(False); confirm.setAutoDefault(False)
        confirm.setStyleSheet(
            f"QPushButton{{background:#3A2800;color:{C['amber']};"
            f"border:2px solid {C['amber']};border-radius:4px;"
            f"padding:8px 20px;font-weight:700;}}"
            f"QPushButton:hover{{background:#4A3400;}}"
        )
        confirm.clicked.connect(self.accept)
        bl.addWidget(cancel); bl.addWidget(confirm); l.addLayout(bl)
