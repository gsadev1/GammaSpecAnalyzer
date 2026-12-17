# core/fingerprint.py
import numpy as np
from scipy.stats import pearsonr
from core.peak_analyzer import snip_bg

# The universal grid: 0 keV to 2999 keV in exactly 1 keV increments.
# All fingerprints in the JSON library will be strictly 3000-element arrays.
STANDARD_GRID = np.arange(0, 3000, 1.0)

def generate_fingerprint(energies, counts, apply_snip=True):
    """
    Transforms a raw spectrum into a standardized, normalized mathematical vector.
    """
    # 1. Strip the Compton Continuum (Net Photopeak Isolation)
    if apply_snip:
        # Assuming energies and counts are already background-subtracted if a BG file was loaded
        continuum = snip_bg(counts, energies)
        net_counts = np.maximum(counts - continuum, 0)
    else:
        net_counts = counts

    # 2. Interpolate onto the Standardized 1-keV Grid
    # left=0, right=0 ensures that if a spectrum ends at 2500 keV, the rest is padded with zeros
    interp_counts = np.interp(STANDARD_GRID, energies, net_counts, left=0, right=0)

    # 3. Vector Normalization (L2 Norm for Cosine Similarity)
    norm = np.linalg.norm(interp_counts)
    if norm > 0:
        normalized_counts = interp_counts / norm
    else:
        normalized_counts = interp_counts  # Fallback if array is completely empty

    return normalized_counts

def calculate_match_metrics(test_fingerprint, library_fingerprint):
    """
    Compares an unknown live fingerprint against a known library fingerprint.
    Returns the three statistical fit metrics.
    """
    # 1. Cosine similarity (Since both are L2 normalized, this is just the dot product)
    # Range: 0.0 (No overlap) to 1.0 (Perfect match)
    cosine_sim = np.dot(test_fingerprint, library_fingerprint)

    # 2. Pearson Correlation Coefficient (r)
    # Guard against constant/all-zero vectors to prevent NaN and ConstantInputWarning
    if np.ptp(test_fingerprint) == 0.0 or np.ptp(library_fingerprint) == 0.0:
        r_val = 0.0
    else:
        r_val, _ = pearsonr(test_fingerprint, library_fingerprint)

    # 3. Mean Squared Error (MSE)
    # Range: 0.0 (Perfect match) to positive values (Measures absolute residual distance)
    mse = np.mean((test_fingerprint - library_fingerprint) ** 2)

    return {
        'cosine_similarity': float(cosine_sim),
        'pearson_r': float(r_val),
        'mse': float(mse)
    }

def match_against_library(test_fingerprint, fingerprint_library):
    """
    Iterates through the entire loaded JSON library and returns the top matches.
    """
    results = []
    
    for lib_name, lib_data in fingerprint_library.items():
        lib_fingerprint = np.array(lib_data['spectrum_array'])
        metrics = calculate_match_metrics(test_fingerprint, lib_fingerprint)
        
        results.append({
            'name': lib_name,
            'metadata': lib_data.get('metadata', {}),
            'metrics': metrics,
            'array': lib_fingerprint
        })
        
    # Sort results primarily by highest Cosine Similarity
    results.sort(key=lambda x: x['metrics']['cosine_similarity'], reverse=True)
    
    return results