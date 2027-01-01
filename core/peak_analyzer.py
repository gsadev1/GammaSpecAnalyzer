# core/peak_analyzer.py
import os
import re
import xml.etree.ElementTree as ET
import pandas as pd
import numpy as np
from scipy.signal import find_peaks, savgol_filter, peak_widths
from scipy.optimize import curve_fit

CS137_REF_ENERGY_KEV = 661.7

def _xml_local_tag(tag):
    """Strips optional XML namespace URI from an ElementTree tag."""
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ""

def _xml_find_first(elem, local_name, skip_tags=()):
    """Depth-first search for the first descendant matching local_name, skipping subtrees in skip_tags."""
    if elem is None:
        return None
    for child in elem:
        tag = _xml_local_tag(child.tag)
        if tag in skip_tags:
            continue
        if tag == local_name:
            return child
        found = _xml_find_first(child, local_name, skip_tags=skip_tags)
        if found is not None:
            return found
    return None

def _xml_find_all(elem, local_name, skip_tags=()):
    """Depth-first search returning all descendants matching local_name, skipping subtrees in skip_tags."""
    results = []
    if elem is None:
        return results
    for child in elem:
        tag = _xml_local_tag(child.tag)
        if tag in skip_tags:
            continue
        if tag == local_name:
            results.append(child)
        results.extend(_xml_find_all(child, local_name, skip_tags=skip_tags))
    return results

def _parse_iso8601_duration(text):
    """Parses an ISO-8601 duration (e.g. 'PT3600S', 'PT1H5M12.5S') or plain numeric seconds."""
    if not text:
        return None
    s = str(text).strip()
    try:
        val = float(s)
        return val if val > 0 else None
    except ValueError:
        pass

    m = re.fullmatch(
        r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?",
        s,
        re.IGNORECASE,
    )
    if not m or not any(m.groups()):
        return None
    days = float(m.group(1) or 0.0)
    hours = float(m.group(2) or 0.0)
    mins = float(m.group(3) or 0.0)
    secs = float(m.group(4) or 0.0)
    total = days * 86400.0 + hours * 3600.0 + mins * 60.0 + secs
    return total if total > 0 else None

def _decode_n42_channel_data(text, compression=None):
    """Decodes whitespace-separated N42.42 ChannelData (supporting optional CountedZeroes compression)."""
    tokens = str(text or "").strip().split()
    raw_vals = [int(round(float(tok))) for tok in tokens]
    if compression and "zero" in str(compression).lower():
        expanded = []
        i = 0
        n = len(raw_vals)
        while i < n:
            if raw_vals[i] == 0 and (i + 1) < n:
                expanded.extend([0] * max(0, raw_vals[i + 1]))
                i += 2
            else:
                expanded.append(raw_vals[i])
                i += 1
        return expanded
    return raw_vals

def _normalize_xml_detector_model(name):
    """Maps Radiacode XML device names (e.g. 'RadiaCode-110') to GSA preset labels when recognized."""
    if not name:
        return None
    clean = str(name).strip()
    low = clean.lower()
    if "103g" in low:
        return "Radiacode 103G"
    if "110" in low and ("radia" in low or "rc" in low):
        return "Radiacode 110"
    if "103" in low and ("radia" in low or "rc" in low):
        return "Radiacode 103"
    if "102" in low and ("radia" in low or "rc" in low):
        return "Radiacode 102"
    return clean

