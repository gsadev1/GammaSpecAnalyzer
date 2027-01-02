import math
import os
import re
import pandas as pd

def endf_to_float(endf_str):
    s = endf_str.strip()
    if not s:
        return 0.0
    s = re.sub(r'(?<=\d)([+-])(?=\d)', r'E\1', s)
    try:
        return float(s)
    except ValueError:
        return 0.0

def endf_to_int(endf_str):
    s = endf_str.strip()
    if not s:
        return 0
    try:
        return int(s)
    except ValueError:
        return int(round(endf_to_float(s)))
    
def resolve_overlapping_lines(gammas, threshold_kev=1.0):
    gammas_sorted = sorted(gammas, key=lambda x: x['Intensity_percent'], reverse=True)
    retained = []
    
    for g in gammas_sorted:
        is_overlap = any(abs(g['Energy_keV'] - r['Energy_keV']) < threshold_kev for r in retained)
        if not is_overlap:
            retained.append(g)
            
    return sorted(retained, key=lambda x: x['Energy_keV'])

def parse_discrete_gammas_from_lines(decay_lines, min_intensity_percent=0.0, min_energy_kev=0.0, resolution_kev=1.0, include_xrays=False):
    """Exact ENDF-6 MF=8/MT=457 discrete radiation parser applying FD normalization."""
    gammas = []
    n_lines = len(decay_lines)
    if n_lines < 3:
        return gammas

    # 1. HEAD record: ZA, AWR, LIS, LISO, NST, NSP
    head = decay_lines[0]
    nst = endf_to_int(head[44:55])
    nsp = endf_to_int(head[55:66])
    if nst == 1 or nsp <= 0:
        return gammas
    i = 1

    # 2. LIST 1 (half-life & mean energies): T1/2, dT1/2, 0, 0, 2*NC, 0
    if i >= n_lines:
        return gammas
    n_e_vals = endf_to_int(decay_lines[i][44:55])
    i += 1 + math.ceil(n_e_vals / 6)

    # 3. LIST 2 (spin, parity, decay modes): SPI, PAR, 0, 0, 6*NDK, NDK
    if i >= n_lines:
        return gammas
    n_dk_vals = endf_to_int(decay_lines[i][44:55])
    i += 1 + math.ceil(n_dk_vals / 6)

    # 4. NSP radiation-type blocks
    for _ in range(nsp):
        if i >= n_lines:
            break
        rec = decay_lines[i]
        styp = endf_to_float(rec[11:22])
        lcon = endf_to_int(rec[22:33])
        n_norm_vals = endf_to_int(rec[44:55])
        ner = endf_to_int(rec[55:66])
        i += 1

        # Normalization record: FD, dFD, ER_av, dER_av, FC, dFC
        if i >= n_lines:
            break
        norm_line = decay_lines[i]
        fd = endf_to_float(norm_line[0:11])
        d_fd = endf_to_float(norm_line[11:22])
        if fd <= 0.0:
            fd = 1.0
        i += max(1, math.ceil(n_norm_vals / 6))

        # Discrete lines (present when LCON != 1)
        if lcon != 1:
            is_target_styp = (styp == 0.0) or (styp == 9.0 and include_xrays)
            rad_type = 'Gamma' if styp == 0.0 else 'X-ray'
            for _ in range(ner):
                if i >= n_lines:
                    break
                e_line = decay_lines[i]
                energy_ev = endf_to_float(e_line[0:11])
                d_energy_ev = endf_to_float(e_line[11:22])
                nt = endf_to_int(e_line[44:55])
                n_data_lines = max(1, math.ceil(nt / 6))

                if is_target_styp and (i + 1) < n_lines:
                    data_line = decay_lines[i + 1]
                    ri = endf_to_float(data_line[22:33])
                    d_ri = endf_to_float(data_line[33:44])

                    # Apply discrete normalization factor FD and propagate dFD via RSS
                    yield_frac = fd * ri
                    d_yield_frac = math.hypot(fd * d_ri, ri * d_fd)

                    intensity_pct = yield_frac * 100.0
                    energy_kev = energy_ev / 1000.0

                    if min_energy_kev <= energy_kev <= 15000.0 and 0.0 < yield_frac <= 2.0:
                        if intensity_pct >= min_intensity_percent:
                            gammas.append({
                                'Energy_keV': round(energy_kev, 3),
                                'Energy_Uncertainty_keV': round(d_energy_ev / 1000.0, 5),
                                'Intensity_percent': round(intensity_pct, 4),
                                'Uncertainty_percent': round(d_yield_frac * 100.0, 4),
                                'Type': rad_type,
                            })

                i += 1 + n_data_lines

        # Continuous spectrum TAB1 record (present when LCON != 0)
        if lcon != 0 and i < n_lines:
            tab_head = decay_lines[i]
            lcov = endf_to_int(tab_head[33:44])
            nr = endf_to_int(tab_head[44:55])
            np_pts = endf_to_int(tab_head[55:66])
            i += 1 + math.ceil((2 * nr) / 6) + math.ceil((2 * np_pts) / 6)
            if lcov != 0 and i < n_lines:
                cov_vals = endf_to_int(decay_lines[i][44:55])
                i += 1 + math.ceil(cov_vals / 6)

    if resolution_kev > 0:
        gammas = resolve_overlapping_lines(gammas, threshold_kev=resolution_kev)

    return gammas

