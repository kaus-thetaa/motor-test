# GSE — Static Fire Ground Station

Dark-theme PyQt6 desktop app + live GitHub Pages browser demo.  
Serial data in → live plots → CSV on disk → export with one click.

---

## Run the desktop app

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux

pip install -r requirements.txt
python main.py
```

Opens immediately in **SIM MODE** — no hardware needed.  
Press **SWITCH TO LIVE** in the header once your microcontroller is connected.

---

## Simulate without hardware

The app defaults to `SimulatedReader` which generates a full 20-second burn profile (ignition → main burn → tail-off) with realistic noise. Just run `python main.py` and arm → launch.

---

## Use with your microcontroller

1. Flash `arduino/gse_fake_sensor.ino` on any Arduino / ESP32 board
2. Set the port in `config/config.yaml` → `serial.port: "COM3"` (or leave `"AUTO"`)
3. Click **SWITCH TO LIVE** in the app header

Same packet format works with the RYLR998 when it arrives — just change the port.

---

## Export CSV

Click **⬇ EXPORT CSV** in the header or sidebar at any time.  
The file is also written live to `sessions/` — every 10 packets flushed to disk, so data survives a crash.

CSV columns: `host_time, seq, timestamp_ms, pressure, thrust, temp, rssi, snr`

---

## GitHub Pages demo

Push to GitHub, then enable Pages:  
**Settings → Pages → Source: GitHub Actions**

Live at: `https://<username>.github.io/<repo>/`

The browser demo has the same simulation, plots, gauges, flame widget, ARM → LAUNCH interlock, and CSV export (downloads to your machine).

```bash
git init
git add .
git commit -m "feat: GSE v1"
git remote add origin https://github.com/YOUR_USER/YOUR_REPO.git
git push -u origin main
```

---

## Project structure

```
gse/
├── main.py                      ← entry point
├── requirements.txt
├── arduino/
│   └── gse_fake_sensor.ino      ← flash this for hardware-in-the-loop testing
├── config/
│   └── config.yaml              ← port, channels, thresholds — edit here only
├── core/
│   ├── config_loader.py
│   ├── serial_reader.py         ← SerialReader (real) + SimulatedReader (fallback)
│   ├── session.py               ← CSV writer + plot ring buffer
│   └── state_machine.py         ← SAFE / ARMED / BURN / COMPLETE
├── gui/
│   ├── main_window.py           ← full UI: plots, sidebar, control bar
│   └── widgets.py               ← AnalogGauge, BurnProgress, FlameWidget
├── docs/
│   └── index.html               ← GitHub Pages browser demo
└── sessions/                    ← CSV files written here (gitignored)
```

---

## When real hardware arrives

| What | Where | Change |
|---|---|---|
| Serial port | `config/config.yaml` → `serial.port` | e.g. `"COM5"` or `"/dev/ttyUSB0"` |
| Sensor ranges | `config/config.yaml` → `channels[].range_max` | From datasheets |
| Thresholds | `config/config.yaml` → `warning_threshold` / `critical_threshold` | From safety review |
| Burn duration | `config/config.yaml` → `expected_burn_duration_s` | From grain design |
| Packet fields | `config/config.yaml` → `packet.fields` | Must match firmware |
