#!/usr/bin/env python3
"""Jetpack Joyride save file editor.

Reads and writes game_save.bin / google_play_snapshot.bin, the AES-128-CBC
encrypted JSON save files used both by the stock Android app and this
homebrew Switch port (same hardcoded key/IV, reverse engineered from the
Android app's com.halfbrick.mortar.HBSupport.Encrypt/Decrypt).

Run with: python jj_save_editor.py
Requires: pip install cryptography
"""
import json
import os
import shutil
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
except ImportError:
    raise SystemExit(
        "The 'cryptography' package is required. Install it with:\n"
        "    pip install cryptography"
    )

AES_KEY = b"10D8AB13CC516B87"
AES_IV = b"AA778145A3498513"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))
DEFAULT_GAME_SAVE = os.path.join(
    REPO_ROOT, "sdmc", "switch", "jetpackjoyride_nx",
    "switch", "jetpackjoyride_nx", "save", "game_save.bin",
)
DEFAULT_SNAPSHOT = os.path.join(
    REPO_ROOT, "sdmc", "switch", "jetpackjoyride_nx",
    "save", "google_play_snapshot.bin",
)
DEFAULT_ASSETS_ZIP = os.path.join(
    REPO_ROOT, "sdmc", "switch", "jetpackjoyride_nx", "assets", "assets.zip",
)


def load_catalog(assets_zip_path):
    """Read Configs/purchasables/list_1.json (the game's master list of every
    known purchasable/item ID) plus each item's own config, from assets.zip.

    Returns a dict: {item_id: category_tag}. category_tag is a rough
    classification (cosmetic/vehicle item vs. currency vs. internal test IDs
    etc.) so the UI can hint at what an ID actually is; it is not load-bearing
    for correctness, just for display.
    """
    import zipfile

    with zipfile.ZipFile(assets_zip_path) as z:
        catalog_ids = json.loads(z.read("Configs/purchasables/list_1.json"))
        result = {}
        for pid in catalog_ids:
            cfg = None
            try:
                cfg = json.loads(z.read(f"Configs/purchasables/{pid}_1.json"))
            except KeyError:
                pass
            result[pid] = _classify_catalog_id(pid, cfg)
    return result


def _classify_catalog_id(pid, cfg):
    upper = pid.upper()
    if cfg is None:
        return "no config found"
    if "REFERENCE_PRICE" in upper:
        return "internal price reference"
    if upper.startswith("COIN_PACK") or "COINS_REWARD" in upper or "EVENT_TOKEN" in upper:
        return "currency pack"
    if upper.endswith("_DISCOUNT"):
        return "discount variant"
    if pid.endswith("OneTime"):
        return "one-time offer bundle"
    if upper.startswith("TRIFOLD_OFFER"):
        return "timed offer bundle"
    if upper.startswith("CONSUMABLE_") or upper.startswith("SAM_REPAIR"):
        return "consumable"
    if upper.startswith("UNLOCK_MISSION"):
        return "mission unlock token"
    if pid in ("SplitGroupID", "SplitTestID") or upper.startswith("SPONSORED_VIDEO"):
        return "internal / A-B test"
    metas = (cfg or {}).get("metas", {})
    if metas.get("hidden") or metas.get("force_hide"):
        return "hidden/cosmetic item"
    return "cosmetic/vehicle item"


# Other user_data sections that are backed by their own master ID list in the
# game's asset catalog, the same way inventory is backed by
# Configs/purchasables/list_1.json. Each entry maps a top-level user_data key
# to (catalog path in assets.zip, how to pull the id list out of that JSON,
# the default value to use when adding a missing id).
FIELD_CATALOG_SOURCES = {
    "achievements": {
        "label": "Achievements",
        "zip_path": "Configs/achievements_lists/all_1.json",
        "extract": lambda obj: list(obj),
        "default": None,
    },
    "bank": {
        "label": "Currencies (bank)",
        "zip_path": "Configs/currencies_lists/all_1.json",
        "extract": lambda obj: list(obj),
        "default": None,
    },
    "statistics": {
        "label": "Daily statistics",
        "zip_path": "Configs/statistics/default_1.json",
        "extract": lambda obj: list(obj.get("daily_statistics", [])),
        "default": 0,
    },
}