def _parse_xml_spectrum(filepath):
    """Parses Radiacode/BecqMoni (<ResultDataFile>) and ANSI N42.42 (<RadInstrumentData>) XML spectra."""
    with open(filepath, 'r', encoding='utf-8-sig', errors='ignore') as f:
        xml_text = f.read()

    root = ET.fromstring(xml_text)
    counts = []
    coeffs = []
    channel_energies = None
    accum_time_sec = None
    detector_model = None

    # --- Format 1: Radiacode / BecqMoni / InterSpec (<ResultDataFile> / <EnergySpectrum>) ---
    spec_node = _xml_find_first(root, "EnergySpectrum", skip_tags=("BackgroundEnergySpectrum",))
    if spec_node is None:
        spec_node = _xml_find_first(root, "BackgroundEnergySpectrum")

    if spec_node is not None:
        spec_data = _xml_find_first(spec_node, "Spectrum") or spec_node
        dp_nodes = _xml_find_all(spec_data, "DataPoint")
        counts = [int(round(float(dp.text.strip()))) for dp in dp_nodes if dp.text and dp.text.strip()]

        # Energy calibration coefficients (ascending order: a0, a1, a2, ...)
        cal_node = _xml_find_first(spec_node, "EnergyCalibration")
        if cal_node is None:
            cal_node = _xml_find_first(root, "EnergyCalibration", skip_tags=("BackgroundEnergySpectrum",))
        if cal_node is not None:
            coef_nodes = _xml_find_all(cal_node, "Coefficient")
            coeffs = [float(c.text.strip()) for c in coef_nodes if c.text and c.text.strip()]

        # Accumulation / measurement time [s]
        for t_tag in ("MeasurementTime", "LiveTime", "RealTime"):
            t_node = _xml_find_first(spec_node, t_tag)
            if t_node is not None and t_node.text and t_node.text.strip():
                t_val = _parse_iso8601_duration(t_node.text)
                if t_val is not None:
                    accum_time_sec = t_val
                    break

        # Detector model name
        dev_ref = _xml_find_first(root, "DeviceConfigReference", skip_tags=("BackgroundEnergySpectrum",))
        if dev_ref is not None:
            name_node = _xml_find_first(dev_ref, "Name")
            if name_node is not None and name_node.text and name_node.text.strip():
                detector_model = _normalize_xml_detector_model(name_node.text)
        if not detector_model:
            for m_tag in ("DeviceName", "DetectorName", "RadInstrumentModelName"):
                m_node = _xml_find_first(root, m_tag)
                if m_node is not None and m_node.text and m_node.text.strip():
                    detector_model = _normalize_xml_detector_model(m_node.text)
                    break

    # --- Format 2: ANSI N42.42 (<RadInstrumentData> / <ChannelData>) ---
    if not counts:
        measurements = _xml_find_all(root, "RadMeasurement")
        chosen_meas = None
        for meas in measurements:
            cls_node = _xml_find_first(meas, "MeasurementClassCode")
            cls_txt = (cls_node.text or "").strip().lower() if cls_node is not None else ""
            if _xml_find_first(meas, "ChannelData") is not None:
                if cls_txt == "foreground":
                    chosen_meas = meas
                    break
                if chosen_meas is None and cls_txt != "background":
                    chosen_meas = meas
        if chosen_meas is None and measurements:
            chosen_meas = next((m for m in measurements if _xml_find_first(m, "ChannelData") is not None), None)

        search_scope = chosen_meas if chosen_meas is not None else root
        n42_spec = _xml_find_first(search_scope, "Spectrum") or search_scope
        ch_node = _xml_find_first(n42_spec, "ChannelData")
        if ch_node is not None and ch_node.text and ch_node.text.strip():
            comp = ch_node.attrib.get("compressionCode") or ch_node.attrib.get("CompressionCode")
            counts = _decode_n42_channel_data(ch_node.text, compression=comp)

            # Resolve EnergyCalibration by reference id if present, otherwise first available
            cal_ref = n42_spec.attrib.get("energyCalibrationReference")
            cal_node = None
            if cal_ref:
                for cand in _xml_find_all(root, "EnergyCalibration"):
                    if cand.attrib.get("id") == cal_ref:
                        cal_node = cand
                        break
            if cal_node is None:
                cal_node = _xml_find_first(search_scope, "EnergyCalibration") or _xml_find_first(root, "EnergyCalibration")

            if cal_node is not None:
                cv_node = _xml_find_first(cal_node, "CoefficientValues")
                ce_node = _xml_find_first(cal_node, "ChannelEnergies")
                if cv_node is not None and cv_node.text and cv_node.text.strip():
                    coeffs = [float(tok) for tok in cv_node.text.strip().split()]
                elif ce_node is not None and ce_node.text and ce_node.text.strip():
                    channel_energies = [float(tok) for tok in ce_node.text.strip().split()]

            for t_tag in ("LiveTimeDuration", "RealTimeDuration", "MeasurementTime"):
                t_node = _xml_find_first(n42_spec, t_tag) or _xml_find_first(search_scope, t_tag)
                if t_node is not None and t_node.text and t_node.text.strip():
                    t_val = _parse_iso8601_duration(t_node.text)
                    if t_val is not None:
                        accum_time_sec = t_val
                        break

            m_node = _xml_find_first(root, "RadInstrumentModelName")
            if m_node is not None and m_node.text and m_node.text.strip():
                detector_model = _normalize_xml_detector_model(m_node.text)

    if not counts:
        raise ValueError(f"No spectrum channel counts (<DataPoint> or <ChannelData>) found in XML file: {filepath}")

    n_ch = len(counts)
    channels = np.arange(n_ch, dtype=np.int64)

    if channel_energies is not None and len(channel_energies) in (n_ch, n_ch + 1):
        energies = np.asarray(channel_energies[:n_ch], dtype=np.float64)
    elif coeffs:
        ch_f = channels.astype(np.float64)
        energies = np.zeros(n_ch, dtype=np.float64)
        for power, coef in enumerate(coeffs):
            energies += coef * (ch_f ** power)
    else:
        # Leave at 0.0 so MainWindow._apply_calibration(force=False) returns to active UI calibration
        energies = np.zeros(n_ch, dtype=np.float64)

    df = pd.DataFrame({
        "channel": channels,
        "energy": energies,
        "count": np.asarray(counts, dtype=np.int64),
    })
    meta = {
        "detector_model": detector_model,
        "accumulation_time_sec": accum_time_sec,
        "coeffs": coeffs,
    }
    return df, meta

