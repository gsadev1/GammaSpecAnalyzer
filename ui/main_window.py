# ui/main_window.py
import os
import re
import sys
import json
import ctypes
import threading
import time
import queue
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import pandas as pd
from PIL import Image, ImageTk

from core.peak_analyzer import (
    load_spectrum_file,
    parse_xml_spectrum_metadata,
    compute_peaks,
    snip_bg,
    apply_activity,
    classify_decay_chains,
)
from core.geo_mapper import parse_track_file, compute_track_stats
from core.device_interface import DetectorBridge, is_radiacode_zero, UNSUPPORTED_ZERO_MSG
from core.bluetooth_scanner import scan_radiacode_devices
from core.fingerprint import generate_fingerprint, match_against_library

from core.units import UnitManager

from ui.spectrum_tab import SpectrumTab
from ui.telemetry_tab import TelemetryTab
from ui.calibration_tab import CalibrationTab
from ui.map_tab import MapTab
from ui.library_editor import LibraryEditorDialog
from ui.results_panel import ResultsPanel
from ui.fingerprint_tab import FingerprintTab
from ui.fingerprint_editor import FingerprintEditorDialog

RADIACODE_FWHM_SPECS = {
    "Radiacode 103G": 7.4,  # Keep 103G at top so longer string is evaluated first
    "Radiacode 103": 8.4,
    "Radiacode 102": 9.4,
    "Radiacode 110": 8.4,
    "Radiacode-103G": 7.4,
    "Radiacode-103": 8.4,
    "Radiacode-102": 9.4,
    "Radiacode-110": 8.4,
}

def resource_path(relative_path):
    """ Get the absolute path to a resource, works for dev and for PyInstaller """
    try:
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = os.path.abspath(".")

    return os.path.join(base_path, relative_path)

class GammaSpecApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.device_info_str = ""
        self.title("Gamma Spectroscopy Analyzer - v1.1")
        self.geometry("1400x850")
        try:
            self.state('zoomed')
        except tk.TclError:
            self.attributes('-zoomed', True)
        
        try:
            myappid = 'radiacode.gammaspecanalyzer.gui.1.1'
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
        except Exception:
            pass

        try:
            icon_path = resource_path("logo.ico")  # Point to the .ico file
            self.iconbitmap(icon_path)             # Use iconbitmap instead of iconphoto
        except Exception as e:
            print(f"Warning: Could not load logo.ico. {e}")

        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.df_sample, self.df_bg, self.df_iso = None, None, None
        self.results_df, self.continuum, self.current_track_df = None, None, None
        self.is_live_data_active = False 
        self.live_duration = 0.0
        
        self.current_peak_report = "Select an analysis or plot a track to generate report."
        self.current_track_report = "Select an analysis or plot a track to generate report."
        
        self.current_theme = "bright"
        self.is_dark_theme = False
        self.theme_colors = {"bg": "#f7fafc", "fg": "#2d3748", "card": "#ffffff", "accent": "#2b6cb0", "plot_bg": "#ffffff"}
        
        self.config_file = "gammaspec_settings.json"
        
        self.units = UnitManager()
        self.visible_peak_columns = list(ResultsPanel.PEAK_TABLE_COLUMNS)
        self._last_telemetry_packet = None
        self._last_telemetry_transport = "USB"
        
        self.fingerprint_library = {}
        self.fingerprint_file = os.path.join("data", "fingerprints.json")
        self._load_fingerprint_library()
        
        self.bridge = DetectorBridge()
        self.is_live_polling = False
        self.live_update_job = None
        
        self._live_queue = queue.Queue(maxsize=2)
        self._live_stop_event = None
        self._live_worker_thread = None
        self._live_session_id = 0
        self._live_params = {}
        
        self.last_ble_mac = ""
        self._is_connecting = False
        self._hw_meta_fetched = False
        self._last_parsed_sample_path = None
        
        # For measurement control
        self.meas_ctrl_active = False
        self.meas_ctrl_config = None
        self._meas_ui_state = None
        self.meas_save_dir = os.getcwd()
        
        self._load_nuclear_libraries()
        self._set_app_icon()
        self._setup_styles()
        self._setup_menubar()
        self._create_layout()
        self._load_settings()

    def _set_app_icon(self):
        png_path = resource_path("logo.png")
        if os.path.exists(png_path):
            try:
                img = Image.open(png_path).convert("RGBA")
                self.icon_photo = ImageTk.PhotoImage(img)
                self.iconphoto(True, self.icon_photo)
            except Exception: 
                pass

    def _setup_styles(self):
        self.style = ttk.Style()
        self.style.theme_use('clam')
        self.style.configure('.', font=('Segoe UI', 10))
        self.style.configure('Header.TLabel', font=('Segoe UI', 12, 'bold'), foreground='#1a365d')
        self.style.configure('Accent.TButton', font=('Segoe UI', 10, 'bold'), foreground='white', background='#2b6cb0')
        self.style.map('Accent.TButton', background=[('active', '#2c5282')])

    def _setup_menubar(self):
        menubar = tk.Menu(self)

        library_menu = tk.Menu(menubar, tearoff=0)
        library_menu.add_command(label="Fingerprint library", command=self._open_fingerprint_manager)
        library_menu.add_command(label="Nuclear libraries", command=self._open_library_editor)
        menubar.add_cascade(label="Library manager", menu=library_menu)

        settings_menu = tk.Menu(menubar, tearoff=0)

        themes_menu = tk.Menu(settings_menu, tearoff=0)
        themes_menu.add_command(label="Bright theme", command=lambda: self._set_theme("bright"))
        themes_menu.add_command(label="Dark theme", command=lambda: self._set_theme("dark"))
        themes_menu.add_command(label="Ocean theme", command=lambda: self._set_theme("ocean"))
        themes_menu.add_command(label="Midnight theme", command=lambda: self._set_theme("midnight"))
        themes_menu.add_command(label="Forest theme", command=lambda: self._set_theme("forest"))
        settings_menu.add_cascade(label="Themes", menu=themes_menu)

        settings_menu.add_command(label="Units", command=self._open_settings_dialog)
        settings_menu.add_command(label="Photopeak table", command=self._open_peak_columns_dialog)
        menubar.add_cascade(label="Settings", menu=settings_menu)

        self.config(menu=menubar)
        
    def _open_settings_dialog(self):
        """Opens the Settings dialog with an extensible Notebook starting on the Units tab."""
        dialog = tk.Toplevel(self)
        dialog.title("Settings")
        dialog.transient(self)
        dialog.grab_set()
        dialog.configure(bg=self.theme_colors['card'])

        container = ttk.Frame(dialog, padding=10)
        container.pack(fill=tk.BOTH, expand=True)

        sys_var = tk.StringVar(value=self.units.system)
        rad_var = tk.StringVar(value=self.units.rad_unit)
        act_var = tk.StringVar(value=self.units.activity_unit)

        def commit(close_after=False):
            self.units.configure(
                system=sys_var.get(),
                rad_unit=rad_var.get(),
                activity_unit=act_var.get(),
            )
            self.apply_unit_settings(save=True)
            if close_after:
                dialog.destroy()

        btn_row = ttk.Frame(container)
        btn_row.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        ttk.Button(btn_row, text="Cancel", command=dialog.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(btn_row, text="Apply", command=lambda: commit(close_after=False)).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(btn_row, text="OK", style='Accent.TButton', command=lambda: commit(close_after=True)).pack(side=tk.RIGHT)

        nb = ttk.Notebook(container)
        nb.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        units_tab = ttk.Frame(nb, padding=12)
        nb.add(units_tab, text=" Units ")

        # 1. General unit system
        sys_box = ttk.LabelFrame(units_tab, text=" Unit System (Temperature & Distance) ", padding=8)
        sys_box.pack(fill=tk.X, pady=(0, 8))
        ttk.Radiobutton(sys_box, text="Metric (°C, m / km)", variable=sys_var, value="metric").pack(anchor='w', pady=2)
        ttk.Radiobutton(sys_box, text="Imperial (°F, ft / mi)", variable=sys_var, value="imperial").pack(anchor='w', pady=2)

        # 2. Radiation / Dose units separately
        rad_box = ttk.LabelFrame(units_tab, text=" Radiation & Dose Units ", padding=8)
        rad_box.pack(fill=tk.X, pady=(0, 8))
        rad_row = ttk.Frame(rad_box)
        rad_row.pack(fill=tk.X)
        ttk.Radiobutton(rad_row, text="Sv (µSv / nSv)", variable=rad_var, value="Sv").pack(side=tk.LEFT, padx=(0, 14))
        ttk.Radiobutton(rad_row, text="rem (µrem / mrem)", variable=rad_var, value="rem").pack(side=tk.LEFT, padx=(0, 14))
        ttk.Radiobutton(rad_row, text="R (µR / mR)", variable=rad_var, value="R").pack(side=tk.LEFT)

        # 3. Activity units separately
        act_box = ttk.LabelFrame(units_tab, text=" Activity Units (Photopeak Table) ", padding=8)
        act_box.pack(fill=tk.X, pady=(0, 8))
        act_row = ttk.Frame(act_box)
        act_row.pack(fill=tk.X)
        ttk.Radiobutton(act_row, text="Bq", variable=act_var, value="Bq").pack(side=tk.LEFT, padx=(0, 20))
        ttk.Radiobutton(act_row, text="nCi", variable=act_var, value="nCi").pack(side=tk.LEFT, padx=(0, 20))
        ttk.Radiobutton(act_row, text="pCi", variable=act_var, value="pCi").pack(side=tk.LEFT)

        ttk.Label(
            units_tab,
            text="Note: Energy [keV] and count rate [cps] remain universal.\nExported CSV/TXT files use the active units.",
            font=('Segoe UI', 8, 'italic'),
            justify=tk.LEFT,
        ).pack(anchor='w', pady=(4, 0))

        dialog.update_idletasks()
        req_w = max(460, dialog.winfo_reqwidth() + 24)
        req_h = dialog.winfo_reqheight() + 16
        dialog.geometry(f"{req_w}x{req_h}")
        dialog.minsize(req_w, req_h)
        
    def _open_peak_columns_dialog(self):
        """Opens a popup allowing the user to choose which Identified Photopeaks columns are shown."""
        dialog = tk.Toplevel(self)
        dialog.title("Photopeak Table Columns")
        dialog.transient(self)
        dialog.grab_set()
        dialog.configure(bg=self.theme_colors['card'])

        container = ttk.Frame(dialog, padding=12)
        container.pack(fill=tk.BOTH, expand=True)

        headings = self.results_panel.get_peak_column_headings()
        current_visible = set(self.results_panel.get_visible_peak_columns())
        col_vars = {
            col: tk.BooleanVar(value=(col in current_visible))
            for col in ResultsPanel.PEAK_TABLE_COLUMNS
        }

        def select_all():
            for var in col_vars.values():
                var.set(True)

        def commit(close_after=False):
            chosen = [col for col in ResultsPanel.PEAK_TABLE_COLUMNS if col_vars[col].get()]
            if not chosen:
                messagebox.showwarning(
                    "Selection Required",
                    "Please select at least one column to display.",
                    parent=dialog,
                )
                return
            self.visible_peak_columns = chosen
            self.results_panel.apply_peak_columns()
            self._save_settings()
            if close_after:
                dialog.destroy()

        # Pack bottom button bar first so it is never clipped on high-DPI displays
        btn_row = ttk.Frame(container)
        btn_row.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        ttk.Button(btn_row, text="Select all", command=select_all).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Cancel", command=dialog.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(btn_row, text="Apply", command=lambda: commit(close_after=False)).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(btn_row, text="OK", style='Accent.TButton', command=lambda: commit(close_after=True)).pack(side=tk.RIGHT)

        box = ttk.LabelFrame(container, text=" Visible Columns (Identified Photopeaks) ", padding=10)
        box.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        cols_list = ResultsPanel.PEAK_TABLE_COLUMNS
        split_idx = (len(cols_list) + 1) // 2
        for idx, col in enumerate(cols_list):
            r = idx if idx < split_idx else idx - split_idx
            c = 0 if idx < split_idx else 1
            ttk.Checkbutton(box, text=headings[col], variable=col_vars[col]).grid(
                row=r, column=c, sticky='w', padx=(4, 18), pady=3
            )

        ttk.Label(
            container,
            text="Note: Selected columns apply to both the displayed table and exported CSV/TXT files.",
            font=('Segoe UI', 8, 'italic'),
            justify=tk.LEFT,
        ).pack(side=tk.TOP, anchor='w', pady=(8, 0))

        dialog.update_idletasks()
        req_w = max(390, dialog.winfo_reqwidth() + 24)
        req_h = dialog.winfo_reqheight() + 16
        dialog.geometry(f"{req_w}x{req_h}")
        dialog.minsize(req_w, req_h)

    def _refresh_hardware_status_banner(self):
        """Re-formats the live hardware status banner across two lines using active UnitManager settings."""
        telemetry = self._last_telemetry_packet
        if not telemetry or not self.bridge.is_connected:
            return
        transport = self._last_telemetry_transport or self.bridge.connection_type or "USB"
        status_color = "#1E90FF" if transport == "Bluetooth" else "green"

        d_err = telemetry.get('dose_rate_err_pct')
        c_err = telemetry.get('cps_err_pct')
        d_err_str = f" (±{d_err:.1f}%)" if d_err is not None else ""
        c_err_str = f" (±{c_err:.1f}%)" if c_err is not None else ""

        line1 = [
            f"Status: Online ({transport})",
            f"Dose rate: {self.units.format_status_dose_rate(telemetry['dose_rate'])}{d_err_str}",
            f"Count rate: {telemetry['cps']:.1f} cps{c_err_str}",
        ]

        line2 = []
        if telemetry.get('temperature') is not None:
            t_disp = self.units.temp_from_c(float(telemetry['temperature']))
            line2.append(f"Temp: {t_disp:.1f} {self.units.temp_unit()}")
        if telemetry.get('battery') is not None:
            usb_tag = " (USB)" if (telemetry.get('usb_power') or transport == "USB") else ""
            line2.append(f"Batt: {telemetry['battery']:.0f}%{usb_tag}")
        if telemetry.get('accumulated_dose') is not None:
            line2.append(f"Dose: {self.units.format_status_accum_dose(telemetry['accumulated_dose'])}")

        banner_text = " | ".join(line1)
        if line2:
            banner_text += "\n" + " | ".join(line2)

        self.conn_status_var.set(banner_text)
        self.status_label.config(foreground=status_color)

    def apply_unit_settings(self, save=True):
        """Propagates active unit preferences across all tabs, banners, and reports."""
        if hasattr(self, 'telemetry_tab') and hasattr(self.telemetry_tab, 'apply_units'):
            self.telemetry_tab.apply_units()
        if hasattr(self, 'map_tab') and hasattr(self.map_tab, 'apply_units'):
            self.map_tab.apply_units()
        if hasattr(self, 'results_panel') and hasattr(self.results_panel, 'apply_units'):
            self.results_panel.apply_units()

        if self.current_track_df is not None and not self.current_track_df.empty:
            self.update_track_report()

        self._refresh_hardware_status_banner()

        if self.meas_ctrl_active and self.meas_ctrl_config is not None:
            elapsed_sec = float(getattr(self, 'live_duration', 0.0) or 0.0)
            session_dose_usv = float(getattr(self.telemetry_tab, '_session_dose_usv', 0.0) or 0.0)
            total_counts = (
                int(self.df_sample['count'].sum())
                if self.df_sample is not None and not self.df_sample.empty
                else 0
            )
            self._update_measurement_progress_ui(elapsed_sec, session_dose_usv, total_counts, spinning=True)

        if save:
            self._save_settings()

    def _load_nuclear_libraries(self):
        self.lib_file = "nuclear_libraries.json"
        self.libraries = {}
        if os.path.exists(self.lib_file):
            try:
                with open(self.lib_file, 'r') as f:
                    self.libraries = json.load(f)
            except Exception: pass
            
        if not self.libraries:
            legacy_path = "Inventory/master_inv.csv"
            if os.path.exists(legacy_path):
                try:
                    sep = ';' if ';' in open(legacy_path, 'r', encoding='utf-8').read() else ','
                    df = pd.read_csv(legacy_path, sep=sep)
                    df.columns = df.columns.str.strip()
                    
                    rename_map = {
                        'Nuclide': 'Isotope', 'Category': 'Chain', 
                        'Intensity_percent': 'Intensity', 'Energy_keV': 'Energy_lib',
                        'Uncertainty_percent': 'Uncertainty', 'Unc': 'Uncertainty'
                    }
                    df = df.rename(columns=rename_map)
                    
                    if 'Uncertainty' not in df.columns: df['Uncertainty'] = 0.0
                    if 'Type' not in df.columns: df['Type'] = 'gamma'
                    
                    df['Intensity'] = pd.to_numeric(df['Intensity'], errors='coerce')
                    df['Energy_lib'] = pd.to_numeric(df['Energy_lib'], errors='coerce')
                    df['Uncertainty'] = pd.to_numeric(df['Uncertainty'], errors='coerce').fillna(0.0)
                    df = df.dropna(subset=['Isotope', 'Energy_lib'])
                    
                    self.libraries["JEFF-3.3"] = df.to_dict('records')
                    self._save_libraries_file()
                except Exception: pass
                
        if not self.libraries:
            self.libraries["Empty Default"] = []
            
    def _save_libraries_file(self):
        try:
            with open(self.lib_file, "w") as f:
                json.dump(self.libraries, f, indent=4)
        except Exception as e:
            print(f"Failed saving library: {e}")

    def update_library_dropdown(self):
        keys = list(self.libraries.keys())
        self.lib_cb.config(values=keys)
        if self.lib_var.get() not in keys:
            self.lib_var.set(keys[0] if keys else "")

    def _open_library_editor(self):
        LibraryEditorDialog(self, self)
        
    def _get_current_library_name(self):
        """Universally resolves the active nuclear library name without returning 'UNKNOWN'."""
        for var_name in ['library_var', 'lib_var', 'selected_lib_var']:
            var_obj = getattr(self, var_name, None)
            if var_obj is not None and hasattr(var_obj, 'get'):
                val = var_obj.get().strip()
                if val and val != "UNKNOWN":
                    return val

        for attr_name in ['active_library', 'current_library', 'selected_library']:
            val = getattr(self, attr_name, None)
            if isinstance(val, str) and val.strip() and val.strip() != "UNKNOWN":
                return val.strip()

        return "JEFF-3.3"
    
    def _load_fingerprint_library(self):
        """Loads the saved fingerprints from disk."""
        os.makedirs(os.path.dirname(self.fingerprint_file), exist_ok=True)
        if os.path.exists(self.fingerprint_file):
            try:
                with open(self.fingerprint_file, 'r') as f:
                    self.fingerprint_library = json.load(f)
            except Exception as e:
                print(f"Error loading fingerprint library: {e}")
                self.fingerprint_library = {}
    
    def _generate_master_plot_title(self):
        model_attr = getattr(self, 'detector_model', "Radiacode 110")
        current_model = model_attr.get() if hasattr(model_attr, 'get') else str(model_attr)
        lib_name = self._get_current_library_name()
        fwhm_val = self.fwhm_var.get()
        return f"Gamma spectroscopy with {current_model} | Lib: {lib_name} | FWHM: {fwhm_val} %"

    def _create_layout(self):
        main_paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        left_frame = ttk.Frame(main_paned, width=450, padding=10)
        main_paned.add(left_frame, weight=1)

        file_box = ttk.LabelFrame(left_frame, text=" Input files ", padding=10)
        file_box.pack(fill=tk.X, pady=5)

        self.path_sample = self._create_file_row(file_box, "Sample spectrum:", self._browse_sample)
        self.path_bg = self._create_file_row(file_box, "Background spectrum:", self._browse_bg, clear_command=self._clear_bg)
        self.path_track = self._create_file_row(file_box, "Geographic track:", self._browse_track)
        
        lib_frame = ttk.Frame(file_box)
        lib_frame.pack(fill=tk.X, pady=3)
        ttk.Label(lib_frame, text="Nuclear library:", width=22, anchor='w').pack(side=tk.LEFT)
        self.lib_var = tk.StringVar()
        self.lib_cb = ttk.Combobox(lib_frame, textvariable=self.lib_var, state="readonly", width=25)
        self.lib_cb.pack(side=tk.LEFT, padx=5)

        self.update_library_dropdown()
        if "JEFF-3.3" in self.libraries:
            self.lib_var.set("JEFF-3.3")

        hw_box = ttk.LabelFrame(left_frame, text=" Hardware Interface ", padding=10)
        hw_box.pack(fill=tk.X, pady=5)

        self.conn_status_var = tk.StringVar(value="Status: Offline")
        self.status_label = ttk.Label(
            hw_box,
            textvariable=self.conn_status_var,
            foreground="red",
            font=('', 10, 'bold'),
            justify=tk.LEFT,
        )
        self.status_label.pack(side=tk.TOP, anchor='w', pady=(0, 5))

        conn_row = ttk.Frame(hw_box)
        conn_row.pack(fill=tk.X, pady=(0, 4))

        self.usb_btn = ttk.Button(conn_row, text="Connect USB", command=self._connect_usb)
        self.usb_btn.pack(side=tk.LEFT, padx=2)
        self.bt_btn = ttk.Button(conn_row, text="Connect Bluetooth", command=self._connect_bluetooth)
        self.bt_btn.pack(side=tk.LEFT, padx=2)
        self.disconnect_btn = ttk.Button(conn_row, text="Disconnect", command=self._disconnect_hardware, state=tk.DISABLED)
        self.disconnect_btn.pack(side=tk.LEFT, padx=2)

        ctrl_row = ttk.Frame(hw_box)
        ctrl_row.pack(fill=tk.X)

        self.live_btn = ttk.Button(ctrl_row, text="Start Live View", command=self._toggle_live_view, state=tk.DISABLED)
        self.live_btn.pack(side=tk.LEFT, padx=2)
        self.reset_spec_btn = ttk.Button(ctrl_row, text="Reset Spectrum", command=self._reset_live_spectrum, state=tk.DISABLED)
        self.reset_spec_btn.pack(side=tk.LEFT, padx=2)
        self.live_peaks_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(ctrl_row, text="Live Peak Eval", variable=self.live_peaks_var).pack(side=tk.LEFT, padx=5)
        
        meas_row = ttk.Frame(hw_box)
        meas_row.pack(fill=tk.X, pady=(4, 0))
        self.meas_ctrl_btn = ttk.Button(
            meas_row,
            text="Measurement control",
            command=self._open_measurement_control,
            state=tk.DISABLED,
        )
        self.meas_ctrl_btn.pack(side=tk.LEFT, padx=2)
        
        self.stop_meas_btn = ttk.Button(
            meas_row,
            text="Stop measurement",
            command=self._stop_controlled_measurement,
            state=tk.DISABLED,
        )
        self.stop_meas_btn.pack(side=tk.LEFT, padx=4)

        opt_box = ttk.LabelFrame(left_frame, text=" Configuration & Constraints ", padding=10)
        opt_box.pack(fill=tk.X, pady=5)

        ttk.Label(opt_box, text="ROI of nuclides:").grid(row=0, column=0, sticky='w', pady=2)
        self.chain_var = tk.StringVar(value="U-Chains Only")
        ttk.Combobox(opt_box, textvariable=self.chain_var, state="readonly", values=["All Chains", "U-Chains Only", "Th-Chain Only", "All Nuclides"]).grid(row=0, column=1, sticky='ew', pady=2, padx=5)

        ttk.Label(opt_box, text="Base Tolerance [keV]:").grid(row=1, column=0, sticky='w', pady=2)
        self.tol_var = tk.DoubleVar(value=2.8)
        ttk.Entry(opt_box, textvariable=self.tol_var, width=10).grid(row=1, column=1, sticky='w', pady=2, padx=5)

        ttk.Label(opt_box, text="Detector FWHM [%]:").grid(row=2, column=0, sticky='w', pady=2)
        self.fwhm_var = tk.DoubleVar(value=8.4)
        ttk.Entry(opt_box, textvariable=self.fwhm_var, width=10).grid(row=2, column=1, sticky='w', pady=2, padx=5)

        ttk.Label(opt_box, text="Physics model:").grid(row=3, column=0, sticky='w', pady=2)
        self.model_var = tk.StringVar(value="Complex (Multi-peak)")
        ttk.Combobox(opt_box, textvariable=self.model_var, state="readonly", values=["Complex (Multi-peak)", "Simple (Standalone)"]).grid(row=3, column=1, sticky='ew', pady=2, padx=5)

        ttk.Label(opt_box, text="Measurement time [s]:").grid(row=4, column=0, sticky='w', pady=2)
        self.time_var = tk.DoubleVar(value=1.0)
        ttk.Entry(opt_box, textvariable=self.time_var, width=10).grid(row=4, column=1, sticky='w', pady=2, padx=5)

        self.include_xrays_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt_box, text="Include X-ray lines", variable=self.include_xrays_var).grid(row=5, column=0, columnspan=2, sticky='w', pady=2)

        self.model_combo_var = tk.StringVar(value="Radiacode 110")
        ttk.Label(opt_box, text="Model Preset:").grid(row=6, column=0, sticky='w', pady=2)
        self.model_preset_combo = ttk.Combobox(
            opt_box,
            textvariable=self.model_combo_var,
            values=["Radiacode 102", "Radiacode 103", "Radiacode 103G", "Radiacode 110"],
            state="readonly",
            width=14,
        )
        self.model_preset_combo.grid(row=6, column=1, sticky='ew', padx=5, pady=2)
        self.model_preset_combo.bind(
            "<<ComboboxSelected>>",
            lambda e: self.apply_model_fwhm_preset(self.model_combo_var.get(), is_offline_manual=True),
        )

        btn_frame = ttk.Frame(left_frame, padding=5)
        btn_frame.pack(fill=tk.X, pady=5)
        
        ttk.Button(btn_frame, text="Run peak analysis", style='Accent.TButton', command=self._run_analysis).pack(side=tk.LEFT, padx=2)
        self.cal_btn = ttk.Button(btn_frame, text="Calibration curve", style='Accent.TButton', command=lambda: self.cal_tab.plot_calibration_curve(), state=tk.DISABLED)
        self.cal_btn.pack(side=tk.LEFT, padx=2)
        self.new_cal_btn = ttk.Button(btn_frame, text="New calibration", style='Accent.TButton', command=lambda: self.cal_tab.run_new_calibration(), state=tk.DISABLED)
        self.new_cal_btn.pack(side=tk.LEFT, padx=2)
        self.fingerprint_btn = ttk.Button(btn_frame, text="Fingerprint", command=self._run_fingerprint, state=tk.DISABLED)
        self.fingerprint_btn.pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="Plot track", style='Accent.TButton', command=self._run_track_analysis).pack(side=tk.LEFT, padx=2)

        self.results_panel = ResultsPanel(left_frame, controller=self)
        self.results_panel.pack(fill=tk.BOTH, expand=True, pady=5)

        right_frame = ttk.Frame(main_paned, padding=5)
        main_paned.add(right_frame, weight=3)

        self.notebook = ttk.Notebook(right_frame)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self.spectrum_tab = SpectrumTab(self.notebook, controller=self)
        self.notebook.add(self.spectrum_tab, text=" Interactive Spectrum ")

        self.telemetry_tab = TelemetryTab(self.notebook, controller=self)
        self.notebook.add(self.telemetry_tab, text=" Live Telemetry ")

        self.cal_tab = CalibrationTab(self.notebook, controller=self)
        self.notebook.add(self.cal_tab, text=" Calibration Curve ")
        
        self.fingerprint_tab = FingerprintTab(self.notebook, self)
        self.notebook.add(self.fingerprint_tab, text="Fingerprint")

        self.map_tab = MapTab(self.notebook, controller=self)
        self.notebook.add(self.map_tab, text=" Interactive Survey Map ")
        
    def _apply_calibration(self, df, force=True):
        """Applies UI calibration coefficients to a dataframe.
        When force=False (offline CSVs), preserves any existing valid energy column."""
        if df is None or df.empty:
            return df

        if not force and 'energy' in df.columns:
            e_vals = pd.to_numeric(df['energy'], errors='coerce')
            if e_vals.notna().all() and (e_vals != 0.0).any():
                return df

        try:
            a = float(self.cal_tab.cal_a_var.get())
            b = float(self.cal_tab.cal_b_var.get())
            c = float(self.cal_tab.cal_c_var.get())

            # If UI is set to default (0, 1, 0), don't wipe out existing CSV energy data
            if a == 0.0 and b == 1.0 and c == 0.0:
                if 'energy' not in df.columns or (df['energy'] == 0.0).all():
                    df['energy'] = df['channel'].astype(float)
            else:
                df['energy'] = c + (b * df['channel']) + (a * (df['channel'] ** 2))
        except Exception:
            pass
        return df

    def _on_hardware_connected(self, transport_label, info, cal):
        """Shared UI and calibration sync after either USB or Bluetooth connects."""
        self._is_connecting = False
        self._hw_meta_fetched = False
        self._latched_usb_model = None

        status_color = "#1E90FF" if transport_label == "Bluetooth" else "green"
        self.conn_status_var.set(f"Status: Online ({transport_label})")
        self.status_label.config(foreground=status_color)
        self.usb_btn.config(state=tk.DISABLED)
        self.bt_btn.config(state=tk.DISABLED)
        self.disconnect_btn.config(state=tk.NORMAL)
        self.live_btn.config(state=tk.NORMAL)
        self.reset_spec_btn.config(state=tk.NORMAL)
        self.meas_ctrl_btn.config(state=tk.NORMAL)        

        self.device_info_str = f"Detector: {info}\n" if info else ""

        if cal:
            self.cal_tab.cal_a_var.set(f"{cal['a']:.5e}")
            self.cal_tab.cal_b_var.set(f"{cal['b']:.5f}")
            self.cal_tab.cal_c_var.set(f"{cal['c']:.5f}")

    def _disconnect_hardware(self, status_text="Status: Offline"):
        """Stops live polling (if active) and cleanly releases the USB or BLE link."""
        if self.is_live_polling:
            self._toggle_live_view()
        self._stop_live_worker()
        self.bridge.disconnect()
        self._is_connecting = False
        self._hw_meta_fetched = False
        self._latched_usb_model = None
        self._last_telemetry_packet = None

        self.conn_status_var.set(status_text)
        self.status_label.config(foreground="red")
        self.usb_btn.config(state=tk.NORMAL)
        self.bt_btn.config(state=tk.NORMAL)
        self.disconnect_btn.config(state=tk.DISABLED)
        self.live_btn.config(state=tk.DISABLED)
        self.reset_spec_btn.config(state=tk.DISABLED)
        self.meas_ctrl_btn.config(state=tk.DISABLED)
        self.stop_meas_btn.config(state=tk.DISABLED)

    def _connect_usb(self):
        if self._is_connecting:
            return
        if self.is_live_polling:
            self._toggle_live_view()

        success, msg = self.bridge.connect_usb()
        if success:
            info = self.bridge.get_device_info()
            cal = self.bridge.read_calibration()
            self._on_hardware_connected("USB", info, cal)
        else:
            self.conn_status_var.set("Status: Offline")
            self.status_label.config(foreground="red")
            if "not supported" in msg.lower():
                messagebox.showerror("Unsupported Device", msg)
            else:
                messagebox.showerror("Connection Error", f"Failed to connect to detector:\n{msg}")

    def _connect_bluetooth(self):
        if self._is_connecting:
            return

        dialog = tk.Toplevel(self)
        dialog.title("Connect Radiacode via Bluetooth")
        dialog.geometry("430x320")
        dialog.transient(self)
        dialog.grab_set()

        status_var = tk.StringVar(value="Scanning for nearby Radiacode devices...")
        ttk.Label(dialog, textvariable=status_var, font=('Segoe UI', 9, 'italic')).pack(anchor='w', padx=10, pady=(10, 4))

        list_frame = ttk.Frame(dialog)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        device_listbox = tk.Listbox(list_frame, height=6)
        device_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=device_listbox.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        device_listbox.config(yscrollcommand=scrollbar.set)

        discovered_macs = []

        mac_frame = ttk.Frame(dialog)
        mac_frame.pack(fill=tk.X, padx=10, pady=6)
        ttk.Label(mac_frame, text="MAC Address:").pack(side=tk.LEFT)
        mac_var = tk.StringVar(value=self.last_ble_mac)
        ttk.Entry(mac_frame, textvariable=mac_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))

        show_all_var = tk.BooleanVar(value=False)

        def on_select(_event=None):
            sel = device_listbox.curselection()
            if sel and sel[0] < len(discovered_macs):
                mac_var.set(discovered_macs[sel[0]])

        device_listbox.bind("<<ListboxSelect>>", on_select)

        def run_scan():
            scan_btn.config(state=tk.DISABLED)
            status_var.set("Scanning for BLE devices (5 s)...")
            device_listbox.delete(0, tk.END)
            discovered_macs.clear()
            radiacode_only = not show_all_var.get()

            def worker():
                try:
                    found = scan_radiacode_devices(timeout=5.0, radiacode_only=radiacode_only)
                    err = None
                except Exception as exc:
                    found = []
                    err = str(exc)

                def update_ui():
                    if not dialog.winfo_exists():
                        return
                    scan_btn.config(state=tk.NORMAL)
                    if err:
                        status_var.set(f"Scan error: {err}")
                        return
                    if not found:
                        status_var.set("No matching devices found. Ensure mobile app is disconnected.")
                        return
                    for name, addr in found:
                        discovered_macs.append(addr)
                        device_listbox.insert(tk.END, f"{name}  ({addr})")
                    status_var.set(f"Found {len(found)} device(s). Select one or use the MAC box below.")
                    if len(found) == 1:
                        device_listbox.selection_set(0)
                        mac_var.set(found[0][1])

                self.after(0, update_ui)

            threading.Thread(target=worker, daemon=True).start()

        def on_confirm(_event=None):
            mac = mac_var.get().strip()
            if not mac:
                messagebox.showwarning("Missing MAC", "Select a device or enter a valid Bluetooth MAC address.", parent=dialog)
                return
            sel = device_listbox.curselection()
            if sel and is_radiacode_zero(device_listbox.get(sel[0])):
                messagebox.showerror("Unsupported Device", UNSUPPORTED_ZERO_MSG, parent=dialog)
                return
            dialog.destroy()
            self._start_bluetooth_connect(mac)

        device_listbox.bind("<Double-Button-1>", on_confirm)

        opt_row = ttk.Frame(dialog)
        opt_row.pack(fill=tk.X, padx=10, pady=(0, 6))
        ttk.Checkbutton(opt_row, text="Show all BLE devices", variable=show_all_var, command=run_scan).pack(side=tk.LEFT)

        btn_row = ttk.Frame(dialog)
        btn_row.pack(fill=tk.X, padx=10, pady=(0, 10))
        scan_btn = ttk.Button(btn_row, text="Rescan", command=run_scan)
        scan_btn.pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Cancel", command=dialog.destroy).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(btn_row, text="Connect", style='Accent.TButton', command=on_confirm).pack(side=tk.RIGHT)

        run_scan()

    def _start_bluetooth_connect(self, mac_address):
        if self.is_live_polling:
            self._toggle_live_view()

        self._is_connecting = True
        self.usb_btn.config(state=tk.DISABLED)
        self.bt_btn.config(state=tk.DISABLED)
        self.conn_status_var.set("Status: Connecting to BLE...")
        self.status_label.config(foreground="orange")

        def worker():
            success, msg = self.bridge.connect_bluetooth(mac_address)
            info = self.bridge.get_device_info() if success else ""
            cal = self.bridge.read_calibration() if success else None

            def finish():
                if success:
                    self.last_ble_mac = mac_address
                    self._save_settings()
                    self._on_hardware_connected("Bluetooth", info, cal)
                else:
                    self._is_connecting = False
                    self.usb_btn.config(state=tk.NORMAL)
                    self.bt_btn.config(state=tk.NORMAL)
                    self.conn_status_var.set("Status: Offline")
                    self.status_label.config(foreground="red")
                    if "not supported" in msg.lower():
                        messagebox.showerror("Unsupported Device", msg)
                    else:
                        messagebox.showerror(
                            "Bluetooth Connection Error",
                            f"Failed to connect to detector at {mac_address}:\n{msg}\n\nMake sure the Radiacode is powered on and disconnected from the phone app."
                        )

            self.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def _toggle_live_view(self):
        if not self.is_live_polling:
            self._clear_measurement_progress_ui()
            self.is_live_polling = True
            self.is_live_data_active = True
            self.path_sample.set("Not Selected")
            self.live_btn.config(text="Stop Live View")
            self.time_var.set(1.0)
            self._start_live_worker(initial_delay_sec=0.0)
        else:
            self.is_live_polling = False
            self.is_live_data_active = False
            self.live_btn.config(text="Start Live View")
            self._stop_live_worker()

            if self.meas_ctrl_active:
                self.meas_ctrl_active = False
                if hasattr(self, 'stop_meas_btn'):
                    self.stop_meas_btn.config(state=tk.DISABLED)
                if self._meas_ui_state is not None:
                    self._meas_ui_state['primary_text'] += " [Stopped]"
                    self._meas_ui_state['spinning'] = False
                    if self.notebook.index(self.notebook.select()) != self.notebook.index(self.map_tab):
                        self.results_panel.show_measurement_progress(**self._meas_ui_state)

            if hasattr(self, 'spectrum_tab'):
                self.spectrum_tab.clear_highlights()
                self.spectrum_tab.canvas.draw_idle()
                
    def _reset_live_spectrum(self):
        """Asks for confirmation before clearing the hardware spectrum memory."""
        confirm = messagebox.askyesno(
            "Confirm Reset",
            "Are you sure you want to reset the live spectrum?\nThis action cannot be undone."
        )
        if not confirm:
            return

        if self.bridge.reset_spectrum():
            self.bridge.drain_data_buf()
            self.time_var.set(1.0)
            self.live_duration = 0.0
            self.accumulation_time_sec = 0.0
            if self.df_sample is not None and (self.is_live_data_active or self.path_sample.get() == "Not Selected"):
                self.df_sample['count'] = 0
                self.continuum = None
                self.results_df = None
                if hasattr(self, 'results_panel'):
                    self.results_panel.update_peaks()
                self._force_update_plot()
            if self.is_live_polling:
                self._start_live_worker(initial_delay_sec=0.3)
        else:
            messagebox.showerror("Reset Error", "Failed to clear the detector spectrum memory.")
            
    def _parse_and_apply_header_metadata(self, filepath: str):
        """Scans the metadata header of an imported CSV/TXT/XML/N42 file and safely updates UI controls."""
        if not os.path.exists(filepath):
            return

        try:
            self._last_parsed_sample_path = filepath

            if filepath.lower().endswith(('.xml', '.n42')):
                meta = parse_xml_spectrum_metadata(filepath)
                model_val = meta.get('detector_model')
                if model_val and str(model_val).upper() != "UNKNOWN":
                    self.detector_model = model_val
                    self.apply_model_fwhm_preset(model_val, is_offline_manual=True)

                sec_val = meta.get('accumulation_time_sec')
                if sec_val is not None and sec_val > 0:
                    self.accumulation_time_sec = float(sec_val)
                    self.time_var.set(round(float(sec_val), 2))

                self.update_idletasks()
                return

            with open(filepath, 'r', encoding='utf-8-sig', errors='ignore') as f:
                for line in f:
                    line = line.strip().lstrip('\ufeff')

                    if not line.startswith('#'):
                        if len(line) > 0:
                            break
                        continue

                    line_lower = line.lower()

                    # 1. Extract detector model -> update hardware preset in main window
                    if "detector model" in line_lower:
                        parts = line.split(":", 1)
                        if len(parts) > 1:
                            model_val = parts[1].strip()
                            if model_val and model_val.upper() != "UNKNOWN":
                                self.detector_model = model_val
                                self.apply_model_fwhm_preset(model_val, is_offline_manual=True)

                    # 2. Extract accumulation time -> update measurement time in main window
                    elif "accumulation time" in line_lower:
                        parts = line.split(":", 1)
                        if len(parts) > 1:
                            time_str = parts[1].strip()
                            match = re.search(r"([0-9.]+)\s*(?:sec|s|\()", time_str, re.IGNORECASE)
                            if match:
                                sec_val = float(match.group(1))
                                if sec_val > 0:
                                    self.accumulation_time_sec = sec_val
                                    self.time_var.set(round(sec_val, 2))

            self.update_idletasks()

        except Exception as e:
            print(f"Notice: Could not parse metadata header from {filepath}: {e}")

    @staticmethod
    def _apply_calibration_coeffs(df, a, b, c):
        """Pure NumPy/Pandas calibration helper safe to call from the background worker thread."""
        if df is None or df.empty:
            return df
        if a == 0.0 and b == 1.0 and c == 0.0:
            if 'energy' not in df.columns or (df['energy'] == 0.0).all():
                df['energy'] = df['channel'].astype(float)
        else:
            df['energy'] = c + (b * df['channel']) + (a * (df['channel'] ** 2))
        return df

    def _get_cached_live_library(self, lib_name, include_xrays):
        """Main-thread helper: caches filtered df_iso and keeps overlay_group_combo synchronized."""
        lib_cache_key = (lib_name, include_xrays)
        if getattr(self, 'df_iso', None) is not None and getattr(self, '_last_silent_lib_key', None) == lib_cache_key:
            return self.df_iso

        if lib_name in self.libraries:
            df_lib = pd.DataFrame(self.libraries[lib_name])
            if not df_lib.empty:
                if 'Uncertainty' not in df_lib.columns:
                    df_lib['Uncertainty'] = 0.0
                if 'Type' not in df_lib.columns:
                    df_lib['Type'] = 'Gamma'
                if not include_xrays:
                    df_lib = df_lib[df_lib['Type'].str.lower() != 'x-ray']
            self.df_iso = df_lib
            self._last_silent_lib_key = lib_cache_key

            if (
                hasattr(self, 'spectrum_tab')
                and hasattr(self.spectrum_tab, 'overlay_group_combo')
                and not self.df_iso.empty
                and 'Chain' in self.df_iso.columns
            ):
                groups = ["None", "U-chains"] + sorted([
                    str(x) for x in self.df_iso['Chain'].dropna().unique()
                    if str(x) not in ["None", "U-chains", "Misc."]
                ])
                self.spectrum_tab.overlay_group_combo.config(values=groups)
                if self.spectrum_tab.overlay_group_var.get() not in groups:
                    self.spectrum_tab.overlay_group_var.set("None")

        return getattr(self, 'df_iso', None)

    def _snapshot_live_params(self):
        """Captures Tk variables into a plain dict on the main thread for safe worker-thread reads."""
        try:
            cal_a = float(self.cal_tab.cal_a_var.get())
            cal_b = float(self.cal_tab.cal_b_var.get())
            cal_c = float(self.cal_tab.cal_c_var.get())
        except Exception:
            cal_a, cal_b, cal_c = 0.0, 1.0, 0.0

        try:
            fwhm_pct = float(self.fwhm_var.get())
        except Exception:
            fwhm_pct = 8.4

        try:
            tol = float(self.tol_var.get())
        except Exception:
            tol = 2.8

        try:
            time_sec = float(self.time_var.get())
        except Exception:
            time_sec = 1.0

        live_peaks = bool(self.live_peaks_var.get()) if hasattr(self, 'live_peaks_var') else False
        lib_name = self._get_current_library_name()
        include_xrays = bool(self.include_xrays_var.get()) if hasattr(self, 'include_xrays_var') else True
        df_iso = self._get_cached_live_library(lib_name, include_xrays) if live_peaks else None

        return {
            'cal_a': cal_a,
            'cal_b': cal_b,
            'cal_c': cal_c,
            'fwhm_pct': fwhm_pct,
            'tol': tol,
            'time_sec': time_sec,
            'live_peaks': live_peaks,
            'lib_name': lib_name,
            'df_iso': df_iso,
            'model_choice': self.model_var.get() if hasattr(self, 'model_var') else "Complex (Multi-peak)",
            'chain_choice': self.chain_var.get() if hasattr(self, 'chain_var') else "All Chains",
            'detector_model': getattr(self, 'detector_model', 'Radiacode 110'),
            'serial_number': getattr(self, 'serial_number', 'UNKNOWN'),
            'firmware_version': getattr(self, 'firmware_version', 'UNKNOWN'),
            'hw_meta_fetched': bool(self._hw_meta_fetched),
        }

    def _start_live_worker(self, initial_delay_sec=0.0):
        """Starts a fresh daemon worker thread and main-thread queue drainer for live polling."""
        self._stop_live_worker()
        self._live_params = self._snapshot_live_params()

        stop_event = threading.Event()
        self._live_stop_event = stop_event
        session_id = self._live_session_id

        self._live_worker_thread = threading.Thread(
            target=self._live_worker_loop,
            args=(session_id, stop_event, initial_delay_sec),
            daemon=True,
        )
        self._live_worker_thread.start()
        self.live_update_job = self.after(80, self._drain_live_queue)

    def _stop_live_worker(self):
        """Signals any active worker thread to exit, invalidates in-flight packets, and cancels UI drain."""
        self._live_session_id += 1
        if self._live_stop_event is not None:
            self._live_stop_event.set()
            self._live_stop_event = None
        if getattr(self, 'live_update_job', None):
            try:
                self.after_cancel(self.live_update_job)
            except Exception:
                pass
            self.live_update_job = None
        while True:
            try:
                self._live_queue.get_nowait()
            except queue.Empty:
                break

    def _enqueue_live_packet(self, packet):
        """Drops any stale unread packet before inserting the latest tick so the UI never falls behind."""
        while True:
            try:
                self._live_queue.put_nowait(packet)
                return
            except queue.Full:
                try:
                    self._live_queue.get_nowait()
                except queue.Empty:
                    pass

    def _compute_live_peaks_payload(self, df_sample, duration, params, device_info_str, detector_model):
        """Pure-Python/SciPy live peak deconvolution executed inside the background worker thread."""
        df_iso = params.get('df_iso')
        if df_sample is None or df_sample.empty or df_iso is None or df_iso.empty:
            return None, None

        lib_name = params['lib_name']
        tol = params['tol']
        fwhm_pct = params['fwhm_pct']
        model_choice = params['model_choice']
        choice = params['chain_choice']

        try:
            if choice == "All Chains":
                u_results, _ = compute_peaks(
                    df_sample, df_iso, ['35U-chain', '38U-chain'],
                    tol, model_choice, fwhm_662_pct=fwhm_pct,
                )
                th_results, _ = compute_peaks(
                    df_sample, df_iso, ['Th-chain'],
                    tol, model_choice, fwhm_662_pct=fwhm_pct,
                )
                clf = classify_decay_chains(u_results, th_results)
                peaks_df = clf['selected_df']
                report_str = self._format_chain_classification_report(
                    clf,
                    prefix_tag=f"Live view active ({lib_name})\n{device_info_str}",
                )
            else:
                if choice == "U-Chains Only":
                    allowed_chains = ['35U-chain', '38U-chain']
                elif choice == "Th-Chain Only":
                    allowed_chains = ['Th-chain']
                else:
                    allowed_chains = None

                peaks_df, _ = compute_peaks(
                    df_sample, df_iso, allowed_chains,
                    tol, model_choice, fwhm_662_pct=fwhm_pct,
                )
                n_peaks = len(peaks_df) if (peaks_df is not None and not peaks_df.empty) else 0
                dev_info = device_info_str.rstrip(" |\n")
                dev_line = f"{dev_info}\n" if dev_info else ""
                report_str = f"Live view active ({lib_name})\n{dev_line}Identified Peaks: {n_peaks}"

            if peaks_df is not None and not peaks_df.empty:
                t = duration if duration > 0 else max(float(params.get('time_sec', 1.0)), 1.0)
                apply_activity(peaks_df, t, detector_model)

            return peaks_df, report_str
        except Exception as e:
            print(f"Live peak analysis error: {e}")
            return None, "Error in live peak analysis"

    def _live_worker_loop(self, session_id, stop_event, initial_delay_sec=0.0):
        """Background daemon loop performing USB/BLE reads, SNIP continuum, and optional live peak fitting."""
        if initial_delay_sec > 0.0 and stop_event.wait(initial_delay_sec):
            return

        hw_meta_sent = bool(self._live_params.get('hw_meta_fetched', False))

        while not stop_event.is_set():
            tick_start = time.monotonic()
            params = self._live_params

            # 1. Fetch live spectrum & apply calibration + SNIP off the main thread
            live_result = self.bridge.fetch_live_spectrum()
            if stop_event.is_set():
                return

            if isinstance(live_result, tuple):
                live_df, duration = live_result
                has_duration = True
            else:
                live_df, duration = live_result, 0.0
                has_duration = False

            continuum = None
            if live_df is not None and not live_df.empty:
                live_df = self._apply_calibration_coeffs(
                    live_df, params['cal_a'], params['cal_b'], params['cal_c']
                )
                s_counts = live_df['count'].values
                energies = live_df['energy'].values
                if len(s_counts) > 0:
                    continuum = snip_bg(s_counts, energies, fwhm_662_pct=params['fwhm_pct'])

            # 2. Fetch live telemetry
            telemetry = self.bridge.fetch_live_telemetry()
            if stop_event.is_set():
                return

            if not self.bridge.is_connected:
                self._enqueue_live_packet({'type': 'disconnected', 'session_id': session_id})
                return

            transport = self.bridge.connection_type or "USB"

            # 3. One-shot hardware metadata read
            hw_meta = None
            if not hw_meta_sent and not params.get('hw_meta_fetched', False):
                hw_meta = self.bridge.read_hardware_metadata()
                if hw_meta is not None:
                    hw_meta_sent = True

            eff_model = (hw_meta['detector_model'] if hw_meta else None) or params['detector_model']
            eff_sn = (hw_meta['serial_number'] if hw_meta and hw_meta['serial_number'] else None) or params['serial_number']
            eff_fw = (hw_meta['firmware_version'] if hw_meta and hw_meta['firmware_version'] else None) or params['firmware_version']
            dev_info_str = f"{eff_model} (SN: {eff_sn}) - FW: {eff_fw} | "

            # 4. Optional live peak evaluation (runs off the main thread)
            peaks_computed = False
            peaks_df = None
            report_str = None
            if params.get('live_peaks') and live_df is not None and not live_df.empty:
                peaks_df, report_str = self._compute_live_peaks_payload(
                    live_df, duration, params, dev_info_str, eff_model
                )
                peaks_computed = True

            if stop_event.is_set():
                return

            self._enqueue_live_packet({
                'type': 'data',
                'session_id': session_id,
                'live_df': live_df,
                'duration': duration,
                'has_duration': has_duration,
                'continuum': continuum,
                'telemetry': telemetry,
                'transport': transport,
                'hw_meta': hw_meta,
                'peaks_computed': peaks_computed,
                'peaks_df': peaks_df,
                'report_str': report_str,
            })

            poll_interval_sec = 1.5 if transport == "Bluetooth" else 1.0
            elapsed = time.monotonic() - tick_start
            wait_sec = max(0.05, poll_interval_sec - elapsed)
            if stop_event.wait(wait_sec):
                return

    def _drain_live_queue(self):
        """Main-thread 80 ms consumer that applies worker packets cleanly without blocking the UI."""
        if not self.is_live_polling:
            self.live_update_job = None
            return

        # Refresh worker's parameter snapshot from live Tk controls
        self._live_params = self._snapshot_live_params()

        latest_packet = None
        disconnected = False
        while True:
            try:
                pkt = self._live_queue.get_nowait()
            except queue.Empty:
                break
            if pkt.get('session_id') != self._live_session_id:
                continue
            if pkt.get('type') == 'disconnected':
                disconnected = True
                break
            latest_packet = pkt

        if disconnected:
            self._disconnect_hardware(status_text="Status: Offline (Connection Lost)")
            return

        if latest_packet is not None:
            stopped = self._apply_live_packet(latest_packet)
            if stopped:
                return

        if self.is_live_polling:
            self.live_update_job = self.after(80, self._drain_live_queue)

    def _apply_live_packet(self, pkt):
        """Applies one completed background worker packet to Tkinter widgets and Matplotlib canvases."""
        live_df = pkt['live_df']
        duration = pkt['duration']

        if pkt['has_duration']:
            self.live_duration = duration
            if duration > 0:
                self.time_var.set(round(duration, 1))
        elif live_df is not None:
            self.time_var.set(round(self.time_var.get() + 1.0, 1))

        try:
            self.accumulation_time_sec = float(self.time_var.get())
        except (ValueError, TypeError):
            self.accumulation_time_sec = 0.0

        if live_df is not None:
            self.df_sample = live_df
            if self.df_bg is None or (hasattr(self.df_bg, 'empty') and not self.df_bg.empty and (self.df_bg['count'] == 0.0).all()):
                self._load_background_file()
            self.continuum = pkt['continuum']
            self.current_energies = self.df_sample['energy'].values
            self.current_counts = self.df_sample['count'].values

        telemetry = pkt['telemetry']
        transport = pkt['transport']
        
        if telemetry:
            self._last_telemetry_packet = telemetry
            self._last_telemetry_transport = transport
            self._refresh_hardware_status_banner()
            self.telemetry_tab.update_telemetry(telemetry)

        hw_meta = pkt.get('hw_meta')
        if hw_meta is not None:
            if hw_meta.get('serial_number'):
                self.serial_number = hw_meta['serial_number']
            if hw_meta.get('firmware_version'):
                self.firmware_version = hw_meta['firmware_version']
            if hw_meta.get('detector_model'):
                self.detector_model = hw_meta['detector_model']
            self._hw_meta_fetched = True

        if getattr(self, 'detector_model', 'UNKNOWN') != 'UNKNOWN' and self.bridge.is_connected:
            if getattr(self, '_latched_usb_model', None) != self.detector_model:
                self._latched_usb_model = self.detector_model
                self.apply_model_fwhm_preset(self.detector_model, is_offline_manual=False)

        m_clean = getattr(self, 'detector_model', 'Radiacode 110')
        s_clean = getattr(self, 'serial_number', 'UNKNOWN')
        f_clean = getattr(self, 'firmware_version', 'UNKNOWN')
        self.device_info_str = f"{m_clean} (SN: {s_clean}) - FW: {f_clean} | "

        if self.live_peaks_var.get():
            if pkt.get('peaks_computed') and pkt.get('report_str') is not None:
                self.results_df = pkt['peaks_df']
                self.current_peak_report = pkt['report_str']
                if hasattr(self, 'notebook') and hasattr(self, 'map_tab'):
                    if self.notebook.index(self.notebook.select()) != self.notebook.index(self.map_tab):
                        self.results_panel.set_report(self.current_peak_report)
                        self.results_panel.update_peaks()

                if self.results_df is not None and not self.results_df.empty:
                    if hasattr(self, 'cal_btn') and self.cal_btn is not None:
                        self.cal_btn.config(state=tk.NORMAL)
                    if hasattr(self, 'fingerprint_btn') and self.fingerprint_btn is not None:
                        self.fingerprint_btn.config(state=tk.NORMAL)
                elif getattr(self, 'is_live_data_active', False):
                    if hasattr(self, 'cal_btn') and self.cal_btn is not None:
                        self.cal_btn.config(state=tk.DISABLED)
                    if hasattr(self, 'new_cal_btn') and self.new_cal_btn is not None:
                        self.new_cal_btn.config(state=tk.DISABLED)
                    if hasattr(self, 'fingerprint_btn') and self.fingerprint_btn is not None:
                        self.fingerprint_btn.config(state=tk.NORMAL)
        else:
            target_report = f"{self.device_info_str}Live view active (Peak Evaluation Disabled)."
            if getattr(self, 'current_peak_report', '') != target_report:
                self.results_df = None
                self.current_peak_report = target_report
                if hasattr(self, 'notebook') and hasattr(self, 'map_tab'):
                    if self.notebook.index(self.notebook.select()) != self.notebook.index(self.map_tab):
                        self.results_panel.set_report(self.current_peak_report)
                        self.results_panel.update_peaks()

        # Repaint Interactive Spectrum only while it is the active visible tab
        if self.df_sample is not None and hasattr(self, 'spectrum_tab') and self.spectrum_tab.winfo_ismapped():
            p_b = getattr(self, 'path_bg', None)
            bg_name = os.path.basename(p_b.get()) if p_b and "Not Selected" not in p_b.get() else "None Loaded"
            self.spectrum_tab.update_live_plot(bg_name)

        if self.meas_ctrl_active:
            if self._check_measurement_control():
                return True

        return False
        
    def _format_chain_classification_report(self, clf, prefix_tag=""):
        """Formats the physics-weighted U/Th chain classification summary for the report box."""
        if clf['decision'] == "Mixed (U + Th)":
            prob_line = f"Chain share: U {clf['u_prob']:.1f}% | Th {clf['th_prob']:.1f}%"
        elif clf['decision'] == "Undetermined":
            prob_line = "Certainty: N/A"
        else:
            prob_line = f"Certainty ({clf['decision']}): {clf['certainty']:.1f} %"

        header = prefix_tag.rstrip(" |\n")
        if header:
            header += "\n"

        return (
            f"{header}"
            f"U-peaks: {clf['n_u']} (Score: {clf['score_u']:.1f}, MAE: {clf['mae_u']:.2f} keV)\n"
            f"Th-peaks: {clf['n_th']} (Score: {clf['score_th']:.1f}, MAE: {clf['mae_th']:.2f} keV)\n"
            f"{prob_line}\n"
            f"Detected: {clf['decision']}"
        )
        
    def _silent_run_analysis(self):
        """Executes live background photopeak deconvolution without triggering canvas repaints."""
        if not getattr(self, 'is_live_data_active', False):
            return
        if self.df_sample is None or self.df_sample.empty:
            return

        try:
            lib_name = self._get_current_library_name()
            include_xrays = bool(self.include_xrays_var.get()) if hasattr(self, 'include_xrays_var') else True
            lib_cache_key = (lib_name, include_xrays)

            # Reload and filter library only when the selected library or X-ray toggle changes
            if getattr(self, 'df_iso', None) is None or getattr(self, '_last_silent_lib_key', None) != lib_cache_key:
                if lib_name in self.libraries:
                    df_lib = pd.DataFrame(self.libraries[lib_name])
                    if not df_lib.empty:
                        if 'Uncertainty' not in df_lib.columns:
                            df_lib['Uncertainty'] = 0.0
                        if 'Type' not in df_lib.columns:
                            df_lib['Type'] = 'Gamma'
                        if not include_xrays:
                            df_lib = df_lib[df_lib['Type'].str.lower() != 'x-ray']
                    self.df_iso = df_lib
                    self._last_silent_lib_key = lib_cache_key

                    if (
                        hasattr(self, 'spectrum_tab')
                        and hasattr(self.spectrum_tab, 'overlay_group_combo')
                        and not self.df_iso.empty
                        and 'Chain' in self.df_iso.columns
                    ):
                        groups = ["None", "U-chains"] + sorted([
                            str(x) for x in self.df_iso['Chain'].dropna().unique()
                            if str(x) not in ["None", "U-chains", "Misc."]
                        ])
                        self.spectrum_tab.overlay_group_combo.config(values=groups)
                        if self.spectrum_tab.overlay_group_var.get() not in groups:
                            self.spectrum_tab.overlay_group_var.set("None")

            if self.df_iso is None or self.df_iso.empty:
                return

            tol = float(self.tol_var.get()) if hasattr(self, 'tol_var') else 2.8
            fwhm_pct = float(self.fwhm_var.get()) if hasattr(self, 'fwhm_var') else 8.4
            model_choice = self.model_var.get() if hasattr(self, 'model_var') else "Complex (Multi-peak)"
            choice = self.chain_var.get() if hasattr(self, 'chain_var') else "All Chains"

            # Keep fingerprint buffers fresh
            self.current_energies = self.df_sample['energy'].values
            self.current_counts = self.df_sample['count'].values

            try:
                if choice == "All Chains":
                    u_results, _ = compute_peaks(
                        self.df_sample, self.df_iso, ['35U-chain', '38U-chain'],
                        tol, model_choice, fwhm_662_pct=fwhm_pct,
                    )
                    th_results, _ = compute_peaks(
                        self.df_sample, self.df_iso, ['Th-chain'],
                        tol, model_choice, fwhm_662_pct=fwhm_pct,
                    )
                    clf = classify_decay_chains(u_results, th_results)
                    peaks_df = clf['selected_df']
                    report_str = self._format_chain_classification_report(
                        clf,
                        prefix_tag=f"Live view active ({lib_name})\n{self.device_info_str}",
                    )
                else:
                    if choice == "U-Chains Only":
                        allowed_chains = ['35U-chain', '38U-chain']
                    elif choice == "Th-Chain Only":
                        allowed_chains = ['Th-chain']
                    else:
                        allowed_chains = None

                    peaks_df, _ = compute_peaks(
                        self.df_sample, self.df_iso, allowed_chains,
                        tol, model_choice, fwhm_662_pct=fwhm_pct,
                    )
                    n_peaks = len(peaks_df) if (peaks_df is not None and not peaks_df.empty) else 0
                    dev_info = self.device_info_str.rstrip(" |\n")
                    dev_line = f"{dev_info}\n" if dev_info else ""
                    report_str = f"Live view active ({lib_name})\n{dev_line}Identified Peaks: {n_peaks}"

            except Exception as e:
                print(f"Live peak analysis error: {e}")
                peaks_df = None
                report_str = "Error in live peak analysis"

            self.results_df = peaks_df

            if self.results_df is not None and not self.results_df.empty:
                t = self.time_var.get() if hasattr(self, 'time_var') and self.time_var.get() > 0 else 1.0
                apply_activity(self.results_df, t, getattr(self, 'detector_model', 'Radiacode 110'))

            self.current_peak_report = report_str

            if hasattr(self, 'notebook') and hasattr(self, 'map_tab'):
                if self.notebook.index(self.notebook.select()) != self.notebook.index(self.map_tab):
                    self.results_panel.set_report(self.current_peak_report)
                    self.results_panel.update_peaks()

            if self.results_df is not None and not self.results_df.empty:
                if hasattr(self, 'cal_btn') and self.cal_btn is not None:
                    self.cal_btn.config(state=tk.NORMAL)
                if hasattr(self, 'fingerprint_btn') and self.fingerprint_btn is not None:
                    self.fingerprint_btn.config(state=tk.NORMAL)
            else:
                if getattr(self, 'is_live_data_active', False):
                    if hasattr(self, 'cal_btn') and self.cal_btn is not None:
                        self.cal_btn.config(state=tk.DISABLED)
                    if hasattr(self, 'new_cal_btn') and self.new_cal_btn is not None:
                        self.new_cal_btn.config(state=tk.DISABLED)
                    if hasattr(self, 'fingerprint_btn') and self.fingerprint_btn is not None:
                        self.fingerprint_btn.config(state=tk.NORMAL)

        except Exception as e:
            print(f"Silent analysis error: {e}")

    def _on_tab_changed(self, event=None):
        current_tab = self.notebook.index(self.notebook.select())
        if current_tab == self.notebook.index(self.map_tab):
            self.results_panel.hide_measurement_progress()
            self.results_panel.update_track()
            self.results_panel.set_report(self.current_track_report)
        else:
            self.results_panel.update_peaks()
            self.results_panel.set_report(self.current_peak_report)
            if self._meas_ui_state is not None:
                self.results_panel.show_measurement_progress(**self._meas_ui_state)
            if current_tab == self.notebook.index(self.telemetry_tab):
                self.telemetry_tab._update_live_plots()
            elif current_tab == self.notebook.index(self.spectrum_tab) and self.df_sample is not None:
                self._force_update_plot()

    def _load_settings(self):
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r') as f:
                    d = json.load(f)
                    if 'current_theme' in d: self._set_theme(d['current_theme'])
                    if 'path_sample' in d: self.path_sample.set(d['path_sample'])
                    if 'path_bg' in d: self.path_bg.set(d['path_bg'])
                    if 'path_track' in d: self.path_track.set(d['path_track'])
                    if 'lib_name' in d and d['lib_name'] in self.libraries:
                        self.lib_var.set(d['lib_name']) 
                    if 'cal_a' in d: self.cal_tab.cal_a_var.set(d['cal_a'])
                    if 'cal_b' in d: self.cal_tab.cal_b_var.set(d['cal_b'])
                    if 'cal_c' in d: self.cal_tab.cal_c_var.set(d['cal_c'])
                    if 'cal_curr_color' in d: self.cal_tab.cal_curr_color_var.set(d['cal_curr_color'])
                    if 'cal_pts_color' in d: self.cal_tab.cal_pts_color_var.set(d['cal_pts_color'])
                    if 'cal_cw_color' in d: self.cal_tab.cal_cw_color_var.set(d['cal_cw_color'])
                    if 'cal_log_y' in d: self.cal_tab.cal_log_y_var.set(d['cal_log_y'])
                    if 'cal_show_cursor' in d: self.cal_tab.show_cursor_var.set(d['cal_show_cursor'])
                    
                    if 'telemetry_show_uncertainty' in d:
                        self.telemetry_tab.show_uncertainty_var.set(d['telemetry_show_uncertainty'])
                    self.units.configure(
                            system=d.get('unit_system', 'metric'),
                            rad_unit=d.get('rad_unit', 'Sv'),
                            activity_unit=d.get('activity_unit', 'Bq'),
                    )
                    
                    if 'visible_peak_columns' in d and isinstance(d['visible_peak_columns'], list):
                        saved_visible = set(d['visible_peak_columns'])
                        saved_known = set(d.get('known_peak_columns', d['visible_peak_columns']))
                        newly_added = [c for c in ResultsPanel.PEAK_TABLE_COLUMNS if c not in saved_known]
                        valid_cols = [
                                c for c in ResultsPanel.PEAK_TABLE_COLUMNS
                                if c in saved_visible or c in newly_added
                        ]
                        if valid_cols:
                            self.visible_peak_columns = valid_cols
                    
                    self.apply_unit_settings(save=False)
                    tel_unit = d.get('telemetry_dose_unit')
                    if tel_unit and tel_unit in self.units.telemetry_dose_rate_units():
                        self.telemetry_tab.dose_unit_var.set(tel_unit)
                        self.telemetry_tab._redraw_plots()            
                    if 'smooth_val' in d: 
                        self.spectrum_tab.smooth_var.set(d['smooth_val'])
                        self.spectrum_tab.smooth_val_label.config(text=str(int(d['smooth_val'])))
                    if 'xscale_var' in d: self.spectrum_tab.xscale_var.set(d['xscale_var'])
                    if 'show_cursor' in d: self.spectrum_tab.show_cursor_var.set(d['show_cursor'])
                    if 'physics_model' in d: self.model_var.set(d['physics_model'])
                    if 'include_xrays' in d: self.include_xrays_var.set(d['include_xrays'])
                    ov_grp = d.get('overlay_group', "None")
                    if ov_grp == "Misc.": ov_grp = "None"
                    self.spectrum_tab.overlay_group_var.set(ov_grp)
                    if 'map_size' in d: self.map_tab.map_size_var.set(d['map_size'])
                    if 'last_ble_mac' in d and d['last_ble_mac']:
                        self.last_ble_mac = d['last_ble_mac']
                    if 'meas_save_dir' in d and d['meas_save_dir'] and os.path.isdir(d['meas_save_dir']):
                        self.meas_save_dir = d['meas_save_dir']
                        
            except Exception: pass

    def _save_settings(self):
        data = {
            'current_theme': self.current_theme,
            'path_sample': self.path_sample.get(), 'path_bg': self.path_bg.get(),
            'path_track': self.path_track.get(), 'lib_name': self.lib_var.get(),
            'cal_a': self.cal_tab.cal_a_var.get(), 'cal_b': self.cal_tab.cal_b_var.get(),
            'cal_c': self.cal_tab.cal_c_var.get(), 'cal_curr_color': self.cal_tab.cal_curr_color_var.get(),
            'cal_pts_color': self.cal_tab.cal_pts_color_var.get(), 'cal_cw_color': self.cal_tab.cal_cw_color_var.get(),
            'cal_log_y': self.cal_tab.cal_log_y_var.get(),
            'cal_show_cursor': self.cal_tab.show_cursor_var.get(),
            'telemetry_show_uncertainty': self.telemetry_tab.show_uncertainty_var.get(),
            'unit_system': self.units.system,
            'rad_unit': self.units.rad_unit,
            'activity_unit': self.units.activity_unit,
            'telemetry_dose_unit': self.telemetry_tab.dose_unit_var.get(),
            'visible_peak_columns': self.visible_peak_columns,
            'known_peak_columns': list(ResultsPanel.PEAK_TABLE_COLUMNS),
            'smooth_val': self.spectrum_tab.smooth_var.get(), 'overlay_group': self.spectrum_tab.overlay_group_var.get(),
            'xscale_var': self.spectrum_tab.xscale_var.get(),
            'show_cursor': self.spectrum_tab.show_cursor_var.get(),
            'physics_model': self.model_var.get(),
            'include_xrays': self.include_xrays_var.get(),
            'map_size': self.map_tab.map_size_var.get(),
            'last_ble_mac': self.last_ble_mac,
            'meas_save_dir': self.meas_save_dir
        }
        try:
            with open(self.config_file, 'w') as f: json.dump(data, f)
        except Exception: pass

    def _create_file_row(self, master, label_text, command, clear_command=None):
        frame = ttk.Frame(master)
        frame.pack(fill=tk.X, pady=3)
        ttk.Label(frame, text=label_text, width=22, anchor='w').pack(side=tk.LEFT)
        var = tk.StringVar(value="Not Selected")
        ttk.Entry(frame, textvariable=var, state='readonly').pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        if clear_command is not None:
            ttk.Button(frame, text="Clear", width=6, command=clear_command).pack(side=tk.RIGHT, padx=(2, 0))
        ttk.Button(frame, text="Browse...", width=10, command=command).pack(side=tk.RIGHT)
        return var

    def _clear_bg(self):
        self.path_bg.set("Not Selected")
        self.df_bg = None
        self._save_settings()
        if self.df_sample is not None:
            self._force_update_plot()

    def _browse_sample(self):
        self._set_path(
            self.path_sample,
            [
                ("Spectrum Files", "*.csv;*.txt;*.xml;*.n42"),
                ("CSV Files", "*.csv"),
                ("Text Files", "*.txt"),
                ("XML / N42 Files", "*.xml;*.n42"),
            ],
        )
        if self.path_sample.get() != "Not Selected":
            if self.is_live_polling:
                self._toggle_live_view()
            self.is_live_data_active = False
            self._clear_measurement_progress_ui()
            self._parse_and_apply_header_metadata(self.path_sample.get())

            # Wipe lingering live detector data from the interactive plot
            if hasattr(self, 'spectrum_tab'):
                self.spectrum_tab.clear_highlights()
                self.spectrum_tab.ax.clear()
                self.spectrum_tab.canvas.draw_idle()

    def _load_background_file(self):
        """Safely loads and calibrates the background spectrum file into memory."""
        p_b = self.path_bg.get() if hasattr(self, 'path_bg') else "Not Selected"
        if p_b and "Not Selected" not in p_b and os.path.exists(p_b):
            try:
                df_bg_parsed = load_spectrum_file(p_b)
                if df_bg_parsed is not None and not df_bg_parsed.empty:
                    self.df_bg = self._apply_calibration(df_bg_parsed, force=False)
                    return True
            except Exception as e:
                print(f"Notice: Could not parse background file {p_b}: {e}")
        return False

    def _browse_bg(self):
        self._set_path(
            self.path_bg,
            [
                ("Spectrum Files", "*.csv;*.txt;*.xml;*.n42"),
                ("CSV Files", "*.csv"),
                ("Text Files", "*.txt"),
                ("XML / N42 Files", "*.xml;*.n42"),
            ],
        )
        if self.path_bg.get() != "Not Selected" and os.path.exists(self.path_bg.get()):
            self._load_background_file()
            self._force_update_plot()
    
    def _browse_track(self): self._set_path(self.path_track, [("Radiacode Track Files", "*.rctrk"), ("All Files", "*.*")])

    def _set_path(self, stringvar, filetypes):
        path = filedialog.askopenfilename(filetypes=filetypes)
        if path: 
            stringvar.set(path)
            self._save_settings() 

    def _set_theme(self, theme_mode):
        self.current_theme = theme_mode
        
        if theme_mode == "dark":
            self.is_dark_theme = True
            bg_color, fg_color, card_bg, accent_bg, plot_bg = "#1a202c", "#e2e8f0", "#2d3748", "#2b6cb0", "#1a202c"
        elif theme_mode == "ocean":
            self.is_dark_theme = True
            bg_color, fg_color, card_bg, accent_bg, plot_bg = "#0f172a", "#f8fafc", "#1e293b", "#0284c7", "#0f172a"
        elif theme_mode == "midnight":
            self.is_dark_theme = True
            bg_color, fg_color, card_bg, accent_bg, plot_bg = "#000000", "#e5e5e5", "#111111", "#d946ef", "#000000"
        elif theme_mode == "forest":
            self.is_dark_theme = False
            bg_color, fg_color, card_bg, accent_bg, plot_bg = "#f0fdf4", "#064e3b", "#ffffff", "#059669", "#ffffff"
        else: # bright
            self.is_dark_theme = False
            bg_color, fg_color, card_bg, accent_bg, plot_bg = "#f7fafc", "#2d3748", "#ffffff", "#2b6cb0", "#ffffff"
            
        self.theme_colors = {"bg": bg_color, "fg": fg_color, "card": card_bg, "accent": accent_bg, "plot_bg": plot_bg}
            
        self.style.configure('.', background=card_bg, foreground=fg_color)
        self.style.configure('TLabelframe', background=card_bg, foreground=fg_color)
        self.style.configure('TLabelframe.Label', background=card_bg, foreground=fg_color if self.is_dark_theme else '#1a365d')
        self.style.configure('TLabel', background=card_bg, foreground=fg_color)
        
        self.style.configure('TEntry', fieldbackground=card_bg if self.is_dark_theme else 'white', foreground=fg_color if self.is_dark_theme else 'black')
        self.style.configure('TButton', background=bg_color if self.is_dark_theme else '#e2e8f0', foreground=fg_color)
        self.style.configure('Accent.TButton', background=accent_bg, foreground='white')
        
        self.style.configure(
            'Horizontal.TProgressbar',
            troughcolor=bg_color,
            background=accent_bg,
            bordercolor=fg_color,
        )
        
        self.style.configure('Treeview', background=card_bg, foreground=fg_color, fieldbackground=card_bg)
        self.style.configure('Treeview.Heading', background=bg_color if self.is_dark_theme else '#e2e8f0', foreground=fg_color)
        
        self.style.map('Treeview', 
            background=[('selected', accent_bg), ('!selected', card_bg)],
            foreground=[('selected', 'white'), ('!selected', fg_color)]
        )
        
        self.option_add('*TCombobox*Listbox.background', card_bg)
        self.option_add('*TCombobox*Listbox.foreground', fg_color)
        self.option_add('*TCombobox*Listbox.selectBackground', accent_bg)
        self.option_add('*TCombobox*Listbox.selectForeground', 'white')
        
        self.style.configure('TCombobox', fieldbackground=card_bg, background=card_bg, foreground=fg_color)
        self.style.map('TCombobox', 
            fieldbackground=[('readonly', card_bg)],
            foreground=[('readonly', fg_color)],
            selectbackground=[('readonly', accent_bg)],
            selectforeground=[('readonly', 'white')]
        )
        
        self.style.configure('TNotebook', background=bg_color)
        self.style.configure('TNotebook.Tab', background=card_bg, foreground=fg_color, padding=[10, 2])
        self.style.map('TNotebook.Tab', 
            background=[('selected', accent_bg), ('active', bg_color)], 
            foreground=[('selected', 'white'), ('active', fg_color)]
        )
            
        self.configure(bg=bg_color)
        self._save_settings()
        
        if hasattr(self, 'spectrum_tab'):
            self.spectrum_tab.apply_theme()
            self.telemetry_tab.apply_theme()
            self.cal_tab.apply_theme()
            self.map_tab.apply_theme()
            self.fingerprint_tab.apply_theme()

    def _run_analysis(self):
        # When initiating offline analysis, ensure highlights are cleared
        if not getattr(self, 'is_live_data_active', False):
            self._clear_measurement_progress_ui()
            if hasattr(self, 'spectrum_tab'):
                self.spectrum_tab.clear_highlights()

        p_s, p_b = self.path_sample.get(), self.path_bg.get()

        if not self.is_live_data_active and "Not Selected" not in p_s and p_s and os.path.exists(p_s):
            if p_s != getattr(self, '_last_parsed_sample_path', None):
                self._parse_and_apply_header_metadata(p_s)

        if not self.is_live_data_active and ("Not Selected" in p_s or not p_s or not os.path.exists(p_s)):
            messagebox.showerror("Missing File", "Please browse and select a sample spectrum file, or start a Live View feed.")
            return

        lib_name = self.lib_var.get()
        if not lib_name or lib_name not in self.libraries:
            messagebox.showerror("Missing Library", "Please select a valid Nuclear Library from the dropdown.")
            return

        if hasattr(self, 'cal_btn') and self.cal_btn is not None:
            self.cal_btn.config(state=tk.DISABLED)
        if hasattr(self, 'new_cal_btn') and self.new_cal_btn is not None:
            self.new_cal_btn.config(state=tk.DISABLED)
        if hasattr(self, 'fingerprint_btn') and self.fingerprint_btn is not None:
            self.fingerprint_btn.config(state=tk.DISABLED)

        try:
            if not self.is_live_data_active:
                self.df_sample = self._apply_calibration(load_spectrum_file(p_s), force=False)
                if not self._load_background_file():
                    self.df_bg = None
            else:
                if self.df_sample is None or self.df_sample.empty:
                    messagebox.showerror("No Live Data", "The live spectrum buffer is empty. Start a live feed first.")
                    return
                if not self._load_background_file():
                    self.df_bg = None

            self.df_iso = pd.DataFrame(self.libraries[lib_name])
            if self.df_iso.empty:
                messagebox.showwarning("Empty Library", f"The selected library '{lib_name}' contains no data.")
                return

            if 'Uncertainty' not in self.df_iso.columns:
                self.df_iso['Uncertainty'] = 0.0
            if 'Type' not in self.df_iso.columns:
                self.df_iso['Type'] = 'Gamma'

            if not self.include_xrays_var.get():
                self.df_iso = self.df_iso[self.df_iso['Type'].str.lower() != 'x-ray']

            choice = self.chain_var.get()
            tol = float(self.tol_var.get())
            fwhm_pct = float(self.fwhm_var.get())
            model_choice = self.model_var.get()

            groups = ["None", "U-chains"] + sorted([
                str(x) for x in self.df_iso['Chain'].dropna().unique()
                if str(x) not in ["None", "U-chains", "Misc."]
            ])
            self.spectrum_tab.overlay_group_combo.config(values=groups)
            if self.spectrum_tab.overlay_group_var.get() not in groups:
                self.spectrum_tab.overlay_group_var.set("None")

            df_s_aligned = self.df_sample.copy()
            
            # --- FINGERPRINT DATA BUFFER ---
            self.current_energies = df_s_aligned['energy'].values
            self.current_counts = df_s_aligned['count'].values

            source_tag = (
                f"Source: Live Detector Feed (Acc. Time: {self.live_duration:.1f} s)\n{self.device_info_str}"
                if self.is_live_data_active else ""
            )

            if choice == "All Chains":
                u_results, self.continuum = compute_peaks(
                    df_s_aligned, self.df_iso, ['35U-chain', '38U-chain'],
                    tol, model_choice, fwhm_662_pct=fwhm_pct,
                )
                th_results, _ = compute_peaks(
                    df_s_aligned, self.df_iso, ['Th-chain'],
                    tol, model_choice, fwhm_662_pct=fwhm_pct,
                )
                clf = classify_decay_chains(u_results, th_results)
                report_str = self._format_chain_classification_report(clf, prefix_tag=source_tag)
                self.results_df = clf['selected_df']
            else:
                if choice == "All Nuclides":
                    self.results_df, self.continuum = compute_peaks(
                        df_s_aligned, self.df_iso, None,
                        tol, model_choice, fwhm_662_pct=fwhm_pct,
                    )
                    prefix = "All Nuclides search active."
                else:
                    allowed = ['35U-chain', '38U-chain'] if choice == "U-Chains Only" else ['Th-chain']
                    self.results_df, self.continuum = compute_peaks(
                        df_s_aligned, self.df_iso, allowed,
                        tol, model_choice, fwhm_662_pct=fwhm_pct,
                    )
                    prefix = "Manual chain filter active."

                if self.results_df is not None and not self.results_df.empty:
                    avg_diff = self.results_df['Diff'].abs().mean()
                    report_str = f"{source_tag}{prefix}\nIdentified Peaks: {len(self.results_df)} | Mean Absolute Diff: {avg_diff:.3f} keV"
                else:
                    report_str = f"{source_tag}{prefix}\nNo peaks identified within the specified parameters."

            if not self.is_live_data_active:
                try:
                    t_val = float(self.time_var.get())
                except (AttributeError, ValueError, TypeError, tk.TclError):
                    t_val = 0.0
                if t_val > 0.0:
                    self.accumulation_time_sec = t_val

            if self.results_df is not None and not self.results_df.empty:
                t = getattr(self, 'accumulation_time_sec', 0.0)
                if t <= 0.0:
                    t = 1.0
                apply_activity(self.results_df, t, getattr(self, 'detector_model', 'Radiacode 110'))

            self.current_peak_report = report_str

            if self.notebook.index(self.notebook.select()) != self.notebook.index(self.map_tab):
                self.results_panel.set_report(self.current_peak_report)
                self.results_panel.update_peaks()

            sample_fn = "Live Detector Feed" if self.is_live_data_active else os.path.basename(p_s)
            bg_fn = os.path.basename(p_b) if (p_b and "Not Selected" not in p_b and os.path.exists(p_b)) else "None Loaded"
            self.spectrum_tab.update_plot(sample_fn, bg_fn)

            if hasattr(self, 'cal_btn') and self.cal_btn is not None:
                self.cal_btn.config(state=tk.NORMAL)
            if hasattr(self, 'new_cal_btn') and self.new_cal_btn is not None:
                self.new_cal_btn.config(state=tk.NORMAL)
            if hasattr(self, 'fingerprint_btn') and self.fingerprint_btn is not None:
                self.fingerprint_btn.config(state=tk.NORMAL)

        except Exception as e:
            messagebox.showerror("Processing Error", f"Failed executing parsing modules:\n{str(e)}")

    def _format_track_report(self, stats):
        u = self.units
        dist_val = u.km_to_dist_long(stats['distance_km'])
        acc_val = u.meters_to_acc(stats['avg_acc'])
        temp_val = u.temp_from_c(stats['avg_temp'])
        d_min = u.nsvh_to_track_dose_rate(stats['dose_min'])
        d_mean = u.nsvh_to_track_dose_rate(stats['dose_mean'])
        d_max = u.nsvh_to_track_dose_rate(stats['dose_max'])
        d_unit = u.track_dose_rate_unit()
        return (
            f"Track: {dist_val:.3f} {u.dist_unit_long()} | Duration: {stats['duration_str']} | "
            f"GPS Acc: {acc_val:.1f} {u.acc_unit()} | Temp: {temp_val:.1f} {u.temp_unit()}\n"
            f"Dose [{d_unit}]: Min: {d_min:.1f} | Mean: {d_mean:.1f} | Max: {d_max:.1f}\n"
            f"Count Rate [cps]: Min: {stats['cps_min']:.1f} | Mean: {stats['cps_mean']:.1f} | Max: {stats['cps_max']:.1f}"
        )

    def _run_track_analysis(self):
        p_t = self.path_track.get()
        if "Not Selected" in p_t or not p_t:
            messagebox.showerror("Missing File", "Please choose a valid .rctrk data file first.")
            return
        try:
            self.current_track_df = parse_track_file(p_t)
            self.map_tab.select_dose_rate_variable()
            self.map_tab.on_map_data_changed()
            self.map_tab.reset_map_view()
            self.notebook.select(self.map_tab)
            self.results_panel.update_track()

            stats = compute_track_stats(self.current_track_df)
            self.track_duration_sec = stats['duration_sec']
            self.current_track_report = self._format_track_report(stats)
            self.results_panel.set_report(self.current_track_report)

        except Exception as e:
            messagebox.showerror("Track Error", f"Failed to parse track:\n{str(e)}")
            
    def update_track_report(self):
        """Dynamically recalculates all track metrics when rows are added or deleted."""
        if self.current_track_df is None or self.current_track_df.empty:
            self.track_duration_sec = 0.0
            self.current_track_report = "No track data available."
        else:
            stats = compute_track_stats(self.current_track_df)
            self.track_duration_sec = stats['duration_sec']
            self.current_track_report = self._format_track_report(stats)

        if hasattr(self, 'results_panel'):
            self.results_panel.set_report(self.current_track_report)

    def _force_update_plot(self):
        current_tab = self.notebook.index(self.notebook.select())
        if current_tab == self.notebook.index(self.map_tab):
            self.map_tab.on_map_data_changed()
        elif current_tab == self.notebook.index(self.spectrum_tab) or current_tab == self.notebook.index(self.cal_tab):
            p_s, p_b = self.path_sample.get(), self.path_bg.get()
            sample_name = "Live Detector Feed" if self.is_live_data_active else os.path.basename(p_s)
            
            if self.df_sample is not None:
                self.spectrum_tab.update_plot(sample_name, os.path.basename(p_b))
                
    def update_peak_report(self):
        """Dynamically recalculates peak metrics when rows are added or deleted."""
        if self.results_df is None or self.results_df.empty:
            self.current_peak_report = "No peaks identified within the specified parameters."
        else:
            choice = self.chain_var.get()
            source_tag = (
                f"Source: Live Detector Feed (Acc. Time: {self.live_duration:.1f} s)\n{self.device_info_str}"
                if getattr(self, 'is_live_data_active', False) else ""
            )

            if choice == "All Chains":
                u_mask = (
                    self.results_df['Chain'].str.contains('U-chain', na=False)
                    if 'Chain' in self.results_df.columns
                    else pd.Series(False, index=self.results_df.index)
                )
                th_mask = (
                    self.results_df['Chain'].str.contains('Th-chain', na=False)
                    if 'Chain' in self.results_df.columns
                    else pd.Series(False, index=self.results_df.index)
                )
                clf = classify_decay_chains(self.results_df[u_mask], self.results_df[th_mask])
                self.current_peak_report = self._format_chain_classification_report(clf, prefix_tag=source_tag)
            else:
                prefix = "All Nuclides search active." if choice == "All Nuclides" else "Manual chain filter active."
                avg_diff = self.results_df['Diff'].abs().mean()
                self.current_peak_report = f"{source_tag}{prefix}\nIdentified Peaks: {len(self.results_df)} | Mean Absolute Diff: {avg_diff:.3f} keV"

        if hasattr(self, 'results_panel'):
            self.results_panel.set_report(self.current_peak_report)
            
    def apply_model_fwhm_preset(self, model_name: str, is_offline_manual: bool = False):
        """Master dispatcher: synchronizes FWHM math, UI Combobox labels, window titles, and Matplotlib canvas headers."""
        if not model_name or model_name == "UNKNOWN": 
            return

        clean_str = str(model_name).strip().lower()
        words = clean_str.replace('-', ' ').split()

        target_key = None

        # 1. TIER ONE: 1:1 dictionary key match (catches UI Combobox selections)
        for k in RADIACODE_FWHM_SPECS.keys():
            if k.lower() == clean_str:
                target_key = k
                break

        # 2. TIER TWO: Discrete token match (catches USB serial telemetry)
        if not target_key:
            for k in RADIACODE_FWHM_SPECS.keys():
                short_tag = k.lower().replace('radiacode', '').replace('-', ' ').strip()
                if short_tag in words:
                    target_key = k
                    break

        if not target_key:
            return

        spec_fwhm = RADIACODE_FWHM_SPECS[target_key]

        # Update FWHM float variable (user input)
        try:
            self.fwhm_var.set(spec_fwhm)
        except AttributeError: pass

        # Keep UI combobox label visually snapped
        if hasattr(self, 'model_combo_var'):
            self.model_combo_var.set(target_key)
        elif hasattr(self, 'model_preset_combo'):
            self.model_preset_combo.set(target_key)

        # Store master model state
        self.detector_model = target_key

        # 4. INSTANT CANVAS REPAINT
        if hasattr(self, 'spectrum_tab'):
            p_bg = getattr(self, 'path_bg', None)
            bg_str = os.path.basename(p_bg.get()) if p_bg and "Not Selected" not in p_bg.get() else "None"
            feed_name = "Live Detector Feed" if getattr(self, 'is_live_data_active', False) else os.path.basename(self.path_sample.get())
            self.spectrum_tab.update_plot(feed_name, bg_str)

        # 5. Bottom UI status report override
        if is_offline_manual or not getattr(self.bridge, 'is_connected', False):
            self.device_info_str = f"{target_key} (Offline Preset) | "
            if hasattr(self, 'results_panel'):
                self.results_panel.set_report(f"{self.device_info_str}Ready.")

        # 6. INSTANT ACTIVITY RECALCULATION: Update table if data already exists
        if getattr(self, 'results_df', None) is not None and not self.results_df.empty:
            t = self.time_var.get() if hasattr(self, 'time_var') and self.time_var.get() > 0 else 1.0
            apply_activity(self.results_df, t, target_key)
            if hasattr(self, 'results_panel'):
                self.results_panel.update_peaks()
                
    def _run_fingerprint(self):
        """
        Grabs the currently loaded spectrum, generates a fingerprint vector,
        finds matches in the library, and pushes the results to the tab.
        """
        # Ensure we have data loaded (using the secured buffers)
        if not hasattr(self, 'current_energies') or getattr(self, 'current_counts', None) is None:
            messagebox.showwarning("No Data", "Please load or stream a spectrum first.")
            return

        # Determine the source name for the plot label
        if getattr(self, 'is_live_data_active', False):
            source_name = "Live Feed"
        else:
            p_s = self.path_sample.get() if hasattr(self, 'path_sample') else ""
            source_name = os.path.basename(p_s) if p_s and "Not Selected" not in p_s else "Unknown File"

        # 1. Generate the standardized live fingerprint (pass the raw counts)
        live_fingerprint = generate_fingerprint(
            self.current_energies, 
            self.current_counts, 
            apply_snip=True 
        )

        # 2. Run the math engine to find matches
        matches = match_against_library(live_fingerprint, self.fingerprint_library)

        # 3. Switch focus to the new tab and update the view (now passing source_name)
        self.notebook.select(self.fingerprint_tab)
        self.fingerprint_tab.update_view(live_fingerprint, matches, source_name)

    def save_new_fingerprint(self, name, metadata, array):
        """
        Called dynamically by FingerprintTab to permanently save a new template.
        """
        self.fingerprint_library[name] = {
            'metadata': metadata,
            'spectrum_array': array.tolist() # Convert NumPy array to JSON list
        }
        self.save_fingerprint_library()

    def save_fingerprint_library(self):
        """Dumps the current dictionary state to disk."""
        try:
            with open(self.fingerprint_file, 'w') as f:
                json.dump(self.fingerprint_library, f, indent=4)
        except Exception as e:
            messagebox.showerror("Save Error", f"Failed to save fingerprint library:\n{str(e)}")
            
    def _open_fingerprint_manager(self):
        FingerprintEditorDialog(self, self)
        
    @staticmethod
    def _format_duration_hms(seconds):
        total = max(0, int(round(seconds)))
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _format_dose_value(self, dose_usv, unit):
        return self.units.format_dose_value(dose_usv, unit)

    def _clear_measurement_progress_ui(self):
        self.meas_ctrl_active = False
        self._meas_ui_state = None
        if hasattr(self, 'stop_meas_btn'):
            self.stop_meas_btn.config(state=tk.DISABLED)
        if hasattr(self, 'results_panel'):
            self.results_panel.hide_measurement_progress()

    def _open_measurement_control(self):
        if not self.bridge.is_connected:
            messagebox.showwarning("Offline", "Please connect to a Radiacode detector first.")
            return

        cfg = self.meas_ctrl_config or {}
        dialog = tk.Toplevel(self)
        dialog.title("Measurement Control")
        dialog.geometry("500x475")
        dialog.transient(self)
        dialog.grab_set()
        dialog.configure(bg=self.theme_colors['card'])

        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            frame,
            text="Stop Limits (first enabled limit reached stops Live View)",
            font=('Segoe UI', 9, 'bold'),
        ).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 8))

        # --- Max Time ---
        use_time_var = tk.BooleanVar(value=bool(cfg.get('max_time_sec')))
        time_unit_var = tk.StringVar(value=cfg.get('time_unit', 'min'))
        time_default = ""
        if cfg.get('max_time_sec'):
            div = {'s': 1.0, 'min': 60.0, 'h': 3600.0}.get(time_unit_var.get(), 60.0)
            time_default = f"{cfg['max_time_sec'] / div:g}"
        else:
            time_default = "10"
        time_val_var = tk.StringVar(value=time_default)

        ttk.Checkbutton(frame, text="Max time:", variable=use_time_var).grid(row=1, column=0, sticky='w', pady=4)
        time_entry = ttk.Entry(frame, textvariable=time_val_var, width=14)
        time_entry.grid(row=1, column=1, sticky='w', padx=6, pady=4)
        time_unit_cb = ttk.Combobox(frame, textvariable=time_unit_var, values=["s", "min", "h"], state="readonly", width=7)
        time_unit_cb.grid(row=1, column=2, sticky='w', pady=4)

        # --- Max Session Dose ---
        use_dose_var = tk.BooleanVar(value=bool(cfg.get('max_dose_usv')))
        valid_dose_units = self.units.meas_dose_units()
        tel_dose_unit = (
            self.units.rate_to_dose_unit(self.telemetry_tab.dose_unit_var.get())
            if getattr(self.telemetry_tab, 'dose_unit_var', None) is not None
            else valid_dose_units[0]
        )
        default_dose_unit = cfg.get('dose_unit', tel_dose_unit)
        if default_dose_unit not in valid_dose_units:
            default_dose_unit = tel_dose_unit if tel_dose_unit in valid_dose_units else valid_dose_units[0]
        dose_unit_var = tk.StringVar(value=default_dose_unit)
        if cfg.get('max_dose_usv'):
            dose_default = f"{self.units.usv_to_unit(cfg['max_dose_usv'], dose_unit_var.get()):g}"
        else:
            dose_default = f"{self.units.usv_to_unit(0.05, dose_unit_var.get()):g}"
        dose_val_var = tk.StringVar(value=dose_default)

        ttk.Checkbutton(frame, text="Max session dose:", variable=use_dose_var).grid(row=2, column=0, sticky='w', pady=4)
        dose_entry = ttk.Entry(frame, textvariable=dose_val_var, width=14)
        dose_entry.grid(row=2, column=1, sticky='w', padx=6, pady=4)
        dose_unit_cb = ttk.Combobox(frame, textvariable=dose_unit_var, values=valid_dose_units, state="readonly", width=7)
        dose_unit_cb.grid(row=2, column=2, sticky='w', pady=4)

        # --- Max Total Counts ---
        use_counts_var = tk.BooleanVar(value=bool(cfg.get('max_counts')))
        counts_val_var = tk.StringVar(value=str(cfg['max_counts']) if cfg.get('max_counts') else "50000")

        ttk.Checkbutton(frame, text="Max total counts:", variable=use_counts_var).grid(row=3, column=0, sticky='w', pady=4)
        counts_entry = ttk.Entry(frame, textvariable=counts_val_var, width=14)
        counts_entry.grid(row=3, column=1, sticky='w', padx=6, pady=4)
        ttk.Label(frame, text="cts (spectrum sum)").grid(row=3, column=2, sticky='w', pady=4)

        # --- Progress Bar Target ---
        ttk.Label(frame, text="Progress bar variable:").grid(row=4, column=0, sticky='w', pady=(10, 4))
        bar_var = tk.StringVar(value=cfg.get('bar_mode', 'Auto (highest %)'))
        ttk.Combobox(
            frame,
            textvariable=bar_var,
            values=["Auto (highest %)", "Time", "Session Dose", "Total Counts"],
            state="readonly",
            width=18,
        ).grid(row=4, column=1, columnspan=2, sticky='w', padx=6, pady=(10, 4))

        def _sync_limit_inputs(*_args):
            time_entry.config(state="normal" if use_time_var.get() else "disabled")
            time_unit_cb.config(state="readonly" if use_time_var.get() else "disabled")
            dose_entry.config(state="normal" if use_dose_var.get() else "disabled")
            dose_unit_cb.config(state="readonly" if use_dose_var.get() else "disabled")
            counts_entry.config(state="normal" if use_counts_var.get() else "disabled")

        for v in (use_time_var, use_dose_var, use_counts_var):
            v.trace_add('write', _sync_limit_inputs)
        _sync_limit_inputs()

        # --- Completion Actions ---
        ttk.Separator(frame, orient='horizontal').grid(row=5, column=0, columnspan=3, sticky='ew', pady=10)
        ttk.Label(frame, text="On Completion", font=('Segoe UI', 9, 'bold')).grid(
            row=6, column=0, columnspan=3, sticky='w', pady=(0, 4)
        )

        notify_var = tk.BooleanVar(value=cfg.get('notify', True))
        ttk.Checkbutton(frame, text="Beep & show completion popup", variable=notify_var).grid(
            row=7, column=0, columnspan=3, sticky='w', pady=2
        )

        autosave_spec_var = tk.BooleanVar(value=cfg.get('autosave_spectrum', False))
        autosave_tel_var = tk.BooleanVar(value=cfg.get('autosave_telemetry', False))
        autosave_peaks_var = tk.BooleanVar(value=cfg.get('autosave_peaks', False))

        save_chk_row = ttk.Frame(frame)
        save_chk_row.grid(row=8, column=0, columnspan=3, sticky='w', pady=2)
        ttk.Label(save_chk_row, text="Auto-save:").pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(save_chk_row, text="Spectrum", variable=autosave_spec_var).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Checkbutton(save_chk_row, text="Telemetry", variable=autosave_tel_var).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Checkbutton(save_chk_row, text="Photopeaks", variable=autosave_peaks_var).pack(side=tk.LEFT)

        fmt_row = ttk.Frame(frame)
        fmt_row.grid(row=9, column=0, columnspan=3, sticky='w', pady=4)
        ttk.Label(fmt_row, text="Output format:").pack(side=tk.LEFT)
        file_ext_var = tk.StringVar(value=cfg.get('file_ext', '.csv'))
        file_ext_cb = ttk.Combobox(
            fmt_row,
            textvariable=file_ext_var,
            values=[".csv", ".txt"],
            state="readonly",
            width=7,
        )
        file_ext_cb.pack(side=tk.LEFT, padx=(6, 10))
        ext_hint_lbl = ttk.Label(fmt_row, text="", font=('Segoe UI', 8, 'italic'))
        ext_hint_lbl.pack(side=tk.LEFT)

        dir_row = ttk.Frame(frame)
        dir_row.grid(row=10, column=0, columnspan=3, sticky='ew', pady=4)
        ttk.Label(dir_row, text="Folder:").pack(side=tk.LEFT)
        save_dir_var = tk.StringVar(value=cfg.get('save_dir', self.meas_save_dir))
        dir_entry = ttk.Entry(dir_row, textvariable=save_dir_var, width=30)
        dir_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)

        def browse_dir():
            chosen = filedialog.askdirectory(initialdir=save_dir_var.get() or os.getcwd(), parent=dialog)
            if chosen:
                save_dir_var.set(chosen)

        dir_btn = ttk.Button(dir_row, text="Browse...", command=browse_dir, width=9)
        dir_btn.pack(side=tk.LEFT)

        prefix_row = ttk.Frame(frame)
        prefix_row.grid(row=11, column=0, columnspan=3, sticky='ew', pady=2)
        ttk.Label(prefix_row, text="File prefix:").pack(side=tk.LEFT)
        prefix_var = tk.StringVar(value=cfg.get('file_prefix', 'measurement'))
        prefix_entry = ttk.Entry(prefix_row, textvariable=prefix_var, width=22)
        prefix_entry.pack(side=tk.LEFT, padx=5)

        def _update_ext_hint(*_args):
            ext = file_ext_var.get()
            ext_hint_lbl.config(text=f"(<prefix>_YYYYMMDD_HHMMSS_*{ext})")

        def _sync_save_inputs(*_args):
            enabled = autosave_spec_var.get() or autosave_tel_var.get() or autosave_peaks_var.get()
            st = "normal" if enabled else "disabled"
            file_ext_cb.config(state="readonly" if enabled else "disabled")
            dir_entry.config(state=st)
            dir_btn.config(state=st)
            prefix_entry.config(state=st)

        file_ext_var.trace_add('write', _update_ext_hint)
        autosave_spec_var.trace_add('write', _sync_save_inputs)
        autosave_tel_var.trace_add('write', _sync_save_inputs)
        autosave_peaks_var.trace_add('write', _sync_save_inputs)
        _update_ext_hint()
        _sync_save_inputs()

        # --- Action Buttons ---
        def on_start():
            max_time_sec = None
            max_dose_usv = None
            max_counts = None

            if use_time_var.get():
                try:
                    t_val = float(time_val_var.get())
                except ValueError:
                    messagebox.showerror("Invalid Input", "Max time must be a valid number.", parent=dialog)
                    return
                if t_val <= 0:
                    messagebox.showerror("Invalid Input", "Max time must be greater than 0.", parent=dialog)
                    return
                mult = {'s': 1.0, 'min': 60.0, 'h': 3600.0}[time_unit_var.get()]
                max_time_sec = t_val * mult

            if use_dose_var.get():
                try:
                    d_val = float(dose_val_var.get())
                except ValueError:
                    messagebox.showerror("Invalid Input", "Max session dose must be a valid number.", parent=dialog)
                    return
                if d_val <= 0:
                    messagebox.showerror("Invalid Input", "Max session dose must be greater than 0.", parent=dialog)
                    return
                max_dose_usv = self.units.unit_to_usv(d_val, dose_unit_var.get())

            if use_counts_var.get():
                try:
                    c_val = int(round(float(counts_val_var.get())))
                except ValueError:
                    messagebox.showerror("Invalid Input", "Max total counts must be a valid integer.", parent=dialog)
                    return
                if c_val <= 0:
                    messagebox.showerror("Invalid Input", "Max total counts must be greater than 0.", parent=dialog)
                    return
                max_counts = c_val

            if max_time_sec is None and max_dose_usv is None and max_counts is None:
                messagebox.showwarning(
                    "No Limit Set",
                    "Please enable and enter at least one stop limit before starting.",
                    parent=dialog,
                )
                return

            save_spec = bool(autosave_spec_var.get())
            save_tel = bool(autosave_tel_var.get())
            save_peaks = bool(autosave_peaks_var.get())
            file_ext = file_ext_var.get() if file_ext_var.get() in (".csv", ".txt") else ".csv"
            save_dir = save_dir_var.get().strip() or os.getcwd()
            file_prefix = re.sub(r'[<>:"/\\|?*]+', '_', prefix_var.get().strip()) or "measurement"

            if (save_spec or save_tel or save_peaks) and not os.path.isdir(save_dir):
                messagebox.showerror("Invalid Folder", f"Output folder does not exist:\n{save_dir}", parent=dialog)
                return

            bar_mode = bar_var.get()
            if bar_mode == "Time" and max_time_sec is None:
                bar_mode = "Auto (highest %)"
            elif bar_mode == "Session Dose" and max_dose_usv is None:
                bar_mode = "Auto (highest %)"
            elif bar_mode == "Total Counts" and max_counts is None:
                bar_mode = "Auto (highest %)"

            confirm = messagebox.askyesno(
                "Confirm Reset & Start",
                "Starting a controlled measurement will completely reset the detector spectrum "
                "accumulation and clear live telemetry.\n\nDo you want to reset and start now?",
                parent=dialog,
            )
            if not confirm:
                return

            new_cfg = {
                'max_time_sec': max_time_sec,
                'time_unit': time_unit_var.get(),
                'max_dose_usv': max_dose_usv,
                'dose_unit': dose_unit_var.get(),
                'max_counts': max_counts,
                'bar_mode': bar_mode,
                'notify': bool(notify_var.get()),
                'autosave_spectrum': save_spec,
                'autosave_telemetry': save_tel,
                'autosave_peaks': save_peaks,
                'file_ext': file_ext,
                'save_dir': save_dir,
                'file_prefix': file_prefix,
            }
            self.meas_save_dir = save_dir
            self._save_settings()
            dialog.destroy()
            self._start_controlled_measurement(new_cfg)

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=12, column=0, columnspan=3, sticky='ew', pady=(14, 0))
        ttk.Button(btn_row, text="Cancel", command=dialog.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(btn_row, text="Start measurement", style='Accent.TButton', command=on_start).pack(side=tk.RIGHT)

        frame.columnconfigure(1, weight=1)

    def _start_controlled_measurement(self, cfg):
        """Resets hardware spectrum + live telemetry and launches auto-stopped Live View."""
        self._stop_live_worker()

        if not self.bridge.reset_spectrum():
            messagebox.showerror(
                "Reset Error",
                "Failed to reset the detector spectrum memory. Measurement was not started.",
            )
            return

        # Drain any stale pre-reset packets queued in the detector DATA_BUF
        self.bridge.drain_data_buf()

        # Reset local spectrum buffers, plots, and live telemetry
        self.time_var.set(1.0)
        self.live_duration = 0.0
        self.accumulation_time_sec = 0.0
        self.df_sample = None
        self.continuum = None
        self.results_df = None
        if hasattr(self, 'telemetry_tab'):
            self.telemetry_tab.clear_data()
        if hasattr(self, 'spectrum_tab'):
            self.spectrum_tab.clear_highlights()
            self.spectrum_tab.update_plot("Live Detector Feed", "None")
        if hasattr(self, 'results_panel'):
            self.results_panel.update_peaks()

        self.meas_ctrl_config = cfg
        self.meas_ctrl_active = True

        self.is_live_polling = True
        self.is_live_data_active = True
        self.path_sample.set("Not Selected")
        self.live_btn.config(text="Stop Live View")
        if hasattr(self, 'stop_meas_btn'):
            self.stop_meas_btn.config(state=tk.NORMAL)

        # Show initial 0% progress + rotating radiation trefoil immediately
        self._update_measurement_progress_ui(0.0, 0.0, 0, spinning=True)

        # Short 300 ms settle delay after hardware spectrum_reset() before the first read
        self._start_live_worker(initial_delay_sec=0.3)

    def _stop_controlled_measurement(self):
        """Manually stops an active controlled measurement and triggers completion actions (auto-save + popup)."""
        if not self.meas_ctrl_active:
            return

        elapsed_sec = float(getattr(self, 'live_duration', 0.0) or 0.0)
        session_dose_usv = float(getattr(self.telemetry_tab, '_session_dose_usv', 0.0) or 0.0)
        total_counts = (
            int(self.df_sample['count'].sum())
            if self.df_sample is not None and not self.df_sample.empty
            else 0
        )
        self._complete_controlled_measurement(
            "Stopped manually by user",
            elapsed_sec,
            session_dose_usv,
            total_counts,
            status_suffix=" [Stopped]",
            popup_title="Measurement Stopped",
        )

    def _update_measurement_progress_ui(
        self, elapsed_sec, session_dose_usv, total_counts, status_suffix="", spinning=False
    ):
        """Builds progress bar + secondary progressing metrics and pushes them to ResultsPanel."""
        cfg = self.meas_ctrl_config
        if not cfg:
            return

        max_t = cfg['max_time_sec']
        max_d = cfg['max_dose_usv']
        max_c = cfg['max_counts']

        valid_dose_units = self.units.meas_dose_units()
        tel_dose_unit = (
            self.units.rate_to_dose_unit(self.telemetry_tab.dose_unit_var.get())
            if hasattr(self, 'telemetry_tab')
            else valid_dose_units[0]
        )
        dose_unit = cfg.get('dose_unit', tel_dose_unit)
        if max_d is None or dose_unit not in valid_dose_units:
            dose_unit = tel_dose_unit if tel_dose_unit in valid_dose_units else valid_dose_units[0]

        pct_map = {}
        if max_t is not None:
            pct_map['time'] = min(100.0, (elapsed_sec / max_t) * 100.0)
        if max_d is not None:
            pct_map['dose'] = min(100.0, (session_dose_usv / max_d) * 100.0)
        if max_c is not None:
            pct_map['counts'] = min(100.0, (total_counts / max_c) * 100.0)

        bar_mode = cfg.get('bar_mode', 'Auto (highest %)')
        mode_to_key = {'Time': 'time', 'Session Dose': 'dose', 'Total Counts': 'counts'}
        if bar_mode in mode_to_key and mode_to_key[bar_mode] in pct_map:
            primary_key = mode_to_key[bar_mode]
        else:
            primary_key = max(pct_map, key=pct_map.get) if pct_map else 'time'

        def _fmt_metric(key, include_pct=True):
            if key == 'time':
                cur = self._format_duration_hms(elapsed_sec)
                if max_t is not None:
                    lim = self._format_duration_hms(max_t)
                    pct_s = f" ({pct_map['time']:.1f}%)" if include_pct else ""
                    return f"Time: {cur} / {lim}{pct_s}"
                return f"Time: {cur}"
            elif key == 'dose':
                cur = self._format_dose_value(session_dose_usv, dose_unit)
                if max_d is not None:
                    lim = self._format_dose_value(max_d, dose_unit)
                    pct_s = f" ({pct_map['dose']:.1f}%)" if include_pct else ""
                    return f"Session dose: {cur} / {lim}{pct_s}"
                return f"Session dose: {cur}"
            else:
                if max_c is not None:
                    pct_s = f" ({pct_map['counts']:.1f}%)" if include_pct else ""
                    return f"Total counts: {total_counts:,} / {max_c:,} cts{pct_s}"
                return f"Total counts: {total_counts:,} cts"

        primary_pct = pct_map.get(primary_key, 0.0)
        primary_text = _fmt_metric(primary_key, include_pct=True) + status_suffix
        other_keys = [k for k in ('time', 'dose', 'counts') if k != primary_key]
        secondary_text = "  |  ".join(_fmt_metric(k, include_pct=False) for k in other_keys)

        self._meas_ui_state = {
            'primary_text': primary_text,
            'pct': primary_pct,
            'secondary_text': secondary_text,
            'spinning': bool(spinning),
        }
        if hasattr(self, 'notebook') and hasattr(self, 'map_tab'):
            if self.notebook.index(self.notebook.select()) != self.notebook.index(self.map_tab):
                self.results_panel.show_measurement_progress(**self._meas_ui_state)

    def _check_measurement_control(self):
        """Updates live progress UI and stops measurement if any configured limit is reached."""
        cfg = self.meas_ctrl_config
        if not cfg:
            return False

        elapsed_sec = float(getattr(self, 'live_duration', 0.0) or 0.0)
        session_dose_usv = float(getattr(self.telemetry_tab, '_session_dose_usv', 0.0) or 0.0)
        total_counts = (
            int(self.df_sample['count'].sum())
            if self.df_sample is not None and not self.df_sample.empty
            else 0
        )

        hit_reasons = []
        if cfg['max_time_sec'] is not None and elapsed_sec >= cfg['max_time_sec']:
            hit_reasons.append(f"Time ({self._format_duration_hms(cfg['max_time_sec'])})")
        if cfg['max_dose_usv'] is not None and session_dose_usv >= cfg['max_dose_usv']:
            hit_reasons.append(
                f"Session dose ({self._format_dose_value(cfg['max_dose_usv'], cfg['dose_unit'])})"
            )
        if cfg['max_counts'] is not None and total_counts >= cfg['max_counts']:
            hit_reasons.append(f"Total counts ({cfg['max_counts']:,} cts)")

        if hit_reasons:
            self._complete_controlled_measurement(
                ", ".join(hit_reasons), elapsed_sec, session_dose_usv, total_counts
            )
            return True

        self._update_measurement_progress_ui(elapsed_sec, session_dose_usv, total_counts, spinning=True)
        return False

    def _complete_controlled_measurement(
        self,
        reason,
        elapsed_sec,
        session_dose_usv,
        total_counts,
        status_suffix=" [Completed]",
        popup_title="Measurement Complete",
    ):
        """Freezes live acquisition upon completion or manual stop, auto-saves if requested, and notifies."""
        cfg = self.meas_ctrl_config or {}
        self.meas_ctrl_active = False

        # Stop polling cleanly without erasing the frozen spectrum or telemetry
        self.is_live_polling = False
        self.live_btn.config(text="Start Live View")
        if hasattr(self, 'stop_meas_btn'):
            self.stop_meas_btn.config(state=tk.DISABLED)
        self._stop_live_worker()

        self.accumulation_time_sec = elapsed_sec
        if elapsed_sec > 0:
            self.time_var.set(round(elapsed_sec, 1))

        # If Photopeaks auto-save is requested and Live Peak Eval was off, run one final peak pass
        if cfg.get('autosave_peaks') and (
            not self.live_peaks_var.get()
            or self.results_df is None
            or self.results_df.empty
        ):
            self._silent_run_analysis()

        self._update_measurement_progress_ui(
            elapsed_sec, session_dose_usv, total_counts, status_suffix=status_suffix, spinning=False
        )

        saved_files = []
        save_errors = []
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        save_dir = cfg.get('save_dir', self.meas_save_dir)
        prefix = cfg.get('file_prefix', 'measurement')
        ext = cfg.get('file_ext', '.csv')
        if not ext.startswith('.'):
            ext = f".{ext}"

        if cfg.get('autosave_spectrum'):
            spec_path = os.path.join(save_dir, f"{prefix}_{stamp}_spectrum{ext}")
            try:
                self.results_panel.export_spectrum_to_path(spec_path)
                saved_files.append(f"Spectrum   : {spec_path}")
            except Exception as e:
                save_errors.append(f"Spectrum auto-save failed: {e}")

        if cfg.get('autosave_telemetry'):
            tel_path = os.path.join(save_dir, f"{prefix}_{stamp}_telemetry{ext}")
            try:
                self.telemetry_tab.export_csv(tel_path)
                saved_files.append(f"Telemetry  : {tel_path}")
            except Exception as e:
                save_errors.append(f"Telemetry auto-save failed: {e}")

        if cfg.get('autosave_peaks'):
            peaks_path = os.path.join(save_dir, f"{prefix}_{stamp}_peaks{ext}")
            try:
                self.results_panel.export_peaks_table_to_path(peaks_path)
                saved_files.append(f"Photopeaks : {peaks_path}")
            except Exception as e:
                save_errors.append(f"Photopeaks auto-save skipped: {e}")

        self.is_live_data_active = False

        if cfg.get('notify', True):
            try:
                self.bell()
            except Exception:
                pass

            dose_unit = cfg.get('dose_unit', 'µSv')
            header_line = (
                f"Measurement stopped: {reason}"
                if popup_title == "Measurement Stopped"
                else f"Target limit reached: {reason}"
            )
            msg_lines = [
                header_line,
                "",
                f"Elapsed time : {self._format_duration_hms(elapsed_sec)}",
                f"Session dose : {self._format_dose_value(session_dose_usv, dose_unit)}",
                f"Total counts : {total_counts:,} cts",
            ]
            if saved_files:
                msg_lines.append("")
                msg_lines.append("Auto-saved:")
                msg_lines.extend(saved_files)
            if save_errors:
                msg_lines.append("")
                msg_lines.extend(save_errors)

            messagebox.showinfo(popup_title, "\n".join(msg_lines))
        elif save_errors:
            messagebox.showerror("Auto-Save Error", "\n".join(save_errors))    

    def on_closing(self):
        self._stop_live_worker()
            
        if hasattr(self, 'map_tab') and getattr(self.map_tab, '_map_update_job', None):
            self.after_cancel(self.map_tab._map_update_job)
            
        if hasattr(self, 'spectrum_tab') and getattr(self.spectrum_tab, '_smooth_update_job', None):
            self.after_cancel(self.spectrum_tab._smooth_update_job)
        
        if hasattr(self, 'fingerprint_tab') and getattr(self.fingerprint_tab, '_zoom_job', None):
            self.after_cancel(self.fingerprint_tab._zoom_job)
        
        if hasattr(self, 'results_panel'):
            self.results_panel.stop_measurement_spinner()
        
        if hasattr(self, 'bridge'):
            self.bridge.disconnect()
            
        self._save_settings()
        self.destroy()
        os._exit(0)