# core/geo_mapper.py
import numpy as np
import pandas as pd

def parse_track_file(filepath):
    """Parses .rctrk files and extracts lat, lon, dose rates, cps, time, accuracy, and temperature."""
    df = pd.read_csv(filepath, sep='\t', skiprows=1)
    df.columns = df.columns.str.strip()

    col_map = {c.lower(): c for c in df.columns}
    lat_col = next((col_map[c] for c in ['latitude', 'lat'] if c in col_map), None)
    lon_col = next((col_map[c] for c in ['longitude', 'lon', 'lng'] if c in col_map), None)

    if not lat_col or not lon_col:
        raise ValueError(f"Could not identify Latitude/Longitude columns in: {list(df.columns)}")

    dose_col = next((col_map[c] for c in ['doserate'] if c in col_map), None)
    cps_col = next((col_map[c] for c in ['countrate', 'cps', 'count_rate'] if c in col_map), None)
    time_col = next((col_map[c] for c in ['time', 'date', 'datetime'] if c in col_map), None)
    acc_col = next((col_map[c] for c in ['accuracy', 'acc'] if c in col_map), None)
    temp_col = next((col_map[c] for c in ['temperature', 'temp'] if c in col_map), None)

    df_track = pd.DataFrame()
    df_track['lat'] = pd.to_numeric(df[lat_col], errors='coerce')
    df_track['lon'] = pd.to_numeric(df[lon_col], errors='coerce')

    df_track['dose'] = pd.to_numeric(df[dose_col], errors='coerce') if dose_col else 0.0
    df_track['cps'] = pd.to_numeric(df[cps_col], errors='coerce') if cps_col else 0.0

    if time_col:
        df_track['time'] = pd.to_datetime(df[time_col], errors='coerce')
    else:
        df_track['time'] = pd.NaT

    df_track['accuracy'] = pd.to_numeric(df[acc_col], errors='coerce') if acc_col else 0.0
    df_track['temperature'] = pd.to_numeric(df[temp_col], errors='coerce') if temp_col else 0.0

    df_track = df_track.dropna(subset=['lat', 'lon'])
    df_track['dose'] = df_track['dose'].fillna(0.0)
    df_track['cps'] = df_track['cps'].fillna(0.0)
    df_track['accuracy'] = df_track['accuracy'].fillna(0.0)
    df_track['temperature'] = df_track['temperature'].fillna(0.0)

    if df_track.empty:
        raise ValueError("No valid GPS coordinates found in file.")
    return df_track