def parse_xml_spectrum_metadata(filepath):
    """Extracts detector model, accumulation time [s], and calibration coefficients from an XML/N42 spectrum."""
    try:
        _, meta = _parse_xml_spectrum(filepath)
        return meta
    except Exception as e:
        print(f"Notice: Could not parse XML metadata from {filepath}: {e}")
        return {}

def load_spectrum_file(filepath):
    """Parses a single spectrum CSV/TXT/XML/N42 file and normalizes column names and dtypes."""
    ext = os.path.splitext(str(filepath))[1].lower()
    if ext in (".xml", ".n42"):
        df, _ = _parse_xml_spectrum(filepath)
        return df

    df = pd.read_csv(filepath, sep=None, engine='python', comment='#')

    # 1. Strip whitespace and convert to lowercase
    df.columns = df.columns.str.strip().str.lower()

    # 2. Substring normalizer: maps exactly one column each for channel, energy, and count
    new_cols = {}
    for col in df.columns:
        if 'channel' in col and 'channel' not in new_cols.values():
            new_cols[col] = 'channel'
        elif 'energy' in col and 'energy' not in new_cols.values():
            new_cols[col] = 'energy'

    # Prioritize raw count columns over count_rate / cps / rate columns
    count_col = (
        next((c for c in df.columns if c not in new_cols and 'count' in c and 'rate' not in c and 'cps' not in c), None)
        or next((c for c in df.columns if c not in new_cols and 'count' in c), None)
        or next((c for c in df.columns if c not in new_cols and ('cps' in c or 'rate' in c)), None)
    )
    if count_col is not None:
        new_cols[count_col] = 'count'

    df.rename(columns=new_cols, inplace=True)

    # 3. Cast to internal types
    return df.astype({"channel": "int64", "energy": "float64", "count": "int64"})

def parse_spectra_files(p_s, p_b):
    """Parses sample and background spectra, reliably resolving header variations."""
    return load_spectrum_file(p_s), load_spectrum_file(p_b)

