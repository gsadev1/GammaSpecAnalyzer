# core/units.py
""" Centralized unit conversion and formatting
Internal storage and physics calculations remain SI:
- Dose rate: µSv/h (live telemetry) and nSv/h (geo_mapper stats; raw .rctrk is µR/h)
- Dose: µSv (live telemetry / measurement control) and nSv (map segment stats)
- Temperature: °C
- Distance / GPS accuracy: km / m
- Activity: Bq
"""

VALID_SYSTEMS = ("metric", "imperial")
VALID_RAD_UNITS = ("Sv", "rem", "R")
VALID_ACTIVITY_UNITS = ("Bq", "nCi", "pCi")

# Scaling constants
_DOSE_SCALE_FROM_USV = {
    "µSv": 1.0,
    "µSv/h": 1.0,
    "nSv": 1000.0,
    "nSv/h": 1000.0,
    "µrem": 100.0,
    "µrem/h": 100.0,
    "mrem": 0.1,
    "mrem/h": 0.1,
    "µR": 100.0,
    "µR/h": 100.0,
    "mR": 0.1,
    "mR/h": 0.1,
}

# Conversion constants
_M_TO_FT = 3.280839895013123
_FT_TO_M = 0.3048
_KM_TO_MI = 0.621371192237334
_M_PER_MI = 1609.344
_BQ_PER_NCI = 37.0
_BQ_PER_PCI = 0.037