def load_field_catalog(assets_zip_path, section):
    """Return the list of every known id for a user_data section that has a
    master list in the asset catalog (see FIELD_CATALOG_SOURCES)."""
    import zipfile

    spec = FIELD_CATALOG_SOURCES[section]
    with zipfile.ZipFile(assets_zip_path) as z:
        obj = json.loads(z.read(spec["zip_path"]))
    return spec["extract"](obj)


def load_pickups_catalog(assets_zip_path):
    """Return every known pickup type id, from Configs/pickups/manager_1.json
    (the authoritative list the pickup manager itself spawns from)."""
    import zipfile

    with zipfile.ZipFile(assets_zip_path) as z:
        obj = json.loads(z.read("Configs/pickups/manager_1.json"))
    return list(obj.get("pickups", []))


def decrypt_save(data: bytes) -> dict:
    if len(data) % 16 != 0:
        raise ValueError(f"Save data length {len(data)} is not a multiple of 16")
    decryptor = Cipher(algorithms.AES(AES_KEY), modes.CBC(AES_IV)).decryptor()
    plain = decryptor.update(data) + decryptor.finalize()
    text = plain.rstrip(b"\x00")
    return json.loads(text)


def encrypt_save(obj: dict) -> bytes:
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    pad_len = (-len(raw)) % 16
    padded = raw + b"\x00" * pad_len
    encryptor = Cipher(algorithms.AES(AES_KEY), modes.CBC(AES_IV)).encryptor()
    return encryptor.update(padded) + encryptor.finalize()


def backup_file(path: str) -> None:
    if os.path.exists(path):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(path, f"{path}.{stamp}.bak")