def compute_track_stats(df_track):
    """Computes Haversine distance, multi-day active duration, and summary telemetry metrics."""
    if df_track is None or df_track.empty:
        return {
            'distance_km': 0.0,
            'duration_sec': 0.0,
            'duration_str': '00:00:00',
            'avg_acc': 0.0,
            'avg_temp': 0.0,
            'dose_min': 0.0,
            'dose_mean': 0.0,
            'dose_max': 0.0,
            'cps_min': 0.0,
            'cps_mean': 0.0,
            'cps_max': 0.0,
        }

    lats = df_track['lat'].values
    lons = df_track['lon'].values
    if len(lats) > 1:
        R = 6371.0
        phi1, phi2 = np.radians(lats[:-1]), np.radians(lats[1:])
        dphi = np.radians(lats[1:] - lats[:-1])
        dlambda = np.radians(lons[1:] - lons[:-1])
        a = np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlambda / 2.0) ** 2
        total_dist_km = float(np.sum(R * (2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a)))))
    else:
        total_dist_km = 0.0

    total_seconds = 0.0
    if 'time' in df_track.columns and pd.api.types.is_datetime64_any_dtype(df_track['time']):
        valid_times = df_track.dropna(subset=['time'])
        if not valid_times.empty:
            for _, group in valid_times.groupby(valid_times['time'].dt.date):
                total_seconds += (group['time'].max() - group['time'].min()).total_seconds()

    hours, remainder = divmod(int(total_seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    time_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    doses = df_track['dose'].values * 10.0
    cps = df_track['cps'].values
    temps = df_track['temperature'].values if 'temperature' in df_track.columns else np.array([], dtype=float)
    accs = df_track['accuracy'].values if 'accuracy' in df_track.columns else np.array([], dtype=float)

    return {
        'distance_km': total_dist_km,
        'duration_sec': float(total_seconds),
        'duration_str': time_str,
        'avg_acc': float(np.mean(accs)) if len(accs) > 0 else 0.0,
        'avg_temp': float(np.mean(temps)) if len(temps) > 0 else 0.0,
        'dose_min': float(np.min(doses)),
        'dose_mean': float(np.mean(doses)),
        'dose_max': float(np.max(doses)),
        'cps_min': float(np.min(cps)),
        'cps_mean': float(np.mean(cps)),
        'cps_max': float(np.max(cps)),
    }
    
def compute_segment_stats(df_track, idx_a, idx_b, max_gap_sec=300.0):
    """Computes along-track distance, active duration, and trapezoidal dose between two positional indices."""
    if df_track is None or df_track.empty:
        return None

    n = len(df_track)
    i0 = max(0, min(int(idx_a), n - 1))
    i1 = max(0, min(int(idx_b), n - 1))
    start_idx, end_idx = (i0, i1) if i0 <= i1 else (i1, i0)

    seg = df_track.iloc[start_idx:end_idx + 1]
    lats = seg['lat'].values.astype(float)
    lons = seg['lon'].values.astype(float)
    doses_nsv_h = seg['dose'].values.astype(float) * 10.0

    # Along-track Haversine distance [m]
    if len(lats) > 1:
        R_m = 6371000.0
        phi1, phi2 = np.radians(lats[:-1]), np.radians(lats[1:])
        dphi = np.radians(lats[1:] - lats[:-1])
        dlambda = np.radians(lons[1:] - lons[:-1])
        a = np.clip(
            np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlambda / 2.0) ** 2,
            0.0, 1.0
        )
        track_dist_m = float(np.sum(R_m * (2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a)))))
    else:
        track_dist_m = 0.0

    # Active duration [s] & trapezoidal accumulated dose [nSv]
    has_time = False
    duration_sec = 0.0
    acc_dose_nsv = None
    skipped_gaps = 0
    t_start_str = "N/A"
    t_end_str = "N/A"

    if 'time' in seg.columns and pd.api.types.is_datetime64_any_dtype(seg['time']):
        valid_mask = seg['time'].notna().values
        if np.sum(valid_mask) >= 1:
            valid_times = seg['time'].values[valid_mask]
            t_start_str = pd.Timestamp(valid_times[0]).strftime("%H:%M:%S")
            t_end_str = pd.Timestamp(valid_times[-1]).strftime("%H:%M:%S")
            has_time = True

        if np.sum(valid_mask) >= 2:
            valid_doses = doses_nsv_h[valid_mask]
            dt = np.diff(valid_times).astype('timedelta64[ms]').astype(float) / 1000.0
            valid_step = (dt > 0.0) & (dt <= max_gap_sec)
            skipped_gaps = int(np.sum(dt > max_gap_sec))
            duration_sec = float(np.sum(dt[valid_step]))
            avg_rates = 0.5 * (valid_doses[:-1] + valid_doses[1:])
            acc_dose_nsv = float(np.sum(avg_rates[valid_step] * (dt[valid_step] / 3600.0)))
        elif has_time:
            acc_dose_nsv = 0.0

    if has_time:
        hours, remainder = divmod(int(round(duration_sec)), 3600)
        minutes, seconds = divmod(remainder, 60)
        duration_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    else:
        duration_str = "N/A"

    # Downsample drawn polyline vertices only (keeps tkintermapview panning responsive)
    step = max(1, len(lats) // 400)
    path_coords = list(zip(lats[::step], lons[::step]))
    if len(lats) > 1 and path_coords[-1] != (lats[-1], lons[-1]):
        path_coords.append((lats[-1], lons[-1]))

    return {
        'start_idx': start_idx,
        'end_idx': end_idx,
        'n_points': len(seg),
        'distance_m': track_dist_m,
        'duration_sec': duration_sec,
        'duration_str': duration_str,
        'acc_dose_nsv': acc_dose_nsv,
        'dose_mean_nsv_h': float(np.mean(doses_nsv_h)) if len(doses_nsv_h) > 0 else 0.0,
        'dose_max_nsv_h': float(np.max(doses_nsv_h)) if len(doses_nsv_h) > 0 else 0.0,
        't_start_str': t_start_str,
        't_end_str': t_end_str,
        'skipped_gaps': skipped_gaps,
        'path_coords': path_coords,
    }