class UnitManager:
    def __init__(self, system="metric", rad_unit="Sv", activity_unit="Bq"):
        self.system = system if system in VALID_SYSTEMS else "metric"
        self.rad_unit = rad_unit if rad_unit in VALID_RAD_UNITS else "Sv"
        self.activity_unit = activity_unit if activity_unit in VALID_ACTIVITY_UNITS else "Bq"

    @property
    def is_imperial(self):
        return self.system == "imperial"

    def configure(self, system=None, rad_unit=None, activity_unit=None):
        if system in VALID_SYSTEMS:
            self.system = system
        if rad_unit in VALID_RAD_UNITS:
            self.rad_unit = rad_unit
        if activity_unit in VALID_ACTIVITY_UNITS:
            self.activity_unit = activity_unit

    def summary_str(self):
        sys_lbl = "Imperial" if self.is_imperial else "Metric"
        return f"{sys_lbl} | {self.rad_unit} | {self.activity_unit}"

    # --- Dose & Dose Rate (internal µSv / µSv/h) ---
    def telemetry_dose_rate_units(self):
        if self.rad_unit == "rem":
            return ["µrem/h", "mrem/h"]
        if self.rad_unit == "R":
            return ["µR/h", "mR/h"]
        return ["µSv/h", "nSv/h"]

    def meas_dose_units(self):
        if self.rad_unit == "rem":
            return ["µrem", "mrem"]
        if self.rad_unit == "R":
            return ["µR", "mR"]
        return ["nSv", "µSv"]

    @staticmethod
    def rate_to_dose_unit(rate_unit):
        s = str(rate_unit)
        return s[:-2] if s.endswith("/h") else s

    @staticmethod
    def dose_scale_from_usv(unit):
        return _DOSE_SCALE_FROM_USV.get(unit, 1.0)

    def usv_to_unit(self, val_usv, unit):
        return val_usv * self.dose_scale_from_usv(unit)

    def unit_to_usv(self, val, unit):
        return val / self.dose_scale_from_usv(unit)

    def format_dose_value(self, dose_usv, unit):
        val = float(self.usv_to_unit(dose_usv, unit))
        if unit == "nSv":
            return f"{val:.1f} nSv"
        if unit == "µSv":
            return f"{val:.4f} µSv"
        if unit in ("µrem", "µR"):
            return f"{val:.2f} {unit}"
        return f"{val:.5f} {unit}"

    def format_status_dose_rate(self, dose_rate_usv_h):
        val = float(dose_rate_usv_h)
        if self.rad_unit == "rem":
            return f"{val * 100.0:.2f} µrem/h"
        if self.rad_unit == "R":
            return f"{val * 100.0:.2f} µR/h"
        return f"{val:.4f} µSv/h"

    def format_status_accum_dose(self, dose_usv):
        val = float(dose_usv)
        if self.rad_unit == "rem":
            urem = val * 100.0
            if urem >= 1000.0:
                return f"{urem / 1000.0:.3f} mrem"
            return f"{urem:.1f} µrem"
        if self.rad_unit == "R":
            ur = val * 100.0
            if ur >= 1000.0:
                return f"{ur / 1000.0:.3f} mR"
            return f"{ur:.1f} µR"
        return f"{val:.3f} µSv"

    # --- Survey Track / Map Dose Rate (internal nSv/h; raw .rctrk is µR/h) ---
    def track_dose_rate_unit(self):
        if self.rad_unit == "rem":
            return "µrem/h"
        if self.rad_unit == "R":
            return "µR/h"
        return "nSv/h"

    def nsvh_to_track_dose_rate(self, val_nsv_h):
        if self.rad_unit in ("rem", "R"):
            return val_nsv_h * 0.1
        return val_nsv_h

    def rctrk_raw_to_track_dose_rate(self, raw_ur_h):
        if self.rad_unit in ("rem", "R"):
            return raw_ur_h
        return raw_ur_h * 10.0

    def track_dose_rate_to_rctrk_raw(self, val):
        if self.rad_unit in ("rem", "R"):
            return val
        return val / 10.0

    def format_segment_dose(self, acc_nsv):
        if acc_nsv is None:
            return "N/A"
        val = float(acc_nsv)
        if self.rad_unit == "rem":
            urem = val * 0.1
            return f"{urem / 1000.0:.3f} mrem" if urem >= 1000.0 else f"{urem:.2f} µrem"
        if self.rad_unit == "R":
            ur = val * 0.1
            return f"{ur / 1000.0:.3f} mR" if ur >= 1000.0 else f"{ur:.2f} µR"
        return f"{val / 1000.0:.3f} µSv" if val >= 1000.0 else f"{val:.2f} nSv"

    # --- Temperature (internal °C; scalar or NumPy array safe) ---
    def temp_unit(self):
        return "°F" if self.is_imperial else "°C"

    def temp_from_c(self, val_c):
        return (val_c * 9.0 / 5.0 + 32.0) if self.is_imperial else val_c

    def temp_to_c(self, val):
        return ((val - 32.0) * 5.0 / 9.0) if self.is_imperial else val

    def temp_min_span(self):
        return 1.8 if self.is_imperial else 1.0

    # --- Distance & GPS Accuracy (internal m / km; scalar or NumPy array safe) ---
    def acc_unit(self):
        return "ft" if self.is_imperial else "m"

    def dist_unit_long(self):
        return "mi" if self.is_imperial else "km"

    def meters_to_acc(self, val_m):
        return (val_m * _M_TO_FT) if self.is_imperial else val_m

    def acc_to_meters(self, val):
        return (val * _FT_TO_M) if self.is_imperial else val

    def km_to_dist_long(self, val_km):
        return (val_km * _KM_TO_MI) if self.is_imperial else val_km

    def format_segment_distance(self, dist_m):
        val = float(dist_m)
        if self.is_imperial:
            ft = val * _M_TO_FT
            if ft >= 5280.0:
                return f"{val / _M_PER_MI:.3f} mi"
            return f"{ft:.1f} ft"
        return f"{val / 1000.0:.3f} km" if val >= 1000.0 else f"{val:.1f} m"

    # --- Activity (internal Bq) ---
    def activity_header(self):
        return f"Activity [{self.activity_unit}]"
    
    def activity_unc_header(self):
        return f"Act. ±1σ [{self.activity_unit}]"

    def activity_from_bq(self, val_bq):
        if self.activity_unit == "nCi":
            return val_bq / _BQ_PER_NCI
        if self.activity_unit == "pCi":
            return val_bq / _BQ_PER_PCI
        return val_bq

    def activity_to_bq(self, val):
        if self.activity_unit == "nCi":
            return val * _BQ_PER_NCI
        if self.activity_unit == "pCi":
            return val * _BQ_PER_PCI
        return val

    def format_activity(self, val_bq):
        v = float(self.activity_from_bq(val_bq))
        if self.activity_unit == "nCi":
            return f"{v:.4f}"
        if self.activity_unit == "pCi":
            return f"{v:.1f}"
        return f"{v:.2f}"