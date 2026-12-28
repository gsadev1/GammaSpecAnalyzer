# ui/telemetry_tab.py
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
import numpy as np
import pandas as pd
from datetime import datetime

class TelemetryTab(ttk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, padding=5)
        self.controller = controller

        self.history = {
            'Time': [],
            'H - effective dose rate [µSv/h]': [],
            'H - dose rate uncertainty [%]': [],
            'A - count rate [count/s]': [],
            'A - count rate uncertainty [%]': [],
            'Session dose [µSv]': [],
            'Temperature [°C]': [],
            'Battery [%]': [],
        }
        self._session_dose_usv = 0.0
        self._last_tick_time = None

        self._create_layout()

    def _create_layout(self):
        toolbar_frame = ttk.Frame(self)
        toolbar_frame.pack(fill=tk.X, side=tk.TOP, pady=5)

        ttk.Button(toolbar_frame, text="Save data", command=self.save_csv).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar_frame, text="Clear telemetry", command=self.clear_data).pack(side=tk.LEFT, padx=5)

        ttk.Label(toolbar_frame, text="Logging interval [s]:").pack(side=tk.LEFT, padx=(20, 2))
        self.log_rate_var = tk.DoubleVar(value=1.0)
        cb_rate = ttk.Combobox(
            toolbar_frame,
            textvariable=self.log_rate_var,
            values=[1.0, 5.0, 10.0, 30.0, 60.0],
            state="readonly",
            width=5,
        )
        cb_rate.pack(side=tk.LEFT, padx=5)

        ttk.Label(toolbar_frame, text="Moving average window [s]:").pack(side=tk.LEFT, padx=(20, 2))
        self.avg_window_var = tk.IntVar(value=4)
        entry_avg = ttk.Entry(toolbar_frame, textvariable=self.avg_window_var, width=5)
        entry_avg.pack(side=tk.LEFT, padx=2)
        entry_avg.bind("<Return>", lambda e: self._redraw_plots())
        entry_avg.bind("<FocusOut>", lambda e: self._redraw_plots())

        ttk.Label(toolbar_frame, text="Dose unit:").pack(side=tk.LEFT, padx=(20, 2))
        self.dose_unit_var = tk.StringVar(value="µSv/h")
        cb_unit = ttk.Combobox(
            toolbar_frame,
            textvariable=self.dose_unit_var,
            values=["µSv/h", "nSv/h"],
            state="readonly",
            width=7,
        )
        cb_unit.pack(side=tk.LEFT, padx=5)
        cb_unit.bind("<<ComboboxSelected>>", lambda e: self._redraw_plots())
        
        self.show_uncertainty_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            toolbar_frame,
            text="Show uncertainty (±%)",
            variable=self.show_uncertainty_var,
            command=self._redraw_plots,
        ).pack(side=tk.LEFT, padx=(18, 5))

        self.fig, self.axs = plt.subplots(5, 1, figsize=(10, 9), sharex=True)
        self.fig.subplots_adjust(hspace=0.25)

        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self.nav_toolbar = NavigationToolbar2Tk(self.canvas, self)
        self.nav_toolbar.update()
        self.nav_toolbar.pack(fill=tk.X, side=tk.BOTTOM)

        self.apply_theme()

    def _get_theme_colors(self):
        if hasattr(self.controller, 'theme_colors'):
            return self.controller.theme_colors
        if hasattr(self.controller, 'get_theme_colors'):
            return self.controller.get_theme_colors()
        return {'card': '#ffffff', 'plot_bg': '#ffffff', 'fg': '#000000'}

    def _apply_current_theme_colors(self):
        """Applies theme colors to the figure, all 5 axes, and the Tk canvas container."""
        tc = self._get_theme_colors()
        fig_bg = tc.get('card', '#ffffff')
        ax_bg = tc.get('plot_bg', '#ffffff')
        text_fg = tc.get('fg', '#000000')
        is_dark = getattr(self.controller, 'is_dark_theme', False)
        grid_alpha = 0.15 if is_dark else 0.1

        if hasattr(self, 'canvas'):
            try:
                self.canvas.get_tk_widget().config(bg=fig_bg)
            except Exception:
                pass

        self.fig.set_facecolor(fig_bg)

        for i, ax in enumerate(self.axs):
            ax.set_facecolor(ax_bg)
            ax.tick_params(colors=text_fg, which='both', labelsize=8, labelbottom=(i == len(self.axs) - 1))
            ax.xaxis.label.set_color(text_fg)
            ax.yaxis.label.set_color(text_fg)
            for spine in ax.spines.values():
                spine.set_color(text_fg)
                spine.set_alpha(0.4)
            ax.grid(True, which='both', color=text_fg, alpha=grid_alpha)

            if ax.get_title():
                ax.set_title(ax.get_title(), fontsize=10, fontweight='bold', pad=6, color=text_fg)

            for txt in ax.texts:
                txt.set_color(text_fg)

            leg = ax.get_legend()
            if leg:
                leg.get_frame().set_facecolor(fig_bg)
                leg.get_frame().set_edgecolor(text_fg)
                for text in leg.get_texts():
                    text.set_color(text_fg)

    def update_telemetry(self, data_dict):
        now = datetime.now()
        dose_rate = float(data_dict.get('dose_rate', 0.0) or 0.0)
        cps = float(data_dict.get('cps', 0.0) or 0.0)

        # Integrate Session Dose on every incoming tick: dose_rate [µSv/h] * dt [s] / 3600
        if self._last_tick_time is not None:
            dt_sec = (now - self._last_tick_time).total_seconds()
            if 0.0 < dt_sec <= 15.0:
                self._session_dose_usv += dose_rate * (dt_sec / 3600.0)
        self._last_tick_time = now

        if self.history['Time']:
            delta = (now - self.history['Time'][-1]).total_seconds()
            if delta < self.log_rate_var.get():
                return

        dose_err = data_dict.get('dose_rate_err_pct', None)
        cps_err = data_dict.get('cps_err_pct', None)
        temp_val = data_dict.get('temperature', None)
        batt_val = data_dict.get('battery', None)

        self.history['Time'].append(now)
        self.history['H - effective dose rate [µSv/h]'].append(dose_rate)
        self.history['H - dose rate uncertainty [%]'].append(float(dose_err) if dose_err is not None else np.nan)
        self.history['A - count rate [count/s]'].append(cps)
        self.history['A - count rate uncertainty [%]'].append(float(cps_err) if cps_err is not None else np.nan)
        self.history['Session dose [µSv]'].append(self._session_dose_usv)
        self.history['Temperature [°C]'].append(float(temp_val) if temp_val is not None else np.nan)
        self.history['Battery [%]'].append(float(batt_val) if batt_val is not None else np.nan)

        if self.winfo_ismapped():
            self._redraw_plots()

    def _redraw_plots(self, force_draw=False):
        for ax in self.axs:
            ax.clear()

        self._apply_current_theme_colors()

        tc = self._get_theme_colors()
        text_fg = tc.get('fg', '#000000')
        fig_bg = tc.get('card', '#ffffff')

        current_unit = self.dose_unit_var.get()
        scale_factor = 1000.0 if current_unit == "nSv/h" else 1.0
        accum_unit = "nSv" if current_unit == "nSv/h" else "µSv"

        # Always keep axis labels visible even when cleared
        self.axs[0].set_ylabel(f'Dose rate\n[{current_unit}]', color=text_fg, fontsize=9)
        self.axs[1].set_ylabel('Count rate\n[count/s]', color=text_fg, fontsize=9)
        self.axs[2].set_ylabel(f'Session dose\n[{accum_unit}]', color=text_fg, fontsize=9)
        self.axs[3].set_ylabel('Device temperature\n[°C]', color=text_fg, fontsize=9)
        self.axs[4].set_ylabel('Battery\n[%]', color=text_fg, fontsize=9)

        if not self.history['Time']:
            self.axs[4].set_ylim(0, 105)
            self.fig.tight_layout(h_pad=0.35)
            if force_draw:
                self.canvas.draw()
            else:
                self.canvas.draw_idle()
            return

        times = pd.to_datetime(self.history['Time'])
        dose_raw = [d * scale_factor for d in self.history['H - effective dose rate [µSv/h]']]
        count_raw = self.history['A - count rate [count/s]']
        dose_err_arr = np.array(self.history['H - dose rate uncertainty [%]'], dtype=float)
        count_err_arr = np.array(self.history['A - count rate uncertainty [%]'], dtype=float)
        session_dose = [d * scale_factor for d in self.history['Session dose [µSv]']]
        temp_arr = np.array(self.history['Temperature [°C]'], dtype=float)
        batt_arr = np.array(self.history['Battery [%]'], dtype=float)

        try:
            window_s = int(self.avg_window_var.get())
        except (ValueError, AttributeError, tk.TclError):
            window_s = 5

        # --- Plot 1 & 2: Effective Dose Rate & Count Rate ---
        if window_s > 1:
            df = pd.DataFrame({'Dose': dose_raw, 'Count': count_raw}, index=times)
            df_smooth = df.rolling(f'{window_s} s', min_periods=1).mean()

            self.axs[0].plot(times, dose_raw, color='red', alpha=0.3, linewidth=1, label='Raw data')
            self.axs[0].plot(times, df_smooth['Dose'], color='red', linewidth=2, label=f'{window_s} s avg.')

            self.axs[1].plot(times, count_raw, color='blue', alpha=0.3, linewidth=1, label='Raw data')
            self.axs[1].plot(times, df_smooth['Count'], color='blue', linewidth=2, label=f'{window_s} s avg.')
        else:
            self.axs[0].plot(times, dose_raw, color='red', linewidth=2, label='Raw data')
            self.axs[1].plot(times, count_raw, color='blue', linewidth=2, label='Raw data')
            
        if self.show_uncertainty_var.get():
            dose_arr = np.array(dose_raw, dtype=float)
            valid_d_err = ~np.isnan(dose_err_arr)
            if np.any(valid_d_err):
                d_lo = np.maximum(0.0, dose_arr * (1.0 - dose_err_arr / 100.0))
                d_hi = dose_arr * (1.0 + dose_err_arr / 100.0)
                last_d_err = dose_err_arr[valid_d_err][-1]
                self.axs[0].fill_between(
                    times, d_lo, d_hi,
                    where=valid_d_err,
                    color='red', alpha=0.15, linewidth=0,
                    label=f'Uncertainty (±{last_d_err:.1f} %)',
                )

            count_arr = np.array(count_raw, dtype=float)
            valid_c_err = ~np.isnan(count_err_arr)
            if np.any(valid_c_err):
                c_lo = np.maximum(0.0, count_arr * (1.0 - count_err_arr / 100.0))
                c_hi = count_arr * (1.0 + count_err_arr / 100.0)
                last_c_err = count_err_arr[valid_c_err][-1]
                self.axs[1].fill_between(
                    times, c_lo, c_hi,
                    where=valid_c_err,
                    color='blue', alpha=0.15, linewidth=0,
                    label=f'Uncertainty (±{last_c_err:.1f} %)',
                )

        # --- Plot 3: Cumulative Session Dose ---
        dose_fmt = f"{session_dose[-1]:.1f}" if accum_unit == "nSv" else f"{session_dose[-1]:.4f}"
        self.axs[2].plot(
            times,
            session_dose,
            color='#16a34a',
            linewidth=2,
            label=f'Session dose ({dose_fmt} {accum_unit})',
        )

        # --- Plot 4: Device Temperature ---
        valid_temp = ~np.isnan(temp_arr)
        if np.any(valid_temp):
            t_times = times[valid_temp]
            t_vals = temp_arr[valid_temp]
            marker = 'o' if len(t_vals) < 15 else None
            self.axs[3].plot(
                t_times,
                t_vals,
                color='#f97316',
                linewidth=2,
                marker=marker,
                markersize=3,
                label=f'Current temp. ({t_vals[-1]:.1f} °C)',
            )
            t_min, t_max = float(np.min(t_vals)), float(np.max(t_vals))
            if (t_max - t_min) < 1.0:
                t_mid = 0.5 * (t_min + t_max)
                self.axs[3].set_ylim(t_mid - 0.5, t_mid + 0.5)
            self.axs[3].ticklabel_format(axis='y', style='plain', useOffset=False)
        else:
            self.axs[3].text(
                0.5, 0.5, 'Waiting for temperature telemetry...',
                transform=self.axs[3].transAxes,
                ha='center', va='center', alpha=0.6, fontsize=9, color=text_fg,
            )

        # --- Plot 5: Battery Level ---
        valid_batt = ~np.isnan(batt_arr)
        if np.any(valid_batt):
            b_times = times[valid_batt]
            b_vals = batt_arr[valid_batt]
            marker = 'o' if len(b_vals) < 15 else None
            self.axs[4].plot(
                b_times,
                b_vals,
                color='#a855f7',
                linewidth=2,
                marker=marker,
                markersize=3,
                label=f'Battery ({b_vals[-1]:.0f} %)',
            )
        else:
            self.axs[4].text(
                0.5, 0.5, 'Waiting for battery telemetry (RareData)...',
                transform=self.axs[4].transAxes,
                ha='center', va='center', alpha=0.6, fontsize=9, color=text_fg,
            )
        self.axs[4].set_ylim(0, 105)

        for i, ax in enumerate(self.axs):
            ax.grid(True, alpha=0.2, color=text_fg)
            ax.tick_params(colors=text_fg, which='both', labelsize=8, labelbottom=(i == len(self.axs) - 1))
            handles, _ = ax.get_legend_handles_labels()
            if handles:
                leg = ax.legend(loc='upper left', fontsize='x-small')
                leg.get_frame().set_facecolor(fig_bg)
                leg.get_frame().set_edgecolor(text_fg)
                for text in leg.get_texts():
                    text.set_color(text_fg)

        self.fig.autofmt_xdate()
        self.fig.tight_layout(h_pad=0.35)
        self.canvas.draw_idle()

    def export_csv(self, path):
        """Writes recorded telemetry history directly to disk (used by manual save & auto-save)."""
        if not self.history['Time']:
            raise ValueError("No telemetry data available to save.")

        df = pd.DataFrame(self.history)
        if path.endswith('.csv'):
            df.to_csv(path, index=False)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(df.to_string(index=False))

    def save_csv(self):
        if not self.history['Time']:
            return

        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv"), ("Text Files", "*.txt")],
        )
        if not path:
            return

        try:
            self.export_csv(path)
            messagebox.showinfo("Saved", f"Telemetry data saved to {path}")
        except Exception as e:
            messagebox.showerror("Save Error", f"Failed to save telemetry:\n{str(e)}")

    def clear_data(self):
        for k in self.history:
            self.history[k].clear()
        self._session_dose_usv = 0.0
        self._last_tick_time = None
        self._redraw_plots(force_draw=True)
        if hasattr(self, 'nav_toolbar'):
            self.nav_toolbar.update()

    def apply_theme(self):
        self._apply_current_theme_colors()
        if hasattr(self, 'canvas'):
            self.canvas.draw_idle()