def get_resolution_constant(fwhm_662_pct=8.4):
    """Returns k [keV^0.5] where FWHM(E) = k * sqrt(E), calibrated to 661.7 keV."""
    fwhm_pct = float(fwhm_662_pct) if fwhm_662_pct and fwhm_662_pct > 0 else 8.4
    return (fwhm_pct / 100.0) * np.sqrt(CS137_REF_ENERGY_KEV)

def calculate_efficiency(energies, detector_model="Radiacode 110"):
    """Computes full-energy peak efficiency epsilon(E) for the active Radiacode crystal."""
    model_name = str(detector_model or "Radiacode 110")
    if '110' in model_name:
        exp = 0.85  # 3 cm³ CsI(Tl)
    elif '103G' in model_name:
        exp = 0.95  # 1 cm³ GAGG(Ce)
    else:
        exp = 1.15  # 1 cm³ CsI(Tl) (RC 102/103)

    e_arr = np.maximum(np.asarray(energies, dtype=float), 1.0)
    return np.where(e_arr <= 60.0, 1.0, (60.0 / e_arr) ** exp)

def apply_activity(results_df, live_time_sec, detector_model="Radiacode 110"):
    """Calculates and updates 'Activity' [Bq] and 'Activity_Unc' (1-sigma statistical, [Bq]) in-place."""
    if results_df is None or results_df.empty:
        return results_df

    t = float(live_time_sec) if live_time_sec and float(live_time_sec) > 0 else 1.0
    energy = pd.to_numeric(results_df['Measured_E'], errors='coerce').fillna(1.0)
    intensity = pd.to_numeric(results_df['Intensity'], errors='coerce').fillna(100.0)
    intensity = intensity.where(intensity > 0, 100.0)
    area = pd.to_numeric(results_df['Area'], errors='coerce').fillna(0.0)

    epsilon = calculate_efficiency(energy.values, detector_model)
    denom = t * epsilon * (intensity / 100.0)
    activity = area / denom
    results_df['Activity'] = activity

    # 1-sigma statistical uncertainty: net peak area (Poisson + SNIP continuum) + library yield uncertainty (ignoring epsilon "geometry" efficiency for now)
    if 'Area_Unc' in results_df.columns:
        area_unc = pd.to_numeric(results_df['Area_Unc'], errors='coerce')
        area_unc = area_unc.fillna(np.sqrt(np.maximum(area, 0.0)))
    else:
        area_unc = np.sqrt(np.maximum(area, 0.0))

    if 'Uncertainty' in results_df.columns:
        yield_unc_pct = pd.to_numeric(results_df['Uncertainty'], errors='coerce').fillna(0.0).clip(lower=0.0)
    else:
        yield_unc_pct = pd.Series(0.0, index=results_df.index, dtype=float)

    rel_yield_unc = yield_unc_pct / intensity
    results_df['Activity_Unc'] = np.sqrt(
        (area_unc / denom) ** 2 + (activity * rel_yield_unc) ** 2
    )
    return results_df

def gaussian(x, a, mu, sigma):
    """Gaussian curve equation for peak area fitting."""
    return a * np.exp(-((x - mu) ** 2) / (2 * sigma ** 2))

