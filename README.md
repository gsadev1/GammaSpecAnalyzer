<p align="center">
  <img src="logo.png" alt="GammaSpecAnalyzer Logo" width="140">
</p>

<h1 align="center">GammaSpecAnalyzer</h1>

<p align="center">
  <strong>Modular Python desktop suite for real-time and offline gamma spectroscopy, live dosimetry telemetry, energy calibration, spectrum fingerprinting, and geospatial survey mapping with Radiacode&reg; detectors.</strong>
</p>

<p align="center">
  <img src="[https://img.shields.io/badge/Python-3.9%2B-blue](https://img.shields.io/badge/Python-3.9%2B-blue)" alt="Python 3.9+">
  <img src="[https://img.shields.io/badge/Code%20License-MIT-green](https://img.shields.io/badge/Code%20License-MIT-green)" alt="Code License: MIT">
  <img src="[https://img.shields.io/badge/Docs%20License-CC%20BY%204.0-lightgrey](https://img.shields.io/badge/Docs%20License-CC%20BY%204.0-lightgrey)" alt="Docs License: CC BY 4.0">
  <img src="[https://img.shields.io/badge/Hardware-Radiacode%20102%20%7C%20103%20%7C%20103G%20%7C%20110-orange](https://img.shields.io/badge/Hardware-Radiacode%20102%20%7C%20103%20%7C%20103G%20%7C%20110-orange)" alt="Radiacode Detectors">
</p>

---

## Features

- **Interactive Spectrum Analysis:** Two-pass dynamic Savitzky-Golay smoothing, energy-dependent log-linear SNIP continuum stripping, Currie detection-limit filtering, bounded Gaussian photopeak deconvolution (*Simple* and *Complex* models), apparent activity estimation, and physics-weighted Bayesian U/Th decay-chain classification.
- **Dual-Channel Hardware Acquisition:** Real-time spectrum and telemetry streaming over both **USB** (`pyusb`) and cross-platform **Bluetooth LE** (`bleak` via `radiacode >= 0.4.0`), including firmware-aware `RareData` decoding for RC-110 / FW 4.15+ battery and accumulated dose packets.
- **Live Telemetry Dashboard:** Five synchronized time-series plots tracking effective dose rate, count rate (with configurable rolling moving averages), integrated session dose, detector temperature, and battery level, with CSV/TXT export.
- **Energy Calibration Workbench:** Automated and manual anchor-point polynomial fitting (1st–4th degree), residual diagnostics bounded by $\pm 1$ channel-width envelopes, verification test points, and direct read/write of quadratic calibration constants to detector memory.
- **Spectrum Fingerprinting:** SNIP-stripped, L2-normalized template matching on a universal 1 keV energy grid (0–2999 keV) using Cosine Similarity, Pearson Correlation ($r$), and MSE, backed by a local JSON library (`data/fingerprints.json`).
- **Geospatial Survey Mapping:** Interactive visualization of `.rctrk` radiological tracks over OpenStreetMap, Esri World Imagery, and OpenTopoMap layers with dynamic colorbars, proximity snapping, and automated multi-day track statistics.
- **Multi-Library Nuclear Data & UI Themes:** Ships pre-built with **ENDF/B-VII.1**, **JEFF-3.3**, **JEFF-4.0**, and **JENDL-5** in `nuclear_libraries.json`, an ENDF-6 archive parser (`inventory/universal_parser.py`), and five selectable UI themes (*Bright*, *Dark*, *Ocean*, *Midnight*, *Forest*).

> **Supported Hardware:** Radiacode 102, 103, 103G, and 110. *(Radiacode Zero is not supported, as its EPS100 plastic scintillator is designed for dosimetry rather than gamma spectrometry.)*

---

## Installation & Quick Start

### Option 1: Standalone Windows Executable (No Python Required)
1. Download `GammaSpecAnalyzer-v1.0-win64.zip` from the [**Releases**](https://github.com/gsadev1/GammaSpecAnalyzer/releases) page.
2. Extract the archive to any folder.
3. Run `GammaSpecAnalyzer.exe`.

> **USB & Bluetooth Notes (Windows):** USB mode requires the WinUSB driver (installable via [Zadig](https://zadig.akeo.ie/)). Bluetooth LE works natively without extra drivers—ensure the detector is disconnected from the mobile app before scanning.

### Option 2: Run from Source (Windows / Linux)

**Using Conda:**
```bash
git clone https://github.com/gsadev1/GammaSpecAnalyzer.git
cd GammaSpecAnalyzer
conda create -n gammaspec python=3.11
conda activate gammaspec
pip install -r requirements.txt
python main.py
```

**Using Python `venv`:**
```bash
git clone https://github.com/gsadev1/GammaSpecAnalyzer.git
cd GammaSpecAnalyzer
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux:
# source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

*(Linux users may also need system packages `python3-tk`, `libusb-1.0-0`, and `bluez`, plus a udev rule for non-root USB access.)*

### Option 3: Compile a Standalone Executable
With the `gammaspec` environment active inside the repository root:
```bat
python -m PyInstaller --clean --noconfirm --onedir --windowed --name "GammaSpecAnalyzer" --icon "logo.ico" --add-data "logo.ico;." --add-data "logo.png;." --collect-all bleak --collect-all radiacode --collect-all tkintermapview --hidden-import "usb.backend.libusb1" main.py
```
Before launching `dist\GammaSpecAnalyzer\GammaSpecAnalyzer.exe`, copy `nuclear_libraries.json` into `dist\GammaSpecAnalyzer\` so the pre-built nuclear libraries load on startup.

---

## Nuclear Data Libraries

`nuclear_libraries.json` ships ready to use with four pre-extracted decay libraries (and individual CSV extracts are included in `inventory/`):

| Library | Lines | Recommended Use |
| :--- | :---: | :--- |
| **ENDF/B-VII.1** | 156 | General and environmental surveying (NORM) |
| **JEFF-3.3 / JEFF-4.0** | 456 | Research and detailed mineral / decay-chain analysis |
| **JENDL-5** | 127 | Technogenic isotopes and fission-product searches |

To rebuild custom extracts with different energy, resolution, or intensity thresholds, download the raw ENDF-6 archives listed in [`inventory/README.md`](inventory/README.md) and run `inventory/universal_parser.py`.

---

## Documentation

Full mathematical formulations, architecture notes, and worked field examples are provided in the technical specification: [**`Documentation/Documentation_v1.pdf`**](Documentation/Documentation_v1.pdf).

---

## Radiological Safety

If you encounter an unknown, unshielded, or unexpectedly strong radioactive source that may pose a health risk, **do not handle, disturb, or transport the material**. Move to a safe distance immediately, minimize exposure time, keep others away from the area, and notify your national radiation protection or nuclear regulatory authority.

---

## Licensing & Disclaimer

- **Source Code:** Distributed under the [**MIT License**](LICENSE).
- **Technical Specification (`Documentation/Documentation_v1.pdf`):** Licensed under [**CC BY 4.0**](https://creativecommons.org/licenses/by/4.0/). If you build upon or publish results obtained with GammaSpecAnalyzer, please credit and reference this repository.
- **Disclaimer:** Radiacode&reg; is a registered trademark of RadiaCode Ltd. (Limassol, Cyprus). GammaSpecAnalyzer is an independent project with no affiliation with, endorsement by, or support from RadiaCode Ltd. The software is provided "as is", without warranty of any kind, and is not certified for regulatory compliance or radiation-safety decision-making.