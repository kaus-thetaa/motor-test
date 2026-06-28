# Ground Station GSE — Static Fire Control
### v0.1-SIM · PyQt6 Desktop App + GitHub Pages Live Demo

> ⚠️ **SIMULATION BUILD** — No hardware wired yet. All channel values, thresholds, and burn duration are **placeholders** — confirm with electronics and mechanical departments before any real static fire.

---

## Live demo (GitHub Pages)

After pushing to GitHub and enabling Pages (see below), the browser demo runs at:
```
https://<your-username>.github.io/<repo-name>/
```
The web version is a pixel-faithful replica of the desktop app — same state machine, same plots, same ARM → LAUNCH interlock — running entirely in the browser with no server needed.

---

## Desktop app — quick start

```bash
cd thrustmit_gse

python -m venv .venv

# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

---

## Safety interlock

The control bar reads left to right:  **SAFE → ARM → LAUNCH**

| Control | Location | Interaction |
|---|---|---|
| **SAFE / ABORT** | Header (always visible) + bottom bar | Single click or `Escape` key — no confirmation, speed matters |
| **ARM** | Bottom bar | Click → confirmation modal appears. Enter key hits *Cancel* by default; must deliberately click **CONFIRM ARM** |
| **LAUNCH** | Bottom bar | Press and **hold for 1.5 seconds**. A fill bar shows progress; releasing early cancels silently |

One accidental click or keypress cannot trigger a launch at any point.

---

## What changed in this version

- **"THRUSTMIT" name removed** — header now reads "GROUND STATION · STATIC FIRE GSE"
- **SAFE button added** prominently in both header and bottom bar (left of ARM, always visible when armed/burning)
- **Bottom bar flow**: `SAFE` → `|` → `ARM` → `→` → `LAUNCH` — reads as a clear left-to-right sequence
- **Simulation extended** — burn is now 20 s with 8 s tail-off; plot window shows last 30 s
- **GitHub Pages** — `docs/index.html` is a full browser demo with Canvas plots, hold-to-launch, and live simulation

---

## Push to GitHub

```bash
# In the project root
git init
git add .
git commit -m "feat: GSE ground station v0.1-SIM"
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```

### Enable GitHub Pages

1. Go to your repo → **Settings → Pages**
2. Source: **GitHub Actions** (the workflow in `.github/workflows/deploy.yml` handles the rest)
3. Wait ~60 seconds → your site is live at `https://<your-username>.github.io/<repo-name>/`

The workflow auto-deploys on every push to `main`.

---

## Project structure

```
thrustmit_gse/
├── main.py                        ← desktop entry point
├── requirements.txt               ← PyQt6, pyqtgraph, numpy>=2.1, PyYAML
├── README.md
├── .gitignore
├── .github/
│   └── workflows/
│       └── deploy.yml             ← GitHub Pages auto-deploy
├── docs/
│   └── index.html                 ← browser demo (GitHub Pages source)
├── config/
│   └── channels.yaml              ← ALL channel config (thresholds, ranges, colors)
├── core/
│   ├── config_loader.py
│   ├── data_source.py             ← SimulatedSource (20 s burn profile)
│   ├── state_machine.py           ← DISARMED / ARMED / BURN / COMPLETE
│   └── session_logger.py
├── gui/
│   ├── main_window.py             ← layout, plots, SAFE+ARM+LAUNCH bar
│   └── widgets.py
└── sessions/                      ← auto-created; gitignored
```

---

## Placeholder values (update before real fire)

| Item | File | Action |
|---|---|---|
| `expected_burn_duration_s` | `config/channels.yaml` | From grain design |
| `range_max` for all channels | `config/channels.yaml` | From motor design + datasheets |
| Warning/critical thresholds | `config/channels.yaml` | From safety review |
| `motor_designation` | `config/channels.yaml` | Fill in motor code |
| Serial port | `config/channels.yaml` → `serial.port` | `/dev/ttyUSB0` or `COM5` etc. |

---

## Troubleshooting

**`ModuleNotFoundError: No module named 'PyQt6'`** → activate your venv first.

**Blank plots on startup** → wait 1–2 s for the simulated buffer to fill.

**Flame not visible** → it only appears during BURN (intensity = 0 at idle, by design).

**Numpy crash on Python 3.13** → run `pip install --upgrade numpy` (requires numpy ≥ 2.1).

---

*Ground Systems Division — Avionics Team*  
*Simulation build — not for use with live hardware until C++ ingest layer is integrated.*