class SaveEditorApp:
    def __init__(self, root):
        self.root = root
        root.title("Jetpack Joyride Save Editor")
        root.geometry("1050x720")

        self.save_obj = None
        self.user_data = None
        self.loaded_paths = []
        self._node_counter = 0
        self.stats_node_map = {}
        self.catalog = {}  # item_id -> category tag, loaded from assets.zip on demand

        self._build_path_bar()
        self._build_tabs()
        self._build_status_bar()

    # ---------------- path bar ----------------
    def _build_path_bar(self):
        frame = ttk.Frame(self.root, padding=6)
        frame.pack(fill="x")

        ttk.Label(frame, text="game_save.bin:").grid(row=0, column=0, sticky="w")
        self.game_save_var = tk.StringVar(value=DEFAULT_GAME_SAVE)
        ttk.Entry(frame, textvariable=self.game_save_var, width=80).grid(row=0, column=1, padx=4, sticky="ew")
        ttk.Button(frame, text="Browse...", command=lambda: self._browse(self.game_save_var)).grid(row=0, column=2)

        ttk.Label(frame, text="google_play_snapshot.bin:").grid(row=1, column=0, sticky="w")
        self.snapshot_var = tk.StringVar(value=DEFAULT_SNAPSHOT)
        ttk.Entry(frame, textvariable=self.snapshot_var, width=80).grid(row=1, column=1, padx=4, sticky="ew")
        ttk.Button(frame, text="Browse...", command=lambda: self._browse(self.snapshot_var)).grid(row=1, column=2)

        ttk.Label(frame, text="assets.zip (item catalog):").grid(row=2, column=0, sticky="w")
        self.assets_zip_var = tk.StringVar(value=DEFAULT_ASSETS_ZIP)
        ttk.Entry(frame, textvariable=self.assets_zip_var, width=80).grid(row=2, column=1, padx=4, sticky="ew")
        ttk.Button(frame, text="Browse...", command=lambda: self._browse(self.assets_zip_var)).grid(row=2, column=2)

        btns = ttk.Frame(frame)
        btns.grid(row=3, column=0, columnspan=3, pady=6, sticky="w")
        ttk.Button(btns, text="Load", command=self.load).pack(side="left", padx=2)
        self.save_btn = ttk.Button(btns, text="Save (writes both files)", command=self.save, state="disabled")
        self.save_btn.pack(side="left", padx=2)

        frame.columnconfigure(1, weight=1)

    def _browse(self, var):
        initial = var.get()
        initdir = os.path.dirname(initial) if initial else REPO_ROOT
        path = filedialog.askopenfilename(initialdir=initdir)
        if path:
            var.set(path)

    # ---------------- tabs ----------------
    def _build_tabs(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=6)

        self.items_tab = ttk.Frame(self.notebook)
        self.pickups_tab = ttk.Frame(self.notebook)
        self.stats_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.items_tab, text="Items / Unlocks")
        self.notebook.add(self.pickups_tab, text="Pickups")
        self.notebook.add(self.stats_tab, text="Stats (advanced)")

        self._build_items_tab()
        self._build_pickups_tab()
        self._build_stats_tab()

    # ---- items tab ----
    def _build_items_tab(self):
        top = ttk.Frame(self.items_tab, padding=6)
        top.pack(fill="x")

        ttk.Label(top, text="Search:").pack(side="left")
        self.item_search_var = tk.StringVar()
        self.item_search_var.trace_add("write", lambda *_: self._refresh_item_list())
        ttk.Entry(top, textvariable=self.item_search_var, width=36).pack(side="left", padx=4)

        ttk.Button(top, text="Grant Selected", command=self._grant_selected).pack(side="left", padx=4)
        ttk.Button(top, text="Revoke Selected", command=self._revoke_selected).pack(side="left", padx=4)
        ttk.Button(top, text="Unlock ALL Items", command=self._grant_all).pack(side="left", padx=12)
        ttk.Button(top, text="Revoke ALL Items", command=self._revoke_all).pack(side="left", padx=4)

        self.item_count_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.item_count_var).pack(side="right")

        top2 = ttk.Frame(self.items_tab, padding=(6, 0, 6, 6))
        top2.pack(fill="x")
        ttk.Button(top2, text="Add Missing Items From Catalog",
                   command=self._merge_catalog).pack(side="left")
        self.catalog_status_var = tk.StringVar(value="")
        ttk.Label(top2, textvariable=self.catalog_status_var, foreground="#555").pack(side="left", padx=8)

        columns = ("status", "value", "category")
        self.item_tree = ttk.Treeview(self.items_tab, columns=columns, show="tree headings",
                                       selectmode="extended")
        self.item_tree.heading("#0", text="Item ID")
        self.item_tree.heading("status", text="Status")
        self.item_tree.heading("value", text="Raw Value")
        self.item_tree.heading("category", text="Category (from catalog, if loaded)")
        self.item_tree.column("#0", width=380)
        self.item_tree.column("status", width=90, anchor="center")
        self.item_tree.column("value", width=90, anchor="center")
        self.item_tree.column("category", width=220, anchor="w")
        vsb = ttk.Scrollbar(self.items_tab, orient="vertical", command=self.item_tree.yview)
        self.item_tree.configure(yscrollcommand=vsb.set)
        self.item_tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=(0, 6))
        vsb.pack(side="left", fill="y", pady=(0, 6))
        self.item_tree.bind("<Double-1>", lambda e: self._toggle_row(self.item_tree.identify_row(e.y)))

        ttk.Label(self.items_tab,
                  text="Double-click a row to toggle owned/locked. The save only tracks item IDs it has "
                       "already synced — use \"Add Missing Items From Catalog\" to pull in every other "
                       "known ID (from the game's own asset catalog) as a lockable item.",
                  padding=6, foreground="#555").pack(fill="x")

    def _refresh_item_list(self):
        self.item_tree.delete(*self.item_tree.get_children())
        if self.user_data is None:
            return
        inv = self.user_data.setdefault("inventory", {})
        query = self.item_search_var.get().strip().upper()
        shown = 0
        for key in sorted(inv.keys()):
            if query and query not in key:
                continue
            shown += 1
            value = inv[key]
            owned = value not in (None, 0, False)
            status = "OWNED" if owned else "locked"
            category = self.catalog.get(key, "")
            self.item_tree.insert("", "end", iid=f"inv::{key}", text=key,
                                   values=(status, "" if value is None else value, category))
        self.item_count_var.set(f"{shown} / {len(inv)} items shown")

    def _load_item_catalog(self, silent=False):
        """Load self.catalog (id -> category tag) from assets.zip, without
        touching inventory. Used both on Load (so the Category column is
        populated right away) and before an explicit catalog merge."""
        zip_path = self.assets_zip_var.get()
        if not os.path.isfile(zip_path):
            if not silent:
                messagebox.showerror("Catalog not found", f"Could not find assets.zip at:\n{zip_path}")
            return False
        try:
            self.catalog = load_catalog(zip_path)
        except Exception as exc:
            if not silent:
                messagebox.showerror("Catalog load failed", f"Could not read the item catalog:\n{exc}")
            return False
        return True

    def _merge_catalog(self):
        if self.user_data is None:
            messagebox.showinfo("Load a save first", "Load a save before merging the catalog.")
            return
        if not self._load_item_catalog():
            return

        inv = self.user_data.setdefault("inventory", {})
        added = [pid for pid in self.catalog if pid not in inv]
        for pid in added:
            inv[pid] = None
        self._refresh_item_list()
        self.catalog_status_var.set(
            f"Catalog loaded: {len(self.catalog)} known IDs. Added {len(added)} missing IDs as locked "
            f"(inventory now has {len(inv)} entries)."
        )

    def _toggle_row(self, iid):
        if not iid or not iid.startswith("inv::"):
            return
        key = iid[len("inv::"):]
        inv = self.user_data["inventory"]
        inv[key] = None if inv.get(key) not in (None, 0, False) else 1
        self._refresh_item_list()

    def _selected_keys(self):
        return [iid[len("inv::"):] for iid in self.item_tree.selection() if iid.startswith("inv::")]

    def _grant_selected(self):
        inv = self.user_data["inventory"]
        for key in self._selected_keys():
            inv[key] = 1
        self._refresh_item_list()

    def _revoke_selected(self):
        inv = self.user_data["inventory"]
        for key in self._selected_keys():
            inv[key] = None
        self._refresh_item_list()

    def _grant_all(self):
        if self.user_data is None:
            return
        if not messagebox.askyesno("Unlock everything",
                                    "Mark every tracked item (vehicles, skins, heads, bodies, gadgets, "
                                    "bundles) as owned?"):
            return
        inv = self.user_data["inventory"]
        for key in inv:
            inv[key] = 1
        self._refresh_item_list()

    def _revoke_all(self):
        if self.user_data is None:
            return
        if not messagebox.askyesno("Revoke everything", "Mark every tracked item as NOT owned?"):
            return
        inv = self.user_data["inventory"]
        for key in inv:
            inv[key] = None
        self._refresh_item_list()

    # ---- pickups tab ----
    def _build_pickups_tab(self):
        top = ttk.Frame(self.pickups_tab, padding=6)
        top.pack(fill="x")
        ttk.Button(top, text="Add Missing From Catalog", command=self._merge_pickups_catalog).pack(side="left")
        self.pickups_status_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.pickups_status_var, foreground="#555").pack(side="left", padx=8)

        columns = ("currentLevel", "isDiscovered")
        self.pickups_tree = ttk.Treeview(self.pickups_tab, columns=columns, show="tree headings",
                                          selectmode="browse")
        self.pickups_tree.heading("#0", text="Pickup ID")
        self.pickups_tree.heading("currentLevel", text="Current Level")
        self.pickups_tree.heading("isDiscovered", text="Discovered")
        self.pickups_tree.column("#0", width=260)
        self.pickups_tree.column("currentLevel", width=120, anchor="center")
        self.pickups_tree.column("isDiscovered", width=120, anchor="center")
        self.pickups_tree.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.pickups_tree.bind("<Double-1>", self._edit_pickup_row)

        ttk.Label(self.pickups_tab,
                  text="Double-click a row to edit its level / discovered flag. \"Add Missing From "
                       "Catalog\" pulls in any pickup type (Boost, Shield, Slow-Mo, etc.) the save "
                       "hasn't recorded yet, from Configs/pickups/manager_1.json.",
                  padding=6, foreground="#555").pack(fill="x")

    def _refresh_pickups_list(self):
        self.pickups_tree.delete(*self.pickups_tree.get_children())
        if self.user_data is None:
            return
        pickups = self.user_data.setdefault("pickups", {})
        for key in sorted(pickups.keys()):
            entry = pickups[key] or {}
            if not isinstance(entry, dict):
                entry = {}
            level = entry.get("currentLevel")
            discovered = entry.get("isDiscovered")
            self.pickups_tree.insert("", "end", iid=f"pk::{key}", text=key,
                                      values=("" if level is None else level,
                                              "" if discovered is None else discovered))

    def _merge_pickups_catalog(self):
        if self.user_data is None:
            messagebox.showinfo("Load a save first", "Load a save before merging the catalog.")
            return
        zip_path = self.assets_zip_var.get()
        if not os.path.isfile(zip_path):
            messagebox.showerror("Catalog not found", f"Could not find assets.zip at:\n{zip_path}")
            return
        try:
            catalog_ids = load_pickups_catalog(zip_path)
        except Exception as exc:
            messagebox.showerror("Catalog load failed", f"Could not read the pickups catalog:\n{exc}")
            return

        pickups = self.user_data.setdefault("pickups", {})
        added = [pid for pid in catalog_ids if pid not in pickups]
        for pid in added:
            pickups[pid] = {"currentLevel": None, "isDiscovered": None}
        self._refresh_pickups_list()
        self.pickups_status_var.set(
            f"Catalog has {len(catalog_ids)} pickup types. Added {len(added)} missing "
            f"(save now has {len(pickups)})."
        )

    def _edit_pickup_row(self, event):
        iid = self.pickups_tree.identify_row(event.y)
        if not iid or not iid.startswith("pk::"):
            return
        key = iid[len("pk::"):]
        pickups = self.user_data["pickups"]
        entry = pickups.get(key)
        if not isinstance(entry, dict):
            entry = {}
            pickups[key] = entry
        current_level = entry.get("currentLevel")
        current_discovered = entry.get("isDiscovered")

        popup = tk.Toplevel(self.root)
        popup.title(f"Edit: {key}")
        popup.transient(self.root)
        ttk.Label(popup, text=f"Pickup: {key}").grid(row=0, column=0, columnspan=2, padx=10, pady=(10, 4))

        ttk.Label(popup, text="currentLevel (JSON, e.g. 0 or null):").grid(row=1, column=0, sticky="w", padx=10)
        level_var = tk.StringVar(value=json.dumps(current_level))
        level_entry = ttk.Entry(popup, textvariable=level_var, width=20)
        level_entry.grid(row=1, column=1, padx=10, pady=4)

        ttk.Label(popup, text="isDiscovered (JSON, e.g. true/false/null):").grid(row=2, column=0, sticky="w", padx=10)
        discovered_var = tk.StringVar(value=json.dumps(current_discovered))
        discovered_entry = ttk.Entry(popup, textvariable=discovered_var, width=20)
        discovered_entry.grid(row=2, column=1, padx=10, pady=4)

        level_entry.focus_set()
        level_entry.select_range(0, "end")

        def apply(_event=None):
            def parse(text, fallback):
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return fallback

            entry["currentLevel"] = parse(level_var.get(), current_level)
            entry["isDiscovered"] = parse(discovered_var.get(), current_discovered)
            self._refresh_pickups_list()
            popup.destroy()

        ttk.Button(popup, text="Apply", command=apply).grid(row=3, column=0, columnspan=2, pady=(4, 10))
        level_entry.bind("<Return>", apply)
        discovered_entry.bind("<Return>", apply)

    # ---- stats tab (generic JSON tree editor) ----
    def _build_stats_tab(self):
        top = ttk.Frame(self.stats_tab, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Browse and edit any field in the save (coins, distances, ranks, mission "
                             "progress, etc). Double-click a value row to edit it.",
                  foreground="#555").pack(anchor="w")

        missing = ttk.LabelFrame(self.stats_tab, text="Add fields the save doesn't have yet (from the game's own catalog)", padding=6)
        missing.pack(fill="x", padx=6, pady=(0, 6))

        row = ttk.Frame(missing)
        row.pack(fill="x")
        ttk.Label(row, text="Section:").pack(side="left")
        self.field_section_var = tk.StringVar(value=next(iter(FIELD_CATALOG_SOURCES)))
        section_labels = {v["label"]: k for k, v in FIELD_CATALOG_SOURCES.items()}
        self.field_section_label_var = tk.StringVar(value=FIELD_CATALOG_SOURCES[self.field_section_var.get()]["label"])
        combo = ttk.Combobox(row, textvariable=self.field_section_label_var, state="readonly",
                              values=list(section_labels.keys()), width=22)
        combo.pack(side="left", padx=4)
        combo.bind("<<ComboboxSelected>>",
                   lambda e: (self.field_section_var.set(section_labels[self.field_section_label_var.get()]),
                              self._refresh_missing_fields()))
        ttk.Button(row, text="Refresh Missing List", command=self._refresh_missing_fields).pack(side="left", padx=4)
        ttk.Button(row, text="Add Selected", command=self._add_selected_fields).pack(side="left", padx=12)
        ttk.Button(row, text="Add ALL Missing (this section)", command=self._add_all_missing_fields).pack(side="left", padx=4)

        self.missing_status_var = tk.StringVar(value="")
        ttk.Label(missing, textvariable=self.missing_status_var, foreground="#555").pack(anchor="w", pady=(4, 0))

        list_row = ttk.Frame(missing)
        list_row.pack(fill="x", pady=(4, 0))
        self.missing_fields_list = tk.Listbox(list_row, selectmode="extended", height=6, exportselection=False)
        mvsb = ttk.Scrollbar(list_row, orient="vertical", command=self.missing_fields_list.yview)
        self.missing_fields_list.configure(yscrollcommand=mvsb.set)
        self.missing_fields_list.pack(side="left", fill="x", expand=True)
        mvsb.pack(side="left", fill="y")

        body = ttk.Frame(self.stats_tab)
        body.pack(fill="both", expand=True, padx=6, pady=6)

        self.stats_tree = ttk.Treeview(body, columns=("value",), show="tree headings")
        self.stats_tree.heading("#0", text="Field")
        self.stats_tree.heading("value", text="Value")
        self.stats_tree.column("#0", width=420)
        self.stats_tree.column("value", width=320)
        vsb = ttk.Scrollbar(body, orient="vertical", command=self.stats_tree.yview)
        self.stats_tree.configure(yscrollcommand=vsb.set)
        self.stats_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        self.stats_tree.bind("<Double-1>", self._edit_stats_cell)

    def _refresh_missing_fields(self):
        self.missing_fields_list.delete(0, "end")
        if self.user_data is None:
            self.missing_status_var.set("Load a save first.")
            return
        section = self.field_section_var.get()
        zip_path = self.assets_zip_var.get()
        if not os.path.isfile(zip_path):
            self.missing_status_var.set(f"Could not find assets.zip at: {zip_path}")
            return
        try:
            catalog_ids = load_field_catalog(zip_path, section)
        except Exception as exc:
            self.missing_status_var.set(f"Could not read catalog for '{section}': {exc}")
            return
        existing = self.user_data.setdefault(section, {})
        missing = sorted(pid for pid in catalog_ids if pid not in existing)
        for pid in missing:
            self.missing_fields_list.insert("end", pid)
        self.missing_status_var.set(
            f"{len(missing)} of {len(catalog_ids)} known '{section}' fields are missing from this save."
        )

    def _add_fields(self, ids):
        section = self.field_section_var.get()
        default = FIELD_CATALOG_SOURCES[section]["default"]
        target = self.user_data.setdefault(section, {})
        for pid in ids:
            target[pid] = default
        self._populate_stats_tree()
        self._refresh_missing_fields()

    def _add_selected_fields(self):
        if self.user_data is None:
            return
        selected = [self.missing_fields_list.get(i) for i in self.missing_fields_list.curselection()]
        if not selected:
            messagebox.showinfo("Nothing selected", "Select one or more fields in the list first.")
            return
        self._add_fields(selected)

    def _add_all_missing_fields(self):
        if self.user_data is None:
            return
        all_missing = list(self.missing_fields_list.get(0, "end"))
        if not all_missing:
            messagebox.showinfo("Nothing missing", "There are no missing fields for this section.")
            return
        if not messagebox.askyesno("Add all missing fields",
                                    f"Add all {len(all_missing)} missing '{self.field_section_var.get()}' "
                                    f"fields to the save?"):
            return
        self._add_fields(all_missing)

    def _populate_stats_tree(self):
        self.stats_tree.delete(*self.stats_tree.get_children())
        self.stats_node_map.clear()
        self._node_counter = 0
        if self.save_obj is None:
            return
        self._insert_json_node("", "user_data", self.save_obj, "user_data")

    def _insert_json_node(self, parent_iid, label, container, key):
        value = container[key]
        self._node_counter += 1
        iid = f"n{self._node_counter}"
        if isinstance(value, dict):
            node = self.stats_tree.insert(parent_iid, "end", iid=iid, text=str(label), values=("{...}",))
            for k in sorted(value.keys(), key=str):
                self._insert_json_node(node, k, value, k)
        elif isinstance(value, list):
            node = self.stats_tree.insert(parent_iid, "end", iid=iid, text=str(label),
                                           values=(f"[{len(value)} items]",))
            for i in range(len(value)):
                self._insert_json_node(node, f"[{i}]", value, i)
        else:
            self.stats_tree.insert(parent_iid, "end", iid=iid, text=str(label), values=(json.dumps(value),))
            self.stats_node_map[iid] = (container, key)

    def _edit_stats_cell(self, event):
        iid = self.stats_tree.identify_row(event.y)
        if iid not in self.stats_node_map:
            return
        container, key = self.stats_node_map[iid]
        current = container[key]

        popup = tk.Toplevel(self.root)
        popup.title(f"Edit: {key}")
        popup.transient(self.root)
        ttk.Label(popup, text=f"Field: {key}").pack(padx=10, pady=(10, 0))
        ttk.Label(popup, text=f"Current type: {type(current).__name__}  "
                               f"(enter JSON, e.g. 5660 or \"text\" or true)",
                  foreground="#555").pack(padx=10)
        var = tk.StringVar(value=json.dumps(current))
        entry = ttk.Entry(popup, textvariable=var, width=50)
        entry.pack(padx=10, pady=10)
        entry.focus_set()
        entry.select_range(0, "end")

        def apply(_event=None):
            text = var.get()
            try:
                new_value = json.loads(text)
            except json.JSONDecodeError:
                new_value = text
            container[key] = new_value
            self.stats_tree.set(iid, "value", json.dumps(new_value))
            popup.destroy()

        ttk.Button(popup, text="Apply", command=apply).pack(pady=(0, 10))
        entry.bind("<Return>", apply)

    # ---------------- status bar ----------------
    def _build_status_bar(self):
        self.status_var = tk.StringVar(value="Not loaded.")
        ttk.Label(self.root, textvariable=self.status_var, anchor="w", relief="sunken", padding=4).pack(fill="x")

    # ---------------- load / save ----------------
    def load(self):
        paths = [p for p in (self.game_save_var.get(), self.snapshot_var.get()) if p]
        existing = [p for p in paths if os.path.isfile(p)]
        if not existing:
            messagebox.showerror("Load failed", "Neither save file path exists. Check the paths above.")
            return
        primary = existing[0]
        try:
            with open(primary, "rb") as f:
                data = f.read()
            self.save_obj = decrypt_save(data)
        except Exception as exc:
            messagebox.showerror("Load failed", f"Could not decrypt {primary}:\n{exc}")
            return
        self.user_data = self.save_obj.setdefault("user_data", {})
        self.loaded_paths = existing
        self._load_item_catalog(silent=True)
        self._refresh_item_list()
        self._refresh_pickups_list()
        self._populate_stats_tree()
        self._refresh_missing_fields()
        self.save_btn.config(state="normal")
        self.status_var.set(
            f"Loaded from {primary}. Save will overwrite: {', '.join(p for p in (self.game_save_var.get(), self.snapshot_var.get()) if p)}"
        )

    def save(self):
        if self.save_obj is None:
            return
        try:
            data = encrypt_save(self.save_obj)
        except Exception as exc:
            messagebox.showerror("Save failed", f"Could not re-encrypt save:\n{exc}")
            return

        targets = [p for p in (self.game_save_var.get(), self.snapshot_var.get()) if p]
        written = []
        for path in targets:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                backup_file(path)
                with open(path, "wb") as f:
                    f.write(data)
                written.append(path)
            except Exception as exc:
                messagebox.showerror("Save failed", f"Could not write {path}:\n{exc}")
                return
        self.status_var.set(f"Saved {len(data)} bytes to: {', '.join(written)} (backups made alongside).")
        messagebox.showinfo("Saved", "Save written. A timestamped .bak backup of each previous file was kept.")


def main():
    root = tk.Tk()
    SaveEditorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
