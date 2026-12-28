# ui/spectrum_tab.py
import os
import tkinter as tk
from tkinter import ttk
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from scipy.signal import savgol_filter

plt.rcParams['axes.titleweight'] = 'bold'
plt.rcParams['axes.titlesize'] = 12

# Refs.: 
# IMA master list: https://cnmnc.units.it/files/editor/IMA_Master_List_(2026-11).pdf
# Mindat: https://www.mindat.org/minerals.php
# Gurzhiy et al. (2019): Crystal Chemistry and Structural Complexity of Natural and Synthetic Uranyl Selenites. Crystals. 9. 639. 10.3390/cryst9120639. 
chem_comp = [
    r'$\mathrm{Ca(UO_2)_2(PO_4)_2\cdot 11H_2O}$',              # 0: autunite
    r'$\mathrm{Mg_2(UO_2)(CO_3)_3\cdot 18H_2O}$',              # 1: bayleyite
    r'$\mathrm{Ca(UO_2)_6O_4(OH)_6\cdot 8H_2O}$',              # 2: becquerelite
    r'$\mathrm{K_2(UO_2)_2(VO_4)_2\cdot 3H_2O}$',              # 3: carnotite
    r'$\mathrm{CaTh(PO_4)_2}$',                                # 4: cheralite (IMA: (Ca0.5Th0.5)(PO4))
    r'$\mathrm{U(SiO_4)\cdot nH_2O}$',                         # 5: coffinite
    r'$\mathrm{Cu(UO_2)_2(SiO_3OH)_2\cdot 6H_2O}$',            # 6: cuprosklodowskite
    r'$\mathrm{(Y,Ca,Ce,U,Th)(Nb,Ta,Ti)_2O_6}$',               # 7: euxenite-(Y) (ideal IMA: Y(NbTi)O6)
    r'$\mathrm{Ba(UO_2)_3(SeO_3)_2O_2\cdot 4H_2O}$',           # 8: guilleminite (IMA: (H2O)3·H2O)
    r'$\mathrm{Ca_2(UO_2)(CO_3)_3\cdot 11H_2O}$',              # 9: liebigite
    r'$\mathrm{Th(MoO_4)_2\cdot H_2O}$',                       # 10: nuragheite
    r'$\mathrm{Na_2(UO_2)(SO_4)_2\cdot 3H_2O}$',               # 11: oppenheimerite
    r'$\mathrm{NaCa_3(UO_2)(SO_4)(CO_3)_3F\cdot 10H_2O}$',     # 12: schröckingerite
    r'$\mathrm{Mg(UO_2)_2(SiO_3OH)_2\cdot 6H_2O}$',            # 13: sklodowskite
    r'$\mathrm{ThO_2}$',                                       # 14: thorianite
    r'$\mathrm{Cu(UO_2)_2(PO_4)_2\cdot 12H_2O}$',              # 15: torbernite
    r'$\mathrm{Cu(UO_2)_2(PO_4)_2\cdot 8H_2O}$',               # 16: metatorbernite
    r'$\mathrm{UO_2}$',                                        # 17: uraninite
    r'$\mathrm{Ca(UO_2)_2(SiO_3OH)_2\cdot 5H_2O}$',            # 18: uranophane
    r'$\mathrm{(UO_2)_6(SO_4)O_2(OH)_6\cdot 14H_2O}$',         # 19: uranopilite
    r'$\mathrm{(Th,U)SiO_4}$',                                 # 20: uranothorite (variety of thorite)
    r'$\mathrm{Th(SiO_4)}$',                                   # 21: thorite
    r'$\mathrm{Ca(UO_2)(CO_3)_2\cdot 5H_2O}$',                 # 22: zellerite
    r'$\mathrm{Cu(UO_2)_2(AsO_4)_2\cdot 12H_2O}$',             # 23: zeunerite
    r'$\mathrm{K_2[(UO_2)_4(SO_4)_2O_2(OH)_2]\cdot 4H_2O}$'    # 24: zippeite
]

def get_chem_suffix(filename):
    fn_lower = filename.lower()
    if "autunite" in fn_lower: return f" ({chem_comp[0]})"
    elif "bayleyite" in fn_lower: return f" ({chem_comp[1]})"
    elif "becquerelite" in fn_lower: return f" ({chem_comp[2]})"
    elif "carnotite" in fn_lower: return f" ({chem_comp[3]})"
    elif "cheralite" in fn_lower: return f" ({chem_comp[4]})"
    elif "coffinite" in fn_lower: return f" ({chem_comp[5]})"
    elif "cuprosklodowskite" in fn_lower: return f" ({chem_comp[6]})"
    elif "euxenite" in fn_lower: return f" ({chem_comp[7]})"
    elif "guilleminite" in fn_lower: return f" ({chem_comp[8]})"
    elif "liebigite" in fn_lower: return f" ({chem_comp[9]})"
    elif "nuragheite" in fn_lower: return f" ({chem_comp[10]})"
    elif "oppenheimerite" in fn_lower: return f" ({chem_comp[11]})"
    elif any(k in fn_lower for k in ("schröckingerite", "schrockingerite", "schroeckingerite")):
        return f" ({chem_comp[12]})"
    elif "sklodowskite" in fn_lower: return f" ({chem_comp[13]})"
    elif "thorianite" in fn_lower: return f" ({chem_comp[14]})"
    elif "torbernite-meta" in fn_lower or "metatorbernite" in fn_lower:
        return f" ({chem_comp[16]})"
    elif "torbernite" in fn_lower: return f" ({chem_comp[15]})"
    elif "uraninite" in fn_lower: return f" ({chem_comp[17]})"
    elif "uranophane" in fn_lower: return f" ({chem_comp[18]})"
    elif "uranopilite" in fn_lower: return f" ({chem_comp[19]})"
    elif "uranothorite" in fn_lower: return f" ({chem_comp[20]})"
    elif "thorite" in fn_lower: return f" ({chem_comp[21]})"
    elif "zellerite" in fn_lower: return f" ({chem_comp[22]})"
    elif "zeunerite" in fn_lower: return f" ({chem_comp[23]})"
    elif "zippeite" in fn_lower: return f" ({chem_comp[24]})"
    return ""

