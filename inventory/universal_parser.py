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

def resolve_overlapping_lines(gammas, threshold_kev=1.0):
    gammas_sorted = sorted(gammas, key=lambda x: x['Intensity_percent'], reverse=True)
    retained = []
    
    for g in gammas_sorted:
        is_overlap = any(abs(g['Energy_keV'] - r['Energy_keV']) < threshold_kev for r in retained)
        if not is_overlap:
            retained.append(g)
            
    return sorted(retained, key=lambda x: x['Energy_keV'])

def parse_discrete_gammas_from_lines(decay_lines, min_intensity_percent=0.0, min_energy_kev=0.0, resolution_kev=1.0, include_xrays=False):
    """Core parser decoupled from file I/O so it can handle chunks of a monolithic tape."""
    gammas = []
    current_styp = -1.0  
    
    i = 0
    while i < len(decay_lines) - 1:
        line1 = decay_lines[i]
        col1_1 = line1[0:11]
        col2_1 = line1[11:22]
        
        if "0.000000+0" in col1_1 or col1_1.strip() == "0.0":
            current_styp = endf_to_float(col2_1)
            i += 2  
            continue
            
        if current_styp == 0.0 or (current_styp == 9.0 and include_xrays):
            line2 = decay_lines[i+1] if (i+1) < len(decay_lines) else None
            if not line2:
                break
                
            col3_2 = line2[22:33]
            col4_2 = line2[33:44]
            
            energy_ev = endf_to_float(col1_1)
            d_energy_ev = endf_to_float(col2_1)
            yield_frac = endf_to_float(col3_2)
            d_yield_frac = endf_to_float(col4_2)
            
            intensity_pct = yield_frac * 100.0
            energy_kev = energy_ev / 1000.0
            rad_type = 'Gamma' if current_styp == 0.0 else 'X-ray'
            
            if min_energy_kev <= energy_kev <= 15000 and 0.0 < yield_frac <= 2.0: 
                if intensity_pct >= min_intensity_percent: 
                    gammas.append({
                        'Energy_keV': round(energy_kev, 3),
                        'Energy_Uncertainty_keV': round(d_energy_ev / 1000.0, 5),
                        'Intensity_percent': round(intensity_pct, 4),
                        'Uncertainty_percent': round(d_yield_frac * 100.0, 4),
                        'Type': rad_type 
                    })
                    i += 1  
        i += 1
        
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
# DATA_PATH = os.path.join(BASE_DIR, "JEFF-3.3")
# OUTPUT_CSV = os.path.join(BASE_DIR, "jeff33_parsed_data.csv")
# LIBRARY_NAME = "JEFF-3.3"

# --- ENDF/B-VII.1 Setup ---
# DATA_PATH = os.path.join(BASE_DIR, "ENDF-BVII.1")
# OUTPUT_CSV = os.path.join(BASE_DIR, "endf_gamma_data.csv")
# LIBRARY_NAME = "ENDF/B-VII.1"

# --- JENDL-5 Setup ---
# DATA_PATH = os.path.join(BASE_DIR, "JENDL-5")
# OUTPUT_CSV = os.path.join(BASE_DIR, "jendl5_gamma_data.csv")
# LIBRARY_NAME = "JENDL-5"

# --- JEFF-4.0 Setup (Monolithic Tape) ---
DATA_PATH = os.path.join(BASE_DIR, "JEFF-4.0", "Radioactive_Decay_Data_JEFF-40.txt")
OUTPUT_CSV = os.path.join(BASE_DIR, "jeff40_gamma_data.csv")
LIBRARY_NAME = "JEFF-4.0"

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