# ui/library_editor.py
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import pandas as pd

class LibraryEditorDialog(tk.Toplevel):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.title("Nuclear Library Manager")
        self.geometry("950x600")
        self.transient(parent)
        self.grab_set()
        
        self.configure(bg=self.controller.theme_colors['card'])
        
        self._create_layout()
        
    def _create_layout(self):
        # Top Frame (Controls)
        top_frame = ttk.Frame(self, padding=10)
        top_frame.pack(fill=tk.X)
        
        ttk.Label(top_frame, text="Active Library:").pack(side=tk.LEFT, padx=5)
        self.active_lib_var = tk.StringVar()
        self.lib_cb = ttk.Combobox(top_frame, textvariable=self.active_lib_var, state="readonly", width=25)
        self.lib_cb.pack(side=tk.LEFT, padx=5)
        self.lib_cb.bind("<<ComboboxSelected>>", self.on_lib_select)
        
        ttk.Button(top_frame, text="Import CSV...", command=self.import_csv).pack(side=tk.LEFT, padx=5)
        ttk.Button(top_frame, text="Save (Overwrite)", style='Accent.TButton', command=self.save_current).pack(side=tk.LEFT, padx=5)
        ttk.Button(top_frame, text="Save As New...", command=self.save_as_new).pack(side=tk.LEFT, padx=5)
        ttk.Button(top_frame, text="Delete Library", command=self.delete_lib).pack(side=tk.RIGHT, padx=5)
        
        # Treeview
        tree_frame = ttk.Frame(self, padding=10)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        
        self.cols = ("Isotope", "Chain", "Energy_lib", "Intensity", "Uncertainty", "Type")
        self.tree = ttk.Treeview(tree_frame, columns=self.cols, show='headings', selectmode='extended')
        
        headings = {
            "Isotope": "Isotope", 
            "Chain": "Chain Category", 
            "Energy_lib": "Energy [keV]", 
            "Intensity": "Intensity [%]",
            "Uncertainty": "Uncertainty [%]",
            "Type": "Type"
        }
        
        for c in self.cols:
            self.tree.heading(c, text=headings[c])
            self.tree.column(c, anchor="center", width=130, stretch=True)
        
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.LEFT, fill=tk.Y)
        
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)
        
        # Bottom Frame (Edit/Add)
        bot_frame = ttk.LabelFrame(self, text=" Row Editor ", padding=10)
        bot_frame.pack(fill=tk.X, padx=10, pady=10)
        
        self.entries = {}
        for i, col in enumerate(self.cols):
            row_idx = 0 if i < 3 else 1
            col_idx = (i % 3) * 2
            
            ttk.Label(bot_frame, text=headings[col] + ":").grid(row=row_idx, column=col_idx, padx=5, pady=5, sticky='e')
            ent = ttk.Entry(bot_frame, width=15)
            ent.grid(row=row_idx, column=col_idx+1, padx=5, pady=5, sticky='w')
            self.entries[col] = ent
            
        btn_frame = ttk.Frame(bot_frame)
        btn_frame.grid(row=2, column=0, columnspan=6, pady=10)
        
        ttk.Button(btn_frame, text="Add New Row", command=self.add_row).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Update Selected", command=self.update_row).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Delete Selected", command=self.delete_row).pack(side=tk.LEFT, padx=5)
        
        self.refresh_cb()
        if self.controller.lib_var.get() in self.controller.libraries:
            self.active_lib_var.set(self.controller.lib_var.get())
            self.on_lib_select()

    def refresh_cb(self):
        keys = list(self.controller.libraries.keys())
        self.lib_cb.config(values=keys)
        
    def on_lib_select(self, event=None):
        self.tree.delete(*self.tree.get_children())
        lib_name = self.active_lib_var.get()
        if lib_name in self.controller.libraries:
            for row in self.controller.libraries[lib_name]:
                self.tree.insert("", "end", values=(
                    row.get("Isotope", ""), 
                    row.get("Chain", ""), 
                    row.get("Energy_lib", ""), 
                    row.get("Intensity", ""),
                    row.get("Uncertainty", 0.0),
                    row.get("Type", "gamma")
                ))
    
    def import_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV/Text Files", "*.csv;*.txt")])
        if not path: return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                sep = ';' if ';' in f.read() else ','
            df = pd.read_csv(path, sep=sep)
            df.columns = df.columns.str.strip()
            
            rename_map = {
                'Nuclide': 'Isotope', 
                'Category': 'Chain', 
                'Intensity_percent': 'Intensity', 
                'Energy_keV': 'Energy_lib',
                'Uncertainty_percent': 'Uncertainty',
                'Unc': 'Uncertainty'
            }
            df = df.rename(columns=rename_map)
            
            if 'Chain' not in df.columns: df['Chain'] = 'Misc.'
            if 'Uncertainty' not in df.columns: df['Uncertainty'] = 0.0
            if 'Type' not in df.columns: df['Type'] = 'gamma'

            df['Intensity'] = pd.to_numeric(df['Intensity'], errors='coerce')
            df['Energy_lib'] = pd.to_numeric(df['Energy_lib'], errors='coerce')
            df['Uncertainty'] = pd.to_numeric(df['Uncertainty'], errors='coerce').fillna(0.0)
            df['Type'] = df['Type'].astype(str)

            df = df.dropna(subset=['Isotope', 'Energy_lib'])
            
            self.tree.delete(*self.tree.get_children())
            for _, row in df.iterrows():
                self.tree.insert("", "end", values=(
                    row['Isotope'], row['Chain'], row['Energy_lib'], 
                    row['Intensity'], row['Uncertainty'], row['Type']
                ))
                
            messagebox.showinfo("Import", "Import successful. Review the data and use 'Save As New...' or 'Save (Overwrite)' to keep these changes.", parent=self)
        except Exception as e:
            messagebox.showerror("Import Error", str(e), parent=self)
            
    def _get_current_data(self):
        data = []
        for child in self.tree.get_children():
            v = self.tree.item(child, "values")
            try:
                data.append({
                    "Isotope": str(v[0]), 
                    "Chain": str(v[1]), 
                    "Energy_lib": float(v[2]), 
                    "Intensity": float(v[3]),
                    "Uncertainty": float(v[4]) if str(v[4]).strip() else 0.0,
                    "Type": str(v[5])
                })
            except ValueError: pass
        return data

    def save_current(self):
        lib_name = self.active_lib_var.get()
        if not lib_name:
            messagebox.showwarning("Warning", "No active library selected. Use 'Save As New...'", parent=self)
            return
        
        self.controller.libraries[lib_name] = self._get_current_data()
        self.controller._save_libraries_file()
        self.controller.update_library_dropdown()
        messagebox.showinfo("Saved", f"Library '{lib_name}' updated successfully.", parent=self)
        
    def save_as_new(self):
        new_name = simpledialog.askstring("Save As", "Enter new library name:", parent=self)
        if new_name is not None:
            new_name = new_name.strip()
            if not new_name:
                messagebox.showwarning("Warning", "Library name cannot be empty.", parent=self)
                return
            if new_name in self.controller.libraries:
                if not messagebox.askyesno("Overwrite", f"Library '{new_name}' already exists. Overwrite?", parent=self):
                    return
            self.controller.libraries[new_name] = self._get_current_data()
            self.controller._save_libraries_file()
            self.active_lib_var.set(new_name)
            self.refresh_cb()
            self.controller.update_library_dropdown()
            self.controller.lib_var.set(new_name)
            messagebox.showinfo("Saved", f"Library '{new_name}' saved successfully.", parent=self)

    def delete_lib(self):
        lib_name = self.active_lib_var.get()
        if not lib_name: return
        if messagebox.askyesno("Confirm Delete", f"Are you sure you want to permanently delete '{lib_name}'?", parent=self):
            del self.controller.libraries[lib_name]
            self.controller._save_libraries_file()
            self.tree.delete(*self.tree.get_children())
            self.active_lib_var.set("")
            self.refresh_cb()
            self.controller.update_library_dropdown()
            
    def on_tree_select(self, event):
        sel = self.tree.selection()
        if not sel: return
        vals = self.tree.item(sel[0], 'values')
        for i, c in enumerate(self.cols):
            self.entries[c].delete(0, tk.END)
            self.entries[c].insert(0, vals[i])
            
    def add_row(self):
        v = [self.entries[c].get() for c in self.cols]
        if not all(v):
            messagebox.showwarning("Input Error", "Please fill all fields before adding a row.", parent=self)
            return
        try:
            float(v[2]); float(v[3]); float(v[4])
            self.tree.insert("", "end", values=tuple(v))
        except ValueError:
            messagebox.showwarning("Input Error", "Energy, Intensity, and Uncertainty fields must contain valid numbers.", parent=self)
            
    def update_row(self):
        sel = self.tree.selection()
        if not sel: return
        v = [self.entries[c].get() for c in self.cols]
        try:
            float(v[2]); float(v[3]); float(v[4])
            for item in sel:
                self.tree.item(item, values=tuple(v))
        except ValueError:
            messagebox.showwarning("Input Error", "Energy, Intensity, and Uncertainty fields must contain valid numbers.", parent=self)

    def delete_row(self):
        for item in self.tree.selection():
            self.tree.delete(item)