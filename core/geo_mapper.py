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