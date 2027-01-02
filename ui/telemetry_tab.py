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
            'Session dose uncertainty [µSv]': [],
            'Session dose uncertainty [%]': [],
            'Temperature [°C]': [],
            'Battery [%]': [],
        }
        self._session_dose_usv = 0.0
        self._session_dose_var_usv2 = 0.0
        self._last_dose_dispersion = 1.5
        self._last_tick_time = None
        self._usb_power = False

        # Live-update artist cache
        self._live_artists = {}
        self._live_state_key = None
        self._home_xlim = None
        self._last_auto_xlim = None
        self._resize_job = None

        self._create_layout()
    
    @property
    def session_dose_uncertainty_usv(self):
        return 2.0 * float(np.sqrt(max(self._session_dose_var_usv2, 0.0)))
        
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
        init_units = (
            self.controller.units.telemetry_dose_rate_units()
            if hasattr(self.controller, 'units')
            else ["µSv/h", "nSv/h"]
        )
        self.dose_unit_var = tk.StringVar(value=init_units[0])
        self.cb_unit = ttk.Combobox(
            toolbar_frame,
            textvariable=self.dose_unit_var,
            values=init_units,
            state="readonly",
            width=9,
        )
        self.cb_unit.pack(side=tk.LEFT, padx=5)
        self.cb_unit.bind("<<ComboboxSelected>>", self._on_dose_unit_selected)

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
        self.canvas.mpl_connect('resize_event', self._on_canvas_resize)

        self.nav_toolbar = NavigationToolbar2Tk(self.canvas, self)
        self.nav_toolbar.update()
        self.nav_toolbar.pack(fill=tk.X, side=tk.BOTTOM)

        self.apply_theme()
        
    def _on_dose_unit_selected(self, _event=None):
        if hasattr(self.controller, '_save_settings'):
            self.controller._save_settings()
        self._redraw_plots()

    def apply_units(self):
        """Syncs the dose unit dropdown to the active radiation unit family and redraws with active units."""
        u = self.controller.units
        valid_units = u.telemetry_dose_rate_units()
        if hasattr(self, 'cb_unit'):
            self.cb_unit.config(values=valid_units)
        if self.dose_unit_var.get() not in valid_units:
            self.dose_unit_var.set(valid_units[0])
        self._redraw_plots()

    def _on_canvas_resize(self, _event):
        if self._resize_job is not None:
            try:
                self.after_cancel(self._resize_job)
            except Exception:
                pass
        self._resize_job = self.after(100, self._refit_layout)

    def _refit_layout(self):
        self._resize_job = None
        if not self.winfo_exists():
            return
        try:
            self.fig.tight_layout(h_pad=0.35)
            self.canvas.draw_idle()
        except Exception:
            pass

    def _invalidate_live_cache(self):
        self._live_artists.clear()
        self._live_state_key = None
        self._home_xlim = None
        self._last_auto_xlim = None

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

    @staticmethod
    def _set_padded_ylim(ax, y_min, y_max, clamp_zero=True):
        """Sets clean y-limits with 5% headroom without triggering singular-limit warnings."""
        y_min = float(y_min)
        y_max = float(y_max)
        span = y_max - y_min
        if span <= 0.0:
            pad = max(abs(y_max) * 0.05, 1e-4)
        else:
            pad = span * 0.05
        lo = max(0.0, y_min - pad) if clamp_zero else (y_min - pad)
        hi = y_max + pad
        if hi <= lo:
            hi = lo + 1e-4
        ax.set_ylim(lo, hi)

    def _is_user_zoomed(self):
        """Returns True if the user zoomed/panned away from the auto-scrolling x-limits."""
        if self._last_auto_xlim is None:
            return False
        cur = self.axs[0].get_xlim()
        tol = 1e-9
        # If user clicked Home, Matplotlib restores _home_xlim -> resume live auto-scrolling
        if self._home_xlim is not None:
            if abs(cur[0] - self._home_xlim[0]) <= tol and abs(cur[1] - self._home_xlim[1]) <= tol:
                return False
        return (
            abs(cur[0] - self._last_auto_xlim[0]) > tol
            or abs(cur[1] - self._last_auto_xlim[1]) > tol
        )

    def _compute_plot_payload(self):
        """Prepares scaled telemetry arrays, rolling averages, uncertainty envelopes, and structural state key."""
        tc = self._get_theme_colors()
        u = self.controller.units
        valid_units = u.telemetry_dose_rate_units()
        current_unit = self.dose_unit_var.get()
        if current_unit not in valid_units:
            current_unit = valid_units[0]
            self.dose_unit_var.set(current_unit)
        scale_factor = u.dose_scale_from_usv(current_unit)
        accum_unit = u.rate_to_dose_unit(current_unit)
        temp_unit = u.temp_unit()

        times = pd.to_datetime(self.history['Time'])
        dose_arr = np.asarray(self.history['H - effective dose rate [µSv/h]'], dtype=float) * scale_factor
        count_arr = np.asarray(self.history['A - count rate [count/s]'], dtype=float)
        dose_err_arr = np.asarray(self.history['H - dose rate uncertainty [%]'], dtype=float)
        count_err_arr = np.asarray(self.history['A - count rate uncertainty [%]'], dtype=float)
        session_usv_arr = np.asarray(self.history['Session dose [µSv]'], dtype=float)
        session_arr = session_usv_arr * scale_factor
        session_unc_usv_arr = np.asarray(self.history['Session dose uncertainty [µSv]'], dtype=float)
        session_unc_arr = session_unc_usv_arr * scale_factor
        session_unc_pct_arr = np.asarray(self.history['Session dose uncertainty [%]'], dtype=float)        
        temp_arr = u.temp_from_c(np.asarray(self.history['Temperature [°C]'], dtype=float))
        batt_arr = np.asarray(self.history['Battery [%]'], dtype=float)

        try:
            window_s = int(self.avg_window_var.get())
        except (ValueError, AttributeError, tk.TclError):
            window_s = 5

        dose_smooth = None
        count_smooth = None
        if window_s > 1:
            df = pd.DataFrame({'Dose': dose_arr, 'Count': count_arr}, index=times)
            df_smooth = df.rolling(f'{window_s} s', min_periods=1).mean()
            dose_smooth = df_smooth['Dose'].to_numpy(dtype=float)
            count_smooth = df_smooth['Count'].to_numpy(dtype=float)

        show_unc = bool(self.show_uncertainty_var.get())
        valid_d_err = ~np.isnan(dose_err_arr)
        valid_c_err = ~np.isnan(count_err_arr)
        has_d_err = bool(show_unc and np.any(valid_d_err))
        has_c_err = bool(show_unc and np.any(valid_c_err))
        
        valid_s_err = (
            (~np.isnan(session_unc_arr))
            & (~np.isnan(session_unc_pct_arr))
            & (session_arr > 0.0)
        )
        has_s_err = bool(show_unc and np.any(valid_s_err))

        valid_temp = ~np.isnan(temp_arr)
        valid_batt = ~np.isnan(batt_arr)
        has_temp = bool(np.any(valid_temp))
        has_batt = bool(np.any(valid_batt))

        state_key = (
            current_unit,
            temp_unit,
            window_s if window_s > 1 else 1,
            has_d_err,
            has_c_err,
            has_s_err,
            has_temp,
            has_batt,
            bool(getattr(self.controller, 'is_dark_theme', False)),
            tc.get('card'),
            tc.get('plot_bg'),
            tc.get('fg'),
        )

        return {
            'tc': tc,
            'current_unit': current_unit,
            'accum_unit': accum_unit,
            'temp_unit': temp_unit,
            'times': times,
            'dose_arr': dose_arr,
            'count_arr': count_arr,
            'dose_smooth': dose_smooth,
            'count_smooth': count_smooth,
            'window_s': window_s,
            'dose_err_arr': dose_err_arr,
            'count_err_arr': count_err_arr,
            'valid_d_err': valid_d_err,
            'valid_c_err': valid_c_err,
            'has_d_err': has_d_err,
            'has_c_err': has_c_err,
            'session_usv_last': float(session_usv_arr[-1]) if len(session_usv_arr) > 0 else 0.0,
            'session_arr': session_arr,
            'session_unc_usv_last': float(session_unc_usv_arr[valid_s_err][-1]) if np.any(valid_s_err) else 0.0,
            'session_unc_arr': session_unc_arr,
            'session_unc_pct_arr': session_unc_pct_arr,
            'valid_s_err': valid_s_err,
            'has_s_err': has_s_err,
            'temp_arr': temp_arr,
            'valid_temp': valid_temp,
            'has_temp': has_temp,
            'batt_arr': batt_arr,
            'valid_batt': valid_batt,
            'has_batt': has_batt,
            'usb_power': bool(self._usb_power),
            'state_key': state_key,
        }

    def update_telemetry(self, data_dict):
        now = datetime.now()
        dose_rate = float(data_dict.get('dose_rate', 0.0) or 0.0)
        cps = float(data_dict.get('cps', 0.0) or 0.0)
        dose_err = data_dict.get('dose_rate_err_pct', None)
        cps_err = data_dict.get('cps_err_pct', None)
        self._usb_power = bool(data_dict.get('usb_power', False))

        # Update spectral dose-dispersion factor gamma = e_H / e_R when neither channel is clamped at 50%
        if (
            dose_err is not None
            and cps_err is not None
            and float(dose_err) > 0.0
            and float(cps_err) > 0.0
            and float(dose_err) < 49.5
            and float(cps_err) < 49.5
        ):
            raw_gamma = float(dose_err) / float(cps_err)
            self._last_dose_dispersion = float(np.clip(raw_gamma, 1.0, 5.0))

        # Integrate Session Dose and its 1-sigma variance on every incoming tick
        if self._last_tick_time is not None:
            dt_sec = (now - self._last_tick_time).total_seconds()
            if 0.0 < dt_sec <= 15.0:
                d_step = dose_rate * (dt_sec / 3600.0)
                self._session_dose_usv += d_step
                if dose_rate > 0.0 and cps > 0.0:
                    gamma = self._last_dose_dispersion
                    self._session_dose_var_usv2 += (
                        ((dose_rate / 3600.0) ** 2) * (gamma ** 2) * (dt_sec / cps)
                    )
        self._last_tick_time = now

        if self.history['Time']:
            delta = (now - self.history['Time'][-1]).total_seconds()
            if delta < self.log_rate_var.get():
                return

        temp_val = data_dict.get('temperature', None)
        batt_val = data_dict.get('battery', None)

        if self._session_dose_usv > 0.0 and self._session_dose_var_usv2 > 0.0:
            sess_unc_usv = 2.0 * float(np.sqrt(self._session_dose_var_usv2))
            sess_unc_pct = 100.0 * sess_unc_usv / self._session_dose_usv
        else:
            sess_unc_usv = 0.0
            sess_unc_pct = 0.0

        self.history['Time'].append(now)
        self.history['H - effective dose rate [µSv/h]'].append(dose_rate)
        self.history['H - dose rate uncertainty [%]'].append(float(dose_err) if dose_err is not None else np.nan)
        self.history['A - count rate [count/s]'].append(cps)
        self.history['A - count rate uncertainty [%]'].append(float(cps_err) if cps_err is not None else np.nan)
        self.history['Session dose [µSv]'].append(self._session_dose_usv)
        self.history['Session dose uncertainty [µSv]'].append(sess_unc_usv)
        self.history['Session dose uncertainty [%]'].append(sess_unc_pct)
        self.history['Temperature [°C]'].append(float(temp_val) if temp_val is not None else np.nan)
        self.history['Battery [%]'].append(float(batt_val) if batt_val is not None else np.nan)

        if self.winfo_ismapped():
            self._update_live_plots()

    def _redraw_plots(self, force_draw=False):
        """Full 5-subplot rebuild (first tick, clear, settings/theme change, or sensor arrival)."""
        self._invalidate_live_cache()
        for ax in self.axs:
            ax.clear()

        self._apply_current_theme_colors()

        tc = self._get_theme_colors()
        text_fg = tc.get('fg', '#000000')
        fig_bg = tc.get('card', '#ffffff')

        u = self.controller.units
        current_unit = self.dose_unit_var.get()
        accum_unit = u.rate_to_dose_unit(current_unit)
        temp_unit = u.temp_unit()

        # Always keep axis labels visible even when cleared
        self.axs[0].set_ylabel(f'Dose rate\n[{current_unit}]', color=text_fg, fontsize=9)
        self.axs[1].set_ylabel('Count rate\n[cps]', color=text_fg, fontsize=9)
        self.axs[2].set_ylabel(f'Session dose\n[{accum_unit}]', color=text_fg, fontsize=9)
        self.axs[3].set_ylabel(f'Device temperature\n[{temp_unit}]', color=text_fg, fontsize=9)
        self.axs[4].set_ylabel('Battery\n[%]', color=text_fg, fontsize=9)

        if not self.history['Time']:
            self.axs[4].set_ylim(0, 105)
            self.fig.tight_layout(h_pad=0.35)
            if force_draw:
                self.canvas.draw()
            else:
                self.canvas.draw_idle()
            return

        p = self._compute_plot_payload()
        times = p['times']
        dose_arr = p['dose_arr']
        count_arr = p['count_arr']
        window_s = p['window_s']

        # --- Plot 1 & 2: Effective Dose Rate & Count Rate ---
        if window_s > 1:
            self._live_artists['dose_raw'], = self.axs[0].plot(
                times, dose_arr, color='red', alpha=0.3, linewidth=1, zorder=2, label='Raw data'
            )
            self._live_artists['dose_avg'], = self.axs[0].plot(
                times, p['dose_smooth'], color='red', linewidth=2, zorder=3, label=f'{window_s} s avg.'
            )
            self._live_artists['count_raw'], = self.axs[1].plot(
                times, count_arr, color='blue', alpha=0.3, linewidth=1, zorder=2, label='Raw data'
            )
            self._live_artists['count_avg'], = self.axs[1].plot(
                times, p['count_smooth'], color='blue', linewidth=2, zorder=3, label=f'{window_s} s avg.'
            )
        else:
            self._live_artists['dose_raw'], = self.axs[0].plot(
                times, dose_arr, color='red', linewidth=2, zorder=3, label='Raw data'
            )
            self._live_artists['count_raw'], = self.axs[1].plot(
                times, count_arr, color='blue', linewidth=2, zorder=3, label='Raw data'
            )

        if p['has_d_err']:
            d_lo = np.maximum(0.0, dose_arr * (1.0 - p['dose_err_arr'] / 100.0))
            d_hi = dose_arr * (1.0 + p['dose_err_arr'] / 100.0)
            last_d_err = p['dose_err_arr'][p['valid_d_err']][-1]
            self._live_artists['dose_unc_poly'] = self.axs[0].fill_between(
                times, d_lo, d_hi,
                where=p['valid_d_err'],
                color='red', alpha=0.15, linewidth=0, zorder=1,
                label=f'Uncertainty (±{last_d_err:.1f} %)',
            )

        if p['has_c_err']:
            c_lo = np.maximum(0.0, count_arr * (1.0 - p['count_err_arr'] / 100.0))
            c_hi = count_arr * (1.0 + p['count_err_arr'] / 100.0)
            last_c_err = p['count_err_arr'][p['valid_c_err']][-1]
            self._live_artists['count_unc_poly'] = self.axs[1].fill_between(
                times, c_lo, c_hi,
                where=p['valid_c_err'],
                color='blue', alpha=0.15, linewidth=0, zorder=1,
                label=f'Uncertainty (±{last_c_err:.1f} %)',
            )

        # --- Plot 3: Cumulative Session Dose ---
        session_arr = p['session_arr']
        session_lbl = u.format_dose_value(p['session_usv_last'], accum_unit)
        self._live_artists['session_line'], = self.axs[2].plot(
            times,
            session_arr,
            color='#16a34a',
            linewidth=2,
            zorder=3,
            label=f'Session dose ({session_lbl})',
        )
        if p['has_s_err']:
            s_lo = np.maximum(0.0, session_arr - p['session_unc_arr'])
            s_hi = session_arr + p['session_unc_arr']
            last_s_pct = p['session_unc_pct_arr'][p['valid_s_err']][-1]
            s_unc_lbl = u.format_dose_value(p['session_unc_usv_last'], accum_unit)
            self._live_artists['session_unc_poly'] = self.axs[2].fill_between(
                times, s_lo, s_hi,
                where=p['valid_s_err'],
                color='#16a34a', alpha=0.18, linewidth=0, zorder=1,
                label=f'Uncertainty ±2σ ({s_unc_lbl}, ±{last_s_pct:.1f} %)',
            )

        # --- Plot 4: Device Temperature ---
        if p['has_temp']:
            t_times = times[p['valid_temp']]
            t_vals = p['temp_arr'][p['valid_temp']]
            marker = 'o' if len(t_vals) < 15 else 'None'
            self._live_artists['temp_line'], = self.axs[3].plot(
                t_times,
                t_vals,
                color='#f97316',
                linewidth=2,
                marker=marker,
                markersize=3,
                label=f'Current temp. ({t_vals[-1]:.1f} {temp_unit})',
            )
            t_min, t_max = float(np.min(t_vals)), float(np.max(t_vals))
            min_span = u.temp_min_span()
            if (t_max - t_min) < min_span:
                t_mid = 0.5 * (t_min + t_max)
                self.axs[3].set_ylim(t_mid - 0.5 * min_span, t_mid + 0.5 * min_span)
            self.axs[3].ticklabel_format(axis='y', style='plain', useOffset=False)
        else:
            self.axs[3].text(
                0.5, 0.5, 'Waiting for temperature telemetry...',
                transform=self.axs[3].transAxes,
                ha='center', va='center', alpha=0.6, fontsize=9, color=text_fg,
            )

        # --- Plot 5: Battery Level ---
        if p['has_batt']:
            b_times = times[p['valid_batt']]
            b_vals = p['batt_arr'][p['valid_batt']]
            marker = 'o' if len(b_vals) < 15 else 'None'
            batt_suffix = ", USB power" if p['usb_power'] else ""
            self._live_artists['batt_line'], = self.axs[4].plot(
                b_times,
                b_vals,
                color='#a855f7',
                linewidth=2,
                marker=marker,
                markersize=3,
                label=f"Battery ({b_vals[-1]:.0f} %{batt_suffix})",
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
                leg_texts = leg.get_texts()
                for text in leg_texts:
                    text.set_color(text_fg)
                if i == 0 and p['has_d_err'] and leg_texts:
                    self._live_artists['dose_unc_leg_text'] = leg_texts[-1]
                elif i == 1 and p['has_c_err'] and leg_texts:
                    self._live_artists['count_unc_leg_text'] = leg_texts[-1]
                elif i == 2 and leg_texts:
                    self._live_artists['session_leg_text'] = leg_texts[0]
                    if p['has_s_err'] and len(leg_texts) > 1:
                        self._live_artists['session_unc_leg_text'] = leg_texts[-1]
                elif i == 3 and p['has_temp'] and leg_texts:
                    self._live_artists['temp_leg_text'] = leg_texts[0]
                elif i == 4 and p['has_batt'] and leg_texts:
                    self._live_artists['batt_leg_text'] = leg_texts[0]

        self.fig.autofmt_xdate()
        self.fig.tight_layout(h_pad=0.35)

        self._live_state_key = p['state_key']
        self._home_xlim = self.axs[0].get_xlim()
        self._last_auto_xlim = self._home_xlim

        if hasattr(self, 'nav_toolbar'):
            self.nav_toolbar.update()
            self.nav_toolbar.push_current()

        if force_draw:
            self.canvas.draw()
        else:
            self.canvas.draw_idle()

    def _update_live_plots(self):
        """Fast Level 2 in-place update across all 5 telemetry subplots."""
        if not self.history['Time']:
            self._redraw_plots()
            return

        p = self._compute_plot_payload()
        dose_line = self._live_artists.get('dose_raw')
        if (
            self._live_state_key != p['state_key']
            or dose_line is None
            or dose_line.axes is not self.axs[0]
        ):
            self._redraw_plots()
            return

        times = p['times']
        dose_arr = p['dose_arr']
        count_arr = p['count_arr']
        user_zoomed = self._is_user_zoomed()

        # 1. Update Dose Rate & Count Rate lines (+ optional uncertainty bands)
        self._live_artists['dose_raw'].set_data(times, dose_arr)
        self._live_artists['count_raw'].set_data(times, count_arr)
        if p['window_s'] > 1:
            self._live_artists['dose_avg'].set_data(times, p['dose_smooth'])
            self._live_artists['count_avg'].set_data(times, p['count_smooth'])

        d_min = float(np.min(dose_arr))
        d_max = float(np.max(dose_arr))
        if p['has_d_err']:
            d_lo = np.maximum(0.0, dose_arr * (1.0 - p['dose_err_arr'] / 100.0))
            d_hi = dose_arr * (1.0 + p['dose_err_arr'] / 100.0)
            old_poly = self._live_artists.get('dose_unc_poly')
            if old_poly is not None:
                try:
                    old_poly.remove()
                except Exception:
                    pass
            self._live_artists['dose_unc_poly'] = self.axs[0].fill_between(
                times, d_lo, d_hi,
                where=p['valid_d_err'],
                color='red', alpha=0.15, linewidth=0, zorder=1,
                label='_nolegend_',
            )
            last_d_err = p['dose_err_arr'][p['valid_d_err']][-1]
            leg_txt = self._live_artists.get('dose_unc_leg_text')
            if leg_txt is not None:
                leg_txt.set_text(f'Uncertainty (±{last_d_err:.1f} %)')
            d_min = min(d_min, float(np.nanmin(d_lo[p['valid_d_err']])))
            d_max = max(d_max, float(np.nanmax(d_hi[p['valid_d_err']])))

        c_min = float(np.min(count_arr))
        c_max = float(np.max(count_arr))
        if p['has_c_err']:
            c_lo = np.maximum(0.0, count_arr * (1.0 - p['count_err_arr'] / 100.0))
            c_hi = count_arr * (1.0 + p['count_err_arr'] / 100.0)
            old_poly = self._live_artists.get('count_unc_poly')
            if old_poly is not None:
                try:
                    old_poly.remove()
                except Exception:
                    pass
            self._live_artists['count_unc_poly'] = self.axs[1].fill_between(
                times, c_lo, c_hi,
                where=p['valid_c_err'],
                color='blue', alpha=0.15, linewidth=0, zorder=1,
                label='_nolegend_',
            )
            last_c_err = p['count_err_arr'][p['valid_c_err']][-1]
            leg_txt = self._live_artists.get('count_unc_leg_text')
            if leg_txt is not None:
                leg_txt.set_text(f'Uncertainty (±{last_c_err:.1f} %)')
            c_min = min(c_min, float(np.nanmin(c_lo[p['valid_c_err']])))
            c_max = max(c_max, float(np.nanmax(c_hi[p['valid_c_err']])))

        # 2. Update Session Dose (+ optional 1-sigma uncertainty band)
        u = self.controller.units
        session_arr = p['session_arr']
        self._live_artists['session_line'].set_data(times, session_arr)
        accum_unit = p['accum_unit']
        if 'session_leg_text' in self._live_artists:
            session_lbl = u.format_dose_value(p['session_usv_last'], accum_unit)
            self._live_artists['session_leg_text'].set_text(f'Session dose ({session_lbl})')

        s_min = float(np.min(session_arr))
        s_max = float(np.max(session_arr))
        if p['has_s_err']:
            s_lo = np.maximum(0.0, session_arr - p['session_unc_arr'])
            s_hi = session_arr + p['session_unc_arr']
            old_poly = self._live_artists.get('session_unc_poly')
            if old_poly is not None:
                try:
                    old_poly.remove()
                except Exception:
                    pass
            self._live_artists['session_unc_poly'] = self.axs[2].fill_between(
                times, s_lo, s_hi,
                where=p['valid_s_err'],
                color='#16a34a', alpha=0.18, linewidth=0, zorder=1,
                label='_nolegend_',
            )
            last_s_pct = p['session_unc_pct_arr'][p['valid_s_err']][-1]
            s_unc_lbl = u.format_dose_value(p['session_unc_usv_last'], accum_unit)
            leg_txt = self._live_artists.get('session_unc_leg_text')
            if leg_txt is not None:
                leg_txt.set_text(f'Uncertainty ±2σ ({s_unc_lbl}, ±{last_s_pct:.1f} %)')
            s_min = min(s_min, float(np.nanmin(s_lo[p['valid_s_err']])))
            s_max = max(s_max, float(np.nanmax(s_hi[p['valid_s_err']])))

        # 3. Update Device Temperature
        t_vals = None
        if p['has_temp'] and 'temp_line' in self._live_artists:
            t_times = times[p['valid_temp']]
            t_vals = p['temp_arr'][p['valid_temp']]
            t_line = self._live_artists['temp_line']
            t_line.set_data(t_times, t_vals)
            t_line.set_marker('o' if len(t_vals) < 15 else 'None')
            if 'temp_leg_text' in self._live_artists:
                self._live_artists['temp_leg_text'].set_text(f"Current temp. ({t_vals[-1]:.1f} {p['temp_unit']})")

        # 4. Update Battery Level
        if p['has_batt'] and 'batt_line' in self._live_artists:
            b_times = times[p['valid_batt']]
            b_vals = p['batt_arr'][p['valid_batt']]
            b_line = self._live_artists['batt_line']
            b_line.set_data(b_times, b_vals)
            b_line.set_marker('o' if len(b_vals) < 15 else 'None')
            if 'batt_leg_text' in self._live_artists:
                batt_suffix = ", USB power" if p['usb_power'] else ""
                self._live_artists['batt_leg_text'].set_text(f"Battery ({b_vals[-1]:.0f} %{batt_suffix})")

        # 5. Update shared x-axis and per-subplot y-limits unless user manually zoomed/panned
        if not user_zoomed:
            if len(times) >= 2:
                span_t = times[-1] - times[0]
                if span_t.total_seconds() > 0:
                    pad_t = span_t * 0.05
                    self.axs[0].set_xlim(times[0] - pad_t, times[-1] + pad_t)
            self._last_auto_xlim = self.axs[0].get_xlim()

            self._set_padded_ylim(self.axs[0], d_min, d_max, clamp_zero=True)
            self._set_padded_ylim(self.axs[1], c_min, c_max, clamp_zero=True)
            self._set_padded_ylim(self.axs[2], s_min, s_max, clamp_zero=True)

            if t_vals is not None and len(t_vals) > 0:
                t_min, t_max = float(np.min(t_vals)), float(np.max(t_vals))
                min_span = u.temp_min_span()
                if (t_max - t_min) < min_span:
                    t_mid = 0.5 * (t_min + t_max)
                    self.axs[3].set_ylim(t_mid - 0.5 * min_span, t_mid + 0.5 * min_span)
                else:
                    self._set_padded_ylim(self.axs[3], t_min, t_max, clamp_zero=False)

        self.canvas.draw_idle()

    def export_csv(self, path):
        """Writes recorded telemetry history in the active UI units (used by manual save & auto-save)."""
        if not self.history['Time']:
            raise ValueError("No telemetry data available to save.")

        u = self.controller.units
        valid_units = u.telemetry_dose_rate_units()
        current_unit = self.dose_unit_var.get()
        if current_unit not in valid_units:
            current_unit = valid_units[0]
        scale = u.dose_scale_from_usv(current_unit)
        accum_unit = u.rate_to_dose_unit(current_unit)
        temp_unit = u.temp_unit()

        dose_vals = np.asarray(self.history['H - effective dose rate [µSv/h]'], dtype=float) * scale
        sess_vals = np.asarray(self.history['Session dose [µSv]'], dtype=float) * scale
        sess_unc_vals = np.asarray(self.history['Session dose uncertainty [µSv]'], dtype=float) * scale
        temp_vals = u.temp_from_c(np.asarray(self.history['Temperature [°C]'], dtype=float))

        df = pd.DataFrame({
            'Time': self.history['Time'],
            f'H - effective dose rate [{current_unit}]': dose_vals,
            'H - dose rate uncertainty [%]': self.history['H - dose rate uncertainty [%]'],
            'A - count rate [cps]': self.history['A - count rate [count/s]'],
            'A - count rate uncertainty [%]': self.history['A - count rate uncertainty [%]'],
            f'Session dose [{accum_unit}]': sess_vals,
            f'Session dose ±2σ [{accum_unit}]': sess_unc_vals,
            'Session dose ±2σ [%]': self.history['Session dose uncertainty [%]'],
            f'Temperature [{temp_unit}]': temp_vals,
            'Battery [%]': self.history['Battery [%]'],
        })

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
        self._session_dose_var_usv2 = 0.0
        self._last_dose_dispersion = 1.5
        self._last_tick_time = None
        self._redraw_plots(force_draw=True)
        if hasattr(self, 'nav_toolbar'):
            self.nav_toolbar.update()

    def apply_theme(self):
        self._apply_current_theme_colors()
        self._live_state_key = None
        if hasattr(self, 'canvas'):
            self.canvas.draw_idle()