def snip_bg(y, energies, fwhm_662_pct=8.4):
    """Energy-Dependent Log-Linear SNIP algorithm with Two-Pass Dynamic Smoothing."""
    k_avg = get_resolution_constant(fwhm_662_pct)

    kev_per_ch = np.gradient(energies)
    kev_per_ch[kev_per_ch <= 0] = 1.0

    # Dynamic Energy-Dependent Window Calculation
    fwhm_ch = (k_avg * np.sqrt(np.maximum(energies, 1))) / kev_per_ch
    low_e_multiplier = 1.0 + 0.8 * np.exp(-energies / 120.0)
    high_e_multiplier = 1.0 + 3.5 * (np.maximum(energies - 2000.0, 0) / 1000.0)

    snip_window = fwhm_ch * low_e_multiplier * high_e_multiplier
    m_array = np.clip(snip_window, 4, 200).astype(int)
    max_iter = np.max(m_array)

    # Two-pass dynamic Savitzky-Golay smoothing
    y_smooth_low = savgol_filter(y, window_length=5, polyorder=2)
    y_smooth_high = savgol_filter(y, window_length=15, polyorder=2)

    blend = np.clip((energies - 200.0) / 800.0, 0.0, 1.0)
    y_smooth = np.maximum(y_smooth_low * (1.0 - blend) + y_smooth_high * blend, 0)

    v = np.log(y_smooth + 1)
    n = len(v)

    # 10th-percentile edge padding to prevent artificial edge drops
    def get_edge_pad(v_arr, is_left=True):
        chunk = v_arr[:200] if is_left else v_arr[-300:]
        valid = chunk[chunk > 0.05]
        if len(valid) > 10:
            return np.percentile(valid, 10)
        return np.median(chunk) if len(chunk) > 0 else 0.0

    left_pad = get_edge_pad(v, is_left=True)
    right_pad = get_edge_pad(v, is_left=False)

    pad_len = max_iter * 2
    v_pad = np.pad(v, pad_len, mode='constant', constant_values=(left_pad, right_pad))
    m_pad = np.pad(m_array, pad_len, mode='edge')

    for p in range(1, max_iter + 1):
        valid_indices = np.where(m_pad >= p)[0]
        valid_indices = valid_indices[(valid_indices >= p) & (valid_indices < len(v_pad) - p)]
        if len(valid_indices) == 0:
            continue

        left = v_pad[valid_indices - p]
        right = v_pad[valid_indices + p]
        avg = (left + right) / 2.0

        replace_mask = v_pad[valid_indices] > avg
        v_pad[valid_indices[replace_mask]] = avg[replace_mask]

    v_final = v_pad[pad_len:pad_len + n]
    return np.exp(v_final) - 1

