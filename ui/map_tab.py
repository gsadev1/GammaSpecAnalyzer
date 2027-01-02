# ui/map_tab.py
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
import matplotlib as mpl
import matplotlib.colors as mcolors
from PIL import Image, ImageDraw, ImageTk, ImageGrab
import math

from core.geo_mapper import compute_segment_stats

try:
    import tkintermapview
    HAS_MAPVIEW = True
except ImportError:
    HAS_MAPVIEW = False

class MapScaleBar(tk.Canvas):
    """A Web Mercator scale ruler supporting Metric (m/km) and Imperial (ft/mi)."""
    def __init__(self, map_widget, parent_container, controller=None, **kwargs):
        super().__init__(
            parent_container, width=140, height=26, bg="#ffffff",
            highlightthickness=1, highlightbackground="#444444", **kwargs
        )
        self.map_widget = map_widget
        self.controller = controller
        self._loop()

    def _loop(self):
        self.delete("all")
        try:
            lat = 45.1
            for attr in ("get_position", "position", "_position", "last_position"):
                val = getattr(self.map_widget, attr, None)
                if callable(val):
                    try:
                        val = val()
                    except Exception:
                        continue
                if isinstance(val, (list, tuple)) and len(val) >= 2:
                    lat = float(val[0])
                    break

            zoom = 10
            for z_attr in ("zoom", "last_zoom", "_zoom"):
                z_val = getattr(self.map_widget, z_attr, None)
                if z_val is not None:
                    zoom = float(z_val)
                    break

            m_per_px = (40075016.686 * math.cos(math.radians(lat))) / (256 * (2 ** zoom))
            is_imp = bool(self.controller and hasattr(self.controller, 'units') and self.controller.units.is_imperial)

            if is_imp:
                ft_per_px = m_per_px * 3.280839895013123
                target_ft = 80 * ft_per_px
                steps_ft = [
                    5, 10, 20, 50, 100, 200, 500, 1000, 2000,
                    5280, 10560, 26400, 52800, 105600, 264000,
                    528000, 1056000, 2640000, 5280000, 10560000, 26400000,
                ]
                snapped_ft = min(steps_ft, key=lambda x: abs(x - target_ft))
                bar_px = int(snapped_ft / ft_per_px)
                lbl = f"{snapped_ft} ft" if snapped_ft < 5280 else f"{int(round(snapped_ft / 5280))} mi"
            else:
                target_m = 80 * m_per_px
                steps_m = [
                    1, 2, 5, 10, 20, 50, 100, 200, 500,
                    1000, 2000, 5000, 10000, 20000, 50000,
                    100000, 200000, 500000, 1000000, 2000000, 5000000,
                ]
                snapped_m = min(steps_m, key=lambda x: abs(x - target_m))
                bar_px = int(snapped_m / m_per_px)
                lbl = f"{snapped_m} m" if snapped_m < 1000 else f"{int(snapped_m / 1000)} km"

            x1 = (140 - bar_px) // 2
            x2 = x1 + bar_px

            self.create_line(x1, 18, x2, 18, width=2, fill="#000000")
            self.create_line(x1, 14, x1, 22, width=2, fill="#000000")
            self.create_line(x2, 14, x2, 22, width=2, fill="#000000")
            self.create_text(70, 8, text=lbl, font=("Arial", 8, "bold"), fill="#000000")
        except Exception:
            pass

        self.after(400, self._loop)
        
