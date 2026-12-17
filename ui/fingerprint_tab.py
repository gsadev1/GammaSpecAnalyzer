# ui/fingerprint_tab.py
import tkinter as tk
from tkinter import ttk, messagebox
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
import numpy as np
import pandas as pd

# Import the standard grid from your math engine
from core.fingerprint import STANDARD_GRID

class FingerprintTab(ttk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        
        # Store the current un-saved fingerprint in memory
        self.current_live_fingerprint = None
        self.current_matches = []
        
        self.peak_artists = []
        self.match_lines = {}
        self.live_line = None
        self.hidden_matches = set()
        self._zoom_job = None
        
        self._create_layout()

    def _create_layout(self):
        # --- TOP: Matplotlib Plot Area ---
        self.plot_frame = ttk.Frame(self)
        self.plot_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Removed tight_layout=True from here to stop dynamic layout callbacks firing during canvas.draw()
        self.fig, self.ax = plt.subplots(figsize=(6, 4))
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.plot_frame)
        
        # --- Matplotlib Navigation Toolbar ---
        self.toolbar = NavigationToolbar2Tk(self.canvas, self.plot_frame)
        self.toolbar.update()
        
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Connect the zoom/pan event to scale the annotation bubbles dynamically
        self.zoom_cb_id = self.ax.callbacks.connect('xlim_changed', self.on_zoom_pan)

        # --- BOTTOM: Metrics Table & Controls ---
        self.bottom_frame = ttk.Frame(self)
        self.bottom_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)
        
        # Action Buttons (Left side of bottom frame)
        self.btn_frame = ttk.Frame(self.bottom_frame)
        self.btn_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        
        self.save_btn = ttk.Button(
            self.btn_frame, 
            text="Save Current as Fingerprint", 
            command=self._prompt_save_fingerprint,
            state=tk.DISABLED 
        )
        self.save_btn.pack(side=tk.TOP, pady=5, fill=tk.X)
        
        # Log Scale Toggle
        self.log_scale_var = tk.BooleanVar(value=False)
        self.log_chk = ttk.Checkbutton(
            self.btn_frame,
            text="Log Y-Scale",
            variable=self.log_scale_var,
            command=self._on_log_toggle  
        )
        self.log_chk.pack(side=tk.TOP, pady=2, anchor=tk.W)

        # Lib_E Toggle (Gray Dashed Lines & Uncertainty)
        self.show_lib_e_var = tk.BooleanVar(value=False)
        self.show_lib_e_chk = ttk.Checkbutton(
            self.btn_frame,
            text="Lib_E",
            variable=self.show_lib_e_var,
            command=self._on_annotation_toggle
        )
        self.show_lib_e_chk.pack(side=tk.TOP, pady=2, anchor=tk.W)

        # Meas_E Toggle (Red Dotted Lines & Bubbles)
        self.show_meas_e_var = tk.BooleanVar(value=False)
        self.show_meas_e_chk = ttk.Checkbutton(
            self.btn_frame,
            text="Meas_E",
            variable=self.show_meas_e_var,
            command=self._on_annotation_toggle
        )
        self.show_meas_e_chk.pack(side=tk.TOP, pady=2, anchor=tk.W)
        
        # Treeview for Metrics (Right side of bottom frame) - Expanded to 6 items
        columns = ("show", "rank", "name", "cosine", "pearson", "mse")
        self.tree = ttk.Treeview(self.bottom_frame, columns=columns, show="headings", height=6)
        
        self.tree.heading("show", text="Show/hide")
        self.tree.heading("rank", text="Match rank")
        self.tree.heading("name", text="Fingerprint name")
        self.tree.heading("cosine", text="Cosine sim. (1.0=Max)")
        self.tree.heading("pearson", text="PCC")
        self.tree.heading("mse", text="MSE")
        
        self.tree.column("show", width=80, anchor=tk.CENTER)
        self.tree.column("rank", width=80, anchor=tk.CENTER)
        self.tree.column("name", width=150, anchor=tk.CENTER)
        self.tree.column("cosine", width=120, anchor=tk.CENTER)
        self.tree.column("pearson", width=100, anchor=tk.CENTER)
        self.tree.column("mse", width=100, anchor=tk.CENTER)
        
        self.tree.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        # Bind the click event to handle the toggles
        self.tree.bind('<ButtonRelease-1>', self._on_tree_click)
        
        # Apply current UI theme on layout creation
        self.apply_theme()

    def update_view(self, live_fingerprint, matches, source_name="Unknown"):
        """
        Called by main_window. Updates the memory buffers and refreshes the UI.
        """
        self.current_live_fingerprint = live_fingerprint
        self.current_matches = matches
        self.source_name = source_name
        self.save_btn.config(state=tk.NORMAL)
        
        # Reset hidden states for a fresh comparison
        self.hidden_matches.clear()
        
        self._redraw_plot()
        self._update_table()

    def _on_log_toggle(self):
        """Changes Y-scale in-place without clearing axes or losing X-zoom."""
        if self.current_live_fingerprint is None: return

        if hasattr(self, 'zoom_cb_id'):
            try: self.ax.callbacks.disconnect(self.zoom_cb_id)
            except Exception: pass

        if self.log_scale_var.get():
            self.ax.set_ylim(bottom=1e-4, top=None)
            self.ax.set_yscale('log')
        else:
            self.ax.set_yscale('linear')
            max_y = np.max(self.current_live_fingerprint) if len(self.current_live_fingerprint) > 0 else 0
            if self.current_matches:
                for match in self.current_matches[:6]:
                    if match['name'] not in self.hidden_matches:
                        max_y = max(max_y, np.max(match['array']))
            self.ax.set_ylim(bottom=0, top=(1.25 * max_y) if max_y > 0 else 1.0)

        self.draw_peak_annotations(expand_y=False)
        self.canvas.draw_idle()

        self.zoom_cb_id = self.ax.callbacks.connect('xlim_changed', self.on_zoom_pan)

    def _on_annotation_toggle(self):
        """Toggles markers in-place without clearing axes or losing zoom."""
        if self.current_live_fingerprint is None: return

        if hasattr(self, 'zoom_cb_id'):
            try: self.ax.callbacks.disconnect(self.zoom_cb_id)
            except Exception: pass

        self.draw_peak_annotations(expand_y=False)
        self.canvas.draw_idle()

        self.zoom_cb_id = self.ax.callbacks.connect('xlim_changed', self.on_zoom_pan)
        
    def _on_tree_click(self, event):
        """Intercepts clicks in the Treeview to natively toggle trace visibility."""
        region = self.tree.identify_region(event.x, event.y)
        if region != "cell": return
        
        col = self.tree.identify_column(event.x)
        if col == "#1": # The 'show/hide' column
            item_id = self.tree.identify_row(event.y) # iid is the fingerprint name
            if not item_id or item_id not in self.match_lines:
                return
            
            # 1. Toggle visibility state in memory
            if item_id in self.hidden_matches:
                self.hidden_matches.remove(item_id)
            else:
                self.hidden_matches.add(item_id)
                
            # 2. Update the Treeview Unicode checkbox visually
            vals = list(self.tree.item(item_id, "values"))
            vals[0] = "☐" if item_id in self.hidden_matches else "☑"
            self.tree.item(item_id, values=vals)
            
            # 3. Update the Matplotlib line visibility safely in-place
            if hasattr(self, 'match_lines') and item_id in self.match_lines:
                self.match_lines[item_id].set_visible(item_id not in self.hidden_matches)
            
            # 4. Dynamically rebuild the legend to omit hidden traces
            handles, labels = self.ax.get_legend_handles_labels()
            visible_handles = [h for h in handles if h.get_visible()]
            visible_labels = [l for h, l in zip(handles, labels) if h.get_visible()]
            
            if visible_handles:
                self.ax.legend(visible_handles, visible_labels, loc='upper right')
            else:
                legend = self.ax.get_legend()
                if legend: legend.remove()
                
            # Apply theme colors to the newly rebuilt legend box
            self._apply_current_theme_colors()
            self.canvas.draw_idle()

    def _redraw_plot(self):
        """
        Handles strictly the Matplotlib rendering. Only called on brand new fingerprints.
        """
        if self.current_live_fingerprint is None:
            return
            
        if hasattr(self, 'zoom_cb_id'):
            try:
                self.ax.callbacks.disconnect(self.zoom_cb_id)
            except Exception:
                pass
            
        self.ax.clear()
        self.match_lines.clear()
        
        # Set all old artists to invisible before clearing to prevent Zombie DPI crashes
        for a in self.peak_artists:
            try:
                a.set_visible(False)
            except Exception:
                pass
        self.peak_artists.clear() 

        self.ax.set_title("Fingerprint identifier", fontweight='bold')
        self.ax.set_xlabel("$E$ - energy [keV]")
        self.ax.set_ylabel("$n$ - normalized amplitude [-]")
        
        # Determine the absolute highest y-value across ALL visible plotted lines for headroom
        max_y = np.max(self.current_live_fingerprint) if len(self.current_live_fingerprint) > 0 else 0
        if self.current_matches:
            for match in self.current_matches[:6]:
                if match['name'] not in self.hidden_matches:
                    max_y = max(max_y, np.max(match['array']))
        
        # Handle Log vs Linear scaling and physics bounds
        if self.log_scale_var.get():
            self.ax.set_ylim(bottom=1e-4, top=None) 
            self.ax.set_yscale('log')
        else:
            self.ax.set_yscale('linear')
            self.ax.set_ylim(bottom=0, top=(1.25 * max_y) if max_y > 0 else 1.0)
        
        # PRE-CLIP ZERO VALUES TO 1e-4 TO PERMANENTLY SUPPRESS MATPLOTLIB LOG WARNINGS
        safe_live = np.maximum(self.current_live_fingerprint, 1e-4)
        
        # Plot the live unknown spectrum with the dynamic source name
        tc = getattr(self.controller, 'theme_colors', {'fg': 'black'})
        is_dark = getattr(self.controller, 'is_dark_theme', False)
        live_color = tc.get('fg', '#e5e5e5') if is_dark else 'black'
        label_text = f"Spectrum: {self.source_name}" if hasattr(self, 'source_name') else "Current Spectrum"
        self.live_line, = self.ax.plot(STANDARD_GRID, safe_live, color=live_color, linewidth=1.5, label=label_text)
        
        # Plot matches or show empty warning
        if not self.current_matches:
            self.ax.text(0.5, 0.5, 'Library Empty\nNo matches available.', 
                         transform=self.ax.transAxes, ha='center', va='center', 
                         alpha=0.5, fontsize=12, fontweight='bold')
        else:
            colors = ['red', 'blue', 'green', 'orange', 'purple', 'cyan']
            for i, match in enumerate(self.current_matches[:6]):
                name = match['name']
                chem_comp = match.get('metadata', {}).get('chem_comp', '').strip()
                
                # Append the chemical composition string to the legend if it exists
                if chem_comp:
                    match_label = f"Match {i+1}: {name} ({chem_comp})"
                else:
                    match_label = f"Match {i+1}: {name}"
                
                # PRE-CLIP ZERO VALUES TO 1e-4
                safe_match = np.maximum(match['array'], 1e-4)
                
                is_visible = name not in self.hidden_matches
                line, = self.ax.plot(
                    STANDARD_GRID, 
                    safe_match, 
                    color=colors[i % len(colors)], 
                    alpha=0.5, 
                    label=match_label,
                    visible=is_visible
                )
                # Store line artist for quick toggling later
                self.match_lines[name] = line
                
        # Only build the legend from elements actively set to visible
        handles, labels = self.ax.get_legend_handles_labels()
        visible_handles = [h for h in handles if h.get_visible()]
        visible_labels = [l for h, l in zip(handles, labels) if h.get_visible()]
        if visible_handles:
            self.ax.legend(visible_handles, visible_labels, loc='upper right')
        
        self.draw_peak_annotations(expand_y=True)
        
        # INSTANT THEME APPLICATION: Re-stamp colors over the cleared axes before the frame renders
        self._apply_current_theme_colors()

        # Enforce static tight layout before reconnecting the callback
        self.fig.tight_layout()
        
        # Re-sync the Navigation Toolbar so "Home" locks onto this default view
        self.toolbar.update()
        
        # Reconnect the callback after all plotting is finished
        self.zoom_cb_id = self.ax.callbacks.connect('xlim_changed', self.on_zoom_pan)

        # Update canvas
        self.canvas.draw()

    def on_zoom_pan(self, event_ax):
        """
        Triggered dynamically whenever the user zooms or pans.
        Delayed by 50ms to allow the Home button to fully restore both xlim and ylim before rendering.
        """
        if self.current_live_fingerprint is None: return
        
        if self._zoom_job is not None:
            self.after_cancel(self._zoom_job)
            
        self._zoom_job = self.after(50, self._delayed_draw_annotations)

    def _delayed_draw_annotations(self):
        """Executes the annotation refresh safely after toolbar navigation completes."""
        if self.current_live_fingerprint is None: return

        # Disconnect momentarily to prevent recursive loops during redraw
        if hasattr(self, 'zoom_cb_id'):
            try:
                self.ax.callbacks.disconnect(self.zoom_cb_id)
            except Exception:
                pass
            
        self.draw_peak_annotations(expand_y=False)
        self.canvas.draw_idle()
        
        self.zoom_cb_id = self.ax.callbacks.connect('xlim_changed', self.on_zoom_pan)

    def draw_peak_annotations(self, expand_y=False):
        """
        Handles dynamic text bubble evasion and plotting the Lib_E / Meas_E markers.
        """
        # 1. Clear old annotation artists safely
        for a in self.peak_artists:
            try:
                a.set_visible(False)
                a.remove()
            except Exception:
                pass
        self.peak_artists.clear()

        df_res = getattr(self.controller, 'results_df', None)
        if df_res is None or df_res.empty: return

        xmin, xmax = self.ax.get_xlim()
        ymin, ymax = self.ax.get_ylim()

        # Filter strictly to visible peaks to save compute cycles during zoom
        visible_peaks = df_res[(df_res['Measured_E'] >= xmin) & (df_res['Measured_E'] <= xmax)]

        # --- 2. Lib_E Toggle (Gray Dashed Lines & Uncertainty Span) ---
        if self.show_lib_e_var.get():
            for _, row in visible_peaks.iterrows():
                if 'Lib_E' in row and not pd.isna(row['Lib_E']):
                    lib_e = row['Lib_E']
                    unc_pct = row.get('Uncertainty', 0.0)
                    
                    line = self.ax.axvline(x=lib_e, color='gray', linestyle='--', linewidth=1.0, alpha=0.6, zorder=0.8)
                    self.peak_artists.append(line)
                    
                    if unc_pct > 0:
                        unc_kev = lib_e * (unc_pct / 100.0)
                        span = self.ax.axvspan(lib_e - unc_kev, lib_e + unc_kev, color='gray', alpha=0.3, lw=0, zorder=0.5)
                        self.peak_artists.append(span)

        # --- 3. Meas_E Toggle (Red Dotted Lines & Scaling Text Bubbles) ---
        if self.show_meas_e_var.get():
            x_buffer = (xmax - xmin) * 0.04
            y_step_factor = 1.8 if self.log_scale_var.get() else 1.0
            y_linear_step = (ymax - ymin) * 0.1
            
            tc = getattr(self.controller, 'theme_colors', {'fg': 'black', 'card': 'white'})
            text_fg = tc.get('fg', 'black')
            bg_box = tc.get('card', 'white')
            placed_labels = []

            for _, row in visible_peaks.iterrows():
                if 'Measured_E' in row and not pd.isna(row['Measured_E']):
                    meas_e = row['Measured_E']
                    if meas_e >= STANDARD_GRID[-1]: continue
                    
                    # Find exact height of the normalized curve at this energy
                    idx = np.abs(STANDARD_GRID - meas_e).argmin()
                    base_y = self.current_live_fingerprint[idx]
                    
                    current_y = base_y
                    if self.log_scale_var.get():
                        current_y = max(current_y, 1e-3) * 2.0
                    else:
                        # Ensures bubble is placed 8% (relative to active view height) above the curve 
                        current_y = current_y + (ymax - ymin) * 0.08
                    
                    # Evade overlaps dynamically
                    overlap = True
                    attempts = 0
                    while overlap and attempts < 10:
                        overlap = False
                        for (px_min, px_max, py) in placed_labels:
                            if (meas_e > px_min) and (meas_e < px_max):
                                if self.log_scale_var.get():
                                    if abs(np.log10(current_y) - np.log10(py)) < 0.2:
                                        current_y *= y_step_factor
                                        overlap = True; break
                                else:
                                    if abs(current_y - py) < (ymax - ymin) * 0.08:
                                        current_y += y_linear_step
                                        overlap = True; break
                        attempts += 1
                        
                    # Contain text within plot boundaries if not expanding axes
                    if not expand_y:
                        if self.log_scale_var.get():
                            if current_y > ymax * 0.8: current_y = ymax * 0.8
                        else:
                            if current_y > ymax - (ymax - ymin) * 0.05: current_y = ymax - (ymax - ymin) * 0.05
                    
                    placed_labels.append((meas_e - x_buffer, meas_e + x_buffer, current_y))
                    
                    # Render and track the artists
                    iso = row.get('Isotope', 'Unknown')
                    line = self.ax.vlines(meas_e, ymin=base_y, ymax=current_y, color='red', linestyle=':', lw=0.8, alpha=0.85, zorder=2.5)
                    txt = self.ax.text(meas_e, current_y, f"{iso}\n{meas_e:.1f} keV", fontsize=8, fontweight='bold', ha='center', va='bottom', bbox=dict(facecolor=bg_box, alpha=0.85, edgecolor='red', boxstyle='round,pad=0.2', lw=0.5), color=text_fg, zorder=3.0)
                    
                    # Prevent text caching layout crashes
                    txt.set_in_layout(False)
                    self.peak_artists.extend([line, txt])

            # Expand the top of the graph to fit text if drawing for the first time
            if expand_y and placed_labels:
                max_label_y = max(label[2] for label in placed_labels)
                if self.log_scale_var.get():
                    if max_label_y * 5 > ymax: self.ax.set_ylim(bottom=1e-4, top=max_label_y * 5)
                else:
                    if max_label_y * 1.15 > ymax: self.ax.set_ylim(bottom=0, top=max_label_y * 1.15)

    def _update_table(self):
        """
        Handles strictly the Treeview table rendering.
        """
        for row in self.tree.get_children():
            self.tree.delete(row)
            
        if not self.current_matches:
            self.tree.insert("", tk.END, values=("-", "-", "No fingerprints in library", "-", "-", "-"))
        else:
            for i, match in enumerate(self.current_matches[:6]):
                m = match['metrics']
                name = match['name']
                
                # Check memory state to render Unicode Box
                show_char = "☐" if name in self.hidden_matches else "☑"
                
                self.tree.insert("", tk.END, iid=name, values=(
                    show_char,
                    f"#{i+1}",
                    name,
                    f"{m['cosine_similarity']:.4f}",
                    f"{m['pearson_r']:.4f}",
                    f"{m['mse']:.2e}"
                ))

    def _prompt_save_fingerprint(self):
        if self.current_live_fingerprint is None:
            return
            
        dialog = tk.Toplevel(self)
        dialog.title("Save Fingerprint")
        dialog.geometry("400x350")
        dialog.transient(self.controller)
        dialog.grab_set()
        dialog.configure(bg=self.controller.theme_colors['card'])
        
        fields = ["Name", "Chem. Composition", "Location", "Crystal Structure", "Detector", "Acc. time [s]", "Notes"]
        entries = {}
        
        for field in fields:
            frame = ttk.Frame(dialog)
            frame.pack(fill=tk.X, padx=10, pady=2)
            ttk.Label(frame, text=field + ":", width=18).pack(side=tk.LEFT)
            ent = ttk.Entry(frame)
            ent.pack(side=tk.LEFT, fill=tk.X, expand=True)
            entries[field] = ent
            
        entries["Detector"].insert(0, getattr(self.controller, 'detector_model', 'Unknown'))
        if getattr(self.controller, 'is_live_data_active', False):
            acc_time = getattr(self.controller, 'accumulation_time_sec', 0.0)
        else:
            try:
                acc_time = float(self.controller.time_var.get())
            except (AttributeError, ValueError, TypeError, tk.TclError):
                acc_time = getattr(self.controller, 'accumulation_time_sec', 0.0)
        entries["Acc. time [s]"].insert(0, str(acc_time))
        
        def commit_save():
            name = entries["Name"].get().strip()
            if not name:
                messagebox.showerror("Error", "Fingerprint must have a name.", parent=dialog)
                return
                
            metadata = {
                'chem_comp': entries["Chem. Composition"].get().strip(),
                'location': entries["Location"].get().strip(),
                'crystal_struct': entries["Crystal Structure"].get().strip(),
                'detector': entries["Detector"].get().strip(),
                'acc_time': entries["Acc. time [s]"].get().strip(),
                'notes': entries["Notes"].get().strip(),
                'saved_on': np.datetime64('now').astype(str) # Fast ISO timestamp
            }
            
            self.controller.save_new_fingerprint(name, metadata, self.current_live_fingerprint)
            dialog.destroy()
            messagebox.showinfo("Success", f"Fingerprint '{name}' saved!")
            
        ttk.Button(dialog, text="Save to Library", command=commit_save).pack(pady=15)

    def _apply_current_theme_colors(self):
        """Applies theme colors to the figure, all axes, and the Tk canvas container."""
        if hasattr(self.controller, 'theme_colors'):
            tc = self.controller.theme_colors
        elif hasattr(self.controller, 'get_theme_colors'):
            tc = self.controller.get_theme_colors()
        else:
            tc = {'card': '#ffffff', 'plot_bg': '#ffffff', 'fg': '#000000'}
            
        fig_bg = tc.get('card', '#ffffff')
        ax_bg = tc.get('plot_bg', '#ffffff')
        text_fg = tc.get('fg', '#000000')
        is_dark = getattr(self.controller, 'is_dark_theme', False)
        grid_alpha = 0.15 if is_dark else 0.1

        # Style the underlying Tkinter canvas widget to prevent white bleed-through
        if hasattr(self, 'canvas'):
            try:
                self.canvas.get_tk_widget().config(bg=fig_bg)
            except Exception:
                pass

        self.fig.set_facecolor(fig_bg)
        self.ax.set_facecolor(ax_bg)
        self.ax.tick_params(colors=text_fg, which='both')
        self.ax.xaxis.label.set_color(text_fg)
        self.ax.yaxis.label.set_color(text_fg)
        
        # Override the grid with dynamic theme colors
        self.ax.grid(True, which='both', color=text_fg, alpha=grid_alpha, linestyle='--')

        if self.ax.get_title():
            self.ax.set_title(self.ax.get_title(), fontsize=11, fontweight='bold', pad=8, color=text_fg)

        if getattr(self, 'live_line', None) is not None:
            self.live_line.set_color(text_fg if is_dark else 'black')
            
        leg = self.ax.get_legend()
        if leg:
            leg.get_frame().set_facecolor(fig_bg)
            leg.get_frame().set_edgecolor(text_fg)
            for text in leg.get_texts():
                text.set_color(text_fg)

    def apply_theme(self):
        """Triggers a universal re-style of the current frame."""
        self._apply_current_theme_colors()
        if hasattr(self, 'canvas'):
            self.canvas.draw_idle()