def compute_peaks(df_sample, df_iso, allowed_chains, tolerance_base, model="Complex (Multi-peak)", fwhm_662_pct=8.4):
    """Calculates peak finding, dynamic SNIP stripping, and tightly bounded Gaussian area."""
    energies = df_sample['energy'].values
    counts = df_sample['count'].values

    continuum = snip_bg(counts, energies, fwhm_662_pct=fwhm_662_pct)
    net_counts = np.maximum(counts - continuum, 0)

    is_all_nuclides = (allowed_chains is None)
    is_simple = (model == "Simple (Standalone)")

    if not is_all_nuclides:
        mask_iso = df_iso['Chain'].isin(allowed_chains) | df_iso['Isotope'].isin(allowed_chains)
        active_library = df_iso[mask_iso].copy()
    else:
        active_library = df_iso

    smoothed = savgol_filter(net_counts, window_length=7, polyorder=2)
    local_noise = np.sqrt(np.maximum(continuum, 1))

    indices, props = find_peaks(smoothed, distance=4, prominence=0.5)
    prominences = props['prominences']
    widths, _, _, _ = peak_widths(smoothed, indices, rel_height=0.5)

    raw_candidates = []
    chain_counts = {}

    target_triplet = [241.9, 295.2, 351.9]
    th_target = [727.3]

    is_u_search = is_all_nuclides or any('38U' in c for c in allowed_chains)
    is_th_search = is_all_nuclides or any('Th' in c for c in allowed_chains)

    k_avg = get_resolution_constant(fwhm_662_pct)
    kev_per_ch_array = np.gradient(energies)
    kev_per_ch_array[kev_per_ch_array <= 0] = 1.0

    for i, idx in enumerate(indices):
        e_m = energies[idx]
        prom = prominences[i]
        measured_width_ch = widths[i]

        kev_per_channel = kev_per_ch_array[idx]
        approx_fwhm_kev = k_avg * np.sqrt(max(e_m, 1.0))
        expected_fwhm_ch = approx_fwhm_kev / kev_per_channel
        sig = net_counts[idx] / local_noise[idx]

        # Branch-specific filter and fit parameters
        if is_simple:
            if measured_width_ch > expected_fwhm_ch * 2.0:
                continue
            if prom < max(local_noise[idx] * 4.0, net_counts[idx] * 0.15):
                continue
            default_threshold = 5.0 if e_m < 1000 else 6.0
        else:
            if measured_width_ch > expected_fwhm_ch * 4.0:
                continue
            if prom < max(local_noise[idx] * 1.5, net_counts[idx] * 0.03):
                continue
            default_threshold = 3.5 if e_m < 1000 else 6.0

        is_target_zone = is_u_search and any(abs(e_m - t) < 5.0 for t in target_triplet)
        is_th_target_zone = is_th_search and any(abs(e_m - t) < 6.0 for t in th_target)

        if not is_simple and (is_target_zone or is_th_target_zone):
            current_threshold, current_tol_base = 1.5, 4.5
        else:
            current_threshold, current_tol_base = default_threshold, tolerance_base

        if sig <= current_threshold:
            continue

        sigma_guess_chan = expected_fwhm_ch / 2.355

        if is_simple:
            local_win_start = max(0, idx - 4)
            local_win_end = min(len(energies), idx + 5)
            fit_idx = local_win_start + np.argmax(smoothed[local_win_start:local_win_end])
            left_limit = max(2, int(sigma_guess_chan * 1.0))
            right_limit = max(4, int(sigma_guess_chan * 2.2))
            sigma_bounds = (sigma_guess_chan * 0.8, sigma_guess_chan * 1.4)
            mu_shift = 1.0
        else:
            fit_idx = idx
            core_limit = max(3, int(sigma_guess_chan * 2.355 * 0.8))
            left_limit = core_limit
            right_limit = core_limit
            sigma_bounds = (sigma_guess_chan * 0.75, sigma_guess_chan * 1.25)
            mu_shift = 1.5

        start_idx = max(0, fit_idx - left_limit)
        end_idx = min(len(energies), fit_idx + right_limit + 1)

        x_fit_chan = np.arange(start_idx, end_idx)
        y_fit = net_counts[start_idx:end_idx]

        a_guess = net_counts[fit_idx]
        mu_guess_chan = float(fit_idx)

        try:
            popt, _ = curve_fit(
                gaussian,
                x_fit_chan,
                y_fit,
                p0=[a_guess, mu_guess_chan, sigma_guess_chan],
                bounds=([0, mu_guess_chan - mu_shift, sigma_bounds[0]],
                        [np.inf, mu_guess_chan + mu_shift, sigma_bounds[1]]),
                maxfev=1000,
            )
            fit_a, fit_mu_chan, fit_sigma_chan = popt
            gaussian_area = fit_a * fit_sigma_chan * np.sqrt(2 * np.pi)
            experimental_fwhm = fit_sigma_chan * 2.355 * kev_per_channel

            if is_simple and 0 <= fit_mu_chan < len(energies) - 1:
                idx_low = int(np.floor(fit_mu_chan))
                fraction = fit_mu_chan - idx_low
                e_m_final = energies[idx_low] + fraction * (energies[idx_low + 1] - energies[idx_low])
            else:
                e_m_final = energies[fit_idx]
        except Exception:
            fit_a = np.max(y_fit) if len(y_fit) > 0 else 0
            fit_mu_chan = float(fit_idx)
            fit_sigma_chan = sigma_guess_chan
            gaussian_area = np.sum(np.maximum(y_fit, 0))
            experimental_fwhm = approx_fwhm_kev
            e_m_final = energies[fit_idx]

        # 1-sigma statistical uncertainty of net peak area: sqrt(A_net + 2 * B_ROI) over +/- 2.5 sigma
        roi_half = max(2, int(np.ceil(2.5 * fit_sigma_chan)))
        roi_center = int(round(fit_mu_chan)) if 0 <= fit_mu_chan < len(continuum) else fit_idx
        roi_start = max(0, roi_center - roi_half)
        roi_end = min(len(continuum), roi_center + roi_half + 1)
        bg_roi = float(np.sum(np.maximum(continuum[roi_start:roi_end], 0.0)))
        net_area_pos = max(float(gaussian_area), 0.0)
        area_unc = float(np.sqrt(net_area_pos + 2.0 * bg_roi)) if net_area_pos > 0.0 else 0.0

        tol = current_tol_base * (1 + (e_m_final / 1000))
        if sig > 12.0:
            tol *= 3.0

        mask = (active_library['Energy_lib'] >= e_m_final - tol) & (active_library['Energy_lib'] <= e_m_final + tol)
        matches = []

        for _, row in active_library[mask].iterrows():
            lib_e = row['Energy_lib']
            intensity = row['Intensity']

            if is_all_nuclides and intensity < 1.0:
                continue
            if (
                not is_all_nuclides
                and not (any(abs(lib_e - t) < 2.0 for t in target_triplet) or any(abs(lib_e - t) < 3.0 for t in th_target))
                and intensity < 5.0
                and sig < 10.0
            ):
                continue

            expected_fwhm_kev = k_avg * np.sqrt(lib_e)
            rayleigh_ratio = experimental_fwhm / expected_fwhm_kev if expected_fwhm_kev > 0 else 0.0
            chain = row['Chain']
            chain_counts[chain] = chain_counts.get(chain, 0) + 1

            diff = abs(e_m_final - lib_e)
            score = (intensity * 10.0) / (diff + 0.1)

            matches.append({
                'Measured_E': round(e_m_final, 2),
                'Isotope': row['Isotope'],
                'Type': row.get('Type', 'Gamma'),
                'Chain': chain,
                'Lib_E': lib_e,
                'Uncertainty': row.get('Uncertainty', 0.0),
                'Intensity': intensity,
                'Diff': round(e_m_final - lib_e, 2),
                'Sigma': round(sig, 2),
                'Expected_FWHM': round(expected_fwhm_kev, 2),
                'Measured_FWHM': round(experimental_fwhm, 2),
                'Rayleigh': round(rayleigh_ratio, 3),
                'Area': round(gaussian_area, 1),
                'Area_Unc': round(area_unc, 2),
                'Amplitude': round(fit_a, 2),
                'Sigma_keV': round(fit_sigma_chan * kev_per_channel, 3),
                'Channel': int(df_sample['channel'].values[fit_idx]),
                'Score': score,
            })

        if matches:
            raw_candidates.append(matches)

    if not raw_candidates:
        return pd.DataFrame(), continuum

    final_selections = []
    for m in raw_candidates:
        if is_all_nuclides:
            sorted_matches = sorted(m, key=lambda x: x['Score'], reverse=True)
        else:
            sorted_matches = sorted(
                m,
                key=lambda x: (chain_counts.get(x['Chain'], 0), -abs(x['Diff']), x['Intensity']),
                reverse=True,
            )
        final_selections.append(sorted_matches[0])

    results_df = (
        pd.DataFrame(final_selections)
        .drop_duplicates(subset=["Measured_E", "Isotope"])
        .sort_values("Measured_E")
    )
    return results_df, continuum