class SpectrumTab(ttk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, padding=5)
        self.controller = controller

        self._smooth_update_job = None
        self._zoom_job = None
        self._xlim_cb_id = None
        self._ylim_cb_id = None
        self.peak_artists, self.highlight_artists = [], []

        # Interactive cursor state
        self._cursor_x = None
        self._cursor_y = None
        self._cursor_is_energy = True
        self._cursor_is_log = True
        self._cursor_is_norm = False
        self._cursor_is_smoothed = False
        self._cursor_bg = None
        self._cursor_vline = None
        self._cursor_hline = None
        self._cursor_marker = None
        self._cursor_annot = None
        self._cursor_snap_px = None
        
        # Live-update artist cache
        self._live_spec_line = None
        self._live_bg_line = None
        self._live_cont_line = None
        self._live_legend_spec_text = None
        self._live_state_key = None
        self._live_default_xlim = None
        self._live_user_zoomed = False

        self._create_layout()
        self._connect_zoom_callbacks()
        self.canvas.mpl_connect('draw_event', self._on_canvas_draw)
        self.canvas.mpl_connect('motion_notify_event', self._on_mouse_move)
        self.canvas.mpl_connect('axes_leave_event', self._on_mouse_leave)
        self.canvas.mpl_connect('resize_event', self._on_canvas_resize)

    def _create_layout(self):
        self.fig, self.ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        tray_frame = ttk.Frame(self, padding=2)
        tray_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=2)
        
        row1 = ttk.Frame(tray_frame)
        row1.pack(fill=tk.X, pady=2)
        
        ttk.Label(row1, text="Spectrum colour:").pack(side=tk.LEFT, padx=(5, 2))
        self.spec_color_var = tk.StringVar(value="red")
        ttk.Combobox(row1, textvariable=self.spec_color_var, values=["red", "blue", "green", "black", "orange", "yellow", "magenta", "cyan"], width=10, state="readonly").pack(side=tk.LEFT, padx=5)
        
        ttk.Label(row1, text="Background colour:").pack(side=tk.LEFT, padx=(15, 2))
        self.bg_color_var = tk.StringVar(value="darkblue")
        ttk.Combobox(row1, textvariable=self.bg_color_var, values=["darkblue", "gray", "purple", "black", "forestgreen", "darkred","cyan","magenta"], width=10, state="readonly").pack(side=tk.LEFT, padx=5)

        ttk.Label(row1, text="Continuum colour:").pack(side=tk.LEFT, padx=(15, 2))
        self.cont_color_var = tk.StringVar(value="orange")
        ttk.Combobox(row1, textvariable=self.cont_color_var, values=["orange", "gray", "purple", "black", "forestgreen", "darkred", "cyan", "magenta", "yellow"], width=10, state="readonly").pack(side=tk.LEFT, padx=5)

        ttk.Label(row1, text="Cont. style:").pack(side=tk.LEFT, padx=(10, 2))
        self.cont_style_var = tk.StringVar(value="--")
        ttk.Combobox(row1, textvariable=self.cont_style_var, values=["--", "-", ":", "-."], width=5, state="readonly").pack(side=tk.LEFT, padx=5)

        ttk.Label(row1, text="Y-scale:").pack(side=tk.LEFT, padx=(15, 2))
        self.yscale_var = tk.StringVar(value="Logarithmic")
        ttk.Combobox(row1, textvariable=self.yscale_var, values=["Logarithmic", "Linear"], width=11, state="readonly").pack(side=tk.LEFT, padx=5)

        ttk.Label(row1, text="X-scale:").pack(side=tk.LEFT, padx=(15, 2))
        self.xscale_var = tk.StringVar(value="Energy [keV]")
        ttk.Combobox(row1, textvariable=self.xscale_var, values=["Energy [keV]", "Channel number [-]"], width=15, state="readonly").pack(side=tk.LEFT, padx=5)
        
        for child in row1.winfo_children():
            if isinstance(child, ttk.Combobox): child.bind("<<ComboboxSelected>>", self.on_color_changed)

        row2 = ttk.Frame(tray_frame)
        row2.pack(fill=tk.X, pady=2)

        self.show_bg_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="Show background spectrum", variable=self.show_bg_var, command=self.on_color_changed).pack(side=tk.LEFT, padx=(5, 10))

        self.show_cont_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Show Compton continuum", variable=self.show_cont_var, command=self.on_color_changed).pack(side=tk.LEFT, padx=10)

        self.fill_peaks_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Fill peak areas", variable=self.fill_peaks_var, command=self.on_color_changed).pack(side=tk.LEFT, padx=(20, 5))
        
        ttk.Label(row2, text="Fill opacity:").pack(side=tk.LEFT, padx=(10, 2))
        self.fill_alpha_var = tk.DoubleVar(value=0.3)
        ttk.Scale(row2, from_=0.1, to=1.0, variable=self.fill_alpha_var, command=self.on_fill_alpha_changed, length=160).pack(side=tk.LEFT, padx=5)

        self.show_cursor_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="Show cursor", variable=self.show_cursor_var, command=self._on_cursor_toggle).pack(side=tk.LEFT, padx=(15, 5))

        row3 = ttk.Frame(tray_frame)
        row3.pack(fill=tk.X, pady=2)

        self.norm_y_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row3, text="Normalize Y-axis", variable=self.norm_y_var, command=self.on_color_changed).pack(side=tk.LEFT, padx=(5, 10))

        self.show_lib_lines_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row3, text="Show peak matches", variable=self.show_lib_lines_var, command=self.on_color_changed).pack(side=tk.LEFT, padx=(10, 2))

        ttk.Label(row3, text="Lib_E colour:").pack(side=tk.LEFT, padx=(5, 2))
        self.lib_line_color_var = tk.StringVar(value="gray")
        cb_lib = ttk.Combobox(row3, textvariable=self.lib_line_color_var, values=["gray", "red", "blue", "green", "black", "orange", "yellow", "magenta", "cyan"], width=8, state="readonly")
        cb_lib.pack(side=tk.LEFT, padx=5)
        cb_lib.bind("<<ComboboxSelected>>", self.on_color_changed)
        
        ttk.Label(row3, text="Overlay category:").pack(side=tk.LEFT, padx=(10, 2))
        self.overlay_group_var = tk.StringVar(value="None")
        self.overlay_group_combo = ttk.Combobox(row3, textvariable=self.overlay_group_var, values=["None"], width=12, state="readonly")
        self.overlay_group_combo.pack(side=tk.LEFT, padx=5)
        self.overlay_group_combo.bind("<<ComboboxSelected>>", self.on_color_changed)

        ttk.Label(row3, text="Smoothing:").pack(side=tk.LEFT, padx=(10, 2))
        self.smooth_val_label = ttk.Label(row3, text="0", width=3, anchor="center")
        self.smooth_val_label.pack(side=tk.LEFT)
        self.smooth_var = tk.DoubleVar(value=0.0)
        ttk.Scale(row3, from_=0, to=50, variable=self.smooth_var, command=self.on_smooth_slider_move, length=100).pack(side=tk.LEFT, padx=5)

        self.toolbar = NavigationToolbar2Tk(self.canvas, self)
        self.toolbar.update()
        self.toolbar.pack(fill=tk.X, side=tk.BOTTOM)

    def on_color_changed(self, event=None):
        if self.controller.df_sample is not None:
            p_s = self.controller.path_sample.get()
            p_b = self.controller.path_bg.get()
            sample_name = "Live Detector Feed" if self.controller.is_live_data_active else os.path.basename(p_s)
            bg_name = os.path.basename(p_b) if (p_b and "Not Selected" not in p_b and os.path.exists(p_b)) else "None Loaded"
            self.update_plot(sample_name, bg_name)

    def on_smooth_slider_move(self, event=None):
        val = int(self.smooth_var.get())
        self.smooth_val_label.config(text=f"{val}")
        if self._smooth_update_job is not None: self.after_cancel(self._smooth_update_job)
        self._smooth_update_job = self.after(100, self.on_color_changed)
            
    def on_fill_alpha_changed(self, event=None):
        if self.controller.df_sample is not None and self.fill_peaks_var.get():
            self._disconnect_zoom_callbacks()
            self.draw_peak_annotations(expand_y=False)
            self.canvas.draw_idle()
            self._connect_zoom_callbacks()
            
    def _set_layout_frozen(self, frozen):
        """Pauses Matplotlib's constrained_layout solver during steady-state live frames."""
        if not hasattr(self.fig, 'set_layout_engine'):
            return
        try:
            current = self.fig.get_layout_engine()
            if frozen and current is not None:
                self.fig.set_layout_engine('none')
            elif not frozen and current is None:
                self.fig.set_layout_engine('constrained')
        except Exception:
            pass

    def _on_canvas_resize(self, event):
        self._set_layout_frozen(False)

    def _invalidate_live_cache(self):
        self._live_spec_line = None
        self._live_bg_line = None
        self._live_cont_line = None
        self._live_legend_spec_text = None
        self._live_state_key = None
        self._live_default_xlim = None
        self._live_user_zoomed = False

    def update_plot(self, sample_name, bg_name):
        if self._zoom_job is not None:
            self.after_cancel(self._zoom_job)
            self._zoom_job = None
        self._disconnect_zoom_callbacks()
        self._invalidate_live_cache()
        self._set_layout_frozen(False)
        self.ax.clear()

        tc = self.controller.theme_colors
        fig_bg = tc['card']
        ax_bg = tc['plot_bg']
        text_fg = tc['fg']
        grid_alpha = 0.15 if self.controller.is_dark_theme else 0.1

        self.fig.set_facecolor(fig_bg)
        self.ax.set_facecolor(ax_bg)
        self.ax.tick_params(colors=text_fg, which='both')
        self.ax.xaxis.label.set_color(text_fg)
        self.ax.yaxis.label.set_color(text_fg)

        if self.controller.df_sample is None:
            self._cursor_x = None
            self._cursor_y = None
            self.canvas.draw()
            return

        is_energy = self.xscale_var.get() == "Energy [keV]"
        x_data = self.controller.df_sample['energy'].values[:-1] if is_energy else self.controller.df_sample['channel'].values[:-1]
        raw_y_sample = self.controller.df_sample['count'].values[:-1].astype(float)

        # Static background curve plot
        p_b = getattr(self.controller, 'path_bg', None)
        bg_path_valid = p_b and "Not Selected" not in p_b.get() and os.path.exists(p_b.get())

        if self.controller.df_bg is not None and not self.controller.df_bg.empty and (not self.controller.is_live_data_active or bg_path_valid):
            raw_y_bg = self.controller.df_bg['count'].values[:-1].astype(float)

            # Ensure background array length matches live/sample spectrum to prevent dimension mismatch crashes
            if len(raw_y_bg) > len(raw_y_sample):
                raw_y_bg = raw_y_bg[:len(raw_y_sample)]
            elif len(raw_y_bg) < len(raw_y_sample):
                raw_y_bg = np.pad(raw_y_bg, (0, len(raw_y_sample) - len(raw_y_bg)), mode='constant')

            has_bg = not np.all(raw_y_bg == 0)
            if not has_bg:
                bg_name = "None Loaded"
        else:
            raw_y_bg = np.zeros_like(raw_y_sample)
            has_bg = False
            bg_name = "None Loaded"

        smooth_val = int(self.smooth_var.get())
        win = smooth_val * 2 + 1
        if smooth_val > 0:
            if win > len(raw_y_sample) - 1:
                win = len(raw_y_sample) - 1 if (len(raw_y_sample) - 1) % 2 != 0 else len(raw_y_sample) - 2
            if win >= 3:
                raw_y_sample = np.maximum(savgol_filter(raw_y_sample, win, 2), 0)
                if has_bg:
                    raw_y_bg = np.maximum(savgol_filter(raw_y_bg, win, 2), 0)

        raw_max = float(np.max(raw_y_sample)) if len(raw_y_sample) > 0 else 1.0
        if raw_max == 0:
            raw_max = 1.0
        norm_factor = 1.0 / raw_max if self.norm_y_var.get() else 1.0

        y_sample = raw_y_sample * norm_factor
        if self.controller.is_live_data_active:
            dur = getattr(self.controller, 'live_duration', 0.0)
            display_name = f"Live Detector Feed (Acc. Time: {dur:.1f} s)"
        else:
            display_name = sample_name + get_chem_suffix(sample_name)

        self._live_spec_line, = self.ax.step(
            x_data, y_sample, where='mid',
            label=f"Spectrum: {display_name}",
            color=self.spec_color_var.get(), lw=1.2, zorder=3,
        )

        show_bg_active = bool(self.show_bg_var.get() and has_bg)
        if show_bg_active:
            y_bg = raw_y_bg * norm_factor
            self._live_bg_line, = self.ax.step(
                x_data, y_bg, where='mid',
                label=f"Background: {bg_name}",
                color=self.bg_color_var.get(), lw=1.0, alpha=0.7, zorder=1,
            )

        show_cont_active = bool(self.show_cont_var.get() and self.controller.continuum is not None)
        if show_cont_active:
            min_len = min(len(self.controller.continuum[:-1]), len(raw_y_sample))
            if min_len > 0:
                base_bg_added = self.controller.continuum[:-1][:min_len].astype(float)
                if smooth_val > 0 and win >= 3 and win <= len(base_bg_added):
                    base_bg_added = np.maximum(savgol_filter(base_bg_added, win, 2), 0)
                self._live_cont_line, = self.ax.step(
                    x_data[:min_len], base_bg_added * norm_factor, where='mid',
                    label="Compton continuum",
                    color=self.cont_color_var.get(), lw=1.2,
                    linestyle=self.cont_style_var.get(), zorder=2,
                )
            else:
                show_cont_active = False

        x_end = float(x_data[-1]) if len(x_data) > 0 else 1024.0
        self.ax.set_xlim(0, x_end)

        if self.yscale_var.get() == "Logarithmic":
            self.ax.set_yscale('log')
            self.ax.set_ylim(
                1.0 * norm_factor if not self.norm_y_var.get() else (1.0 / raw_max),
                np.max(y_sample) * 15 if len(y_sample) > 0 and np.max(y_sample) > 0 else 10,
            )
            self.ax.set_ylabel(
                r"$\mathrm{\log(N/N_{max})}$ - norm. log counts [-]"
                if self.norm_y_var.get()
                else r"$\mathrm{\log N}$ - log counts [-]",
                fontsize=11,
            )
        else:
            self.ax.set_yscale('linear')
            self.ax.set_ylim(0, np.max(y_sample) * 1.1 if len(y_sample) > 0 and np.max(y_sample) > 0 else 10)
            self.ax.set_ylabel(
                r"$\mathrm{N/N_{max}}$ - norm. counts [-]"
                if self.norm_y_var.get()
                else r"$\mathrm{N}$ - counts [-]",
                fontsize=11,
            )

        if is_energy:
            self.ax.set_xlabel("$E$ - energy [keV]", fontsize=11)
        else:
            self.ax.set_xlabel("$x$ - channel number [-]", fontsize=11)

        self.ax.grid(True, which='both', color=text_fg, alpha=grid_alpha)
        canonical_title = self.controller._generate_master_plot_title()
        self.ax.set_title(canonical_title, fontsize=12, fontweight='bold', pad=10, color=text_fg)

        self.draw_peak_annotations(expand_y=True)
        leg = self.ax.legend(loc='upper right', fontsize=10, facecolor=fig_bg, edgecolor=text_fg)
        if leg:
            leg_texts = leg.get_texts()
            for text in leg_texts:
                text.set_color(text_fg)
            if leg_texts:
                self._live_legend_spec_text = leg_texts[0]

        # Cache plotted bin centers/heights and build cursor artists
        self._cursor_x = np.asarray(x_data, dtype=float)
        self._cursor_y = np.asarray(y_sample, dtype=float)
        self._cursor_is_energy = is_energy
        self._cursor_is_log = (self.yscale_var.get() == "Logarithmic")
        self._cursor_is_norm = bool(self.norm_y_var.get())
        self._cursor_is_smoothed = (smooth_val > 0 and win >= 3)
        self._init_cursor_artists()

        self._live_default_xlim = (0.0, x_end)
        self._live_user_zoomed = False
        if self.controller.is_live_data_active:
            self._live_state_key = (
                is_energy,
                self.yscale_var.get(),
                bool(self.norm_y_var.get()),
                show_bg_active,
                bg_name if show_bg_active else None,
                show_cont_active,
                self.spec_color_var.get(),
                self.bg_color_var.get(),
                self.cont_color_var.get(),
                self.cont_style_var.get(),
                canonical_title,
                len(x_data),
                round(x_end, 1),
                bool(self.controller.is_dark_theme),
                tc.get('card'),
                tc.get('plot_bg'),
                tc.get('fg'),
            )

        self.canvas.draw()
        if hasattr(self, 'toolbar'):
            self.toolbar.update()
            self.toolbar.push_current()
        self._connect_zoom_callbacks()

    def update_live_plot(self, bg_name="None Loaded"):
        """Fast in-place live spectrum update (Level 2): avoids ax.clear(), legend rebuilds, and layout thrash."""
        if (
            self.controller.df_sample is None
            or not self.controller.is_live_data_active
            or self._live_spec_line is None
            or self._live_spec_line.axes is not self.ax
        ):
            self.update_plot("Live Detector Feed", bg_name)
            return

        is_energy = self.xscale_var.get() == "Energy [keV]"
        x_data = self.controller.df_sample['energy'].values[:-1] if is_energy else self.controller.df_sample['channel'].values[:-1]
        raw_y_sample = self.controller.df_sample['count'].values[:-1].astype(float)

        p_b = getattr(self.controller, 'path_bg', None)
        bg_path_valid = p_b and "Not Selected" not in p_b.get() and os.path.exists(p_b.get())
        if self.controller.df_bg is not None and not self.controller.df_bg.empty and bg_path_valid:
            raw_y_bg = self.controller.df_bg['count'].values[:-1].astype(float)
            if len(raw_y_bg) > len(raw_y_sample):
                raw_y_bg = raw_y_bg[:len(raw_y_sample)]
            elif len(raw_y_bg) < len(raw_y_sample):
                raw_y_bg = np.pad(raw_y_bg, (0, len(raw_y_sample) - len(raw_y_bg)), mode='constant')
            has_bg = not np.all(raw_y_bg == 0)
            if not has_bg:
                bg_name = "None Loaded"
        else:
            raw_y_bg = None
            has_bg = False
            bg_name = "None Loaded"

        show_bg_active = bool(self.show_bg_var.get() and has_bg)
        show_cont_active = bool(
            self.show_cont_var.get()
            and self.controller.continuum is not None
            and min(len(self.controller.continuum[:-1]), len(raw_y_sample)) > 0
        )
        tc = self.controller.theme_colors
        canonical_title = self.controller._generate_master_plot_title()
        x_end = float(x_data[-1]) if len(x_data) > 0 else 1024.0

        state_key = (
            is_energy,
            self.yscale_var.get(),
            bool(self.norm_y_var.get()),
            show_bg_active,
            bg_name if show_bg_active else None,
            show_cont_active,
            self.spec_color_var.get(),
            self.bg_color_var.get(),
            self.cont_color_var.get(),
            self.cont_style_var.get(),
            canonical_title,
            len(x_data),
            round(x_end, 1),
            bool(self.controller.is_dark_theme),
            tc.get('card'),
            tc.get('plot_bg'),
            tc.get('fg'),
        )

        # Any structural change (scale, color, toggles, calibration, theme, title) triggers a clean full rebuild
        if state_key != self._live_state_key:
            self.update_plot("Live Detector Feed", bg_name)
            return

        smooth_val = int(self.smooth_var.get())
        win = smooth_val * 2 + 1
        if smooth_val > 0:
            if win > len(raw_y_sample) - 1:
                win = len(raw_y_sample) - 1 if (len(raw_y_sample) - 1) % 2 != 0 else len(raw_y_sample) - 2
            if win >= 3:
                raw_y_sample = np.maximum(savgol_filter(raw_y_sample, win, 2), 0)
                if show_bg_active and self.norm_y_var.get() and raw_y_bg is not None:
                    raw_y_bg = np.maximum(savgol_filter(raw_y_bg, win, 2), 0)

        raw_max = float(np.max(raw_y_sample)) if len(raw_y_sample) > 0 else 1.0
        if raw_max == 0:
            raw_max = 1.0
        norm_factor = 1.0 / raw_max if self.norm_y_var.get() else 1.0
        y_sample = raw_y_sample * norm_factor

        # 1. Update Line2D curves
        self._live_spec_line.set_data(x_data, y_sample)

        if show_bg_active and self.norm_y_var.get() and self._live_bg_line is not None and raw_y_bg is not None:
            self._live_bg_line.set_data(x_data, raw_y_bg * norm_factor)

        if show_cont_active and self._live_cont_line is not None:
            min_len = min(len(self.controller.continuum[:-1]), len(raw_y_sample))
            base_bg_added = self.controller.continuum[:-1][:min_len].astype(float)
            if smooth_val > 0 and win >= 3 and win <= len(base_bg_added):
                base_bg_added = np.maximum(savgol_filter(base_bg_added, win, 2), 0)
            self._live_cont_line.set_data(x_data[:min_len], base_bg_added * norm_factor)

        # 2. Update legend accumulation-time string
        if self._live_legend_spec_text is not None:
            dur = getattr(self.controller, 'live_duration', 0.0)
            self._live_legend_spec_text.set_text(f"Spectrum: Live Detector Feed (Acc. Time: {dur:.1f} s)")

        # 3. Adjust y-limits only when necessary (and never override active user zoom)
        ylim_changed = False
        if not self._live_user_zoomed:
            cur_ymin, cur_ymax = self.ax.get_ylim()
            max_y = float(np.max(y_sample)) if len(y_sample) > 0 else 0.0
            self._disconnect_zoom_callbacks()
            if self.yscale_var.get() == "Logarithmic":
                target_ymin = 1.0 * norm_factor if not self.norm_y_var.get() else (1.0 / raw_max)
                target_ymax = max_y * 15.0 if max_y > 0 else 10.0
                if (
                    max_y * 2.5 > cur_ymax
                    or cur_ymax > max(target_ymax * 3.0, 20.0)
                    or abs(cur_ymin - target_ymin) > max(target_ymin * 0.05, 1e-12)
                ):
                    self.ax.set_ylim(target_ymin, target_ymax)
                    ylim_changed = True
            else:
                target_ymax = max_y * 1.15 if max_y > 0 else 10.0
                if max_y > cur_ymax * 0.92 or cur_ymax > max(target_ymax * 1.8, 15.0):
                    self.ax.set_ylim(0.0, target_ymax)
                    ylim_changed = True
            self._connect_zoom_callbacks()

        # 4. Refresh peak annotations only when peaks exist, need clearing, or overlay needs y-rescaling
        has_peaks = self.controller.results_df is not None and not self.controller.results_df.empty
        has_overlay = self.overlay_group_var.get() != "None"
        if has_peaks or self.peak_artists or (has_overlay and ylim_changed):
            pre_ylim = self.ax.get_ylim()
            self._disconnect_zoom_callbacks()
            self.draw_peak_annotations(expand_y=not self._live_user_zoomed)
            self._connect_zoom_callbacks()
            if self.ax.get_ylim() != pre_ylim:
                ylim_changed = True

        # 5. Keep interactive cursor arrays fresh
        self._cursor_x = np.asarray(x_data, dtype=float)
        self._cursor_y = np.asarray(y_sample, dtype=float)
        self._cursor_is_energy = is_energy
        self._cursor_is_log = (self.yscale_var.get() == "Logarithmic")
        self._cursor_is_norm = bool(self.norm_y_var.get())
        self._cursor_is_smoothed = (smooth_val > 0 and win >= 3)

        # 6. Skip constrained_layout solver on steady ticks and paint asynchronously
        self._set_layout_frozen(not ylim_changed)
        self.canvas.draw_idle()

    def _connect_zoom_callbacks(self):
        self._disconnect_zoom_callbacks()
        self._xlim_cb_id = self.ax.callbacks.connect('xlim_changed', self.on_zoom_pan)
        self._ylim_cb_id = self.ax.callbacks.connect('ylim_changed', self.on_zoom_pan)

    def _disconnect_zoom_callbacks(self):
        for attr in ('_xlim_cb_id', '_ylim_cb_id'):
            cb_id = getattr(self, attr, None)
            if cb_id is not None:
                try:
                    self.ax.callbacks.disconnect(cb_id)
                except Exception:
                    pass
                setattr(self, attr, None)

    def on_zoom_pan(self, event_ax):
        if self.controller.df_sample is None:
            return
        if self._live_default_xlim is not None:
            xmin, xmax = self.ax.get_xlim()
            dx = max(self._live_default_xlim[1] - self._live_default_xlim[0], 1e-6)
            at_default_x = (
                abs(xmin - self._live_default_xlim[0]) <= 0.005 * dx
                and abs(xmax - self._live_default_xlim[1]) <= 0.005 * dx
            )
            self._live_user_zoomed = not at_default_x
        self._hide_cursor()
        if self._zoom_job is not None:
            self.after_cancel(self._zoom_job)
        self._zoom_job = self.after(30, self._finish_zoom_pan)

    def _finish_zoom_pan(self):
        self._zoom_job = None
        if self.controller.df_sample is None:
            return
        self._disconnect_zoom_callbacks()
        self._set_layout_frozen(False)
        self.draw_peak_annotations(expand_y=False)

        tree = self.controller.results_panel.tree
        sel = tree.selection()
        if sel and "Energy" in tree.cget("columns"):
            try:
                energy = float(tree.item(sel[0])['values'][3])
                self.highlight_peak(energy)
            except Exception:
                pass

        self.canvas.draw_idle()
        self._connect_zoom_callbacks()

    def draw_peak_annotations(self, expand_y=False):
        for a in self.peak_artists + self.highlight_artists:
            try: a.remove()
            except: pass
        self.peak_artists.clear()
        self.highlight_artists.clear()

        df_res = self.controller.results_df
        if df_res is None or df_res.empty: return

        is_energy = self.xscale_var.get() == "Energy [keV]"
        x_data_plot = self.controller.df_sample['energy'].values[:-1] if is_energy else self.controller.df_sample['channel'].values[:-1]
        energies = self.controller.df_sample['energy'].values[:-1]
        channels = self.controller.df_sample['channel'].values[:-1]
        
        def get_x(e):
            if is_energy: return e
            return np.interp(e, energies, channels)

        raw_y_sample = self.controller.df_sample['count'].values[:-1].astype(float)
        smooth_val = int(self.smooth_var.get())
        win = smooth_val * 2 + 1
        if smooth_val > 0:
            if win > len(raw_y_sample) - 1:
                win = len(raw_y_sample) - 1 if (len(raw_y_sample) - 1) % 2 != 0 else len(raw_y_sample) - 2
            if win >= 3:
                raw_y_sample = np.maximum(savgol_filter(raw_y_sample, win, 2), 0)

        raw_max = float(np.max(raw_y_sample)) if len(raw_y_sample) > 0 else 1.0
        if raw_max == 0: raw_max = 1.0
        norm_factor = 1.0 / raw_max if self.norm_y_var.get() else 1.0
        y_sample = raw_y_sample * norm_factor

        xmin, xmax = self.ax.get_xlim()
        ymin, ymax = self.ax.get_ylim()
        x_span = max(xmax - xmin, 1e-9)
        px_per_pt = self.fig.dpi / 72.0
        ax_w_px = float(self.ax.bbox.width)
        if ax_w_px < 100.0:
            ax_w_px = max(float(self.canvas.get_tk_widget().winfo_width()) * 0.85, 600.0)
        edge_pad = (6.0 * px_per_pt / ax_w_px) * x_span

        y_step_factor = 1.8 if self.yscale_var.get() == "Logarithmic" else 1.0
        y_linear_step = (ymax - ymin) * 0.1
        
        tc = self.controller.theme_colors
        bg_box = tc['card']
        text_fg = tc['fg']
        placed_labels = []
        
        group = self.overlay_group_var.get()
        df_iso = self.controller.df_iso
        if group != "None" and df_iso is not None:
            line_color = self.lib_line_color_var.get()
            
            if group == "U-chains":
                group_df = df_iso[(df_iso['Chain'].isin(['35U-chain', '38U-chain'])) & (df_iso['Intensity'] > 1.0)]
            else:
                group_df = df_iso[(df_iso['Chain'] == group) & (df_iso['Intensity'] > 1.0)]
                
            for _, row in group_df.iterrows():
                e = row['Energy_lib']
                x_pos = get_x(e)
                if xmin <= x_pos <= xmax:
                    self.peak_artists.append(self.ax.axvline(x=x_pos, color=line_color, linestyle=':', linewidth=1.2, alpha=0.5, zorder=0.7))
                    ov_ha = 'left' if x_pos < xmin + x_span * 0.03 else ('right' if x_pos > xmax - x_span * 0.03 else 'center')
                    self.peak_artists.append(self.ax.text(x_pos, ymax * 0.98, f"{row['Isotope']}", fontsize=7, fontweight='bold', ha=ov_ha, va='top', bbox=dict(facecolor=bg_box, alpha=0.6, edgecolor='none', pad=0.1), color=line_color, zorder=0.8, in_layout=False, clip_on=True))

        visible_peaks = df_res[(df_res['Measured_E'].apply(get_x) >= xmin) & (df_res['Measured_E'].apply(get_x) <= xmax)]
        
        if self.show_lib_lines_var.get():
            for _, row in visible_peaks.iterrows():
                lib_e = row['Lib_E']
                unc_pct = row.get('Uncertainty', 0.0)
                
                # Draw the central expected energy line
                self.peak_artists.append(self.ax.axvline(x=get_x(lib_e), color=self.lib_line_color_var.get(), linestyle='--', linewidth=1.0, alpha=0.6, zorder=0.8))
                
                # Calculate and draw the grey uncertainty field behind the spectra
                if unc_pct > 0:
                    unc_kev = lib_e * (unc_pct / 100.0)
                    x_min = get_x(lib_e - unc_kev)
                    x_max = get_x(lib_e + unc_kev)
                    # zorder=0.5 ensures it renders beneath the continuum, background, and sample curves
                    self.peak_artists.append(self.ax.axvspan(x_min, x_max, color='gray', alpha=0.3, lw=0, zorder=0.5))

        if self.fill_peaks_var.get():
            try:
                cmap_fill = plt.get_cmap('tab10')
            except AttributeError:
                import matplotlib.cm as cm
                cmap_fill = cm.get_cmap('tab10')
            
            # 1. Pre-calculate the clean continuum baseline once outside the loop for speed and sync
            if self.controller.continuum is not None:
                min_len = min(len(self.controller.continuum[:-1]), len(y_sample), len(energies))
                cont_baseline = self.controller.continuum[:-1][:min_len].astype(float)
                
                # Apply matching Savitzky-Golay smoothing so fill contours perfectly to the dashed line
                smooth_val = int(self.smooth_var.get())
                win = smooth_val * 2 + 1
                if smooth_val > 0 and win >= 3 and win <= len(cont_baseline):
                    cont_baseline = np.maximum(savgol_filter(cont_baseline, win, 2), 0)
            else:
                min_len = min(len(y_sample), len(energies))
                cont_baseline = None
                
            for c_idx, (_, row) in enumerate(visible_peaks.iterrows()):
                e, amp, sigma_keV = row['Measured_E'], row.get('Amplitude', 0), row.get('Sigma_keV', 1.0)
                
                # Ensure we only evaluate arrays up to min_len to prevent dimension mismatch crashes
                e_slice = energies[:min_len]
                mask = (e_slice >= e - (sigma_keV * 3.5)) & (e_slice <= e + (sigma_keV * 3.5))
                
                if np.any(mask):
                    gauss_net = (amp * np.exp(-((e_slice[mask] - e) ** 2) / (2 * sigma_keV ** 2))) * norm_factor
                    
                    # Use the clean continuum directly 
                    if cont_baseline is not None:
                        base = cont_baseline[mask] * norm_factor
                    else:
                        base = np.zeros(np.sum(mask))
                    
                    bottom_limit = base
                    if self.yscale_var.get() == "Logarithmic":
                        bottom_min = 1.0 * norm_factor if not self.norm_y_var.get() else (1.0 / raw_max)
                        bottom_limit = np.maximum(base, bottom_min)
                        gauss_curve = np.maximum(gauss_net + base, bottom_min)
                    else:
                        gauss_curve = gauss_net + base
                        
                    x_slice = x_data_plot[:min_len]
                    self.peak_artists.append(self.ax.fill_between(x_slice[mask], bottom_limit, gauss_curve, color=cmap_fill(c_idx % 10), alpha=self.fill_alpha_var.get(), zorder=1.5))
                    line_art, = self.ax.plot(x_slice[mask], gauss_curve, color=cmap_fill(c_idx % 10), linewidth=1.5, zorder=1.6)
                    self.peak_artists.append(line_art)

        box_pad_x = (2.5 * px_per_pt / ax_w_px) * x_span

        for _, row in visible_peaks.iterrows():
            e = row['Measured_E']
            if e >= energies[-1]: continue
            idx = np.abs(energies - e).argmin()
            x_pos = get_x(e)

            label_text = f"{row['Isotope']}\n{e:.1f} keV"
            max_chars = max(len(line) for line in label_text.splitlines())
            box_w = ((max_chars * 5.2 + 12.0) * px_per_pt / ax_w_px) * x_span
            half_w = box_w * 0.5

            # Keep dotted leader strictly vertical at x_pos; shift only label alignment near borders
            if x_pos - half_w < xmin + edge_pad:
                ha = 'left'
                text_x = max(x_pos, xmin + box_pad_x)
                label_left = text_x
                label_right = text_x + box_w
            elif x_pos + half_w > xmax - edge_pad:
                ha = 'right'
                text_x = min(x_pos, xmax - box_pad_x)
                label_left = text_x - box_w
                label_right = text_x
            else:
                ha = 'center'
                text_x = x_pos
                label_left = text_x - half_w
                label_right = text_x + half_w

            # Clear both this peak and any taller neighboring peak underneath the label box
            span_mask = (x_data_plot >= label_left) & (x_data_plot <= label_right)
            peak_floor = float(y_sample[idx])
            if np.any(span_mask):
                peak_floor = max(peak_floor, float(np.max(y_sample[span_mask])))

            min_floor = 10.0 * norm_factor if not self.norm_y_var.get() else (10.0 / raw_max)
            current_y = max(peak_floor, min_floor)
            current_y = current_y * 2.0 if self.yscale_var.get() == "Logarithmic" else current_y + (ymax - ymin) * 0.08

            overlap = True
            attempts = 0
            while overlap and attempts < 15:
                overlap = False
                for (px_min, px_max, py) in placed_labels:
                    if (label_right > px_min) and (label_left < px_max):
                        if self.yscale_var.get() == "Logarithmic":
                            if abs(np.log10(max(current_y, 1e-12)) - np.log10(max(py, 1e-12))) < 0.25:
                                current_y *= y_step_factor
                                overlap = True; break
                        else:
                            if abs(current_y - py) < (ymax - ymin) * 0.08:
                                current_y += y_linear_step
                                overlap = True; break
                attempts += 1

            if not expand_y:
                if self.yscale_var.get() == "Logarithmic":
                    if current_y > ymax * 0.5: current_y = ymax * 0.5
                else:
                    if current_y > ymax - (ymax - ymin) * 0.08: current_y = ymax - (ymax - ymin) * 0.08

            placed_labels.append((label_left, label_right, current_y))
            self.peak_artists.append(self.ax.vlines(
                x_pos, ymin=y_sample[idx], ymax=current_y,
                color='red', linestyle=':', lw=0.8, alpha=0.85, zorder=2.5
            ))
            self.peak_artists.append(self.ax.text(
                text_x, current_y, label_text,
                fontsize=8, fontweight='bold', ha=ha, va='bottom',
                bbox=dict(facecolor=bg_box, alpha=0.85, edgecolor='red', boxstyle='round,pad=0.2', lw=0.5),
                color=text_fg, zorder=3.0, in_layout=False, clip_on=True
            ))

        if expand_y and placed_labels:
            max_label_y = max(label[2] for label in placed_labels)
            if self.yscale_var.get() == "Logarithmic":
                if max_label_y * 5 > ymax: self.ax.set_ylim(1.0 * norm_factor if not self.norm_y_var.get() else (1.0 / raw_max), max_label_y * 5)
            else:
                if max_label_y * 1.15 > ymax: self.ax.set_ylim(0, max_label_y * 1.15)

    def highlight_peak(self, energy):
        for artist in self.highlight_artists:
            try: artist.remove()
            except: pass
        self.highlight_artists.clear()
        
        try:
            is_energy = self.xscale_var.get() == "Energy [keV]"
            x_pos = energy if is_energy else np.interp(energy, self.controller.df_sample['energy'].values, self.controller.df_sample['channel'].values)
            hl = self.ax.axvline(x=x_pos, color='yellow', linewidth=8, alpha=0.4, zorder=0.5)
            self.highlight_artists.append(hl)
            self.canvas.draw_idle()
        except Exception: pass

    def clear_highlights(self):
        for artist in self.highlight_artists:
            try: artist.remove()
            except: pass
        self.highlight_artists.clear()
        self.canvas.draw_idle()

    def apply_theme(self):
        if self.controller.df_sample is not None:
            self.on_color_changed()
        else:
            tc = self.controller.theme_colors
            fig_bg = tc['card']
            ax_bg = tc['plot_bg']
            text_fg = tc['fg']

            self.fig.set_facecolor(fig_bg)
            self.ax.set_facecolor(ax_bg)
            self.ax.tick_params(colors=text_fg, which='both')
            self.canvas.draw()
            
    def _init_cursor_artists(self):
        """Creates theme-aware animated dotted crosshairs, bin-center dot, and readout box."""
        tc = self.controller.theme_colors
        text_fg = tc['fg']
        bg_box = tc['card']
        spec_color = self.spec_color_var.get()

        self._cursor_vline, = self.ax.plot(
            [], [], linestyle=':', linewidth=1.0, color=text_fg,
            alpha=0.85, zorder=9, visible=False, animated=True, in_layout=False
        )
        self._cursor_hline, = self.ax.plot(
            [], [], linestyle=':', linewidth=1.0, color=text_fg,
            alpha=0.85, zorder=9, visible=False, animated=True, in_layout=False
        )
        self._cursor_marker, = self.ax.plot(
            [], [], marker='o', markersize=4.5, linestyle='none',
            color=spec_color, markeredgecolor=text_fg, markeredgewidth=0.7,
            zorder=9.5, visible=False, animated=True, in_layout=False
        )
        self._cursor_annot = self.ax.annotate(
            "",
            xy=(0, 0),
            xytext=(12, 12),
            textcoords="offset points",
            fontsize=8,
            color=text_fg,
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor=bg_box,
                edgecolor=text_fg,
                alpha=0.92,
                lw=0.7,
            ),
            zorder=10,
            visible=False,
            animated=True,
            clip_on=True,
            in_layout=False,
        )
        self._cursor_bg = None

    def _on_canvas_draw(self, event):
        """Caches the clean axes background after every full redraw for fast blitting."""
        try:
            self._cursor_bg = self.canvas.copy_from_bbox(self.ax.bbox)
        except Exception:
            self._cursor_bg = None

    def _hide_cursor(self):
        """Hides cursor artists and restores the clean axes background."""
        artists = (self._cursor_vline, self._cursor_hline, self._cursor_marker, self._cursor_annot)
        any_visible = False
        for art in artists:
            if art is not None and art.get_visible():
                art.set_visible(False)
                any_visible = True

        if any_visible and self._cursor_bg is not None:
            try:
                self.canvas.restore_region(self._cursor_bg)
                self.canvas.blit(self.ax.bbox)
            except Exception:
                self.canvas.draw_idle()

    def _on_cursor_toggle(self):
        if not self.show_cursor_var.get():
            self._hide_cursor()

    def _on_mouse_leave(self, event):
        self._hide_cursor()

    def _on_mouse_move(self, event):
        if not self.show_cursor_var.get():
            return
        if event.inaxes != self.ax or event.xdata is None or event.ydata is None:
            self._hide_cursor()
            return
        if hasattr(self, 'toolbar') and getattr(self.toolbar, 'mode', ''):
            self._hide_cursor()
            return
        if (
            self._cursor_x is None
            or self._cursor_y is None
            or len(self._cursor_x) == 0
            or self._cursor_vline is None
            or self._cursor_vline.axes is not self.ax
        ):
            return

        # Snap to the nearest bin center along the x-axis
        idx = int(np.argmin(np.abs(self._cursor_x - event.xdata)))
        x_bin = float(self._cursor_x[idx])
        y_val = float(self._cursor_y[idx])

        xmin, xmax = self.ax.get_xlim()
        ymin, ymax = self.ax.get_ylim()

        if x_bin < xmin or x_bin > xmax:
            self._hide_cursor()
            return

        # Keep zero-count bins valid on log scale by anchoring the drawn point at ymin
        y_plot = max(y_val, ymin) if self._cursor_is_log else y_val

        # Pixel-distance gate around the spectrum line
        if self._cursor_snap_px is not None:
            px_bin, py_bin = self.ax.transData.transform((x_bin, min(y_plot, ymax)))
            if np.hypot(event.x - px_bin, event.y - py_bin) > self._cursor_snap_px:
                self._hide_cursor()
                return

        # Dotted lines from the x-axis (ymin) and y-axis (xmin) meeting at the bin center
        self._cursor_vline.set_data([x_bin, x_bin], [ymin, y_plot])
        self._cursor_hline.set_data([xmin, x_bin], [y_plot, y_plot])
        self._cursor_marker.set_data([x_bin], [y_plot])

        # Format x readout (Energy [keV] or Channel)
        if self._cursor_is_energy:
            x_str = f"E: {x_bin:.2f} keV"
        else:
            x_str = f"Ch: {int(round(x_bin))}"

        # Format y readout (counts / normalized / log10 counts)
        if self._cursor_is_norm:
            y_fmt = f"{y_val:.4f}" if (y_val == 0 or y_val >= 1e-3) else f"{y_val:.2e}"
            if self._cursor_is_log:
                log_str = f"{np.log10(y_val):.2f}" if y_val > 0 else "-inf"
                y_str = f"N/Nmax: {y_fmt} (log10: {log_str})"
            else:
                y_str = f"N/Nmax: {y_fmt}"
        else:
            y_fmt = f"{y_val:.1f}" if self._cursor_is_smoothed else f"{int(round(y_val))}"
            if self._cursor_is_log:
                log_str = f"{np.log10(y_val):.2f}" if y_val > 0 else "-inf"
                y_str = f"N: {y_fmt} (log10: {log_str})"
            else:
                y_str = f"N: {y_fmt}"

        # Keep the floating box next to the mouse and flip near the right/top borders
        rx, ry = self.ax.transAxes.inverted().transform((event.x, event.y))
        dx = -12 if rx > 0.65 else 12
        ha = "right" if rx > 0.65 else "left"
        dy = -12 if ry > 0.82 else 12
        va = "top" if ry > 0.82 else "bottom"

        self._cursor_annot.set_text(f"{x_str}\n{y_str}")
        self._cursor_annot.xy = (event.xdata, event.ydata)
        self._cursor_annot.xyann = (dx, dy)
        self._cursor_annot.set_ha(ha)
        self._cursor_annot.set_va(va)

        for art in (self._cursor_vline, self._cursor_hline, self._cursor_marker, self._cursor_annot):
            art.set_visible(True)

        # Fast blit redraw (falls back to draw_idle if background cache is unavailable)
        if self._cursor_bg is None:
            try:
                self._cursor_bg = self.canvas.copy_from_bbox(self.ax.bbox)
            except Exception:
                self._cursor_bg = None

        if self._cursor_bg is not None:
            try:
                self.canvas.restore_region(self._cursor_bg)
                self.ax.draw_artist(self._cursor_vline)
                self.ax.draw_artist(self._cursor_hline)
                self.ax.draw_artist(self._cursor_marker)
                self.ax.draw_artist(self._cursor_annot)
                self.canvas.blit(self.ax.bbox)
                return
            except Exception:
                pass
        self.canvas.draw_idle()