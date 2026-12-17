# ui/fingerprint_editor.py
import tkinter as tk
from tkinter import ttk, messagebox

class FingerprintEditorDialog(tk.Toplevel):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.title("Fingerprint Library Manager")
        self.geometry("900x500")
        self.controller = controller
        self.transient(parent)
        self.grab_set()
        self.configure(bg=self.controller.theme_colors['card'])

        self.current_selection = None
        self._create_layout()
        self._populate_tree()

    def _create_layout(self):
        # Left side: Treeview
        left_frame = ttk.Frame(self)
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        cols = ("name", "chem", "loc", "struct", "det", "time")
        self.tree = ttk.Treeview(left_frame, columns=cols, show="headings")
        self.tree.heading("name", text="Name")
        self.tree.heading("chem", text="Chem. comp.")
        self.tree.heading("loc", text="Location")
        self.tree.heading("struct", text="Crystal type")
        self.tree.heading("det", text="Detector type")
        self.tree.heading("time", text="Time [s]")
        
        # Adjust column widths
        for col in cols:
            self.tree.column(col, width=100)
            
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.tree.bind('<<TreeviewSelect>>', self._on_select)
        
        scrollbar = ttk.Scrollbar(left_frame, orient=tk.VERTICAL, command=self.tree.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.configure(yscrollcommand=scrollbar.set)
        
        # Right side: Editor Panel
        right_frame = ttk.LabelFrame(self, text="Edit Metadata")
        right_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=10, pady=10)
        
        self.entries = {}
        fields = [
            ("Name", "name"), 
            ("Chemical comp.", "chem_comp"), 
            ("Location", "location"),
            ("Crystal structure", "crystal_struct"),
            ("Detector type", "detector"),
            ("Acc. time [s]", "acc_time"),
            ("Notes", "notes")
        ]
        
        for label_text, dict_key in fields:
            frame = ttk.Frame(right_frame)
            frame.pack(fill=tk.X, padx=5, pady=5)
            ttk.Label(frame, text=label_text + ":", width=15).pack(side=tk.LEFT)
            ent = ttk.Entry(frame, width=25)
            ent.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.entries[dict_key] = ent
            
        btn_frame = ttk.Frame(right_frame)
        btn_frame.pack(fill=tk.X, pady=20, padx=5)
        
        ttk.Button(btn_frame, text="Update", command=self._update_entry).pack(side=tk.LEFT, padx=5, expand=True)
        ttk.Button(btn_frame, text="Delete", command=self._delete_entry).pack(side=tk.RIGHT, padx=5, expand=True)

    def _populate_tree(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
            
        for name, data in self.controller.fingerprint_library.items():
            meta = data.get('metadata', {})
            self.tree.insert("", tk.END, iid=name, values=(
                name,
                meta.get('chem_comp', ''),
                meta.get('location', ''),
                meta.get('crystal_struct', ''),
                meta.get('detector', ''),
                meta.get('acc_time', '')
            ))

    def _on_select(self, event):
        selected = self.tree.selection()
        if not selected:
            return
            
        self.current_selection = selected[0] # The Name (iid)
        data = self.controller.fingerprint_library[self.current_selection]
        meta = data.get('metadata', {})
        
        # Clear and fill entries
        for key, ent in self.entries.items():
            ent.delete(0, tk.END)
            
        self.entries["name"].insert(0, self.current_selection)
        self.entries["chem_comp"].insert(0, meta.get('chem_comp', ''))
        self.entries["location"].insert(0, meta.get('location', ''))
        self.entries["crystal_struct"].insert(0, meta.get('crystal_struct', ''))
        self.entries["detector"].insert(0, meta.get('detector', ''))
        self.entries["acc_time"].insert(0, meta.get('acc_time', ''))
        self.entries["notes"].insert(0, meta.get('notes', ''))

    def _update_entry(self):
        if not self.current_selection:
            return

        new_name = self.entries["name"].get().strip()
        if not new_name:
            messagebox.showwarning("Warning", "Name cannot be empty.", parent=self)
            return

        if new_name != self.current_selection and new_name in self.controller.fingerprint_library:
            if not messagebox.askyesno("Overwrite", f"Fingerprint '{new_name}' already exists. Overwrite?", parent=self):
                return

        # Extract existing array and old metadata
        old_data = self.controller.fingerprint_library.pop(self.current_selection)

        # Build new metadata
        new_meta = old_data.get('metadata', {})
        for key in ["chem_comp", "location", "crystal_struct", "detector", "acc_time", "notes"]:
            new_meta[key] = self.entries[key].get().strip()

        # Re-insert into library
        self.controller.fingerprint_library[new_name] = {
            'metadata': new_meta,
            'spectrum_array': old_data['spectrum_array']
        }

        self.controller.save_fingerprint_library()
        self.current_selection = new_name
        self._populate_tree()
        self.tree.selection_set(new_name)

    def _delete_entry(self):
        if not self.current_selection:
            return
            
        if messagebox.askyesno("Confirm Delete", f"Are you sure you want to delete '{self.current_selection}'?", parent=self):
            self.controller.fingerprint_library.pop(self.current_selection, None)
            self.controller.save_fingerprint_library()
            self.current_selection = None
            
            for ent in self.entries.values():
                ent.delete(0, tk.END)
                
            self._populate_tree()