U_KEY_MARKERS = (351.9, 609.3, 1120.3, 1764.5, 2204.2)
TH_KEY_MARKERS = (583.2, 911.2, 969.0, 2614.5)

def _score_chain_peaks(df, other_energies, key_markers):
    """Computes a weighted evidence score for every matched peak in a chain."""
    if df is None or df.empty:
        return 0.0, pd.Series(dtype=float)

    weights = []
    for _, row in df.iterrows():
        snr = max(float(row.get('Sigma', 0.0)), 0.0)
        s_snr = np.log1p(snr)

        diff = abs(float(row.get('Diff', 0.0)))
        exp_fwhm = float(row.get('Expected_FWHM', 20.0))
        sigma_pos = max(0.25 * exp_fwhm, 2.0)
        s_pos = np.exp(-0.5 * (diff / sigma_pos) ** 2)

        intensity = max(float(row.get('Intensity', 0.0)), 0.0)
        s_yield = np.log10(1.0 + intensity)

        rad_type = str(row.get('Type', 'Gamma')).strip().lower()
        s_type = 0.25 if rad_type == 'x-ray' else 1.0

        meas_e = float(row.get('Measured_E', 0.0))
        lib_e = float(row.get('Lib_E', 0.0))
        is_ambiguous = any(abs(meas_e - oe) <= 0.5 for oe in other_energies)

        if is_ambiguous:
            s_spec = 0.4
        elif any(abs(lib_e - m) <= 4.0 for m in key_markers):
            s_spec = 1.5
        else:
            s_spec = 1.0

        weights.append(s_snr * s_pos * s_yield * s_type * s_spec)

    w_series = pd.Series(weights, index=df.index, dtype=float)
    return float(w_series.sum()), w_series