def get_nuclide_from_header(filepath):
    """Helper for Directory Mode to peek into individual files."""
    try:
        with open(filepath, 'r') as f:
            for _ in range(20):
                line = f.readline()
                if not line: break
                match = re.search(r'^\s*\d{1,3}\s*-\s*([A-Za-z]{1,2})\s*-\s*(\d{1,3}[mM]?)', line[:66])
                if match:
                    return f"{match.group(1).capitalize()}{match.group(2).lower()}"
    except Exception: pass
    return None

def process_monolithic_tape(filepath, target_nuclides):
    """Reads a single massive .txt ENDF tape, mapping MAT numbers to decay lines."""
    mat_to_nuclide = {}
    mat_to_decay_lines = {}
    
    print(f"Reading monolithic tape: {os.path.basename(filepath)}...")
    with open(filepath, 'r') as f:
        for line in f:
            if len(line) < 75: continue
            
            mat = line[66:70].strip()
            mf = line[70:72].strip()
            mt = line[72:75].strip()
            
            # Extract Isotope Name from header block (MF=1, MT=451)
            if mf == '1' and mt == '451':
                if mat not in mat_to_nuclide:
                    match = re.search(r'^\s*\d{1,3}\s*-\s*([A-Za-z]{1,2})\s*-\s*(\d{1,3}[mM]?)', line[:66])
                    if match:
                        mat_to_nuclide[mat] = f"{match.group(1).capitalize()}{match.group(2).lower()}"
            
            # Extract Gamma lines (MF=8, MT=457)
            elif mf == '8' and mt == '457':
                # Only buffer lines for isotopes we actually care about to save RAM
                if mat in mat_to_nuclide and mat_to_nuclide[mat] in target_nuclides:
                    if mat not in mat_to_decay_lines:
                        mat_to_decay_lines[mat] = []
                    mat_to_decay_lines[mat].append(line)
                    
    return mat_to_nuclide, mat_to_decay_lines

