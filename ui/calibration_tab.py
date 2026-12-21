# ui/calibration_tab.py
import os
import tkinter as tk
from tkinter import ttk, messagebox
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

class CalibrationTab(ttk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, padding=5)
        self.controller = controller
        
        self.new_fits = []
        self.pending_quad_coeffs = None
        self.test_points = []
        
        self._create_layout()

    def _create_layout(self):
        self.cal_fig, (self.cal_ax, self.cal_err_ax) = plt.subplots(
            2, 1, figsize=(10, 8), gridspec_kw={'height_ratios': [3, 1]}, sharex=True, constrained_layout=True
        )
        
        self.cal_canvas = FigureCanvasTkAgg(self.cal_fig, master=self)
        self.cal_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        self.cal_toolbar = NavigationToolbar2Tk(self.cal_canvas, self)
        self.cal_toolbar.update()
        self.cal_toolbar.pack(fill=tk.X, side=tk.BOTTOM)

        test_tray = ttk.Frame(self, padding=2)
        test_tray.pack(fill=tk.X, side=tk.BOTTOM, pady=2)
        
        ttk.Label(test_tray, text="Test Energy [keV]:").pack(side=tk.LEFT, padx=(5, 2))
        self.test_e_var = tk.StringVar(value="")
        ttk.Entry(test_tray, textvariable=self.test_e_var, width=10).pack(side=tk.LEFT, padx=2)

        ttk.Label(test_tray, text="Target Curve:").pack(side=tk.LEFT, padx=(15, 2))
        self.test_curve_var = tk.StringVar(value="Current")
        self.test_curve_cb = ttk.Combobox(test_tray, textvariable=self.test_curve_var, values=["Current"], state="readonly", width=32)
        self.test_curve_cb.pack(side=tk.LEFT, padx=5)
        self.test_curve_cb.bind("<<ComboboxSelected>>", self._update_apply_btn_state)
        
        ttk.Button(test_tray, text="Add test point", command=self.add_test_point).pack(side=tk.LEFT, padx=(15, 5))
        ttk.Button(test_tray, text="Clear test points", command=self.clear_test_points).pack(side=tk.LEFT, padx=5)

        cal_tray = ttk.Frame(self, padding=2)
        cal_tray.pack(fill=tk.X, side=tk.BOTTOM, pady=5)

        cal_color_tray = ttk.Frame(self, padding=2)
        cal_color_tray.pack(fill=tk.X, side=tk.BOTTOM, pady=2)
        
        ttk.Label(cal_color_tray, text="Current calibr. curve:").pack(side=tk.LEFT, padx=(5, 2))
        self.cal_curr_color_var = tk.StringVar(value="blue")
        cb_curr = ttk.Combobox(cal_color_tray, textvariable=self.cal_curr_color_var, values=["blue", "red", "green", "black", "orange", "cyan", "magenta"], width=10, state="readonly")
        cb_curr.pack(side=tk.LEFT, padx=5)
        cb_curr.bind("<<ComboboxSelected>>", self.plot_calibration_curve)

        ttk.Label(cal_color_tray, text="Sample peak colour:").pack(side=tk.LEFT, padx=(15, 2))
        self.cal_pts_color_var = tk.StringVar(value="red")
        cb_pts = ttk.Combobox(cal_color_tray, textvariable=self.cal_pts_color_var, values=["red", "blue", "green", "black", "orange", "cyan", "magenta"], width=10, state="readonly")
        cb_pts.pack(side=tk.LEFT, padx=5)
        cb_pts.bind("<<ComboboxSelected>>", self.plot_calibration_curve)

        ttk.Label(cal_color_tray, text="Ch. width colour:").pack(side=tk.LEFT, padx=(15, 2))
        self.cal_cw_color_var = tk.StringVar(value="gray")
        cb_cw = ttk.Combobox(cal_color_tray, textvariable=self.cal_cw_color_var, values=["gray", "red", "blue", "green", "black", "orange", "cyan", "magenta"], width=10, state="readonly")
        cb_cw.pack(side=tk.LEFT, padx=5)
        cb_cw.bind("<<ComboboxSelected>>", self.plot_calibration_curve)

        self.show_new_fits_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(cal_color_tray, text="Show new fits", variable=self.show_new_fits_var, command=self.plot_calibration_curve).pack(side=tk.LEFT, padx=(15, 10))

        self.exclude_xrays_var = tk.BooleanVar(value=True)
        self.exclude_xrays_chk = ttk.Checkbutton(cal_color_tray, text="Exclude X-rays", variable=self.exclude_xrays_var, command=self._on_xray_filter_toggled)
        self.exclude_xrays_chk.pack(side=tk.LEFT, padx=(5, 10))

        ttk.Button(cal_color_tray, text="Clear all new fits", command=self.clear_new_fits).pack(side=tk.LEFT, padx=5)

        self.cal_a_var, self.cal_b_var, self.cal_c_var = tk.StringVar(value="0.0"), tk.StringVar(value="1.0"), tk.StringVar(value="0.0")

        ttk.Label(cal_tray, text="a (x²):").pack(side=tk.LEFT, padx=(5, 2))
        ttk.Entry(cal_tray, textvariable=self.cal_a_var, width=15).pack(side=tk.LEFT, padx=2)

        ttk.Label(cal_tray, text="b (x):").pack(side=tk.LEFT, padx=(15, 2))
        ttk.Entry(cal_tray, textvariable=self.cal_b_var, width=12).pack(side=tk.LEFT, padx=2)

        ttk.Label(cal_tray, text="c (offset):").pack(side=tk.LEFT, padx=(15, 2))
        ttk.Entry(cal_tray, textvariable=self.cal_c_var, width=12).pack(side=tk.LEFT, padx=2)

        ttk.Button(cal_tray, text="Update plot", style='Accent.TButton', command=self.plot_calibration_curve).pack(side=tk.LEFT, padx=(15, 5))
        self.apply_cal_btn = ttk.Button(cal_tray, text="Apply Last Quadratic as Current", command=self.apply_new_calibration, state=tk.DISABLED)
        self.apply_cal_btn.pack(side=tk.LEFT, padx=5)
        
        self.write_cal_btn = ttk.Button(cal_tray, text="Write to Detector", command=self.write_to_detector)
        self.write_cal_btn.pack(side=tk.LEFT, padx=5)
        
    def _get_calibration_anchors(self):
        """Returns results_df filtered according to the X-ray exclusion toggle."""
        df = getattr(self.controller, 'results_df', None)
        if df is None or df.empty:
            return df

        if self.exclude_xrays_var.get() and 'Type' in df.columns:
            mask = df['Type'].astype(str).str.strip().str.lower() != 'x-ray'
            return df[mask].copy()

        return df.copy()

    def _on_xray_filter_toggled(self):
        """Refreshes the calibration plot whenever the X-ray exclusion toggle changes."""
        if getattr(self.controller, 'results_df', None) is not None and not self.controller.results_df.empty:
            self.plot_calibration_curve()

    def _format_poly_eq(self, coeffs):
        deg = len(coeffs) - 1
        terms = []
        for i, c_val in enumerate(coeffs):
            power = deg - i
            if power >= 2: terms.append(f"{c_val:.5e}x^{power}")
            elif power == 1: terms.append(f"{c_val:.5f}x")
            else: terms.append(f"{c_val:.5f}")
        return " + ".join(terms).replace("+ -", "- ")

    def _get_fit_name(self, fit):
        return fit.get('name') or f"Fit Deg {fit['degree']} ({fit['color']})"

    def _get_selected_fit(self):
        curve_name = self.test_curve_var.get()
        if curve_name == "Current":
            return None
        return next((f for f in self.new_fits if self._get_fit_name(f) == curve_name), None)

    def _update_apply_btn_state(self, event=None):
        if not hasattr(self, 'apply_cal_btn'):
            return
        sel_fit = self._get_selected_fit()
        if sel_fit is not None:
            if sel_fit['degree'] == 2:
                self.apply_cal_btn.config(text="Apply Selected Quadratic", state=tk.NORMAL)
            else:
                self.apply_cal_btn.config(text="Apply Selected Quadratic", state=tk.DISABLED)
        elif self.pending_quad_coeffs is not None:
            self.apply_cal_btn.config(text="Apply Last Quadratic as Current", state=tk.NORMAL)
        else:
            self.apply_cal_btn.config(text="Apply Selected Quadratic", state=tk.DISABLED)

    def update_test_curve_options(self):
        vals = ["Current"] + [self._get_fit_name(f) for f in self.new_fits]
        self.test_curve_cb.config(values=vals)
        if self.test_curve_var.get() not in vals:
            self.test_curve_var.set("Current")
        self._update_apply_btn_state()

    def _invert_curve_for_energy(self, E_true, curve_name, a, b, c, max_ch):
        """Inverts the selected target curve to estimate the channel for E_true."""
        if abs(a) < 1e-12:
            ch_curr = (E_true - c) / b if b != 0 else 0.0
        else:
            desc = b**2 - 4.0 * a * (c - E_true)
            if desc >= 0:
                denom = b + np.sqrt(desc)
                ch_curr = (2.0 * (E_true - c)) / denom if denom != 0 else (-b + np.sqrt(desc)) / (2.0 * a)
            else:
                ch_curr = (E_true - c) / b if b != 0 else 0.0

        if curve_name == "Current":
            return ch_curr

        fit = next((f for f in self.new_fits if self._get_fit_name(f) == curve_name), None)
        if fit is None:
            return ch_curr

        coeffs = np.asarray(fit['coeffs'], dtype=float).copy()
        coeffs[-1] -= E_true
        roots = np.roots(coeffs)
        real_roots = [r.real for r in roots if abs(r.imag) < 1e-5 and 0.0 <= r.real <= max_ch]
        if real_roots:
            return min(real_roots, key=lambda r: abs(r - ch_curr))
        return ch_curr
    
    def _get_net_counts(self, df_sample):
        """Returns background- and continuum-subtracted net counts when available."""
        raw_counts = np.asarray(df_sample['count'].values, dtype=float)
        n = len(raw_counts)

        bg_sub = raw_counts
        is_live = getattr(self.controller, 'is_live_data_active', False)
        df_bg = getattr(self.controller, 'df_bg', None)
        if not is_live and df_bg is not None and not df_bg.empty and 'count' in df_bg.columns:
            bg_vals = np.asarray(df_bg['count'].values, dtype=float)
            if len(bg_vals) >= n:
                bg_sub = raw_counts - bg_vals[:n]

        cont = getattr(self.controller, 'continuum', None)
        if cont is not None:
            cont_arr = np.asarray(cont, dtype=float)
            if len(cont_arr) >= n:
                cont_arr = cont_arr[:n]
                # Align continuum with whichever spectrum (bg-subtracted vs raw) it tracks
                if abs(np.median(bg_sub - cont_arr)) <= abs(np.median(raw_counts - cont_arr)):
                    return bg_sub - cont_arr
                return raw_counts - cont_arr

        return bg_sub

    def add_test_point(self):
        try:
            E_true = float(self.test_e_var.get())
        except ValueError:
            messagebox.showerror("Invalid input", "Please enter a valid numeric energy.")
            return

        try:
            a, b, c = float(self.cal_a_var.get()), float(self.cal_b_var.get()), float(self.cal_c_var.get())
        except ValueError:
            messagebox.showerror("Invalid input", "Please enter valid numeric calibration coefficients.")
            return

        curve_name = self.test_curve_var.get()
        df_sample = self.controller.df_sample
        if df_sample is None or df_sample.empty:
            messagebox.showwarning("No Data", "Please run a peak analysis or load a spectrum first.")
            return

        counts_len = len(df_sample)
        channels_arr = (
            np.asarray(df_sample['channel'].values, dtype=float)
            if 'channel' in df_sample.columns
            else np.arange(counts_len, dtype=float)
        )
        max_ch = float(channels_arr[-1]) if len(channels_arr) > 0 else float(counts_len - 1)

        ch_est = self._invert_curve_for_energy(E_true, curve_name, a, b, c, max_ch)
        idx_approx = int(np.argmin(np.abs(channels_arr - ch_est)))

        # Scale search half-window
        gain = abs(b + 2.0 * a * ch_est)
        gain = gain if gain > 0.1 else 2.5
        fwhm_pct = 8.4
        if hasattr(self.controller, 'fwhm_var'):
            try:
                fwhm_pct = float(self.controller.fwhm_var.get())
            except (ValueError, tk.TclError):
                pass
        fwhm_kev = (fwhm_pct / 100.0) * 661.7 * np.sqrt(max(E_true, 20.0) / 661.7)
        half_win = int(np.clip(round(0.8 * (fwhm_kev / gain)), 4, 10))

        # 1. Reuse exact Gaussian-fitted channel if E_true matches an identified peak in results_df
        ch_actual = None
        df_res = getattr(self.controller, 'results_df', None)
        if df_res is not None and not df_res.empty and 'Channel' in df_res.columns:
            best_diff = 1.0
            for col, require_close in (('Lib_E', False), ('Measured_E', True)):
                if col in df_res.columns:
                    sub = df_res.dropna(subset=['Channel', col])
                    if not sub.empty:
                        diffs = np.abs(sub[col].values.astype(float) - E_true)
                        best_i = int(np.argmin(diffs))
                        cand_ch = float(sub['Channel'].values[best_i])
                        if diffs[best_i] <= best_diff and (not require_close or abs(cand_ch - ch_est) <= half_win):
                            best_diff = float(diffs[best_i])
                            ch_actual = cand_ch

        # 2. Otherwise search continuum-subtracted net counts for a strict interior local maximum
        if ch_actual is None:
            net_counts = self._get_net_counts(df_sample)
            start = max(0, idx_approx - half_win)
            end = min(len(net_counts), idx_approx + half_win + 1)
            win_counts = net_counts[start:end].copy()

            if getattr(self.controller, 'continuum', None) is None and len(win_counts) >= 3:
                win_counts = win_counts - np.linspace(win_counts[0], win_counts[-1], len(win_counts))

            # Exclude window edge bins (k=0 and k=len-1) so rising tails cannot hijack the peak
            local_maxima = [
                k for k in range(1, len(win_counts) - 1)
                if win_counts[k] > 0
                and win_counts[k] >= win_counts[k - 1]
                and win_counts[k] >= win_counts[k + 1]
                and (win_counts[k] > win_counts[k - 1] or win_counts[k] > win_counts[k + 1])
            ]

            if not local_maxima:
                messagebox.showwarning(
                    "No Peak Found",
                    f"No photopeak maximum was found within ±{half_win} channels of {E_true:.2f} keV "
                    f"(estimated channel {ch_est:.1f})."
                )
                return

            best_k = max(local_maxima, key=lambda k: win_counts[k])
            best_idx = start + best_k

            # 3-point parabolic sub-channel peak refinement on net counts
            y_m, y_0, y_p = win_counts[best_k - 1], win_counts[best_k], win_counts[best_k + 1]
            denom = y_m - 2.0 * y_0 + y_p
            delta = float(np.clip(0.5 * (y_m - y_p) / denom, -0.5, 0.5)) if denom < 0 else 0.0
            ch_actual = float(channels_arr[best_idx]) + delta

        if curve_name == "Current":
            E_calc = c + b * ch_actual + a * (ch_actual**2)
            func_str = "Current"
        else:
            fit = next((f for f in self.new_fits if self._get_fit_name(f) == curve_name), None)
            if fit is None:
                return
            E_calc = float(np.polyval(fit['coeffs'], ch_actual))
            w_tag = fit.get('weight_tag', 'Uniform')
            func_str = f"Deg {fit['degree']} [{w_tag}] ({fit['color']})"

        error = E_calc - E_true

        self.test_points.append({
            'channel': ch_actual,
            'e_true': E_true,
            'error': error,
            'label': f"{E_true} keV | {func_str} | Err: {error:.2f}"
        })
        self.plot_calibration_curve()

    def clear_test_points(self):
        self.test_points.clear()
        self.plot_calibration_curve()

    def plot_calibration_curve(self, event=None):
        df_sample = self.controller.df_sample
        raw_results_df = self.controller.results_df
        if df_sample is None or raw_results_df is None or raw_results_df.empty: return

        results_df = self._get_calibration_anchors()
        if results_df is None or results_df.empty:
            messagebox.showwarning(
                "No Calibration Anchors",
                "No photopeaks remain after excluding X-rays. Uncheck 'Exclude X-rays' to view or fit them."
            )
            return

        try:
            a, b, c = float(self.cal_a_var.get()), float(self.cal_b_var.get()), float(self.cal_c_var.get())
        except ValueError:
            if event is not None: return
            messagebox.showerror("Invalid input", "Please enter valid numeric coefficients.")
            return
            
        self.controller._save_settings()
        self.cal_ax.clear()
        self.cal_err_ax.clear()
        
        tc = self.controller.theme_colors
        fig_bg = tc['card']
        ax_bg = tc['plot_bg']
        text_fg = tc['fg']
        grid_alpha = 0.15 if self.controller.is_dark_theme else 0.1
        
        self.cal_fig.set_facecolor(fig_bg)
        for ax in (self.cal_ax, self.cal_err_ax):
            ax.set_facecolor(ax_bg)
            ax.tick_params(colors=text_fg, which='both')
            ax.xaxis.label.set_color(text_fg)
            ax.yaxis.label.set_color(text_fg)
        
        channels = df_sample['channel'].values
        cal_energies = c + b * channels + a * (channels ** 2)
        channel_widths = b + 2 * a * channels
        
        self.cal_ax.plot(channels, cal_energies, label=f"Current: $E = {self._format_poly_eq([a, b, c])}$", color=self.cal_curr_color_var.get(), lw=2)
        
        df_meas = results_df.sort_values(by='Channel')
        meas_channels, lib_energies = df_meas['Channel'].values, df_meas['Lib_E'].values 
        
        self.cal_ax.plot(meas_channels, lib_energies, marker='o', linestyle='none', label='Sample anchor peaks', color=self.cal_pts_color_var.get(), markersize=5, zorder=3)
        
        max_err = 1.0
        if self.show_new_fits_var.get():
            for fit in self.new_fits:
                w_tag = fit.get('weight_tag', 'Uniform')
                new_cal_en = np.polyval(fit['coeffs'], channels)
                self.cal_ax.plot(
                    channels, new_cal_en, '--',
                    label=f"Fit (Deg {fit['degree']}, {w_tag}): ${self._format_poly_eq(fit['coeffs'])}$",
                    color=fit['color'], lw=2
                )

                if fit.get('manual_pt'):
                    m_ch, m_e = fit['manual_pt']
                    self.cal_ax.plot(m_ch, m_e, marker='*', linestyle='none', color=fit['color'], markersize=10, zorder=4, label=f"Manual Anchor ({m_e} keV)")

                err_new = np.polyval(fit['coeffs'], meas_channels) - lib_energies
                mae_all = float(np.mean(np.abs(err_new))) if len(err_new) > 0 else 0.0
                w_range = fit.get('weight_range')
                if w_range is not None and len(err_new) > 0:
                    w_min, w_max = w_range
                    in_win = (lib_energies >= w_min) & (lib_energies <= w_max)
                    if np.any(in_win):
                        mae_win = float(np.mean(np.abs(err_new[in_win])))
                        err_label = f"Deg {fit['degree']} [{w_tag}] (MAE win: {mae_win:.2f}, all: {mae_all:.2f} keV)"
                    else:
                        err_label = f"Deg {fit['degree']} [{w_tag}] (MAE: {mae_all:.2f} keV)"
                else:
                    err_label = f"Deg {fit['degree']} [{w_tag}] (MAE: {mae_all:.2f} keV)"

                self.cal_err_ax.plot(meas_channels, err_new, marker='s', linestyle='none', color=fit['color'], markersize=5, label=err_label)
                if len(err_new) > 0:
                    max_err = max(max_err, np.max(np.abs(err_new)))

                if fit.get('manual_pt'):
                    m_ch, m_e = fit['manual_pt']
                    err_manual = np.polyval(fit['coeffs'], m_ch) - m_e
                    self.cal_err_ax.plot(m_ch, err_manual, marker='*', linestyle='none', color=fit['color'], markersize=10, zorder=4)
                    max_err = max(max_err, abs(err_manual))
        
        path_sample = self.controller.path_sample.get()
        sample_name = os.path.basename(path_sample) if path_sample and path_sample != "Not Selected" else "Unknown"
        model_name = getattr(self.controller, 'detector_model', 'Radiacode 110')    
        max_ch = float(len(channels)) if len(channels) > 0 else 1024.0
        self.cal_ax.set_ylabel("$E$ - energy [keV]", fontsize=11)
        self.cal_ax.set_xlim(0., max_ch)
        self.cal_ax.set_ylim(0., 3000.)
        self.cal_ax.tick_params(labelbottom=False)
        
        self.cal_ax.set_title(f"Energy calibration with {model_name} | Sample: {sample_name}", fontsize=12, fontweight='bold', pad=10, color=text_fg)
        
        self.cal_ax.grid(True, which='both', color=text_fg, alpha=grid_alpha)
        
        errors_curr = (c + b * meas_channels + a * (meas_channels ** 2)) - lib_energies 
        
        self.err_zero_line = self.cal_err_ax.axhline(0, color=text_fg, lw=1.0, alpha=0.5)
        cw_color = self.cal_cw_color_var.get()
        self.cal_err_ax.step(channels, channel_widths, where='mid', linestyle='-', color=cw_color, lw=1.5, label=r'$\pm$ 1 ch width')
        self.cal_err_ax.step(channels, -channel_widths, where='mid', linestyle='-', color=cw_color, lw=1.5)

        curr_mae = float(np.mean(np.abs(errors_curr))) if len(errors_curr) > 0 else 0.0
        self.cal_err_ax.plot(meas_channels, errors_curr, marker='o', linestyle='none', color=self.cal_curr_color_var.get(), markersize=5, label=f"Current Error (MAE: {curr_mae:.2f} keV)")

        for tp in self.test_points:
            if 'e_true' in tp:
                self.cal_ax.plot(tp['channel'], tp['e_true'], marker='D', color='black', markersize=6, linestyle='none', zorder=5)
            self.cal_err_ax.plot(tp['channel'], tp['error'], marker='D', color='black', markersize=6, linestyle='none', zorder=5, label=tp['label'])
            max_err = max(max_err, abs(tp['error']))

        if len(errors_curr) > 0:
            max_err = max(max_err, np.max(np.abs(errors_curr)))

        self.cal_err_ax.set_xlabel("$x$ - channel number [-]", fontsize=11)
        self.cal_err_ax.set_ylabel("$\\delta$ - error [keV]", fontsize=11)
        self.cal_err_ax.set_xlim(0., max_ch)
        self.cal_err_ax.grid(True, which='both', color=text_fg, alpha=grid_alpha)
        
        limit = max(max_err * 1.4, (np.max(np.abs(channel_widths)) if len(channel_widths) > 0 else 1.0) * 1.4)
        self.cal_err_ax.set_ylim(-limit, limit)
        
        leg = self.cal_ax.legend(loc='upper left', fontsize=10, facecolor=fig_bg, edgecolor=text_fg)
        if leg:
            for text in leg.get_texts(): text.set_color(text_fg)
            
        err_handles, _ = self.cal_err_ax.get_legend_handles_labels()
        err_ncols = max(1, (len(err_handles) + 2) // 3)
        leg_err = self.cal_err_ax.legend(
            loc='best',
            fontsize=8 if err_ncols > 1 else 9,
            ncols=err_ncols,
            columnspacing=1.0,
            handletextpad=0.4,
            facecolor=fig_bg,
            edgecolor=text_fg,
        )
        if leg_err:
            for text in leg_err.get_texts(): text.set_color(text_fg)
                
        self.controller.notebook.select(self)
        self.cal_canvas.draw()
        self.controller.notebook.select(self)
        
        if hasattr(self.controller, 'new_cal_btn') and self.controller.new_cal_btn is not None:
            df_res = getattr(self.controller, 'results_df', None)
            
            # Verify that identified peaks exist and have valid matched library energies (Lib_E)
            has_valid_peaks = (
                df_res is not None 
                and not df_res.empty 
                and 'Lib_E' in df_res.columns 
                and df_res['Lib_E'].notna().any()
            )
            
            # Unlock 'New calibration' button if live photopeaks or manual test points are present
            if has_valid_peaks or (hasattr(self, 'test_points') and len(self.test_points) > 0):
                self.controller.new_cal_btn.config(state=tk.NORMAL)
            elif getattr(self.controller, 'is_live_data_active', False):
                self.controller.new_cal_btn.config(state=tk.DISABLED)

    def run_new_calibration(self):
        raw_results_df = self.controller.results_df
        if raw_results_df is None or raw_results_df.empty: return

        results_df = self._get_calibration_anchors()
        if results_df is None or results_df.empty:
            messagebox.showwarning(
                "No Calibration Anchors",
                "No photopeaks remain after excluding X-rays. Uncheck 'Exclude X-rays' to include them in the fit."
            )
            return
        df_meas = results_df.dropna(subset=['Channel', 'Lib_E'])

        dialog = tk.Toplevel(self)
        dialog.title("New Calibration Fit")
        dialog.geometry("410x450")
        dialog.transient(self.controller)
        dialog.grab_set()
        dialog.configure(bg=self.controller.theme_colors['card'])

        frame = ttk.Frame(dialog, padding=15)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="Polynomial degree:").grid(row=0, column=0, sticky='w', pady=5)
        deg_var = tk.IntVar(value=2)
        ttk.Combobox(frame, textvariable=deg_var, values=[1, 2, 3, 4], state="readonly", width=16).grid(row=0, column=1, padx=5, pady=5, sticky='w')

        ttk.Label(frame, text="Curve colour:").grid(row=1, column=0, sticky='w', pady=5)
        color_var = tk.StringVar(value="limegreen")
        ttk.Combobox(frame, textvariable=color_var, values=["limegreen", "blue", "red", "black", "orange", "cyan", "magenta", "purple"], state="readonly", width=16).grid(row=1, column=1, padx=5, pady=5, sticky='w')

        # --- Anchor Weighting Section ---
        ttk.Separator(frame, orient='horizontal').grid(row=2, column=0, columnspan=2, sticky='ew', pady=10)
        ttk.Label(frame, text="Anchor Weighting Scheme", font=('', 9, 'bold')).grid(row=3, column=0, columnspan=2, sticky='w', pady=2)

        weight_schemes = [
            "Uniform (w=1)",
            "Low-E (< 650 keV)",
            "Mid-E (650-1500 keV)",
            "High-E (> 1500 keV)",
            "User-defined window",
        ]
        ttk.Label(frame, text="Weighting:").grid(row=4, column=0, sticky='w', pady=5)
        scheme_var = tk.StringVar(value="Uniform (w=1)")
        scheme_cb = ttk.Combobox(frame, textvariable=scheme_var, values=weight_schemes, state="readonly", width=22)
        scheme_cb.grid(row=4, column=1, padx=5, pady=5, sticky='w')

        ttk.Label(frame, text="Window [keV]:").grid(row=5, column=0, sticky='w', pady=5)
        win_frame = ttk.Frame(frame)
        win_frame.grid(row=5, column=1, padx=5, pady=5, sticky='w')
        min_e_var = tk.StringVar(value="")
        max_e_var = tk.StringVar(value="")
        min_e_entry = ttk.Entry(win_frame, textvariable=min_e_var, width=7, state="disabled")
        min_e_entry.pack(side=tk.LEFT)
        ttk.Label(win_frame, text=" – ").pack(side=tk.LEFT)
        max_e_entry = ttk.Entry(win_frame, textvariable=max_e_var, width=7, state="disabled")
        max_e_entry.pack(side=tk.LEFT)

        ttk.Label(frame, text="Weight factor (w):").grid(row=6, column=0, sticky='w', pady=5)
        w_frame = ttk.Frame(frame)
        w_frame.grid(row=6, column=1, padx=5, pady=5, sticky='w')
        weight_var = tk.StringVar(value="3.0")
        weight_entry = ttk.Entry(w_frame, textvariable=weight_var, width=7, state="disabled")
        weight_entry.pack(side=tk.LEFT)
        ttk.Label(w_frame, text=" (outside = 1.0)").pack(side=tk.LEFT)

        def on_scheme_changed(event=None):
            scheme = scheme_var.get()
            if scheme == "Uniform (w=1)":
                min_e_var.set("")
                max_e_var.set("")
                min_e_entry.config(state="disabled")
                max_e_entry.config(state="disabled")
                weight_entry.config(state="disabled")
            elif scheme == "Low-E (< 650 keV)":
                min_e_var.set("0")
                max_e_var.set("650")
                min_e_entry.config(state="disabled")
                max_e_entry.config(state="disabled")
                weight_entry.config(state="normal")
            elif scheme == "Mid-E (650-1500 keV)":
                min_e_var.set("650")
                max_e_var.set("1500")
                min_e_entry.config(state="disabled")
                max_e_entry.config(state="disabled")
                weight_entry.config(state="normal")
            elif scheme == "High-E (> 1500 keV)":
                min_e_var.set("1500")
                max_e_var.set("3000")
                min_e_entry.config(state="disabled")
                max_e_entry.config(state="disabled")
                weight_entry.config(state="normal")
            else:  # User-defined window
                if not min_e_var.get().strip():
                    min_e_var.set("0")
                if not max_e_var.get().strip():
                    max_e_var.set("1000")
                min_e_entry.config(state="normal")
                max_e_entry.config(state="normal")
                weight_entry.config(state="normal")

        scheme_cb.bind("<<ComboboxSelected>>", on_scheme_changed)

        # --- Optional Manual Anchor Section ---
        ttk.Separator(frame, orient='horizontal').grid(row=7, column=0, columnspan=2, sticky='ew', pady=10)
        ttk.Label(frame, text="Optional Manual Anchor Point", font=('', 9, 'bold')).grid(row=8, column=0, columnspan=2, sticky='w', pady=2)

        ttk.Label(frame, text="Channel:").grid(row=9, column=0, sticky='w', pady=5)
        man_ch_var = tk.StringVar()
        ttk.Entry(frame, textvariable=man_ch_var, width=12).grid(row=9, column=1, padx=5, pady=5, sticky='w')

        ttk.Label(frame, text="Energy [keV]:").grid(row=10, column=0, sticky='w', pady=5)
        man_e_var = tk.StringVar()
        ttk.Entry(frame, textvariable=man_e_var, width=12).grid(row=10, column=1, padx=5, pady=5, sticky='w')

        def on_add():
            deg = deg_var.get()
            channels = list(df_meas['Channel'].values)
            energies = list(df_meas['Lib_E'].values)

            c_val = man_ch_var.get().strip()
            e_val = man_e_var.get().strip()

            manual_pt_data = None
            if c_val or e_val:
                try:
                    m_ch = float(c_val)
                    m_e = float(e_val)
                    channels.append(m_ch)
                    energies.append(m_e)
                    manual_pt_data = (m_ch, m_e)
                except ValueError:
                    messagebox.showerror("Error", "If providing a manual anchor, both Channel and Energy must be valid numbers.", parent=dialog)
                    return

            if len(channels) <= deg:
                messagebox.showerror("Error", f"Need at least {deg+1} points for a degree {deg} fit.", parent=dialog)
                return

            e_arr = np.asarray(energies, dtype=float)
            scheme = scheme_var.get()

            if scheme == "Uniform (w=1)":
                weights = np.ones(len(e_arr), dtype=float)
                weight_tag = "Uniform"
                weight_range = None
            else:
                try:
                    w_val = float(weight_var.get())
                except ValueError:
                    messagebox.showerror("Error", "Weight factor must be a valid number.", parent=dialog)
                    return
                if w_val <= 0:
                    messagebox.showerror("Error", "Weight factor must be greater than 0.", parent=dialog)
                    return

                if scheme == "Low-E (< 650 keV)":
                    e_min, e_max = 0.0, 650.0
                    in_window = (e_arr <= 650.0)
                    weight_tag = f"Low-E, w={w_val:g}"
                elif scheme == "Mid-E (650-1500 keV)":
                    e_min, e_max = 650.0, 1500.0
                    in_window = (e_arr >= 650.0) & (e_arr <= 1500.0)
                    weight_tag = f"Mid-E, w={w_val:g}"
                elif scheme == "High-E (> 1500 keV)":
                    e_min, e_max = 1500.0, float('inf')
                    in_window = (e_arr >= 1500.0)
                    weight_tag = f"High-E, w={w_val:g}"
                else:
                    try:
                        e_min = float(min_e_var.get())
                        e_max = float(max_e_var.get())
                    except ValueError:
                        messagebox.showerror("Error", "Min and Max window energies must be valid numbers.", parent=dialog)
                        return
                    if e_min >= e_max:
                        messagebox.showerror("Error", "Min energy must be strictly less than Max energy.", parent=dialog)
                        return
                    in_window = (e_arr >= e_min) & (e_arr <= e_max)
                    weight_tag = f"{e_min:g}-{e_max:g} keV, w={w_val:g}"

                if not np.any(in_window):
                    messagebox.showwarning(
                        "No Anchors in Window",
                        f"No anchor peaks fall inside the selected range for '{scheme}'.\n"
                        "Adjust the energy window or choose another weighting scheme.",
                        parent=dialog
                    )
                    return

                weights = np.where(in_window, w_val, 1.0)
                weight_range = (e_min, e_max)

            coeffs = np.polyfit(channels, energies, deg, w=weights)

            # Build a unique display name for Target Curve & Apply selection
            base_name = f"Fit Deg {deg} [{weight_tag}] ({color_var.get()})"
            existing_names = {self._get_fit_name(f) for f in self.new_fits}
            fit_name = base_name
            suffix = 2
            while fit_name in existing_names:
                fit_name = f"{base_name} #{suffix}"
                suffix += 1

            self.new_fits.append({
                'name': fit_name,
                'degree': deg,
                'coeffs': coeffs,
                'color': color_var.get(),
                'manual_pt': manual_pt_data,
                'weight_tag': weight_tag,
                'weight_range': weight_range,
            })

            if deg == 2:
                self.pending_quad_coeffs = coeffs

            self.update_test_curve_options()
            if deg == 2:
                self.test_curve_var.set(fit_name)
                self._update_apply_btn_state()

            dialog.destroy()
            self.plot_calibration_curve()

        ttk.Button(frame, text="Calculate and Plot", style='Accent.TButton', command=on_add).grid(row=11, column=0, columnspan=2, pady=15, sticky='ew')

    def apply_new_calibration(self):
        sel_fit = self._get_selected_fit()
        if sel_fit is not None:
            if sel_fit['degree'] != 2:
                messagebox.showwarning(
                    "Quadratic Required",
                    "Only 2nd-degree (quadratic) fits can be applied as the current calibration curve."
                )
                return
            coeffs = sel_fit['coeffs']
        elif self.pending_quad_coeffs is not None:
            coeffs = self.pending_quad_coeffs
        else:
            return

        self.cal_a_var.set(f"{coeffs[0]:.5e}")
        self.cal_b_var.set(f"{coeffs[1]:.5f}")
        self.cal_c_var.set(f"{coeffs[2]:.5f}")
        self.plot_calibration_curve()
        self._update_apply_btn_state()
        
    def write_to_detector(self):
        try:
            a = float(self.cal_a_var.get())
            b = float(self.cal_b_var.get())
            c = float(self.cal_c_var.get())
        except ValueError:
            messagebox.showerror("Invalid input", "Please enter valid numeric coefficients.")
            return

        success, msg = self.controller.bridge.write_calibration(a, b, c)
        if success:
            messagebox.showinfo("Hardware Update", msg)
        else:
            messagebox.showerror("Hardware Update Error", msg)
        
    def clear_new_fits(self):
        self.new_fits.clear()
        self.pending_quad_coeffs = None
        self.update_test_curve_options()
        self.plot_calibration_curve()

    def apply_theme(self):
        tc = self.controller.theme_colors
        fig_bg = tc['card']
        ax_bg = tc['plot_bg']
        text_fg = tc['fg']
        grid_alpha = 0.15 if getattr(self.controller, 'is_dark_theme', False) else 0.1

        if hasattr(self, 'cal_canvas'):
            try:
                self.cal_canvas.get_tk_widget().config(bg=fig_bg)
            except Exception:
                pass

        self.cal_fig.set_facecolor(fig_bg)
        for ax in (self.cal_ax, self.cal_err_ax):
            ax.set_facecolor(ax_bg)
            ax.tick_params(colors=text_fg, which='both')
            ax.xaxis.label.set_color(text_fg)
            ax.yaxis.label.set_color(text_fg)
            ax.title.set_color(text_fg)
            ax.grid(True, which='both', color=text_fg, alpha=grid_alpha)

            leg = ax.get_legend()
            if leg:
                leg.get_frame().set_facecolor(fig_bg)
                leg.get_frame().set_edgecolor(text_fg)
                for text in leg.get_texts():
                    text.set_color(text_fg)

        if getattr(self, 'err_zero_line', None) is not None:
            self.err_zero_line.set_color(text_fg)

        self.cal_canvas.draw_idle()