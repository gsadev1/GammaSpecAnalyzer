<p align="center">
  <img src="logo.png" alt="GammaSpecAnalyzer Logo" width="140">
</p>

<h1 align="center">GammaSpecAnalyzer</h1>

<p align="center">
  <strong>Modular Python desktop suite for real-time and offline gamma spectroscopy, live dosimetry telemetry, energy calibration, spectrum fingerprinting, and geospatial survey mapping with Radiacode&reg; detectors.</strong>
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

Full mathematical formulations, architecture notes, and worked field examples are provided in the technical documentation: [**`Documentation/Documentation_v1.pdf`**](Documentation/Documentation_v1.pdf).

---

## Planned Development Activities

- **Monte Carlo code emulator for the Linux release:** An additional emulator to integrate [**OpenMC**](https://docs.openmc.org/en/stable/) for future benchmarking and validation activities. The feature would enable the users to build a digital twin of a given experimental setup, e.g. Marinelli beakers, and to obtain custom geometric efficiency curves for improved activity calculations. 
- **Improving the full-energy peak efficiency (FEPE):** The v1.0 activity calculation features a rudimentary two-stage FEPE correlation, using K-40 and a Marinelli geometry  a more appropriate correlation would be derived to replace the existing approach.
- **Quality-of-life improvements in the UI:** More interactive features, e.g. calibration-curve preference presets will be implemented. At the moment the calibration relies on uniform weights regarding the channel-energy anchor pairs. The preference presets would deploy various weight schemes to favour low-, mid- and high-energy anchors should the user focus on one of these regions. Ultimately the user could also provide a custom ROI with a minimum and maximum energy value.

---

## Radiological Safety

Concerning field and laboratory utilization, **should the user encounter an unknown, unshielded, or unexpectedly strong radioactive source that may pose a health risk, the user must not handle, disturb, or attempt to transport the material. The person should immediately move to a safe distance from the source, minimize exposure time, keep others away from the area, and promptly inform the appropriate national radiation protection or nuclear regulatory authorities of the given country.** Considering the relationship between effective dose and stochastic health risks (such as cancer), the user is advised to refer to the technical documentation for further information.

---

## Licensing & Disclaimer

- **Source Code:** Distributed under the [**MIT License**](LICENSE).
- **Technical Specification (`Documentation/Documentation_v1.pdf`):** Licensed under [**CC BY 4.0**](https://creativecommons.org/licenses/by/4.0/). If you build upon or publish results obtained with GammaSpecAnalyzer, please credit and reference this repository.
- **Disclaimer:** Radiacode&reg; is a registered trademark of RadiaCode Ltd. (Limassol, Cyprus). GammaSpecAnalyzer is an independent project with no affiliation with, endorsement by, or support from RadiaCode Ltd. The software is provided "as is", without warranty of any kind, and is not certified for regulatory compliance or radiation-safety decision-making.

---

## AI Utilization

Google Gemini was used in some aspects of the back end of the application, e.g. USB and Bluetooth porting, function pruning, debugging as well as for the schematic figures of the technical documentation.