def process_nuclear_libraries(jeff_csv_path, data_path, output_csv_path, source_label, 
                              hard_min_intensity=0.1, min_energy_kev=5.0, resolution_kev=1.0, include_xrays=False):
    print(f"Loading target data from {jeff_csv_path}...")
    
    try:
        df_jeff = pd.read_csv(jeff_csv_path, sep=';')
    except Exception as e:
        print(f"CRITICAL ERROR: Could not read {jeff_csv_path}. Error: {e}")
        return

    df_jeff.columns = df_jeff.columns.str.strip()
    df_jeff['Nuclide'] = df_jeff['Nuclide'].astype(str).str.strip()
    df_jeff['Category'] = df_jeff['Category'].astype(str).str.strip()

    if 'Intensity_percent' in df_jeff.columns:
        dynamic_min = df_jeff['Intensity_percent'].min()
        min_intensity_threshold = max(dynamic_min, hard_min_intensity)
    else:
        min_intensity_threshold = hard_min_intensity
    
    print(f"\n--- {source_label} Extraction ---")
    print(f"Filters Active:")
    print(f" - Pruning all lines with Intensity < {min_intensity_threshold}%")
    print(f" - Pruning all lines with Energy < {min_energy_kev} keV")
    print(f" - Resolving overlapping lines within {resolution_kev} keV")
    print(f" - Processing X-Rays: {'Yes' if include_xrays else 'No'}")
    
    target_nuclides = set(df_jeff['Nuclide'].unique())
    category_map = df_jeff.set_index('Nuclide')['Category'].to_dict()

    all_library_data = []
    clean_path = data_path.strip()

    if not os.path.exists(clean_path):
        print(f"\nCRITICAL ERROR: Path does not exist:\n--> '{clean_path}'")
        return

    # ==========================================
    # MODE 1: MONOLITHIC TAPE (Single .txt file)
    # ==========================================
    if os.path.isfile(clean_path):
        print("Detected Monolithic Tape Mode.")
        mat_to_nuclide, mat_to_decay_lines = process_monolithic_tape(clean_path, target_nuclides)
        
        for mat, lines in mat_to_decay_lines.items():
            nuclide_name = mat_to_nuclide[mat]
            gammas = parse_discrete_gammas_from_lines(
                lines, min_intensity_threshold, min_energy_kev, resolution_kev, include_xrays
            )
            for g in gammas:
                g['Nuclide'] = nuclide_name
                g['Source'] = source_label 
                g['Category'] = category_map.get(nuclide_name, 'Unknown')
                all_library_data.append(g)

    # ==========================================
    # MODE 2: DIRECTORY OF FILES (ENDF / JENDL)
    # ==========================================
    elif os.path.isdir(clean_path):
        print("Detected Directory Mode.")
        data_files = []
        for root, dirs, files in os.walk(clean_path):
            for file in files:
                ext = file.lower()
                if ext.endswith(('.endf', '.dat', '.asc')):
                    data_files.append(os.path.join(root, file))
                    
        for filepath in data_files:
            nuclide_name = get_nuclide_from_header(filepath)
            if nuclide_name and nuclide_name in target_nuclides:
                with open(filepath, 'r') as f:
                    lines = [l for l in f if len(l) >= 75 and l[70:72].strip() == '8' and l[72:75].strip() == '457']
                
                gammas = parse_discrete_gammas_from_lines(
                    lines, min_intensity_threshold, min_energy_kev, resolution_kev, include_xrays
                )
                for g in gammas:
                    g['Nuclide'] = nuclide_name
                    g['Source'] = source_label 
                    g['Category'] = category_map.get(nuclide_name, 'Unknown')
                    all_library_data.append(g)

    # Output Construction
    if all_library_data:
        df_out = pd.DataFrame(all_library_data)
        columns_order = ['Energy_keV', 'Energy_Uncertainty_keV', 'Intensity_percent', 
                         'Uncertainty_percent', 'Nuclide', 'Source', 'Type', 'Category']
        df_out = df_out[columns_order]
        df_out.to_csv(output_csv_path, sep=';', index=False)
        print(f"\nSuccess! Extracted {len(df_out)} highly relevant lines to {output_csv_path}.")
    else:
        print("\nNo matching isotopes or lines were found.")

# --- Execution ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JEFF_CSV = os.path.join(BASE_DIR, "target_nuclides.txt")

# Uncomment the desired library preset below:

# --- JEFF-3.3 Setup ---
DATA_PATH = os.path.join(BASE_DIR, "JEFF-3.3")
OUTPUT_CSV = os.path.join(BASE_DIR, "jeff33_parsed_data.csv")
LIBRARY_NAME = "JEFF-3.3"

# --- ENDF/B-VII.1 Setup ---
# DATA_PATH = os.path.join(BASE_DIR, "ENDF-BVII.1")
# OUTPUT_CSV = os.path.join(BASE_DIR, "endf_gamma_data.csv")
# LIBRARY_NAME = "ENDF/B-VII.1"

# --- JENDL-5 Setup ---
# DATA_PATH = os.path.join(BASE_DIR, "JENDL-5")
# OUTPUT_CSV = os.path.join(BASE_DIR, "jendl5_gamma_data.csv")
# LIBRARY_NAME = "JENDL-5"

# --- JEFF-4.0 Setup (Monolithic Tape) ---
#DATA_PATH = os.path.join(BASE_DIR, "JEFF-4.0", "Radioactive_Decay_Data_JEFF-40.txt")
#OUTPUT_CSV = os.path.join(BASE_DIR, "jeff40_gamma_data.csv")
#LIBRARY_NAME = "JEFF-4.0"

# --- Hardware / Spec Limits ---
ABSOLUTE_FLOOR_PERCENT = 1.0
MINIMUM_ENERGY_KEV = 8.0
DETECTOR_RESOLUTION_KEV = 0.5
INCLUDE_XRAYS = True

if __name__ == "__main__":
    process_nuclear_libraries(
        jeff_csv_path=JEFF_CSV,
        data_path=DATA_PATH,
        output_csv_path=OUTPUT_CSV,
        source_label=LIBRARY_NAME,
        hard_min_intensity=ABSOLUTE_FLOOR_PERCENT,
        min_energy_kev=MINIMUM_ENERGY_KEV,
        resolution_kev=DETECTOR_RESOLUTION_KEV,
        include_xrays=INCLUDE_XRAYS,
    )