# ui/results_panel.py
import tkinter as tk
import time
from PIL import Image, ImageDraw, ImageTk
from tkinter import ttk, filedialog, messagebox
import pandas as pd
from core.peak_analyzer import apply_activity
from core.geo_mapper import compute_track_stats

class ResultsPanel(ttk.LabelFrame):
    def __init__(self, parent, controller):
        super().__init__(parent, text=" Data Table ", padding=5)
        self.controller = controller
        self.sort_dirs = {}
        self._spinner_job = None
        self._spinner_start_t = 0.0
        self._spinner_frames = self._build_radiation_spinner_frames(size=22, n_frames=24)
        self._create_layout()

    def _create_layout(self):
        self.report_frame = ttk.LabelFrame(self, text=" Report ", padding=5)
        self.report_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=5)

        # Controlled-measurement progress block (hidden until a controlled measurement starts)
        self.meas_progress_frame = ttk.Frame(self.report_frame)
        self.meas_header_row = ttk.Frame(self.meas_progress_frame)
        self.meas_header_row.pack(fill=tk.X, anchor='w')

        self.meas_primary_label = ttk.Label(
            self.meas_header_row, font=('Consolas', 9, 'bold'), justify=tk.LEFT, text=""
        )
        self.meas_primary_label.pack(side=tk.LEFT, anchor='w')

        self.meas_spinner_label = ttk.Label(
            self.meas_header_row, image=self._spinner_frames[0]
        )

        self.meas_progressbar = ttk.Progressbar(
            self.meas_progress_frame, orient='horizontal', mode='determinate', maximum=100.0
        )
        self.meas_progressbar.pack(fill=tk.X, pady=(2, 3))
        self.meas_secondary_label = ttk.Label(
            self.meas_progress_frame, font=('Consolas', 9), justify=tk.LEFT, text=""
        )
        self.meas_secondary_label.pack(fill=tk.X, anchor='w')
        ttk.Separator(self.meas_progress_frame, orient='horizontal').pack(fill=tk.X, pady=(4, 2))

        self.report_label = ttk.Label(self.report_frame, font=('Consolas', 9), justify=tk.LEFT, text=self.controller.current_peak_report)
        self.report_label.pack(fill=tk.X, anchor='w', padx=5, pady=2)

        action_frame = ttk.Frame(self)
        action_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=2)
        
        ttk.Button(action_frame, text="Add row", command=self._add_tree_row).pack(side=tk.LEFT, padx=2)
        ttk.Button(action_frame, text="Delete row", command=self._delete_tree_row).pack(side=tk.LEFT, padx=2)
        ttk.Button(action_frame, text="Save table", style='Accent.TButton', command=self._save_current_table).pack(side=tk.RIGHT, padx=2)
        ttk.Button(action_frame, text="Save spectrum", style='Accent.TButton', command=self._save_spectrum).pack(side=tk.RIGHT, padx=2)
        ttk.Button(action_frame, text="Update plot", command=self.controller._force_update_plot).pack(side=tk.RIGHT, padx=2)

        grid_frame = ttk.Frame(self)
        grid_frame.pack(fill=tk.BOTH, expand=True)

        self.tree = ttk.Treeview(grid_frame, show='headings', selectmode='extended')
        vsb = ttk.Scrollbar(grid_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(grid_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        
        self.tree.grid(row=0, column=0, sticky='nsew')
        vsb.grid(row=0, column=1, sticky='ns')
        hsb.grid(row=1, column=0, sticky='ew')
        grid_frame.grid_rowconfigure(0, weight=1)
        grid_frame.grid_columnconfigure(0, weight=1)

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Button-1>", self._on_tree_click) 
        self.update_peaks()

    def set_report(self, text):
        self.report_label.configure(text=text)
        
    @staticmethod
    def _build_radiation_spinner_frames(size=22, n_frames=24):
        """Pre-renders 8x supersampled, anti-aliased ISO radiation trefoil frames across 120° symmetry."""
        scale = 8
        hi = size * scale
        cx = cy = hi / 2.0
        r_badge = hi * 0.45
        r_outer = hi * 0.36
        r_inner = hi * 0.135
        r_core = hi * 0.082
        rim_w = max(2, int(round(scale * 0.85)))

        yellow = (250, 204, 21, 255)   # ISO safety yellow
        black = (17, 24, 39, 255)      # Deep charcoal-black
        resample = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.BICUBIC)

        frames = []
        for i in range(n_frames):
            # Pillow angles increase clockwise; 120° covers one full 3-fold symmetry cycle
            base_angle = (i * 120.0) / n_frames
            img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)

            # Circular yellow hazard badge with crisp dark rim
            draw.ellipse(
                (cx - r_badge, cy - r_badge, cx + r_badge, cy + r_badge),
                fill=yellow,
                outline=black,
                width=rim_w,
            )

            # Three 60-degree trefoil blades
            for offset in (0.0, 120.0, 240.0):
                a0 = base_angle + offset
                draw.pieslice(
                    (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer),
                    start=a0,
                    end=a0 + 60.0,
                    fill=black,
                )

            # Yellow moat + black center core
            draw.ellipse(
                (cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner),
                fill=yellow,
            )
            draw.ellipse(
                (cx - r_core, cy - r_core, cx + r_core, cy + r_core),
                fill=black,
            )

            frames.append(ImageTk.PhotoImage(img.resize((size, size), resample=resample)))
        return frames

    def _animate_spinner(self):
        # Wall-clock driven rotation (120° every 1.2 s -> 1 full turn every 3.6 s)
        elapsed = time.monotonic() - self._spinner_start_t
        n = len(self._spinner_frames)
        idx = int((elapsed / 1.2) * n) % n
        self.meas_spinner_label.configure(image=self._spinner_frames[idx])
        self._spinner_job = self.after(50, self._animate_spinner)

    def start_measurement_spinner(self):
        if not self.meas_spinner_label.winfo_ismapped():
            self.meas_spinner_label.pack(side=tk.LEFT, padx=(6, 0))
        if self._spinner_job is None:
            self._spinner_start_t = time.monotonic()
            self.meas_spinner_label.configure(image=self._spinner_frames[0])
            self._spinner_job = self.after(50, self._animate_spinner)

    def stop_measurement_spinner(self):
        if self._spinner_job is not None:
            try:
                self.after_cancel(self._spinner_job)
            except Exception:
                pass
            self._spinner_job = None
        if self.meas_spinner_label.winfo_ismapped():
            self.meas_spinner_label.pack_forget()

    def show_measurement_progress(self, primary_text, pct, secondary_text, spinning=False):
        """Displays and updates the controlled-measurement progress bar above the report text."""
        self.meas_primary_label.configure(text=primary_text)
        self.meas_progressbar['value'] = max(0.0, min(100.0, float(pct)))
        self.meas_secondary_label.configure(text=secondary_text)
        if not self.meas_progress_frame.winfo_ismapped():
            self.meas_progress_frame.pack(fill=tk.X, padx=5, pady=(2, 4), before=self.report_label)
        if spinning:
            self.start_measurement_spinner()
        else:
            self.stop_measurement_spinner()

    def hide_measurement_progress(self):
        """Hides the controlled-measurement progress block and stops the spinner."""
        self.stop_measurement_spinner()
        if self.meas_progress_frame.winfo_ismapped():
            self.meas_progress_frame.pack_forget()
            
    def apply_units(self):
        """Refreshes whichever table (Photopeaks or Survey Track) is currently active."""
        if hasattr(self.controller, 'notebook') and hasattr(self.controller, 'map_tab'):
            if self.controller.notebook.index(self.controller.notebook.select()) == self.controller.notebook.index(self.controller.map_tab):
                self.update_track()
                return
        self.update_peaks()
        
    PEAK_TABLE_COLUMNS = (
        "N", "Isotope", "Type", "Energy", "Lib_E", "Diff",
        "Intensity", "Sigma", "Lib_FWHM", "Meas_FWHM", "Rayleigh", "Area", "Activity", "Activity_Unc",
    )

    def get_peak_column_headings(self):
        """Returns the current display heading for every photopeak table column."""
        u = self.controller.units
        return {
            "N": "N°",
            "Isotope": "Isotope",
            "Type": "Type",
            "Energy": "Meas_E [keV]",
            "Lib_E": "Lib_E [keV]",
            "Diff": "Diff [keV]",
            "Intensity": "Intensity [%]",
            "Sigma": "Sigma [-]",
            "Lib_FWHM": "Lib_FWHM [keV]",
            "Meas_FWHM": "Meas_FWHM [keV]",
            "Rayleigh": "Rayleigh [-]",
            "Area": "Area [cts]",
            "Activity": u.activity_header(),
            "Activity_Unc": u.activity_unc_header(),
        }

    def get_visible_peak_columns(self):
        """Returns the active visible photopeak columns in canonical order (at least one)."""
        selected = getattr(self.controller, 'visible_peak_columns', None)
        if selected:
            visible = tuple(c for c in self.PEAK_TABLE_COLUMNS if c in selected)
            if visible:
                return visible
        return self.PEAK_TABLE_COLUMNS

    def apply_peak_columns(self):
        """Updates visible photopeak columns in-place without losing row selection or scroll position."""
        if "Energy" in self.tree.cget("columns"):
            self.tree.config(displaycolumns=self.get_visible_peak_columns())

    def update_peaks(self):
        self.config(text=" Identified photopeaks ")
        u = self.controller.units
        cols = self.PEAK_TABLE_COLUMNS
        headings = self.get_peak_column_headings()
        visible_cols = self.get_visible_peak_columns()

        # Reset displaycolumns to "#all" first so Tk never validates old track column IDs against new peak columns
        self.tree.config(displaycolumns="#all")
        self.tree.config(columns=cols)
        self.tree.config(displaycolumns=visible_cols)

        for col in cols:
            self.tree.heading(col, text=headings[col], command=lambda c=col: self._sort_table(c))
            if col == "N":
                self.tree.column(col, width=40, minwidth=40, stretch=False, anchor='center')
            elif col in ["Isotope", "Type", "Activity_Unc"]:
                self.tree.column(col, width=85, minwidth=60, stretch=True, anchor='center')
            else:
                self.tree.column(col, width=70, minwidth=50, stretch=True, anchor='center')

        for item in self.tree.get_children():
            self.tree.delete(item)
        if self.controller.results_df is None or self.controller.results_df.empty:
            return

        # 1. Fetch accumulation time
        if getattr(self.controller, "is_live_data_active", False):
            t = getattr(self.controller, "accumulation_time_sec", 0.0)
        else:
            try:
                t = float(self.controller.time_var.get())
            except (AttributeError, ValueError, TypeError, tk.TclError):
                t = getattr(self.controller, "accumulation_time_sec", 0.0)
            if t <= 0.0:
                t = getattr(self.controller, "accumulation_time_sec", 0.0)
        if t <= 0.0:
            t = 1.0

        # 2. Calculate Activity in SI [Bq] via the centralized physics helper
        model_name = getattr(self.controller, 'detector_model', 'Radiacode 110')
        apply_activity(self.controller.results_df, t, model_name)

        for i, (idx, row) in enumerate(self.controller.results_df.iterrows(), start=1):
            area = float(row.get("Area", 0.0))
            if pd.isna(area):
                area = 0.0
            activity_bq = float(row.get("Activity", 0.0))
            if pd.isna(activity_bq):
                activity_bq = 0.0
            activity_unc_bq = float(row.get("Activity_Unc", 0.0))
            if pd.isna(activity_unc_bq):
                activity_unc_bq = 0.0

            self.tree.insert("", "end", iid=f"peak_{idx}", values=(
                i,
                row.get("Isotope", ""),
                row.get("Type", "Gamma"),
                row.get("Measured_E", 0.0),
                row.get("Lib_E", 0.0),
                row.get("Diff", 0.0),
                row.get("Intensity", 0.0),
                row.get("Sigma", 0.0),
                row.get("Expected_FWHM", 0.0),
                row.get("Measured_FWHM", 0.0),
                row.get("Rayleigh", 0.0),
                area,
                u.format_activity(activity_bq),
                u.format_activity(activity_unc_bq),
            ))

    def update_track(self):
        self.config(text=" Survey Track Data ")
        u = self.controller.units
        cols = ("N", "Time", "Lat", "Lon", "Dose", "CPS", "Accuracy", "Temp")
        headings = {
            "N": "N°",
            "Time": "Time",
            "Lat": "Lat [°]",
            "Lon": "Lon [°]",
            "Dose": f"Dose [{u.track_dose_rate_unit()}]",
            "CPS": "Count rate [cps]",
            "Accuracy": f"Acc [{u.acc_unit()}]",
            "Temp": f"Temp [{u.temp_unit()}]",
        }
        # Reset displaycolumns to "#all" first so Tk never validates old peak column IDs (e.g. "Isotope")
        self.tree.config(displaycolumns="#all")
        self.tree.config(columns=cols)

        for col in cols:
            self.tree.heading(col, text=headings[col], command=lambda c=col: self._sort_table(c))
            if col == "N":
                self.tree.column(col, width=40, minwidth=40, stretch=False, anchor='center')
            elif col == "Time":
                self.tree.column(col, width=140, minwidth=100, stretch=True, anchor='center')
            else:
                self.tree.column(col, width=70, minwidth=50, stretch=True, anchor='center')

        for item in self.tree.get_children():
            self.tree.delete(item)
        if self.controller.current_track_df is None or self.controller.current_track_df.empty:
            return
        df = self.controller.current_track_df
        for i, (idx, row) in enumerate(df.iterrows(), start=1):
            time_val = row.get('time', pd.NaT)
            time_str = time_val.strftime('%Y-%m-%d %H:%M:%S') if pd.notnull(time_val) else "---"

            self.tree.insert("", "end", iid=f"track_{idx}", values=(
                i,
                time_str,
                f"{row['lat']:.5f}",
                f"{row['lon']:.5f}",
                f"{u.rctrk_raw_to_track_dose_rate(float(row['dose'])):.1f}",
                f"{row['cps']:.1f}",
                f"{u.meters_to_acc(float(row.get('accuracy', 0.0))):.1f}",
                f"{u.temp_from_c(float(row.get('temperature', 0.0))):.1f}",
            ))

    def _sort_table(self, col):
        current_dir = self.sort_dirs.get(col, True)
        self.sort_dirs[col] = not current_dir
        ascending = current_dir
        
        current_tab = self.controller.notebook.index(self.controller.notebook.select())
        is_peaks = (current_tab != self.controller.notebook.index(self.controller.map_tab))
        
        if is_peaks and self.controller.results_df is not None and not self.controller.results_df.empty:
            if col == "N":
                self.controller.results_df.sort_index(ascending=ascending, inplace=True)
            else:
                col_map = {
                    "Isotope": "Isotope", "Type": "Type", "Energy": "Measured_E", "Lib_E": "Lib_E",
                    "Diff": "Diff", "Intensity": "Intensity", "Sigma": "Sigma",
                    "Lib_FWHM": "Expected_FWHM", "Meas_FWHM": "Measured_FWHM",
                    "Rayleigh": "Rayleigh", "Area": "Area", "Activity": "Activity",
                    "Activity_Unc": "Activity_Unc",
                }
                if col in col_map:
                    self.controller.results_df.sort_values(by=col_map[col], ascending=ascending, inplace=True)
            self.update_peaks()
            
        elif not is_peaks and self.controller.current_track_df is not None and not self.controller.current_track_df.empty:
            if col == "N":
                self.controller.current_track_df.sort_index(ascending=ascending, inplace=True)
            else:
                col_map = {
                    "Time": "time", "Lat": "lat", "Lon": "lon", "Dose": "dose", 
                    "CPS": "cps", "Accuracy": "accuracy", "Temp": "temperature"
                }
                if col in col_map:
                    self.controller.current_track_df.sort_values(by=col_map[col], ascending=ascending, inplace=True)
            self.update_track()

    def _renumber_tree(self):
        for i, item in enumerate(self.tree.get_children(), start=1):
            vals = list(self.tree.item(item, 'values'))
            if vals:
                vals[0] = str(i)
                self.tree.item(item, values=vals)

    def _add_tree_row(self):
        cols = self.tree.cget("columns")
        if not cols: return
        
        current_tab = self.controller.notebook.index(self.controller.notebook.select())
        is_peaks = (current_tab != self.controller.notebook.index(self.controller.map_tab))
        
        dialog = tk.Toplevel(self.controller)
        dialog.title("Add New Row")
        dialog.transient(self.controller)
        dialog.grab_set()
        dialog.configure(bg=self.controller.theme_colors['card'])
        
        frame = ttk.Frame(dialog, padding=15)
        frame.pack(fill=tk.BOTH, expand=True)
        
        entries = {}
        for i, col in enumerate(cols):
            if col == "N": continue
            ttk.Label(frame, text=self.tree.heading(col)['text']).grid(row=i, column=0, sticky='w', pady=5)
            ent = ttk.Entry(frame, width=20)
            ent.grid(row=i, column=1, padx=5, pady=5)
            entries[col] = ent
            
        def on_submit():
            def _val(key):
                return entries[key].get().strip() if key in entries else ""

            try:
                u = self.controller.units
                if is_peaks:
                    if self.controller.results_df is None:
                        self.controller.results_df = pd.DataFrame()
                    new_idx = self.controller.results_df.index.max() + 1 if not self.controller.results_df.empty else 0

                    new_row = {
                        'Isotope': _val('Isotope'),
                        'Type': _val('Type') or 'Gamma',
                        'Chain': 'Manual Entry',  # Protects against U/Th filter crashes
                        'Measured_E': float(_val('Energy') or 0),
                        'Lib_E': float(_val('Lib_E') or 0),
                        'Diff': float(_val('Diff') or 0),
                        'Intensity': float(_val('Intensity') or 0),
                        'Sigma': float(_val('Sigma') or 0),
                        'Expected_FWHM': float(_val('Lib_FWHM') or 0),
                        'Measured_FWHM': float(_val('Meas_FWHM') or 0),
                        'Rayleigh': float(_val('Rayleigh') or 0),
                        'Area': float(_val('Area') or 0),
                        'Uncertainty': 0.0,
                        'Activity': u.activity_to_bq(float(_val('Activity') or 0)),
                        'Activity_Unc': u.activity_to_bq(float(_val('Activity_Unc') or 0)),
                        'Amplitude': 0.0,
                        'Sigma_keV': 1.0,
                        'Channel': 0
                    }
                    new_df = pd.DataFrame([new_row], index=[new_idx])
                    self.controller.results_df = pd.concat([self.controller.results_df, new_df], sort=False)
                    iid_str = f"peak_{new_idx}"

                else:
                    if self.controller.current_track_df is None:
                        self.controller.current_track_df = pd.DataFrame()
                    new_idx = self.controller.current_track_df.index.max() + 1 if not self.controller.current_track_df.empty else 0

                    time_input = _val('Time')
                    try:
                        parsed_time = pd.to_datetime(time_input) if time_input else pd.NaT
                    except Exception:
                        parsed_time = pd.NaT

                    new_row = {
                        'time': parsed_time,
                        'lat': float(_val('Lat') or 0),
                        'lon': float(_val('Lon') or 0),
                        'dose': u.track_dose_rate_to_rctrk_raw(float(_val('Dose') or 0)),
                        'cps': float(_val('CPS') or 0),
                        'accuracy': u.acc_to_meters(float(_val('Accuracy') or 0)),
                        'temperature': u.temp_to_c(float(_val('Temp') or 0)),
                    }
                    new_df = pd.DataFrame([new_row], index=[new_idx])
                    self.controller.current_track_df = pd.concat([self.controller.current_track_df, new_df], sort=False)
                    iid_str = f"track_{new_idx}"

                values = [""] * len(cols)
                values[0] = str(len(self.tree.get_children()) + 1)
                for i, col in enumerate(cols):
                    if col != "N":
                        values[i] = _val(col)

                self.tree.insert("", "end", iid=iid_str, values=tuple(values))
                self._renumber_tree()
                self.controller._force_update_plot()

                if is_peaks:
                    self.controller.update_peak_report()
                else:
                    self.controller.update_track_report()

                dialog.destroy()
            except ValueError:
                messagebox.showerror("Input Error", "Please ensure numerical fields contain valid numbers.", parent=dialog)
                
        ttk.Button(frame, text="Add", style='Accent.TButton', command=on_submit).grid(row=len(cols) + 1, column=0, columnspan=2, pady=10, sticky='ew')

    def _delete_tree_row(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("Selection Required", "Please highlight one or more rows to delete.")
            return
            
        for item in selected:
            if item.startswith("peak_") and self.controller.results_df is not None:
                idx = int(item.split("_")[1])
                if idx in self.controller.results_df.index:
                    self.controller.results_df = self.controller.results_df.drop(idx)
            elif item.startswith("track_") and self.controller.current_track_df is not None:
                idx = int(item.split("_")[1])
                if idx in self.controller.current_track_df.index:
                    self.controller.current_track_df = self.controller.current_track_df.drop(idx)
                    
            self.tree.delete(item)
            
        self._renumber_tree()
        self.controller.spectrum_tab.clear_highlights()
        self.controller.map_tab.clear_highlight()
        self.controller._force_update_plot()
        
        current_tab = self.controller.notebook.index(self.controller.notebook.select())
        if current_tab != self.controller.notebook.index(self.controller.map_tab):
            self.controller.update_peak_report()
        else:
            self.controller.update_track_report()

    def _save_current_table(self):
        all_cols = list(self.tree.cget("columns"))
        if not all_cols or not self.tree.get_children():
            messagebox.showwarning("No Data", "The current table is empty.")
            return

        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv"), ("Text Files", "*.txt"), ("All Files", "*.*")],
        )
        if not file_path:
            return

        try:
            current_tab = self.controller.notebook.index(self.controller.notebook.select())
            is_track = (current_tab == self.controller.notebook.index(self.controller.map_tab))

            if is_track:
                export_cols = all_cols
            else:
                export_cols = [c for c in self.get_visible_peak_columns() if c in all_cols]

            col_indices = [all_cols.index(c) for c in export_cols]
            headings = [self.tree.heading(col)['text'] for col in export_cols]
            data = []
            for item in self.tree.get_children():
                vals = self.tree.item(item, 'values')
                data.append(tuple(vals[idx] for idx in col_indices))

            export_df = pd.DataFrame(data, columns=headings)
            with open(file_path, "w", newline="", encoding="utf-8") as f:
                f.write(self._generate_metadata_header(is_track=is_track))
                if file_path.endswith('.csv'):
                    export_df.to_csv(f, index=False)
                else:
                    f.write(export_df.to_string(index=False))

            messagebox.showinfo("Success", "Table data successfully saved.")
        except Exception as e:
            messagebox.showerror("Save Error", f"An error occurred:\n{str(e)}")

    def export_peaks_table_to_path(self, filepath):
        """Exports the currently displayed photopeak columns from results_df with metadata header."""
        df_res = getattr(self.controller, 'results_df', None)
        if df_res is None or df_res.empty:
            raise ValueError("No identified photopeaks available to save.")

        if getattr(self.controller, "is_live_data_active", False):
            t = getattr(self.controller, "accumulation_time_sec", 0.0)
        else:
            try:
                t = float(self.controller.time_var.get())
            except (AttributeError, ValueError, TypeError, tk.TclError):
                t = getattr(self.controller, "accumulation_time_sec", 0.0)
            if t <= 0.0:
                t = getattr(self.controller, "accumulation_time_sec", 0.0)
        if t <= 0.0:
            t = 1.0

        df_copy = df_res.copy()
        model_name = getattr(self.controller, 'detector_model', 'Radiacode 110')
        apply_activity(df_copy, t, model_name)

        u = self.controller.units
        visible_cols = self.get_visible_peak_columns()
        headings_map = self.get_peak_column_headings()
        headings = [headings_map[col] for col in visible_cols]

        rows = []
        for i, (_, row) in enumerate(df_copy.iterrows(), start=1):
            area = float(row.get("Area", 0.0))
            if pd.isna(area):
                area = 0.0
            activity = float(row.get("Activity", 0.0))
            if pd.isna(activity):
                activity = 0.0
            activity_unc = float(row.get("Activity_Unc", 0.0))
            if pd.isna(activity_unc):
                activity_unc = 0.0

            row_map = {
                "N": i,
                "Isotope": row.get("Isotope", ""),
                "Type": row.get("Type", "Gamma"),
                "Energy": row.get("Measured_E", 0.0),
                "Lib_E": row.get("Lib_E", 0.0),
                "Diff": row.get("Diff", 0.0),
                "Intensity": row.get("Intensity", 0.0),
                "Sigma": row.get("Sigma", 0.0),
                "Lib_FWHM": row.get("Expected_FWHM", 0.0),
                "Meas_FWHM": row.get("Measured_FWHM", 0.0),
                "Rayleigh": row.get("Rayleigh", 0.0),
                "Area": area,
                "Activity": u.format_activity(activity),
                "Activity_Unc": u.format_activity(activity_unc),
            }
            rows.append(tuple(row_map[col] for col in visible_cols))

        export_df = pd.DataFrame(rows, columns=headings)
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            f.write(self._generate_metadata_header(is_track=False))
            if filepath.lower().endswith('.csv'):
                export_df.to_csv(f, index=False)
            else:
                f.write(export_df.to_string(index=False))
                
    def export_spectrum_to_path(self, filepath):
        """Exports the current spectrum with full GammaSpecAnalyzer metadata header directly to filepath."""
        if self.controller.df_sample is None or self.controller.df_sample.empty:
            raise ValueError("There is no spectrum data available to save.")

        df_raw = self.controller.df_sample.copy()
        col_map = {}
        for col in df_raw.columns:
            col_lower = str(col).lower()
            if 'chan' in col_lower:
                col_map[col] = 'Channel [-]'
            elif 'energ' in col_lower:
                col_map[col] = 'Energy [keV]'
            elif 'count' in col_lower or 'cts' in col_lower:
                col_map[col] = 'Counts [-]'

        df_export = df_raw[list(col_map.keys())].rename(columns=col_map)
        sep = ';' if filepath.endswith('.csv') else '\t'

        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            f.write(self._generate_metadata_header())
            df_export.to_csv(f, sep=sep, index=False)

    def _save_spectrum(self):
        # 1. Sanity check: prevent crash if user saves before hardware connects
        if self.controller.df_sample is None or self.controller.df_sample.empty:
            messagebox.showwarning("No Data", "There is no spectrum data available to save yet.")
            return

        filepath = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv"), ("Text Files", "*.txt")],
            title="Save Spectrum Data"
        )
        if not filepath:
            return

        try:
            self.export_spectrum_to_path(filepath)
            messagebox.showinfo("Success", f"Spectrum saved successfully to:\n{filepath}")
        except Exception as e:
            messagebox.showerror("Export Error", f"Failed to save spectrum:\n{str(e)}")

    def _on_tree_click(self, event):
        item = self.tree.identify_row(event.y)
        if item and item in self.tree.selection():
            self.tree.selection_remove(item)
            self.controller.spectrum_tab.clear_highlights()
            self.controller.map_tab.clear_highlight()
            return "break" 

    def _on_tree_select(self, event):
        self.controller.spectrum_tab.clear_highlights()
        self.controller.map_tab.clear_highlight()

        selected = self.tree.selection()
        if not selected: return

        item = self.tree.item(selected[0])
        cols = self.tree.cget("columns")
        
        if "Energy" in cols:
            energy = float(item['values'][3])
            self.controller.spectrum_tab.highlight_peak(energy)
        elif "Lat" in cols:
            lat, lon = float(item['values'][2]), float(item['values'][3])
            self.controller.map_tab.highlight_location(lat, lon)
            
    def _generate_metadata_header(self, is_track: bool = False) -> str:
        """Constructs a standardized, sanitized metadata header for exported files."""
        import os
        import re
        from datetime import datetime

        # Filter to strip all invisible newlines/carriage returns that corrupt formatting
        def clean_str(val):
            return str(val).replace('\n', ' ').replace('\r', ' ').strip()

        def _latex_to_plain(val: str) -> str:
            s = clean_str(val).replace("$", "")
            s = re.sub(r"\\cdot\s*", "·", s)
            s = re.sub(r"\\(?:mathrm|text)\{", "", s)
            s = s.replace("{", "").replace("}", "").replace("_", "").replace("^", "")
            return " ".join(s.split())

        info_str = clean_str(getattr(self.controller, "device_info_str", ""))
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Sample / Track name (+ chemical composition if recognized)
        if is_track:
            sample_label = "Track file            "
            path_var = getattr(self.controller, "path_track", None)
            raw_path = path_var.get() if path_var is not None and hasattr(path_var, "get") else ""
            if raw_path and "Not Selected" not in raw_path:
                sample_str = clean_str(os.path.basename(raw_path))
            else:
                sample_str = "UNKNOWN"
        else:
            sample_label = "Sample name           "
            if getattr(self.controller, "is_live_data_active", False):
                sample_str = "UNKNOWN"
            else:
                path_var = getattr(self.controller, "path_sample", None)
                raw_path = path_var.get() if path_var is not None and hasattr(path_var, "get") else ""
                if not raw_path or "Not Selected" in raw_path:
                    sample_str = "UNKNOWN"
                else:
                    filename = clean_str(os.path.basename(raw_path))
                    chem_formula = ""

                    # 1. Check built-in mineral formulas from ui/spectrum_tab.py
                    try:
                        from ui.spectrum_tab import get_chem_suffix
                        raw_suffix = get_chem_suffix(filename)
                        if raw_suffix:
                            chem_clean = _latex_to_plain(raw_suffix).strip()
                            if chem_clean.startswith("(") and chem_clean.endswith(")"):
                                chem_clean = chem_clean[1:-1].strip()
                            chem_formula = chem_clean
                    except Exception:
                        pass

                    # 2. Fallback: check user-saved fingerprint library metadata
                    if not chem_formula:
                        fp_lib = getattr(self.controller, "fingerprint_library", None) or {}
                        fn_lower = filename.lower()
                        for fp_name, fp_data in sorted(fp_lib.items(), key=lambda kv: len(kv[0]), reverse=True):
                            if len(fp_name) >= 3 and fp_name.lower() in fn_lower:
                                raw_chem = fp_data.get("metadata", {}).get("chem_comp", "")
                                if raw_chem:
                                    chem_formula = _latex_to_plain(raw_chem)
                                    break

                    sample_str = f"{filename} ({chem_formula})" if chem_formula else filename

        model = clean_str(getattr(self.controller, "detector_model", ""))
        if not model or model == "UNKNOWN":
            # Fallback: capture "Radiacode 110"
            m_match = re.search(r"(RadiaCode[\s-]*\d+[A-Z]*)", info_str, re.IGNORECASE)
            model = clean_str(m_match.group(1)) if m_match else "Radiacode 110"

        # Firmware
        fw = clean_str(getattr(self.controller, "firmware_version", ""))
        if not fw or fw == "UNKNOWN":
            fw_match = re.search(r"(?:FW|Firmware)\s*[:=]?\s*([A-Za-z0-9_.-]+)", info_str, re.IGNORECASE)
            fw = clean_str(fw_match.group(1)) if fw_match else "UNKNOWN"

        # Serial number
        serial = clean_str(getattr(self.controller, "serial_number", ""))
        if not serial or serial == "UNKNOWN":
            sn_match = re.search(r"(?:SN|Serial|S/N)\s*[:=]?\s*([A-Za-z0-9_.-]+)", info_str, re.IGNORECASE)
            serial = clean_str(sn_match.group(1)) if sn_match else "UNKNOWN"

        # Nuclear library
        if hasattr(self.controller, '_get_current_library_name'):
            nuc_lib = clean_str(self.controller._get_current_library_name())
        elif hasattr(self, '_get_current_library_name'):
            nuc_lib = clean_str(self._get_current_library_name())
        else:
            nuc_lib = clean_str(
                getattr(self.controller, "active_library",
                getattr(self.controller, "library_name",
                getattr(self, "active_library", "JEFF-3.3")))
            )

        # Detector FWHM [%] and Base Tolerance [keV] from main window
        try:
            fwhm_str = f"{float(self.controller.fwhm_var.get()):.2f} %"
        except (AttributeError, ValueError, TypeError, tk.TclError):
            fwhm_str = "UNKNOWN"

        try:
            tol_str = f"{float(self.controller.tol_var.get()):.2f} keV"
        except (AttributeError, ValueError, TypeError, tk.TclError):
            tol_str = "UNKNOWN"

        # Accumulation time or track duration
        if is_track:
            accum_sec = getattr(self.controller, "track_duration_sec", 0.0)
            if accum_sec <= 0.0 and getattr(self.controller, "current_track_df", None) is not None and not self.controller.current_track_df.empty:
                accum_sec = compute_track_stats(self.controller.current_track_df)["duration_sec"]
            time_label = "Duration"
        else:
            if getattr(self.controller, "is_live_data_active", False):
                accum_sec = getattr(self.controller, "accumulation_time_sec", 0.0)
            else:
                try:
                    accum_sec = float(self.controller.time_var.get())
                except (AttributeError, ValueError, TypeError, tk.TclError):
                    accum_sec = getattr(self.controller, "accumulation_time_sec", 0.0)
            if accum_sec <= 0.0:
                accum_sec = getattr(self.controller, "accumulation_time_sec", 0.0)
            time_label = "Accumulation time"

        mins, secs = divmod(int(accum_sec), 60)
        hours, mins = divmod(mins, 60)
        days, hours = divmod(hours, 24)
        
        time_parts = []
        if days > 0: time_parts.append(f"{days}d")
        if hours > 0: time_parts.append(f"{hours}h")
        if mins > 0: time_parts.append(f"{mins}m")
        time_parts.append(f"{secs}s")
        readable_time = " ".join(time_parts) if time_parts else "0s"

        # Calibration Constants E(x) = c + bx + ax^2
        try:
            a = float(self.controller.cal_tab.cal_a_var.get())
            b = float(self.controller.cal_tab.cal_b_var.get())
            c = float(self.controller.cal_tab.cal_c_var.get())
        except (AttributeError, ValueError):
            a, b, c = 0.0, 1.0, 0.0

        rows = [
            ("Export date & time", current_time),
            ("Units", self.controller.units.summary_str()),
            (sample_label, sample_str),
            ("Detector model", model),
            ("Detector firmware", fw),
            ("Hardware serial", serial),
            ("Nuclear library", nuc_lib),
            ("Detector FWHM", fwhm_str),
            ("Base tolerance", tol_str),
            (time_label, f"{accum_sec:.2f} sec ({readable_time})"),
            ("Calibration curve", "E(x) = a*(x^2) + b*x + c"),
            ("Calibration constants", f"a={a:.6e}, b={b:.6e}, c={c:.6e}"),
        ]

        label_width = max(len(label) for label, _ in rows) + 1  # 22 chars -> 1 space after longest label
        lines = ["# ----- GammaSpecAnalyzer Metadata Header -----"]
        lines.extend(f"# {label:<{label_width}}: {value}" for label, value in rows)
        lines.append("# ---------------------------------------------")
        return "\n".join(lines) + "\n"