class MapTab(ttk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, padding=5)
        self.controller = controller

        self.cbar_label_text = "H - effective dose [nSv/h]"
        self._map_update_job = None
        self.right_click_marker = None
        self.map_highlight_marker = None
        self.icon_cache = {}

        # Two-point segment measurement state
        self.measure_indices = []
        self.measure_markers = []
        self.measure_path = None
        self._measure_df_id = None
        self._measure_card_visible = False
        self._left_press_xy = None

        self._create_layout()
        
    def _get_map_marker_text_color(self):
        """Returns white on Satellite imagery and black on OpenStreetMap / OpenTopo."""
        choice = self.map_layer_cb.get() if hasattr(self, 'map_layer_cb') else ""
        return "#ffffff" if "Satellite" in choice else "#000000"

    def _refresh_marker_text_colors(self):
        """Updates label colors of active A/B and right-click markers when switching map layers."""
        color = self._get_map_marker_text_color()
        markers = list(self.measure_markers)
        if self.right_click_marker is not None:
            markers.append(self.right_click_marker)
        for m in markers:
            try:
                m.text_color = color
                if getattr(m, 'canvas_text', None) is not None:
                    self.map_widget.canvas.itemconfig(m.canvas_text, fill=color)
            except Exception:
                pass
            
    def _switch_tile_server(self, event=None):
        """Switches the Web Map tile provider between OSM, Esri Satellite, and OpenTopo."""
        if not hasattr(self, 'map_widget') or not hasattr(self, 'map_layer_cb'):
            return

        choice = self.map_layer_cb.get()
        if "Satellite" in choice:
            # Esri World Imagery
            self.map_widget.set_tile_server(
                "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                max_zoom=19
            )
            if hasattr(self, 'osm_credit'):
                self.osm_credit.place_forget()
        elif "Topo" in choice:
            # OpenTopoMap (elevation contours and terrain relief)
            self.map_widget.set_tile_server(
                "https://c.tile.opentopomap.org/{z}/{x}/{y}.png",
                max_zoom=17
            )
            if hasattr(self, 'osm_credit'):
                self.osm_credit.place_forget()
        else:
            # Standard OpenStreetMap
            self.map_widget.set_tile_server(
                "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                max_zoom=19
            )
            if hasattr(self, 'osm_credit'):
                self.osm_credit.place(relx=0.01, rely=0.96, anchor="sw")
                
        self._refresh_marker_text_colors()

    def _create_layout(self):
        if not HAS_MAPVIEW:
            ttk.Label(self, text="Please run: pip install tkintermapview\nin your terminal to enable the interactive map module.", justify="center").pack(expand=True)
            return

        toolbar_frame = ttk.Frame(self)
        toolbar_frame.pack(fill=tk.X, side=tk.TOP, pady=(0,5))
        ttk.Button(toolbar_frame, text="Reset map view", command=self.reset_map_view).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar_frame, text="Save map view", command=self.save_interactive_map).pack(side=tk.LEFT, padx=5)
        
        self.measure_mode_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            toolbar_frame,
            text="Measure segment",
            variable=self.measure_mode_var,
            command=self._on_measure_mode_toggled,
        ).pack(side=tk.LEFT, padx=(15, 5))
        self.clear_measure_btn = ttk.Button(
            toolbar_frame,
            text="Clear measurement",
            command=self.clear_measurement,
            state=tk.DISABLED,
        )
        self.clear_measure_btn.pack(side=tk.LEFT, padx=5)

        slider_frame = ttk.Frame(self, padding=5)
        slider_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=5)
        
        ttk.Label(slider_frame, text="Variable:").pack(side=tk.LEFT, padx=(5, 2))
        init_choices = self._get_var_choices()
        self.map_data_var = tk.StringVar(value=init_choices[0])

        self.cb_map = ttk.Combobox(slider_frame, textvariable=self.map_data_var, values=init_choices, state="readonly", width=19)
        self.cb_map.pack(side=tk.LEFT, padx=5)
        self.cb_map.bind("<<ComboboxSelected>>", self.on_map_data_changed)
        
        ttk.Label(slider_frame, text="Opacity:").pack(side=tk.LEFT, padx=(15, 2))
        self.map_alpha_var = tk.DoubleVar(value=1.0)
        self.map_alpha_slider = ttk.Scale(slider_frame, from_=0.1, to=1.0, variable=self.map_alpha_var, command=self.on_map_slider_move, length=80)
        self.map_alpha_slider.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(slider_frame, text="Size:").pack(side=tk.LEFT, padx=(15, 2))
        self.map_size_var = tk.IntVar(value=7)
        ttk.Scale(slider_frame, from_=2, to=24, variable=self.map_size_var, command=self.on_map_slider_move, length=80).pack(side=tk.LEFT, padx=5)
        
        ttk.Label(slider_frame, text="Variable min.:").pack(side=tk.LEFT, padx=(15, 2))
        self.vmin_val_label = ttk.Label(slider_frame, text="0.0", width=6)
        self.vmin_val_label.pack(side=tk.LEFT)
        self.vmin_var = tk.DoubleVar(value=0)
        self.vmin_slider = ttk.Scale(slider_frame, from_=0, to=1000, variable=self.vmin_var, command=self.on_map_slider_move, length=120)
        self.vmin_slider.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(slider_frame, text="Variable max.:").pack(side=tk.LEFT, padx=(15, 2))
        self.vmax_val_label = ttk.Label(slider_frame, text="1000.0", width=6)
        self.vmax_val_label.pack(side=tk.LEFT)
        self.vmax_var = tk.DoubleVar(value=1000)
        self.vmax_slider = ttk.Scale(slider_frame, from_=0, to=1000, variable=self.vmax_var, command=self.on_map_slider_move, length=120)
        self.vmax_slider.pack(side=tk.LEFT, padx=5)
        
        # --- SATELLITE LAYER SWITCHER ---
        ttk.Label(slider_frame, text="Map layer:").pack(side=tk.LEFT, padx=(15, 2))
        self.map_layer_cb = ttk.Combobox(
            slider_frame, 
            values=["OpenStreetMap (Default)", "Esri World Satellite", "OpenTopo (Terrain)"],
            state="readonly", 
            width=22
        )
        self.map_layer_cb.set("OpenStreetMap (Default)")
        self.map_layer_cb.pack(side=tk.LEFT, padx=5)
        self.map_layer_cb.bind("<<ComboboxSelected>>", self._switch_tile_server)

        self.map_frame = ttk.Frame(self)
        self.map_frame.pack(fill=tk.BOTH, expand=True)

        self.cbar_frame = ttk.Frame(self.map_frame, width=100)
        self.cbar_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=5)
        
        tc = self.controller.theme_colors
        bg_color = tc['card']
        fg_color = tc['fg']
        
        self.cbar_canvas = tk.Canvas(self.cbar_frame, width=90, bg=bg_color, highlightthickness=0)
        self.cbar_canvas.pack(fill=tk.Y, expand=True)
        self.cbar_canvas.bind("<Configure>", self.draw_colorbar)

        map_wrapper = ttk.Frame(self.map_frame)
        map_wrapper.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.y_axis_canvas = tk.Canvas(map_wrapper, width=25, bg=bg_color, highlightthickness=0)
        self.y_axis_canvas.pack(side=tk.LEFT, fill=tk.Y)
        self.y_axis_canvas.bind("<Configure>", self.draw_y_axis_label)

        self.bottom_wrapper = tk.Frame(map_wrapper, bg=bg_color)
        self.bottom_wrapper.pack(side=tk.BOTTOM, fill=tk.X)
        
        self.coord_label = tk.Label(self.bottom_wrapper, text="Lat: ---  |  Lon: ---", font=('Consolas', 10, 'bold'), fg=self.controller.theme_colors.get('accent', '#2b6cb0'), bg=bg_color)
        self.coord_label.pack(side=tk.RIGHT, padx=10, pady=5)
        
        self.x_axis_label = tk.Label(self.bottom_wrapper, text="Longitude [Web Mercator projected alignment]", font=('Segoe UI', 10), bg=bg_color, fg=fg_color)
        self.x_axis_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.map_widget = tkintermapview.TkinterMapView(
            map_wrapper,
            corner_radius=0,
            user_agent="GammaSpecAnalyzer/1.1"
        )
        self.map_widget.set_tile_server(
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            max_zoom=19
        )
        
        self.map_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.map_widget.canvas.bind("<Motion>", self.update_mouse_coords)
        self.map_widget.canvas.bind("<Button-3>", self.on_map_right_click)
        
        self.map_widget.canvas.bind("<ButtonPress-1>", self._on_map_left_press, add="+")
        self.map_widget.canvas.bind("<ButtonRelease-1>", self._on_map_left_release, add="+")
        
        # Floating Overlays anchored to map_wrapper (immune to map tile-erasing)
        self.scale_bar = MapScaleBar(self.map_widget, map_wrapper, controller=self.controller)
        self.scale_bar.place(relx=0.98, rely=0.96, anchor="se")
        # Credit to  OpenStreetMap guys
        self.osm_credit = tk.Label(
            map_wrapper,
            text="© OpenStreetMap contributors",
            font=("Arial", 7),
            bg="#ffffff",
            fg="#333333"
        )
        self.osm_credit.place(relx=0.01, rely=0.96, anchor="sw")
        
        # Floating segment-measurement card (top-right, clear of top-left zoom buttons)
        self.measure_card = tk.Frame(
            map_wrapper,
            bg=bg_color,
            highlightthickness=1,
            highlightbackground=fg_color,
            padx=8,
            pady=6,
        )
        self.measure_card_label = tk.Label(
            self.measure_card,
            text="",
            font=('Consolas', 9),
            justify="left",
            bg=bg_color,
            fg=fg_color,
        )
        self.measure_card_label.pack(anchor="w")

    def _clear_all_markers(self):
        if not HAS_MAPVIEW: return
        
        if hasattr(self.map_widget, 'marker_list'):
            while self.map_widget.marker_list:
                marker = self.map_widget.marker_list[0]
                try:
                    marker.delete()
                except Exception:
                    self.map_widget.marker_list.remove(marker)
        else:
            try:
                self.map_widget.delete_all_marker()
            except Exception: pass
                
        self.right_click_marker = None
        self.map_highlight_marker = None
        self.measure_markers = []

    def _get_var_choices(self):
        u = self.controller.units
        return [
            f"Dose Rate [{u.track_dose_rate_unit()}]",
            "Count Rate [cps]",
            f"Accuracy [{u.acc_unit()}]",
            f"Temperature [{u.temp_unit()}]",
        ]

    def _active_var_key(self):
        sel = self.map_data_var.get() if hasattr(self, 'map_data_var') else ""
        if sel.startswith("Dose Rate"):
            return "dose"
        if sel.startswith("Accuracy"):
            return "acc"
        if sel.startswith("Temperature"):
            return "temp"
        return "cps"

    def select_dose_rate_variable(self):
        choices = self._get_var_choices()
        if hasattr(self, 'cb_map'):
            self.cb_map.config(values=choices)
        if hasattr(self, 'map_data_var'):
            self.map_data_var.set(choices[0])

    def apply_units(self):
        """Updates map variable labels, colorbar, markers, and A-B card to the active unit system."""
        if not HAS_MAPVIEW:
            return
        key = self._active_var_key()
        choices = self._get_var_choices()
        idx_map = {"dose": 0, "cps": 1, "acc": 2, "temp": 3}
        if hasattr(self, 'cb_map'):
            self.cb_map.config(values=choices)
        if hasattr(self, 'map_data_var'):
            self.map_data_var.set(choices[idx_map[key]])

        u = self.controller.units
        if key == "dose":
            self.cbar_label_text = f"H - effective dose [{u.track_dose_rate_unit()}]"
        elif key == "acc":
            self.cbar_label_text = f"Accuracy [{u.acc_unit()}]"
        elif key == "temp":
            self.cbar_label_text = f"Temperature [{u.temp_unit()}]"
        else:
            self.cbar_label_text = "A - count rate [cps]"

        if self.controller.current_track_df is not None and not self.controller.current_track_df.empty:
            self.on_map_data_changed()
        else:
            self.draw_colorbar()

    def on_map_data_changed(self, event=None):
        if not HAS_MAPVIEW or self.controller.current_track_df is None: return
        
        df = self.controller.current_track_df
        if df.empty:
            self._clear_all_markers()
            self.cbar_canvas.delete("all")
            return
            
        u = self.controller.units
        key = self._active_var_key()
        if key == "dose":
            vals = u.rctrk_raw_to_track_dose_rate(df['dose'].values)
            self.cbar_label_text = f"H - effective dose [{u.track_dose_rate_unit()}]"
        elif key == "acc":
            vals = u.meters_to_acc(df['accuracy'].values)
            self.cbar_label_text = f"Accuracy [{u.acc_unit()}]"
        elif key == "temp":
            vals = u.temp_from_c(df['temperature'].values)
            self.cbar_label_text = f"Temperature [{u.temp_unit()}]"
        else:
            vals = df['cps'].values
            self.cbar_label_text = "A - count rate [cps]"
            
        min_val, max_val = float(np.min(vals)), float(np.max(vals))
        if min_val == max_val: max_val += 1.0
        
        self.vmin_slider.config(from_=min_val, to=max_val)
        self.vmax_slider.config(from_=min_val, to=max_val)
        self.vmin_var.set(min_val)
        self.vmax_var.set(max_val)
        self.vmin_val_label.config(text=f"{min_val:.1f}")
        self.vmax_val_label.config(text=f"{max_val:.1f}")
        
        if self._map_update_job is not None: self.after_cancel(self._map_update_job)
        self.sync_interactive_map()
            
    def on_map_slider_move(self, event=None):
        if not HAS_MAPVIEW: return
        self.vmin_val_label.config(text=f"{self.vmin_var.get():.1f}")
        self.vmax_val_label.config(text=f"{self.vmax_var.get():.1f}")
        self.draw_colorbar()
        if self._map_update_job is not None: self.after_cancel(self._map_update_job)
        self._map_update_job = self.after(100, self.sync_interactive_map)

    def sync_interactive_map(self):
        if not HAS_MAPVIEW or self.controller.current_track_df is None: return

        df = self.controller.current_track_df
        if df.empty:
            self._clear_all_markers()
            self.cbar_canvas.delete("all")
            return
        
        if self._measure_df_id is not None and self._measure_df_id != id(df):
            self.clear_measurement()
        self._measure_df_id = id(df)

        self._clear_all_markers()

        lats, lons = df['lat'].values, df['lon'].values

        u = self.controller.units
        key = self._active_var_key()
        if key == "dose":
            vals = u.rctrk_raw_to_track_dose_rate(df['dose'].values)
        elif key == "acc":
            vals = u.meters_to_acc(df['accuracy'].values)
        elif key == "temp":
            vals = u.temp_from_c(df['temperature'].values)
        else:
            vals = df['cps'].values

        self.draw_colorbar()

        # Modern colormap access
        try:
            cmap = mpl.colormaps['jet']
        except AttributeError:
            # Fallback for very old matplotlib versions just in case
            import matplotlib.cm as cm
            cmap = cm.get_cmap('jet')

        vmin, vmax = self.vmin_var.get(), self.vmax_var.get()
        if vmin > vmax:
            vmin, vmax = vmax, vmin
        if vmin == vmax:
            vmax = vmin + 1e-9

        norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
        opacity = int(self.map_alpha_var.get() * 255)

        for i in range(0, len(lats), max(1, len(lats) // 1000)):
            lat, lon, val = lats[i], lons[i], vals[i]
            val = min(max(val, vmin), vmax)
            hex_color = mcolors.to_hex(cmap(norm(val)))
            size = int(self.map_size_var.get())
            cache_key = f"{hex_color}_{opacity}_{size}"

            if cache_key not in self.icon_cache:
                img = Image.new('RGBA', (size + 1, size + 1), (255, 255, 255, 0))
                draw = ImageDraw.Draw(img)
                rgb = mcolors.to_rgba(hex_color)
                draw.ellipse((0, 0, size, size), fill=(int(rgb[0]*255), int(rgb[1]*255), int(rgb[2]*255), opacity))
                self.icon_cache[cache_key] = ImageTk.PhotoImage(img)

            self.map_widget.set_marker(lat, lon, icon=self.icon_cache[cache_key], text="")
            
        if self.measure_indices:
            self._render_measure_overlays()

    def on_map_right_click(self, event):
        if not HAS_MAPVIEW or self.controller.current_track_df is None or self.controller.current_track_df.empty:
            return
        if self.right_click_marker is not None:
            try: self.right_click_marker.delete()
            except Exception: pass
            self.right_click_marker = None
            
        lat, lon = self.map_widget.convert_canvas_coords_to_decimal_coords(event.x, event.y)
        lats, lons = self.controller.current_track_df['lat'].values, self.controller.current_track_df['lon'].values
        idx = np.argmin((lats - lat)**2 + (lons - lon)**2)
        n_lat, n_lon = lats[idx], lons[idx]
        
        u = self.controller.units
        key = self._active_var_key()
        if key == "dose":
            val = u.rctrk_raw_to_track_dose_rate(float(self.controller.current_track_df['dose'].values[idx]))
            unit = u.track_dose_rate_unit()
        elif key == "acc":
            val = u.meters_to_acc(float(self.controller.current_track_df['accuracy'].values[idx]))
            unit = u.acc_unit()
        elif key == "temp":
            val = u.temp_from_c(float(self.controller.current_track_df['temperature'].values[idx]))
            unit = u.temp_unit()
        else:
            val, unit = float(self.controller.current_track_df['cps'].values[idx]), "cps"
            
        def _remove_rc_marker(marker):
            try: marker.delete()
            except Exception: pass
            if self.right_click_marker == marker: self.right_click_marker = None
                
        self.right_click_marker = self.map_widget.set_marker(
            n_lat, n_lon, text=f"{val:.1f} {unit}", 
            text_color=self._get_map_marker_text_color(), command=_remove_rc_marker
        )

    def update_mouse_coords(self, event):
        if not HAS_MAPVIEW: return
        lat, lon = self.map_widget.convert_canvas_coords_to_decimal_coords(event.x, event.y)
        self.coord_label.config(text=f"Cursor: {lat:.5f}° N  |  {lon:.5f}° E")

    def reset_map_view(self):
        if self.controller.current_track_df is not None and HAS_MAPVIEW and not self.controller.current_track_df.empty:
            self.map_widget.set_position(self.controller.current_track_df['lat'].mean(), self.controller.current_track_df['lon'].mean())
            self.map_widget.set_zoom(15)

    def highlight_location(self, lat, lon):
        if not HAS_MAPVIEW:
            return
        if self.map_highlight_marker:
            try:
                self.map_highlight_marker.delete()
            except Exception:
                pass

        def _remove_hl_marker(marker):
            try:
                marker.delete()
            except Exception:
                pass
            if self.map_highlight_marker == marker:
                self.map_highlight_marker = None

            tree = self.controller.results_panel.tree
            sel = tree.selection()
            if sel:
                tree.selection_remove(*sel)

        self.map_highlight_marker = self.map_widget.set_marker(
            lat, lon,
            text="Selected",
            marker_color_circle="yellow",
            marker_color_outside="red",
            command=_remove_hl_marker
        )
        self.map_widget.set_position(lat, lon)

    def clear_highlight(self):
        if self.map_highlight_marker:
            try: self.map_highlight_marker.delete()
            except Exception: pass
            self.map_highlight_marker = None

    def draw_y_axis_label(self, event=None):
        if not hasattr(self, 'y_axis_canvas'): return
        self.y_axis_canvas.delete("all")
        tc = self.controller.theme_colors
        self.y_axis_canvas.create_text(15, self.y_axis_canvas.winfo_height() // 2, text="Latitude [Web Mercator projected alignment]", angle=90, fill=tc['fg'], font=('Segoe UI', 10))

    def draw_colorbar(self, event=None):
        if not hasattr(self, 'cbar_canvas'): return
        self.cbar_canvas.delete("all")
        
        height = max(self.cbar_canvas.winfo_height(), 300)
        bar_w, bar_h = 15, min(height - 40, 300) 
        start_y, start_x = (height - bar_h) // 2, 35
        
        # Modern colormap access
        try:
            cmap = mpl.colormaps['jet']
        except AttributeError:
            # Fallback for very old matplotlib versions just in case
            import matplotlib.cm as cm
            cmap = cm.get_cmap('jet')
            
        for y in range(bar_h):
            self.cbar_canvas.create_line(start_x, start_y + y, start_x + bar_w, start_y + y, fill=mcolors.to_hex(cmap(1.0 - (y / bar_h))), width=1)
            
        tc = self.controller.theme_colors
        text_fg = tc['fg']
        vmin, vmax = self.vmin_var.get(), self.vmax_var.get()
        
        for i in range(6):
            fraction = i / 5
            y_pos = start_y + bar_h - (fraction * bar_h)
            val = vmin + fraction * (vmax - vmin)
            self.cbar_canvas.create_text(start_x - 5, y_pos, text=f"{val:.1f}", anchor="e", fill=text_fg, font=('Segoe UI', 9))
            self.cbar_canvas.create_line(start_x, y_pos, start_x + 3, y_pos, fill=text_fg) 
            self.cbar_canvas.create_line(start_x + bar_w - 3, y_pos, start_x + bar_w, y_pos, fill=text_fg)

        self.cbar_canvas.create_text(start_x + 40, height // 2, text=self.cbar_label_text, angle=90, fill=text_fg, font=('Segoe UI', 10, 'bold'))

    def save_interactive_map(self):
        if not HAS_MAPVIEW: return
        file_path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG Files", "*.png")])
        if not file_path: return

        hide_card = False
        if self._measure_card_visible and hasattr(self, 'measure_card'):
            keep_card = messagebox.askyesno(
                "Measurement Overlay",
                "Include the segment measurement card in the saved map image?",
                parent=self,
            )
            if not keep_card:
                hide_card = True
                self.measure_card.place_forget()
                self.update()

        self.after(200, lambda: self._execute_screenshot(file_path, restore_measure_card=hide_card))

    def _execute_screenshot(self, file_path, restore_measure_card=False):
        try:
            # Hide zoom buttons by directly telling the Canvas to hide their underlying drawn shapes
            if HAS_MAPVIEW and hasattr(self, 'map_widget'):
                for btn_name in ('button_zoom_in', 'button_zoom_out'):
                    if hasattr(self.map_widget, btn_name):
                        btn = getattr(self.map_widget, btn_name)
                        if hasattr(btn, 'canvas_rect') and btn.canvas_rect:
                            self.map_widget.canvas.itemconfig(btn.canvas_rect, state='hidden')
                        if hasattr(btn, 'canvas_text') and btn.canvas_text:
                            self.map_widget.canvas.itemconfig(btn.canvas_text, state='hidden')

            # Force immediate GUI redraw to flush the hidden canvas state to the screen
            self.update()
            self.map_frame.update()

            # Capture exact bounding box
            x, y = self.map_frame.winfo_rootx(), self.map_frame.winfo_rooty()
            w, h = self.map_frame.winfo_width(), self.map_frame.winfo_height()

            try:
                img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
            except TypeError:
                img = ImageGrab.grab(bbox=(x, y, x + w, y + h))

            img.save(file_path)
            messagebox.showinfo("Saved", f"Map view successfully saved to:\n{file_path}")

        except Exception as e:
            messagebox.showerror("Save Error", f"Failed to capture map screenshot:\n{str(e)}")

        finally:
            # Restore canvas shapes and optional overlay card
            if HAS_MAPVIEW and hasattr(self, 'map_widget'):
                for btn_name in ('button_zoom_in', 'button_zoom_out'):
                    if hasattr(self.map_widget, btn_name):
                        btn = getattr(self.map_widget, btn_name)
                        try:
                            if hasattr(btn, 'canvas_rect') and btn.canvas_rect:
                                self.map_widget.canvas.itemconfig(btn.canvas_rect, state='normal')
                            if hasattr(btn, 'canvas_text') and btn.canvas_text:
                                self.map_widget.canvas.itemconfig(btn.canvas_text, state='normal')
                        except Exception:
                            pass
            if restore_measure_card and self._measure_card_visible and hasattr(self, 'measure_card'):
                self.measure_card.place(relx=0.99, rely=0.02, anchor="ne")
            self.update_idletasks()

    def apply_theme(self):
        if not HAS_MAPVIEW: return
        tc = self.controller.theme_colors
        bg_color = tc['card']
        fg_color = tc['fg']
        
        self.cbar_canvas.config(bg=bg_color)
        self.y_axis_canvas.config(bg=bg_color)
        self.bottom_wrapper.config(bg=bg_color)
        self.x_axis_label.config(bg=bg_color, fg=fg_color)
        self.coord_label.config(bg=bg_color, fg=self.controller.theme_colors.get('accent', '#2b6cb0'))
                                                                                 
        if hasattr(self, 'measure_card'):
            self.measure_card.config(bg=bg_color, highlightbackground=fg_color)
            self.measure_card_label.config(bg=bg_color, fg=fg_color)                                                                         
        
        self.draw_colorbar()
        self.draw_y_axis_label()
        
    def _is_on_zoom_button(self, x, y):
        """Returns True if canvas coordinates (x, y) fall inside the map zoom +/- buttons."""
        for btn_name in ('button_zoom_in', 'button_zoom_out'):
            btn = getattr(self.map_widget, btn_name, None)
            rect_id = getattr(btn, 'canvas_rect', None) if btn is not None else None
            if rect_id:
                try:
                    bbox = self.map_widget.canvas.bbox(rect_id)
                    if bbox and bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]:
                        return True
                except Exception:
                    pass
        return False

    def _get_map_zoom(self):
        for z_attr in ("zoom", "last_zoom", "_zoom"):
            z_val = getattr(self.map_widget, z_attr, None)
            if z_val is not None:
                return float(z_val)
        return 15.0

    def _show_measure_card(self, text):
        if hasattr(self, 'measure_card'):
            self.measure_card_label.config(text=text)
            self.measure_card.place(relx=0.99, rely=0.02, anchor="ne")
            self._measure_card_visible = True

    def _hide_measure_card(self):
        if hasattr(self, 'measure_card'):
            self.measure_card.place_forget()
            self._measure_card_visible = False

    def _delete_measure_graphics(self):
        for m in self.measure_markers:
            try:
                m.delete()
            except Exception:
                pass
        self.measure_markers = []
        if self.measure_path is not None:
            try:
                self.measure_path.delete()
            except Exception:
                pass
            self.measure_path = None

    def _on_measure_mode_toggled(self):
        if not HAS_MAPVIEW or not hasattr(self, 'map_widget'):
            return
        if self.measure_mode_var.get():
            self.map_widget.canvas.config(cursor="crosshair")
            if not self.measure_indices:
                self._show_measure_card("Measure mode active\nClick Point A on the track")
        else:
            self.map_widget.canvas.config(cursor="")
            if len(self.measure_indices) < 2:
                self._delete_measure_graphics()
                self.measure_indices = []
                self._hide_measure_card()
                if hasattr(self, 'clear_measure_btn'):
                    self.clear_measure_btn.config(state=tk.DISABLED)

    def clear_measurement(self):
        self._delete_measure_graphics()
        self.measure_indices = []
        if hasattr(self, 'clear_measure_btn'):
            self.clear_measure_btn.config(state=tk.DISABLED)
        if self.measure_mode_var.get():
            self._show_measure_card("Measure mode active\nClick Point A on the track")
        else:
            self._hide_measure_card()

    def _on_map_left_press(self, event):
        if not self.measure_mode_var.get():
            self._left_press_xy = None
            return
        self._left_press_xy = (event.x, event.y)

    def _on_map_left_release(self, event):
        if not self.measure_mode_var.get() or self._left_press_xy is None:
            return
        x0, y0 = self._left_press_xy
        self._left_press_xy = None

        # Ignore map drags (> 5 px) and clicks on the top-left +/- zoom buttons
        if math.hypot(event.x - x0, event.y - y0) > 5.0:
            return
        if self._is_on_zoom_button(event.x, event.y):
            return

        df = self.controller.current_track_df
        if df is None or df.empty:
            return

        click_lat, click_lon = self.map_widget.convert_canvas_coords_to_decimal_coords(event.x, event.y)
        lats = df['lat'].values.astype(float)
        lons = df['lon'].values.astype(float)

        # Cosine-weighted nearest-point snap on the displayed track
        cos_lat = max(math.cos(math.radians(click_lat)), 1e-6)
        dlat = lats - click_lat
        dlon = (lons - click_lon) * cos_lat
        idx = int(np.argmin(dlat ** 2 + dlon ** 2))

        # Require click to be reasonably close to a track point (<= 30 px)
        dist_m = math.hypot(float(dlat[idx]), float(dlon[idx])) * 111320.0
        zoom = self._get_map_zoom()
        m_per_px = (40075016.686 * cos_lat) / (256.0 * (2.0 ** zoom))
        snap_radius_px = max(30.0, float(self.map_size_var.get()) * 1.5)
        if m_per_px > 0 and (dist_m / m_per_px) > snap_radius_px:
            return

        self._measure_df_id = id(df)
        if len(self.measure_indices) >= 2:
            self.measure_indices = [idx]
        else:
            self.measure_indices.append(idx)

        if hasattr(self, 'clear_measure_btn'):
            self.clear_measure_btn.config(state=tk.NORMAL)
        self._render_measure_overlays()

    def _render_measure_overlays(self):
        """Draws A/B markers, recorded track highlight path, and updates the floating readout card."""
        df = self.controller.current_track_df
        if not HAS_MAPVIEW or df is None or df.empty or not self.measure_indices:
            return

        self._delete_measure_graphics()
        n = len(df)
        self.measure_indices = [i for i in self.measure_indices if 0 <= i < n]
        if not self.measure_indices:
            self._hide_measure_card()
            return

        text_fg = self._get_map_marker_text_color()

        if len(self.measure_indices) == 1:
            idx_a = self.measure_indices[0]
            lat_a = float(df['lat'].iloc[idx_a])
            lon_a = float(df['lon'].iloc[idx_a])
            m_a = self.map_widget.set_marker(
                lat_a, lon_a,
                text="A",
                marker_color_circle="#ffffff",
                marker_color_outside="#16a34a",
                text_color=text_fg,
            )
            self.measure_markers = [m_a]

            t_str = ""
            if 'time' in df.columns and df['time'].notna().iloc[idx_a]:
                t_str = f" | {df['time'].iloc[idx_a].strftime('%H:%M:%S')}"
            self._show_measure_card(
                f"Point A selected (#{idx_a + 1}{t_str})\nClick Point B on the track..."
            )
            return

        idx_a, idx_b = self.measure_indices[0], self.measure_indices[1]
        stats = compute_segment_stats(df, idx_a, idx_b)
        if stats is None:
            return

        # Highlight recorded track path between A and B
        if len(stats['path_coords']) >= 2:
            self.measure_path = self.map_widget.set_path(
                stats['path_coords'],
                color="#d946ef",
                width=4,
            )

        lat_a, lon_a = float(df['lat'].iloc[idx_a]), float(df['lon'].iloc[idx_a])
        lat_b, lon_b = float(df['lat'].iloc[idx_b]), float(df['lon'].iloc[idx_b])
        m_a = self.map_widget.set_marker(
            lat_a, lon_a,
            text="A",
            marker_color_circle="#ffffff",
            marker_color_outside="#16a34a",
            text_color=text_fg,
        )
        m_b = self.map_widget.set_marker(
            lat_b, lon_b,
            text="B",
            marker_color_circle="#ffffff",
            marker_color_outside="#dc2626",
            text_color=text_fg,
        )
        self.measure_markers = [m_a, m_b]

        u = self.controller.units
        dist_str = u.format_segment_distance(stats['distance_m'])
        dose_str = u.format_segment_dose(stats['acc_dose_nsv'])
        d_mean = u.nsvh_to_track_dose_rate(stats['dose_mean_nsv_h'])
        d_max = u.nsvh_to_track_dose_rate(stats['dose_max_nsv_h'])
        d_unit = u.track_dose_rate_unit()

        lines = [
            "Segment (A → B)",
            f"Track dist: {dist_str}",
            f"Duration  : {stats['duration_str']}",
            f"Acc. dose : {dose_str}",
            f"Dose rate : {d_mean:.1f} avg / {d_max:.1f} max {d_unit}",
            f"Span      : {stats['t_start_str']}–{stats['t_end_str']} ({stats['n_points']} pts)",
        ]
        if stats['skipped_gaps'] > 0:
            lines.append(f"(excl. {stats['skipped_gaps']} pause gap(s) > 5 min)")

        self._show_measure_card("\n".join(lines))