def classify_decay_chains(u_results, th_results, prior_evidence=2.5):
    """
    Compares U-chain and Th-chain peak matches using weighted spectral evidence
    and a Bayesian prior to determine mineral type, certainty [%], and active peak table.
    """
    n_u = len(u_results) if u_results is not None else 0
    n_th = len(th_results) if th_results is not None else 0

    mae_u = float(u_results['Diff'].abs().mean()) if n_u > 0 else float('inf')
    mae_th = float(th_results['Diff'].abs().mean()) if n_th > 0 else float('inf')

    if n_u == 0 and n_th == 0:
        return {
            'decision': "Undetermined",
            'certainty': 0.0,
            'u_prob': 50.0,
            'th_prob': 50.0,
            'score_u': 0.0,
            'score_th': 0.0,
            'n_u': 0,
            'n_th': 0,
            'mae_u': mae_u,
            'mae_th': mae_th,
            'selected_df': pd.DataFrame(),
        }

    u_energies = u_results['Measured_E'].values if n_u > 0 else []
    th_energies = th_results['Measured_E'].values if n_th > 0 else []

    score_u, w_u = _score_chain_peaks(u_results, th_energies, U_KEY_MARKERS)
    score_th, w_th = _score_chain_peaks(th_results, u_energies, TH_KEY_MARKERS)

    denom = score_u + score_th + 2.0 * prior_evidence
    u_prob = 100.0 * (score_u + prior_evidence) / denom
    th_prob = 100.0 * (score_th + prior_evidence) / denom

    is_mixed = (
        score_u >= 6.0
        and score_th >= 6.0
        and (min(score_u, score_th) / max(score_u, score_th)) >= 0.35
    )

    if is_mixed:
        decision = "Mixed (U + Th)"
        certainty = max(u_prob, th_prob)
        df_u = u_results.copy()
        df_u['_ev'] = w_u
        df_th = th_results.copy()
        df_th['_ev'] = w_th
        merged = (
            pd.concat([df_u, df_th], ignore_index=True)
            .sort_values('_ev', ascending=False)
            .drop_duplicates(subset=['Measured_E'], keep='first')
            .drop(columns=['_ev'])
            .sort_values('Measured_E')
            .reset_index(drop=True)
        )
        selected_df = merged
    elif score_u > score_th or (score_u == score_th and mae_u <= mae_th):
        decision = "U-mineral"
        certainty = u_prob
        selected_df = u_results
    else:
        decision = "Th-mineral"
        certainty = th_prob
        selected_df = th_results

    return {
        'decision': decision,
        'certainty': certainty,
        'u_prob': u_prob,
        'th_prob': th_prob,
        'score_u': score_u,
        'score_th': score_th,
        'n_u': n_u,
        'n_th': n_th,
        'mae_u': mae_u,
        'mae_th': mae_th,
        'selected_df': selected_df,
    }