# ui/map_tab.py
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
import matplotlib as mpl
import matplotlib.colors as mcolors
from PIL import Image, ImageDraw, ImageTk, ImageGrab
import math

try:
    import tkintermapview
    HAS_MAPVIEW = True
except ImportError:
    HAS_MAPVIEW = False

class MapScaleBar(tk.Canvas):
    """A Web Mercator scale ruler with multi-attribute coordinate sniffing."""
    def __init__(self, map_widget, parent_container, **kwargs):
        super().__init__(
            parent_container, width=140, height=26, bg="#ffffff", 
            highlightthickness=1, highlightbackground="#444444", **kwargs
        )
        self.map_widget = map_widget
        self._loop()

    def _loop(self):
        self.delete("all")
        try:
            # Safe coordinate sniff (Defaults to 45.1° N — Croatia's exact mid-latitude)
            lat = 45.1
            for attr in ("get_position", "position", "_position", "last_position"):
                val = getattr(self.map_widget, attr, None)
                if callable(val):
                    try: val = val()
                    except Exception: continue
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
            target_m = 80 * m_per_px

            steps = [
                1, 2, 5, 10, 20, 50, 100, 200, 500, 
                1000, 2000, 5000, 10000, 20000, 50000, 
                100000, 200000, 500000, 1000000, 2000000, 5000000
            ]
            snapped_m = min(steps, key=lambda x: abs(x - target_m))
            bar_px = int(snapped_m / m_per_px)

            lbl = f"{snapped_m} m" if snapped_m < 1000 else f"{int(snapped_m/1000)} km"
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
        
        self._create_layout()
        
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
            # OpenTopoMap (Elevation contours and terrain relief)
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

    def _create_layout(self):
        if not HAS_MAPVIEW:
            ttk.Label(self, text="Please run: pip install tkintermapview\nin your terminal to enable the interactive map module.", justify="center").pack(expand=True)
            return

        toolbar_frame = ttk.Frame(self)
        toolbar_frame.pack(fill=tk.X, side=tk.TOP, pady=(0,5))
        ttk.Button(toolbar_frame, text="Reset map view", command=self.reset_map_view).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar_frame, text="Save map view", command=self.save_interactive_map).pack(side=tk.LEFT, padx=5)

        slider_frame = ttk.Frame(self, padding=5)
        slider_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=5)
        
        ttk.Label(slider_frame, text="Variable:").pack(side=tk.LEFT, padx=(5, 2))
        self.map_data_var = tk.StringVar(value="Dose Rate [nSv/h]")
        
        cb_map = ttk.Combobox(slider_frame, textvariable=self.map_data_var, values=["Dose Rate [nSv/h]", "Count Rate [cps]", "Accuracy [m]", "Temperature [°C]"], state="readonly", width=18)
        cb_map.pack(side=tk.LEFT, padx=5)
        cb_map.bind("<<ComboboxSelected>>", self.on_map_data_changed)
        
        ttk.Label(slider_frame, text="Opacity:").pack(side=tk.LEFT, padx=(15, 2))
        self.map_alpha_var = tk.DoubleVar(value=1.0)
        self.map_alpha_slider = ttk.Scale(slider_frame, from_=0.1, to=1.0, variable=self.map_alpha_var, command=self.on_map_slider_move, length=80)
        self.map_alpha_slider.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(slider_frame, text="Size:").pack(side=tk.LEFT, padx=(15, 2))
        self.map_size_var = tk.IntVar(value=7)
        ttk.Scale(slider_frame, from_=2, to=24, variable=self.map_size_var, command=self.on_map_slider_move, length=80).pack(side=tk.LEFT, padx=5)
        
        ttk.Label(slider_frame, text="Min. limit:").pack(side=tk.LEFT, padx=(15, 2))
        self.vmin_val_label = ttk.Label(slider_frame, text="0.0", width=6)
        self.vmin_val_label.pack(side=tk.LEFT)
        self.vmin_var = tk.DoubleVar(value=0)
        self.vmin_slider = ttk.Scale(slider_frame, from_=0, to=1000, variable=self.vmin_var, command=self.on_map_slider_move, length=120)
        self.vmin_slider.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(slider_frame, text="Max. limit:").pack(side=tk.LEFT, padx=(15, 2))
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
            user_agent="GammaSpecAnalyzer/1.0"
        )
        self.map_widget.set_tile_server(
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            max_zoom=19
        )
        
        self.map_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.map_widget.canvas.bind("<Motion>", self.update_mouse_coords)
        self.map_widget.canvas.bind("<Button-3>", self.on_map_right_click)
        
        # Floating Overlays anchored to map_wrapper (immune to map tile-erasing)
        self.scale_bar = MapScaleBar(self.map_widget, map_wrapper)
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

    def on_map_data_changed(self, event=None):
        if not HAS_MAPVIEW or self.controller.current_track_df is None: return
        
        df = self.controller.current_track_df
        if df.empty:
            self._clear_all_markers()
            self.cbar_canvas.delete("all")
            return
            
        if self.map_data_var.get() == "Dose Rate [nSv/h]":
            vals = df['dose'].values * 10
            self.cbar_label_text = "H - effective dose [nSv/h]"
        elif self.map_data_var.get() == "Accuracy [m]":
            vals = df['accuracy'].values
            self.cbar_label_text = "Accuracy [m]"
        elif self.map_data_var.get() == "Temperature [°C]":
            vals = df['temperature'].values
            self.cbar_label_text = "Temperature [°C]"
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

        self._clear_all_markers()

        lats, lons = df['lat'].values, df['lon'].values

        if self.map_data_var.get() == "Dose Rate [nSv/h]":
            vals = df['dose'].values * 10
        elif self.map_data_var.get() == "Accuracy [m]":
            vals = df['accuracy'].values
        elif self.map_data_var.get() == "Temperature [°C]":
            vals = df['temperature'].values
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
        
        if self.map_data_var.get() == "Dose Rate [nSv/h]":
            val, unit = self.controller.current_track_df['dose'].values[idx] * 10, "nSv/h"
        elif self.map_data_var.get() == "Accuracy [m]":
            val, unit = self.controller.current_track_df['accuracy'].values[idx], "m"
        elif self.map_data_var.get() == "Temperature [°C]":
            val, unit = self.controller.current_track_df['temperature'].values[idx], "°C"
        else:
            val, unit = self.controller.current_track_df['cps'].values[idx], "CPS"
            
        def _remove_rc_marker(marker):
            try: marker.delete()
            except Exception: pass
            if self.right_click_marker == marker: self.right_click_marker = None
                
        self.right_click_marker = self.map_widget.set_marker(
            n_lat, n_lon, text=f"{val:.1f} {unit}", 
            text_color=self.controller.theme_colors['fg'], command=_remove_rc_marker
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
        self.after(200, lambda: self._execute_screenshot(file_path))

    def _execute_screenshot(self, file_path):
        try:
            # Hide buttons by directly telling the Canvas to hide their underlying drawn shapes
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
            # Guaranteed restoration: restore canvas shapes to 'normal' visibility
            if HAS_MAPVIEW and hasattr(self, 'map_widget'):
                for btn_name in ('button_zoom_in', 'button_zoom_out'):
                    if hasattr(self.map_widget, btn_name):
                        btn = getattr(self.map_widget, btn_name)
                        try:
                            if hasattr(btn, 'canvas_rect') and btn.canvas_rect:
                                self.map_widget.canvas.itemconfig(btn.canvas_rect, state='normal')
                            if hasattr(btn, 'canvas_text') and btn.canvas_text:
                                self.map_widget.canvas.itemconfig(btn.canvas_text, state='normal')
                        except Exception: pass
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
        
        self.draw_colorbar()
        self.draw_y_axis_label()