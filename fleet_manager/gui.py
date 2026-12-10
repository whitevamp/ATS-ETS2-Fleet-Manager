"""Window for the ATS/ETS2 Fleet Manager (tkinter, no extra installs)."""

import contextlib
import gc
import threading
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import bank, career, fleet, ledger, mods, stats, storage, unlocks
from .savegame import LARGE_SLOTS, SaveGame, city_name

from . import __version__
APP = "ATS/ETS2 Fleet Manager"
APP_TITLE = f"{APP} {__version__}"   # the window title
ALL_AXLES = "All axles"
WHOLE_SET = "Whole set"
TICK, NOTICK = "☑", "☐"
S = 1.0  # display scaling, set when the window opens


def money(game, n):
    return f"{'-' if n < 0 else ''}{'$' if game == 'ATS' else '€'}{abs(n):,}"


def earnings_rows(s, unit):
    """Hover-card lines: what the truck earned in the game's profit log (nothing if it has none)."""
    e = stats.truck_earnings_of(s, unit)
    if not e or not e.days:
        return []
    km = f"{e.km:,} km" if s.game == "ETS2" else f"{round(e.km * 0.621371):,} miles"
    return [("Profit", f"{money(s.game, e.profit)}  ({e.days} day(s) in the game's profit log)"),
            ("", f"revenue {money(s.game, e.revenue)} - driver {money(s.game, e.wage)} - "
                 f"upkeep {money(s.game, e.maintenance)} - fuel {money(s.game, e.fuel)}"),
            ("", f"{e.loads:,} load(s), {km}")]


def service_rows(s, unit):
    """Hover-card lines: the game's service screen (Repair all / Replace all and the damage bar)."""
    sp = fleet.service_prices(s, unit)
    bar = sp.damage is not None
    rows = []
    if sp.repair_all:
        rows.append(("Repair all", money(s.game, sp.repair_all) + "  ("
                     + (f"damage {sp.damage}% -> {sp.after_repair}%, " if bar else "")
                     + "worn-in wear stays)"))
    replace = fleet.replace_bill(s, unit, sp)   # only the worn groups, as the Repair tab bills
    if replace:
        rows.append(("Replace all", money(s.game, replace)
                     + (f"  (damage {sp.damage}% -> 0%)" if bar and sp.damage else "")
                     + ("" if replace == sp.replace_all else "  (worn parts only)")))
    else:
        rows.append(("Replace all", f"nothing worn  (all parts new: {money(s.game, sp.replace_all)})"))
    fixed, ratio = fleet.coinsurance(s)
    # ETS2 charges the full bill (no coinsurance on its service screen, though the save has the fields)
    if ratio and s.game == "ATS" and (sp.repair_all or replace):
        pay = lambda n: money(s.game, fleet.service_to_pay(s, n))
        parts = ([f"repair {pay(sp.repair_all)}"] if sp.repair_all else []) + \
                ([f"replace {pay(replace)}"] if replace else [])
        rows.append(("You pay", ", ".join(parts)
                     + f"  (coinsurance {money(s.game, fixed)} / {round(ratio * 100)}%)"))
    return rows


def _dpi_aware():
    """Sharp text on scaled displays (otherwise Windows blows the window up as a bitmap)."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


class App(tk.Tk):
    def __init__(self, save_path=None, game=None, force=False):
        _dpi_aware()
        super().__init__()
        self.title(APP_TITLE)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(int(sw * 0.85), int(1500 * sw / 1920 * 1.3)), int(sh * 0.85)
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}")
        self.minsize(int(w * 0.7), int(h * 0.7))
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        style.configure("Head.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Balance.TLabel", font=("Segoe UI", 10, "bold"), foreground="#c00000")
        style.configure("Big.TButton", font=("Segoe UI", 11), padding=(14, 8))
        import tkinter.font as tkfont
        global S
        S = self.winfo_fpixels("1i") / 96.0  # display scaling (1.0 = 100 %)
        line = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        style.configure("Treeview", rowheight=int(line * 1.45))
        style.configure("Treeview.Heading", padding=(4, 3))
        self.force = force
        self.save = None
        self.state = None
        self.frame = None
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if save_path:
            self.load(Path(save_path), game)
        else:
            self.show(PickerFrame(self))

    def show(self, frame):
        if self.frame is not None:
            self.frame.destroy()
        self.frame = frame
        frame.pack(fill="both", expand=True)

    # ------------------------------------------------------------ loading
    def load(self, path, game):
        self.show(LoadingFrame(self, f"Loading {path} ..."))
        result = {}

        def work():
            try:
                result["save"] = SaveGame(path, game)
            except Exception as e:  # shown to the user
                result["error"] = e

        # tkinter objects must only be freed on the main thread; a garbage collection
        # inside the loading thread would free leftovers of the previous screen there.
        gc.collect()
        gc.disable()
        t = threading.Thread(target=work, daemon=True)
        t.start()

        def poll():
            if t.is_alive():
                self.after(150, poll)
                return
            gc.enable()
            gc.collect()
            if "error" in result:
                messagebox.showerror(APP, f"Could not open the save:\n\n{result['error']}")
                self.show(PickerFrame(self))
                return
            self.save = result["save"]
            self.state = {"changes": [], "cloner": fleet.Cloner(self.save),
                          "baseline": fleet.validate(self.save)}
            self.show(MainFrame(self))

        poll()

    def unsaved(self):
        mods_dirty = getattr(self.frame, "mods_dirty", None)
        return bool(self.state and self.state["changes"]) or bool(mods_dirty and mods_dirty())

    def on_close(self):
        if self.unsaved() and not messagebox.askyesno(
                APP, "You have changes that are not written yet (to the save, or the mod list).\n\n"
                     "Quit anyway?"):
            return
        self.destroy()


class LoadingFrame(ttk.Frame):
    def __init__(self, app, text):
        super().__init__(app, padding=40)
        ttk.Label(self, text=text, wraplength=800).pack(pady=(120, 12))
        bar = ttk.Progressbar(self, mode="indeterminate", length=320)
        bar.pack()
        bar.start(12)


# =============================================================================== picker
class PickerFrame(ttk.Frame):
    def __init__(self, app):
        super().__init__(app, padding=24)
        self.app = app
        ttk.Label(self, text=APP, style="Title.TLabel").pack(anchor="w")
        ttk.Label(self, text="Pick a save. Tip: make a manual save in the game, close the game, "
                             "then pick that save here.").pack(anchor="w", pady=(2, 16))

        self.games = storage.installed_games()
        self.game = tk.StringVar(value=self.games[0] if self.games else "ETS2")
        row = ttk.Frame(self)
        row.pack(anchor="w", pady=(0, 12))
        ttk.Label(row, text="Game:", style="Head.TLabel").pack(side="left", padx=(0, 10))
        if len(self.games) > 1:
            for g in self.games:
                ttk.Radiobutton(row, text=storage.GAMES[g]["title"], value=g, variable=self.game,
                                command=self.fill_profiles).pack(side="left", padx=6)
        elif self.games:
            ttk.Label(row, text=storage.GAMES[self.games[0]]["title"]).pack(side="left")
        else:
            ttk.Label(row, text="no ATS or ETS2 profiles found - use 'Open a save folder'").pack(side="left")

        row = ttk.Frame(self)
        row.pack(anchor="w", pady=(0, 8))
        ttk.Label(row, text="Profile:", style="Head.TLabel").pack(side="left", padx=(0, 10))
        self.profile = ttk.Combobox(row, state="readonly", width=48)
        self.profile.pack(side="left")
        self.profile.bind("<<ComboboxSelected>>", lambda e: self.fill_slots())

        ttk.Label(self, text="Saves (newest first):", style="Head.TLabel").pack(anchor="w", pady=(8, 4))
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.slots = ttk.Treeview(box, columns=("slot", "time", "name"), show="headings", height=14)
        for c, w, t in (("slot", 160, "Slot"), ("time", 160, "Saved"), ("name", 420, "Name")):
            self.slots.heading(c, text=t)
            self.slots.column(c, width=int(w * S), anchor="w")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.slots.yview)
        self.slots.configure(yscrollcommand=sb.set)
        self.slots.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.slots.bind("<Double-1>", lambda e: self.open_selected())

        row = ttk.Frame(self)
        row.pack(fill="x", pady=(14, 0))
        ttk.Button(row, text="Open selected save", style="Big.TButton",
                   command=self.open_selected).pack(side="left")
        ttk.Button(row, text="Open a save folder...", command=self.open_folder).pack(side="left", padx=10)

        self.profiles = []
        self.slot_paths = {}
        self.fill_profiles()

    def fill_profiles(self):
        self.profiles = storage.find_profiles(self.game.get()) if self.games else []
        self.profile["values"] = [f"{p.name}{'   (Steam Cloud)' if p.cloud else ''}" for p in self.profiles]
        if self.profiles:
            self.profile.current(0)
        else:
            self.profile.set("")
        self.fill_slots()

    def fill_slots(self):
        self.slots.delete(*self.slots.get_children())
        self.slot_paths = {}
        if not self.profiles:
            return
        prof = self.profiles[self.profile.current()]
        for slot in prof.slots():
            when, name = storage.slot_info(slot)
            name = name.replace("@@noname_save_game@@", "Save").strip()
            iid = self.slots.insert("", "end", values=(slot.name, f"{when:%Y-%m-%d %H:%M}", name))
            self.slot_paths[iid] = slot
        kids = self.slots.get_children()
        if kids:
            self.slots.selection_set(kids[0])

    def open_selected(self):
        sel = self.slots.selection()
        if not sel:
            messagebox.showinfo(APP, "Pick a save first.")
            return
        self.app.load(self.slot_paths[sel[0]], self.game.get())

    def open_folder(self):
        d = filedialog.askdirectory(title="Save slot folder (the one holding game.sii)")
        if d:
            self.app.load(Path(d), None)


# =============================================================================== hover card
class HoverCard:
    """A small details window that follows the mouse over a Treeview's rows.
    text_for(row id) returns the text to show, or None for no card."""

    def __init__(self, tv, text_for):
        self.tv, self.text_for = tv, text_for
        self.win, self.row = None, None
        tv.bind("<Motion>", self.move, add="+")
        tv.bind("<Leave>", lambda e: self.hide(), add="+")
        tv.bind("<MouseWheel>", lambda e: self.hide(), add="+")

    def move(self, e):
        row = self.tv.identify_row(e.y)
        if row != self.row:
            self.hide()
            self.row = row
            try:
                text = self.text_for(row) if row else None
            except Exception as err:  # a card must never spam errors: say so once on the card
                text = f"No details for this one ({type(err).__name__}: {err})"
            if text:
                self.win = tk.Toplevel(self.tv)
                self.win.wm_overrideredirect(True)
                tk.Label(self.win, text=text, justify="left", font=("Consolas", 10), bg="#2b2b2b",
                         fg="#f0f0f0", padx=12, pady=8, relief="solid", borderwidth=1).pack()
        if self.win:
            x, y = e.x_root + 18, e.y_root + 14
            self.win.update_idletasks()
            # keep it on screen: flip to the left/top of the pointer near the edges
            if x + self.win.winfo_width() > self.tv.winfo_screenwidth():
                x = e.x_root - self.win.winfo_width() - 10
            if y + self.win.winfo_height() > self.tv.winfo_screenheight():
                y = e.y_root - self.win.winfo_height() - 10
            self.win.wm_geometry(f"+{x}+{y}")

    def hide(self):
        if self.win:
            self.win.destroy()
        self.win, self.row = None, None


# =============================================================================== main
class MainFrame(ttk.Frame):
    def __init__(self, app):
        super().__init__(app, padding=12)
        self.app = app
        self.save = app.save
        self.state = app.state
        self.ticked = set()

        # ---- header
        head = ttk.Frame(self)
        head.pack(fill="x")
        self.title_lbl = ttk.Label(head, style="Title.TLabel")
        self.title_lbl.pack(anchor="w")
        self.info_lbl = ttk.Label(head)
        self.info_lbl.pack(anchor="w", pady=(2, 0))
        mrow = ttk.Frame(head)
        mrow.pack(anchor="w", pady=(4, 0))
        ttk.Label(mrow, text="Money:", style="Head.TLabel").pack(side="left")
        self.charge = tk.BooleanVar(value=self.state.get("charge", False))
        # AI drivers: who to hire (Drivers tab and the buy tabs share it); hire with bought trucks
        self.drv_gender = tk.StringVar(value=self.state.get("drv_gender", ""))
        # ...and how good: lowest driver's rating, lowest level per skill, best-first order
        self.drv_rating = tk.StringVar(value=self.state.get("drv_rating", "Any"))
        self.drv_sort = tk.StringVar(value=self.state.get("drv_sort", "xp"))
        skills = self.state.get("drv_skills", {})
        self.drv_skill = {k: tk.StringVar(value=str(skills.get(k, 0))) for k, _ in fleet.SKILLS}
        self.hire_with = tk.BooleanVar(value=self.state.get("hire_with", False))
        for text, val in (("Free (bank balance not changed)", False),
                          ("Charge my bank account", True)):
            ttk.Radiobutton(mrow, text=text, value=val, variable=self.charge,
                            command=self.on_money_mode).pack(side="left", padx=(8, 4))
        self.use_loan = tk.BooleanVar(value=self.state.get("loan", False))
        self.loan_boxes, self.balance_lbls = [], []   # filled by money_widgets() in each buy tab
        self.warn_lbl = ttk.Label(head, foreground="#a15c00", wraplength=int(1400 * S))
        self.warn_lbl.pack(anchor="w")

        # ---- bottom bar: packed before the body so a short window shrinks the body, never the bar
        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x")
        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, pady=10)
        body.add(self.build_garages(body), weight=1)
        body.add(self.build_tabs(body), weight=1)

        # buttons first, so a long list of changes can never push them out of the window
        ttk.Button(bar, text="Diagnose...", command=lambda: DiagnoseDialog(self)).pack(side="right", padx=(8, 0))
        ttk.Button(bar, text="Open another save", command=self.other_save).pack(side="right")
        ttk.Button(bar, text="Restore a backup...", command=self.restore).pack(side="right", padx=8)
        ttk.Button(bar, text="Write as new save", command=self.write_new).pack(side="right")
        self.write_btn = ttk.Button(bar, text="Write save", style="Big.TButton", command=self.write)
        self.write_btn.pack(side="right", padx=8)
        self.changes_lbl = ttk.Label(bar, text="No changes yet.", justify="left")
        self.changes_lbl.pack(side="left", fill="x", expand=True)
        self.changes_lbl.bind("<Configure>", lambda e: self.changes_lbl.configure(wraplength=max(200, e.width - 4)))

        self.refresh_all()

    # ------------------------------------------------------------ garages
    def build_garages(self, parent):
        f = ttk.Frame(parent, padding=(0, 0, 8, 0))
        ttk.Label(f, text="Garages - tick the ones to use", style="Head.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="Show:").pack(side="left")
        self.show_var = tk.StringVar(value="Owned")
        cb = ttk.Combobox(row, textvariable=self.show_var, state="readonly", width=11,
                          values=("Owned", "Not owned", "All"))
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.fill_garages())
        ttk.Label(row, text="Find:").pack(side="left", padx=(10, 0))
        self.find_var = tk.StringVar()
        self.find_var.trace_add("write", lambda *a: self.fill_garages())
        ttk.Entry(row, textvariable=self.find_var, width=16).pack(side="left", padx=4)

        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 4))
        ttk.Button(row, text="Tick all owned", command=self.tick_owned).pack(side="left")
        ttk.Button(row, text="Tick all shown", command=self.tick_shown).pack(side="left", padx=4)
        ttk.Button(row, text="Clear ticks", command=self.tick_none).pack(side="left")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 4))
        ttk.Button(row, text="Tick owned with free truck slots",
                   command=self.tick_owned_free).pack(side="left")
        ttk.Button(row, text="Tick owned with free driver slots",
                   command=self.tick_owned_free_drivers).pack(side="left", padx=4)

        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        cols = ("tick", "city", "size", "trucks", "free", "drivers", "women", "men", "trailers", "note")
        self.gtree = ttk.Treeview(box, columns=cols, show="headings", selectmode="extended")
        self.headings = {"tick": "", "city": "City", "size": "Size", "trucks": "Trucks / slots",
                         "free": "Free truck slots", "drivers": "Drivers", "women": "Women", "men": "Men",
                         "trailers": "Trailers parked", "note": ""}
        for c, w, a in (("tick", 34, "center"), ("city", 150, "w"), ("size", 70, "w"),
                        ("trucks", 100, "center"), ("free", 110, "center"), ("drivers", 66, "center"),
                        ("women", 62, "center"), ("men", 52, "center"),
                        ("trailers", 110, "center"), ("note", 50, "w")):
            self.gtree.heading(c, text=self.headings[c], command=lambda c=c: self.sort_by(c))
            self.gtree.column(c, width=int(w * S), anchor=a, stretch=(c == "city"))
        self.sort_col, self.sort_desc = "city", False
        self.gtree.heading("city", text="City ▲")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.gtree.yview)
        self.gtree.configure(yscrollcommand=sb.set)
        self.gtree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.gtree.bind("<ButtonRelease-1>", self.on_garage_click)
        self.gtree.bind("<space>", self.on_garage_space)
        self.gtree.tag_configure("ticked", background="#dcebfb")
        self.gtree.tag_configure("notowned", foreground="#777777")
        self.gsum_lbl = ttk.Label(f)
        self.gsum_lbl.pack(anchor="w", pady=(4, 0))
        return f

    def fill_garages(self):
        self.gtree.delete(*self.gtree.get_children())
        show, find = self.show_var.get(), fleet.name_key(self.find_var.get().strip())
        self.garages = {g.name: g for g in self.save.garages()}
        self._gdrv = {}
        for g in self.sorted_garages():
            if (show == "Owned" and not g.owned) or (show == "Not owned" and g.owned):
                continue
            if find and find not in g.city and find not in fleet.name_key(g.label):
                continue
            tags = (["ticked"] if g.name in self.ticked else []) + ([] if g.owned else ["notowned"])
            self.gtree.insert("", "end", iid=g.name, tags=tags, values=(
                TICK if g.name in self.ticked else NOTICK, g.label, g.size_name if g.owned else "-",
                f"{g.used_slots()}/{len(g.vehicles)}" if g.owned else "-",
                len(g.free_slots()) if g.owned else "-",
                *(self.gdrivers(g) if g.owned else ("-", "-", "-")),
                len(g.trailers) if g.owned else "-", self.note(g)))
        self.update_garage_summary()

    def set_tick(self, names, on):
        for n in names:
            (self.ticked.add if on else self.ticked.discard)(n)
            if self.gtree.exists(n):
                g = self.garages[n]
                self.gtree.set(n, "tick", TICK if on else NOTICK)
                self.gtree.item(n, tags=(["ticked"] if on else []) + ([] if g.owned else ["notowned"]))
        self.update_garage_summary()

    def on_garage_click(self, event):
        if self.gtree.identify_region(event.x, event.y) != "cell":
            return
        row = self.gtree.identify_row(event.y)
        if row:
            self.set_tick([row], row not in self.ticked)

    def on_garage_space(self, event):
        sel = self.gtree.selection()
        if sel:
            self.set_tick(sel, not all(s in self.ticked for s in sel))

    def tick_owned(self):
        self.set_tick([g.name for g in self.garages.values() if g.owned], True)

    def tick_shown(self):
        self.set_tick(self.gtree.get_children(), True)

    def tick_owned_free(self):
        self.set_tick([g.name for g in self.garages.values() if g.owned and g.free_slots()], True)

    def tick_owned_free_drivers(self):
        """Owned garages with a driver slot nobody fills (your own seat doesn't count)."""
        self.set_tick([g.name for g in self.garages.values() if g.owned and
                       any(d == "null" for i, d in enumerate(g.drivers) if i != g.player_slot)], True)

    # click a column heading to sort by it; click again to reverse
    SORT_KEYS = {
        "tick": lambda self, g: g.name not in self.ticked,
        "city": lambda self, g: fleet.name_key(g.label),
        "size": lambda self, g: len(g.vehicles) if g.owned else -1,
        "trucks": lambda self, g: g.used_slots() if g.owned else -1,
        "free": lambda self, g: len(g.free_slots()) if g.owned else -1,
        "trailers": lambda self, g: len(g.trailers) if g.owned else -1,
        "drivers": lambda self, g: self.gdrivers(g)[0] if g.owned else -1,
        "women": lambda self, g: self.gdrivers(g)[1] if g.owned else -1,
        "men": lambda self, g: self.gdrivers(g)[2] if g.owned else -1,
        "note": lambda self, g: self.note(g) == "",
    }

    def gdrivers(self, g):
        """(AI drivers, women, men) in a garage - the player isn't counted."""
        if g.name not in getattr(self, "_gdrv", {}):
            ds = [d for d in g.drivers if d != "null" and d != self.save.player_driver]
            f = sum(fleet.driver_gender(self.save, d) == "F" for d in ds)
            self._gdrv = getattr(self, "_gdrv", {})
            self._gdrv[g.name] = (len(ds), f, len(ds) - f)
        return self._gdrv[g.name]

    def is_hq(self, g):
        return g.city == self.save.player.get("hq_city")

    def note(self, g):
        return ", ".join(t for t, on in (("HQ", self.is_hq(g)), ("you", g.player_slot >= 0)) if on)

    def sorted_garages(self):
        key = self.SORT_KEYS.get(self.sort_col, self.SORT_KEYS["city"])
        by_city = sorted(self.garages.values(), key=lambda g: fleet.name_key(g.label))
        out = sorted(by_city, key=lambda g: key(self, g), reverse=self.sort_desc)
        if self.sort_col in (None, "city"):
            # sorted by name (the default): the home base (HQ) stays at the top, then the
            # garage your own truck is in ("you"), then A-Z or Z-A
            out.sort(key=lambda g: (not self.is_hq(g), g.player_slot < 0))
        return out

    def sort_by(self, col):
        if col == self.sort_col:
            self.sort_desc = not self.sort_desc
        else:
            # numbers: biggest first is the useful default; names: A-Z
            self.sort_col, self.sort_desc = col, col in ("size", "trucks", "free", "drivers", "women",
                                                         "men", "trailers")
        for c, t in self.headings.items():
            arrow = (" ▼" if self.sort_desc else " ▲") if c == self.sort_col and t else ""
            self.gtree.heading(c, text=t + arrow)
        self.fill_garages()

    def tick_none(self):
        self.set_tick(list(self.ticked), False)

    def ticked_list(self):
        return sorted(self.ticked, key=lambda n: (not self.garages[n].owned, fleet.name_key(self.garages[n].label)))

    def update_garage_summary(self):
        gs = [self.garages[n] for n in self.ticked]
        free = sum(len(g.free_slots()) for g in gs if g.owned)
        new = sum(1 for g in gs if not g.owned)
        txt = f"{len(gs)} ticked  |  {free} free truck slot(s)"
        if new:
            txt += f"  |  {new} not owned yet"
        self.gsum_lbl.configure(text=txt)
        self.update_previews()

    # ------------------------------------------------------------ tabs
    def build_tabs(self, parent):
        nb = ttk.Notebook(parent)
        nb.add(self.build_truck_tab(nb), text="  Buy trucks  ")
        nb.add(self.build_used_tab(nb), text="  Used trucks  ")
        nb.add(self.build_trailer_tab(nb), text="  Buy trailers  ")
        nb.add(self.build_used_trailer_tab(nb), text="  Used trailers  ")
        nb.add(self.build_copy_tab(nb), text="  Copy from save  ")
        nb.add(self.build_swap_tab(nb), text="  Swap parts  ")
        nb.add(self.build_sell_tab(nb), text="  Sell  ")
        nb.add(self.build_repair_tab(nb), text="  Repair  ")
        nb.add(self.build_fleet_tab(nb), text="  Fleet  ")
        nb.add(self.build_stats_tab(nb), text="  Statistics  ")
        nb.add(self.build_motor_tab(nb), text="  Cars & buses  ")
        nb.add(self.build_driver_tab(nb), text="  Drivers  ")
        nb.add(self.build_career_tab(nb), text="  Career  ")
        nb.add(self.build_unlock_tab(nb), text="  Unlocks  ")
        nb.add(self.build_mods_tab(nb), text="  Mods  ")
        # the mod list is read the first time the tab is opened (a second or two)
        nb.bind("<<NotebookTabChanged>>",
                lambda e: self.load_mods() if nb.select() == str(self.mods_tab) else None, add="+")
        # the fleet overview is built when its tab is shown (a few seconds in a fleet of thousands)
        self.tabs = nb
        nb.bind("<<NotebookTabChanged>>", lambda e: self.fill_fleet(), add="+")
        nb.bind("<<NotebookTabChanged>>", lambda e: self.fill_stats(), add="+")
        return nb

    # ------------------------------------------------------------ statistics (read only)
    STATS_COLS = (("day", "Day", 40, "e"), ("from", "From", 140, "w"), ("to", "To", 140, "w"),
                  ("cargo", "Cargo", 130, "w"), ("income", "Income", 85, "e"), ("xp", "XP", 60, "e"),
                  ("km", "km", 55, "e"), ("damage", "Damage", 55, "e"), ("truck", "Truck", 120, "w"),
                  ("kind", "Job", 95, "w"))

    def build_stats_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        self.stats_tab = f
        ttk.Label(f, foreground="#666", justify="left", wraplength=int(760 * S), text=(
            "Your career in numbers and every delivery in the game's delivery log, newest first. "
            "Click a heading to sort. Only reads the save. Truck and driver profits are on the Fleet "
            "and Drivers tabs.")).pack(anchor="w", pady=(0, 6))
        self.stats_sum = ttk.Label(f, justify="left", font=("Segoe UI", 10))
        self.stats_sum.pack(anchor="w", pady=(0, 6))
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(0, 4))
        ttk.Label(row, text="Find:").pack(side="left")
        self.stats_find = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.stats_find, width=28)
        e.pack(side="left", padx=4)
        e.bind("<KeyRelease>", lambda ev: self.show_stats())
        self.stats_damaged = tk.BooleanVar()
        ttk.Checkbutton(row, text="Only damaged cargo", variable=self.stats_damaged,
                        command=self.show_stats).pack(side="left", padx=12)
        self.stats_count = ttk.Label(row, foreground="#666")
        self.stats_count.pack(side="left", padx=8)
        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        tv = ttk.Treeview(box, columns=[c for c, *_ in self.STATS_COLS], show="headings")
        for c, title, w, a in self.STATS_COLS:
            tv.heading(c, text=title, command=lambda c=c: self.sort_stats(c))
            tv.column(c, width=int(w * S), anchor=a, stretch=c in ("from", "to"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.stats_tv = tv
        self.stats_rows, self.stats_for = None, None
        self.stats_sort, self.stats_desc = "day", True
        return f

    def fill_stats(self, force=False):
        """Read the delivery log the first time the tab is shown for this save."""
        if not hasattr(self, "tabs") or self.tabs.select() != str(self.stats_tab):
            return
        if force or self.stats_for is not self.save:
            s, g = self.save, self.save.game
            with self.busy("Reading the delivery log..."):
                ds = stats.deliveries(s)
                sm = stats.summary(s, ds)
                self.stats_rows = [{
                    "d": d, "day": d.day + 1, "from": stats.place(g, d.from_company, d.from_city) or "Special transport",
                    "to": stats.place(g, d.to_company, d.to_city) or "Special transport",
                    "cargo": stats.cargo_name(g, d.cargo), "income": d.income, "xp": d.xp, "km": d.km,
                    "damage": d.damage, "truck": stats.truck_label(d.truck), "kind": stats.kind_label(d.kind)}
                    for d in ds]
            self.stats_for = s
            dist = (lambda km: f"{km:,} km") if g == "ETS2" else (lambda km: f"{round(km * 0.621371):,} miles")
            top = ", ".join(f"{stats.cargo_name(g, c)} ({n})" for c, n in sm["top_cargo"]) or "-"
            self.stats_sum.configure(text=(
                f"Deliveries: {sm['deliveries']:,}   -   earned {money(g, sm['income'])} and "
                f"{sm['xp']:,} XP from them   -   {dist(sm['km'])} with cargo\n"
                f"Average delivery: {money(g, sm['avg_income'])}, {dist(sm['avg_km'])}   -   with damaged "
                f"cargo: {sm['damaged']:,}   -   jobs cancelled: {sm['cancelled']:,}\n"
                f"Driven in all: {dist(sm['driven_km'])}   -   fuel bought: "
                + (f"{sm['fuel_litres']:,} litres" if g == "ETS2" else f"{round(sm['fuel_litres'] * 0.264172):,} gallons")
                + "   -   "
                f"days on the road: {sm['days']:,}\n"
                f"Most hauled: {top}"))
            self.stats_tv.heading("km", text="km" if g == "ETS2" else "miles")
        self.show_stats()

    def sort_stats(self, col):
        self.stats_desc = (not self.stats_desc) if self.stats_sort == col else col in (
            "day", "income", "xp", "km", "damage")
        self.stats_sort = col
        self.show_stats()

    def show_stats(self):
        if self.stats_rows is None:
            return
        g = self.save.game
        find = self.stats_find.get().strip().lower()
        rows = [r for r in self.stats_rows
                if (not self.stats_damaged.get() or r["damage"] > 0)
                and (not find or find in f"{r['from']} {r['to']} {r['cargo']} {r['truck']} {r['kind']}".lower())]
        col = self.stats_sort
        num = col in ("day", "income", "xp", "km", "damage")
        rows.sort(key=(lambda r: (r[col], r["d"].ended)) if num else (lambda r: str(r[col]).lower()),
                  reverse=self.stats_desc)
        tv = self.stats_tv
        tv.delete(*tv.get_children())
        dist = (lambda km: f"{km:,}") if g == "ETS2" else (lambda km: f"{round(km * 0.621371):,}")
        for i, r in enumerate(rows[:5000]):       # a long career: the first 5,000 of the sort
            tv.insert("", "end", iid=str(i), values=(
                r["day"], r["from"], r["to"], r["cargo"], money(g, r["income"]), f"{r['xp']:,}",
                dist(r["km"]), f"{r['damage']:.1%}" if r["damage"] else "-", r["truck"], r["kind"]))
        for c, title, *_ in self.STATS_COLS:
            t = ("km" if g == "ETS2" else "miles") if c == "km" else title
            tv.heading(c, text=t + ((" ▼" if self.stats_desc else " ▲") if c == col else ""))
        more = f" (showing the first 5,000)" if len(rows) > 5000 else ""
        self.stats_count.configure(text=f"{len(rows):,} of {len(self.stats_rows):,} deliveries{more}")

    def template_tree(self, parent, kind, multi=None, height=9, src=None, sells=False):
        """A vehicle list. src: a function returning the SaveGame it lists (default: this save).
        sells: add a "Sells for" column (what the game pays for each)."""
        box = ttk.Frame(parent)
        box.pack(fill="x")
        cols = ("model", "price", "value", "garage", "plate") if sells else ("model", "price", "garage", "plate")
        # trailers: Ctrl/Shift-click to pick several, copied as one set
        explicit_multi = multi is not None
        if multi is None:
            multi = kind == "trailer"
        grouped = True  # identical vehicles share one row (click its arrow to see them)
        tv = ttk.Treeview(box, columns=cols, show="tree headings" if grouped else "headings", height=height,
                          selectmode="extended" if multi else "browse")
        tv.grouped = grouped
        # buy/copy trailer lists: a group row is ONE trailer of that kind (several rows = a set);
        # everywhere else (sell, trucks) it stands for every vehicle in it
        tv.group_one = kind == "trailer" and multi and not explicit_multi
        tv.kind = kind
        tv.src, tv.rows, tv.groups = src, {}, {}
        if grouped:
            tv.column("#0", width=int(26 * S), minwidth=int(26 * S), stretch=False)
        tv.auto_pick = not multi or kind == "trailer"  # Sell lists start with nothing highlighted
        tv.titles = {"model": "Truck" if kind == "truck" else "Trailer", "price": "Price",
                     "garage": "Parked in", "plate": "Plate"}
        if sells:
            tv.titles = {"model": tv.titles["model"], "price": "Price", "value": "Sells for",
                         "garage": "Parked in", "plate": "Plate"}
        tv.sells = sells
        for c, w, a in (("model", 220, "w"), ("price", 110, "e"), ("value", 110, "e"), ("garage", 110, "w"),
                        ("plate", 110, "w")):
            if c not in cols:
                continue
            tv.heading(c, text=tv.titles[c], command=lambda c=c: self.sort_templates(tv, kind, c))
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        tv.sort_col, tv.sort_desc = None, False  # None: the save's order (pinned rows first)
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        tv.tip = HoverCard(tv, lambda unit: self.vehicle_card(kind, unit, tv))
        if grouped:
            var = self.group_var(kind)
            what = "trucks" if kind == "truck" else "trailers"
            note = " Picking a group row uses one of them (for a set)." if tv.group_one else ""
            ttk.Checkbutton(parent, text=f"Group identical {what} (same parts and paint)",
                            variable=var, command=lambda: self.on_group(kind)).pack(anchor="w")
            ttk.Label(parent, foreground="#666",
                      text=f"A collapsed group shows how many there are in the Plate column "
                           f"(e.g. \"7 {what}\"). Click its arrow to see each one.{note}"
                      ).pack(anchor="w", padx=(int(22 * S), 0))
        return tv

    def group_var(self, kind):
        """The shared 'Group identical ...' setting for trucks or trailers (remembered)."""
        name = "group_trucks" if kind == "truck" else "group_trailers"
        if not hasattr(self, name):
            setattr(self, name, tk.BooleanVar(value=self.state.get(name, True)))
        return getattr(self, name)

    def on_group(self, kind):
        self.state["group_trucks" if kind == "truck" else "group_trailers"] = self.group_var(kind).get()
        tvs = [self.truck_tv if kind == "truck" else self.trailer_tv, self.sell_tvs[kind]]
        tvs.append(self.sw_tvs[kind])
        if getattr(self, "copy_tvs", None):
            tvs.append(self.copy_tvs[kind])
        for tv in tvs:
            self.fill_templates(tv, kind)
        if kind == "trailer" and self.trailer_each.get():
            self.on_one_of_each()
        self.update_previews()

    def tv_save(self, tv):
        """The SaveGame a vehicle list shows (None: another save not loaded yet)."""
        src = getattr(tv, "src", None)
        return src() if src else self.save

    def picked_units(self, tv):
        """The trucks/trailers highlighted in a list, in list order: a group row counts as all
        the vehicles in it (buy/copy trailer lists: as one of them)."""
        out = []
        sel = set(tv.selection())
        one = getattr(tv, "group_one", False)

        def walk(parent):
            for iid in tv.get_children(parent):
                if iid.startswith("grp:"):
                    if iid in sel:
                        kids = tv.get_children(iid)
                        out.extend(kids[:1] if one else kids)
                    else:
                        walk(iid)
                elif iid in sel:
                    out.append(iid)
        walk("")
        return list(dict.fromkeys(out))

    def select_units(self, tv, units):
        """Highlight these trucks/trailers: a group whose trucks are all in `units` is highlighted
        as the group row, the others one by one."""
        units = set(units)
        rows = []
        one = getattr(tv, "group_one", False)
        for iid in tv.get_children(""):
            if iid.startswith("grp:"):
                kids = tv.get_children(iid)
                if kids and (any(k in units for k in kids) if one else all(k in units for k in kids)):
                    rows.append(iid)
                else:
                    some = [k for k in kids if k in units]
                    if some:
                        tv.item(iid, open=True)  # show the picked ones inside the group
                    rows.extend(some)
            elif iid in units:
                rows.append(iid)
        tv.selection_set(rows)

    def vehicle_card(self, kind, unit, tv=None):
        """Hover card for Buy trucks / Buy trailers: what the game's card shows, plus where it is."""
        s = self.tv_save(tv) if tv is not None else self.save
        if s is None:
            return None
        # the rows fill_templates listed (building the list again per hover is slow in a big save)
        rows_by_unit = getattr(tv, "rows", None) or (getattr(self, "tpl_rows", {}).get(kind) if s is self.save else None)
        if not rows_by_unit:
            rows_by_unit = {t.unit: t for t in s.templates(kind)}
        copies = None
        if unit.startswith("grp:"):
            members = getattr(tv, "groups", {}).get(unit, [])
            if not members:
                return None
            copies, unit = members, members[0]
        t = rows_by_unit.get(unit)
        if t is None or unit not in s.doc:
            return None
        rows = [("Plate", t.plate or "-"), ("Parked in", t.garage or "-")]
        if kind == "truck":
            rows += fleet.truck_details(s, unit, None) + service_rows(s, unit) + earnings_rows(s, unit)
            name = fleet.truck_name(s, unit)
        else:
            rows += fleet.trailer_details(s, unit) + service_rows(s, unit)
            name = fleet.trailer_name(s, unit)
        w = max(len(k) for k, _ in rows) + 2
        head = name + (f"   ({t.role})" if t.role else "")
        if copies:
            where = sorted({rows_by_unit[u].garage for u in copies if u in rows_by_unit and rows_by_unit[u].garage})
            what = "trucks" if kind == "truck" else "trailers"
            rows = [("Copies", f"{len(copies)} identical {what} (card shows the first)"),
                    ("Parked in", f"{len(where)} garages" if len(where) > 1 else (where[0] if where else "-"))] \
                + [r for r in rows if r[0] not in ("Plate", "Parked in")]
            w = max(len(k) for k, _ in rows) + 2
        return "\n".join([f"{head}   -   {money(s.game, t.price)}", ""]
                         + [f"{(k + ':') if k else '':<{w}}{v}" for k, v in rows])

    def sort_templates(self, tv, kind, col):
        """Click a heading to sort by it (A-Z / lowest first); click again to reverse.
        Rows marked 'your truck' / 'last driven' / 'your trailer' stay on top."""
        if tv.sort_col == col:
            tv.sort_desc = not tv.sort_desc
        else:
            tv.sort_col, tv.sort_desc = col, False
        self.fill_templates(tv, kind)

    def fill_templates(self, tv, kind):
        keep = tv.selection()
        tv.delete(*tv.get_children())
        sv = self.tv_save(tv)
        if sv is None:  # another save, not loaded yet
            tv.rows, tv.groups = {}, {}
            return
        listed = sv.templates(kind)
        tv.rows, tv.groups = {t.unit: t for t in listed}, {}
        if sv is self.save:
            if not hasattr(self, "tpl_rows"):
                self.tpl_rows = {}
            self.tpl_rows[kind] = tv.rows
        namer = fleet.truck_name if kind == "truck" else fleet.trailer_name
        names = {t.unit: namer(sv, t.unit) for t in listed}
        sells = getattr(tv, "sells", False)
        value = fleet.sale_values(sv, [t.unit for t in listed]) if sells else {}
        col = tv.sort_col
        if col:
            key = {"model": lambda t: names[t.unit].lower(), "price": lambda t: t.price,
                   "value": lambda t: value.get(t.unit, 0),
                   "garage": lambda t: (t.garage or "").lower(), "plate": lambda t: (t.plate or "").lower()}[col]
            pinned = [t for t in listed if t.role]
            rest = sorted((t for t in listed if not t.role), key=key, reverse=tv.sort_desc)
            listed = pinned + rest
        for c, title in tv.titles.items():
            tv.heading(c, text=title + ((" ▼" if tv.sort_desc else " ▲") if c == col else ""))
        bought = ledger.lookup(sv) if tv in getattr(self, "sell_tvs", {}).values() else {}

        def is_free(t):
            rec = bought.get(ledger.plate_of(sv, t.unit)) if bought else None
            return bool(rec and rec[0] == "free")

        def vals(*v):  # (model, price, [value,] garage, plate)
            return v if sells else v[:2] + v[3:]

        def row(t, parent=""):
            tag = t.role or ("added free" if is_free(t) else "")
            model = names[t.unit] + (f"   ({tag})" if tag else "")
            worth = "-" if t.role else money(sv.game, value.get(t.unit, 0))  # yours / in use: never sold
            tv.insert(parent, "end", iid=t.unit, values=vals(model, money(sv.game, t.price), worth, t.garage, t.plate))

        if getattr(tv, "grouped", False) and self.group_var(kind).get():
            pinned = [t for t in listed if t.role]       # your truck / last driven stay on their own
            for t in pinned:
                row(t)
            for members in fleet.group_identical(sv, [t for t in listed if not t.role], kind):
                if len(members) == 1:
                    row(members[0])
                    continue
                first = members[0]
                gid = "grp:" + first.unit
                tv.groups[gid] = [m.unit for m in members]
                where = {m.garage for m in members if m.garage}
                free = sum(is_free(m) for m in members)
                model = f"{names[first.unit]}   x{len(members)}" + (f"   ({free} added free)" if free else "")
                vs = [value.get(m.unit, 0) for m in members]
                worth = (money(sv.game, vs[0]) if min(vs) == max(vs) else
                         f"{money(sv.game, min(vs))} - {money(sv.game, max(vs))}") if sells else ""
                tv.insert("", "end", iid=gid, open=False, values=vals(
                    model, money(sv.game, first.price), worth,
                    f"{len(where)} garages" if len(where) > 1 else next(iter(where), ""),
                    f"{len(members)} {'trucks' if kind == 'truck' else 'trailers'}"))
                for m in members:
                    row(m, gid)
        else:
            for t in listed:
                row(t)
        if tv is getattr(self, "trailer_tv", None):
            kinds = len(fleet.one_of_each(sv, tv.rows.values()))
            self.trailer_each_cb.configure(text=f"One of each kind I own ({kinds} kinds among "
                                                f"{len(listed)} trailers)")
        kids = tv.get_children()
        keep = [k for k in keep if tv.exists(k)]
        if keep:
            tv.selection_set(keep)
            tv.see(keep[0])
        elif kids and tv.auto_pick:
            tv.selection_set(kids[0])

    def build_truck_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        ttk.Label(f, text="1. Truck to copy (set it up in the game first)", style="Head.TLabel").pack(anchor="w")
        self.truck_tv = self.template_tree(f, "truck")
        ttk.Label(f, text="2. How many", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        self.truck_mode = tk.StringVar(value="count")
        self.truck_count = tk.IntVar(value=5)
        self.truck_per = tk.IntVar(value=1)
        self.count_choices(f, self.truck_mode, self.truck_count, self.truck_per)
        self.truck_buy = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Buy ticked garages I don't own, and upgrade small ones to large, when needed",
                        variable=self.truck_buy, command=self.update_previews).pack(anchor="w", pady=(6, 0))
        self.hire_widgets(f)
        self.money_widgets(f)
        self.truck_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.truck_preview.pack(anchor="w", fill="x")
        ttk.Button(f, text="Add trucks", style="Big.TButton", command=self.add_trucks).pack(anchor="w", pady=8)
        return f

    def build_used_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        ttk.Label(f, text="1. Used truck to buy (the used-truck market in your save)",
                  style="Head.TLabel").pack(anchor="w")
        box = ttk.Frame(f)
        box.pack(fill="x")
        dist = "Miles" if self.save.game == "ATS" else "Km"
        cols = (("model", 230, "Truck", "w"), ("price", 95, "Used price", "e"), ("sell", 95, "Sells for", "e"),
                ("new", 100, "New price", "e"), ("km", 80, dist, "e"), ("wear", 60, "Wear", "e"),
                ("stars", 80, "Condition", "center"), ("restore", 100, "Total Restore", "e"),
                ("left", 110, "Offer ends in", "e"))
        tv = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", height=9, selectmode="browse")
        tv.tag_configure("deal", foreground="#1a7f1a")
        self.used_headings = {c: t for c, _, t, _ in cols}
        self.used_sort, self.used_desc = "left", False   # default: offers ending soonest first
        for c, w, t, a in cols:
            tv.heading(c, text=t, command=lambda c=c: self.sort_used(c))
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        self.used_tv = tv
        self.used_tip = HoverCard(tv, self.used_card)
        ttk.Label(f, text="Hover over a truck for its details (engine, gearbox, tank, part wear). Sells for = what "
                          "the game pays for it once it is yours; the dealer's prices go up and down at random, so "
                          "green ones sell for more than they cost.",
                  foreground="#666", wraplength=int(640 * S), justify="left").pack(anchor="w")
        ttk.Label(f, text="2. How many, and how", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        self.used_mode = tk.StringVar(value="count")
        self.used_count = tk.IntVar(value=1)
        self.used_per = tk.IntVar(value=1)
        self.count_choices(f, self.used_mode, self.used_count, self.used_per)
        row2 = ttk.Frame(f)
        row2.pack(anchor="w", pady=(6, 0))
        self.used_as_new = tk.BooleanVar(value=False)
        ttk.Radiobutton(row2, text="As it is (used price; km and wear kept; the offer leaves the market)",
                        value=False, variable=self.used_as_new, command=self.update_previews).pack(anchor="w")
        ttk.Radiobutton(row2, text="As new (new price, 0 km, no wear; the offer stays)",
                        value=True, variable=self.used_as_new, command=self.update_previews).pack(anchor="w")
        self.used_buy = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Buy ticked garages I don't own, and upgrade small ones to large, when needed",
                        variable=self.used_buy, command=self.update_previews).pack(anchor="w", pady=(6, 0))
        self.hire_widgets(f)
        self.money_widgets(f)
        self.used_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.used_preview.pack(anchor="w", fill="x")
        ttk.Button(f, text="Buy used trucks", style="Big.TButton", command=self.add_used).pack(anchor="w", pady=8)
        return f

    def fill_used(self):
        tv, s = self.used_tv, self.save
        keep = tv.selection()
        tv.delete(*tv.get_children())
        key = {"model": lambda o: o.model, "price": lambda o: o.price, "sell": lambda o: o.sell,
               "new": lambda o: o.new_price, "km": lambda o: o.km, "wear": lambda o: o.wear,
               "stars": lambda o: o.stars, "restore": lambda o: o.restore,
               "left": lambda o: o.days_left}[self.used_sort]
        offers = sorted(sorted(fleet.used_offers(s), key=lambda o: o.model), key=key, reverse=self.used_desc)
        for c, t in self.used_headings.items():
            arrow = (" ▼" if self.used_desc else " ▲") if c == self.used_sort else ""
            tv.heading(c, text=t + arrow)
        for o in offers:
            d =f"{round(o.km * 0.621371):,}" if s.game == "ATS" else f"{o.km:,}"
            left = "ended" if o.days_left <= 0 else f"{o.days_left:.1f} game days"
            tv.insert("", "end", iid=o.offer, values=(o.model, money(s.game, o.price), money(s.game, o.sell),
                                                      money(s.game, o.new_price), d, f"{o.wear:.0%}",
                                                      fleet.star_text(o.stars), money(s.game, o.restore), left),
                      tags=("deal",) if o.sell > o.price else ())
        if keep and tv.exists(keep[0]):
            tv.selection_set(keep[0])

    def used_card(self, offer):
        """Text for the hover card: what the game's used-truck card shows."""
        s = self.save
        if offer not in s.doc:
            return None
        o = s.doc[offer]
        model = fleet.truck_name(s, o.get("truck"))
        rows = fleet.truck_details(s, o.get("truck"), o.get("lefthand_traffic") == "true")
        rows.append(("Total Restore", f"{money(s.game, fleet.restore_price(s, o.get('truck')))} "
                                      "(checked in game)"))
        w = max(len(k) for k, _ in rows) + 2
        return "\n".join([f"{model}   -   {money(s.game, int(o.get('price', '0')))}", ""]
                         + [f"{k + ':':<{w}}{v}" for k, v in rows])

    def sort_used(self, col):
        """Click a heading to sort by it (lowest / A-Z / soonest first); click again to reverse."""
        if col == self.used_sort:
            self.used_desc = not self.used_desc
        else:
            self.used_sort, self.used_desc = col, False
        self.fill_used()

    def plan_used(self):
        sel = self.used_tv.selection()
        if not sel or not self.ticked:
            return None
        count, per = self.count_choice(self.used_mode, self.used_count, self.used_per)
        return self.with_drivers(fleet.plan_used(self.save, sel[0], self.ticked_list(), count,
                                                 self.used_buy.get(), self.used_as_new.get(), per_garage=per))

    def add_used(self):
        self._apply(self.plan_used(), "used trucks")

    def hire_widgets(self, f):
        """'Also hire drivers for these trucks' + who to hire (shared with the Drivers tab)."""
        ttk.Checkbutton(f, text=f"Also hire drivers for these trucks "
                                f"({money(self.save.game, fleet.DRIVER_HIRE_PRICE)} each in Charge mode)",
                        variable=self.hire_with, command=self.on_hire_with).pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(f)
        row.pack(anchor="w", padx=(24, 0))
        ttk.Label(row, text="Hire:").pack(side="left")
        for text, val in (("Anyone", ""), ("Women only", "F"), ("Men only", "M")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.drv_gender,
                            command=self.on_drv_gender).pack(side="left", padx=(8, 0))
        self.pick_widgets(f)
        ttk.Label(f, foreground="#666", wraplength=int(620 * S), justify="left", text=(
            "The game has only 354 drivers in all: when its pool and agencies run out (or run out of the ones "
            "you picked), the rest of the new trucks sit in their garage without a driver.")).pack(
            anchor="w", padx=(24, 0))

    def on_hire_with(self):
        self.state["hire_with"] = self.hire_with.get()
        self.update_previews()

    def with_drivers(self, order):
        """Attach the drivers to hire for a planned truck order (when that box is ticked)."""
        if order is not None and self.hire_with.get() and order.placements:
            order.drivers = fleet.plan_drivers_for(self.save, order.placements, self.drv_gender.get() or None,
                                                   self.drv_pick())
        return order

    def pick_widgets(self, f):
        """Rating / skill minimums and best-first order (the same settings on every tab)."""
        row = ttk.Frame(f)
        row.pack(anchor="w", padx=(24, 0), pady=(2, 0))
        ttk.Label(row, text="Driver's rating at least:").pack(side="left")
        cb = ttk.Combobox(row, textvariable=self.drv_rating, width=5, state="readonly",
                          values=["Any"] + [f"{r:.1f}" for r in fleet.RATINGS])
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_drv_pick())
        ttk.Label(row, text="Best first:").pack(side="left")
        for text, val in (("Most experience", "xp"), ("Highest rating", "rating")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.drv_sort,
                            command=self.on_drv_pick).pack(side="left", padx=(6, 0))
        row = ttk.Frame(f)
        row.pack(anchor="w", padx=(24, 0), pady=(2, 0))
        ttk.Label(row, text="Skills at least:").pack(side="left")
        for key, label in fleet.SKILLS:
            ttk.Label(row, text=label).pack(side="left", padx=(8, 2))
            cb = ttk.Combobox(row, textvariable=self.drv_skill[key], width=2, state="readonly",
                              values=[str(n) for n in range(7)])
            cb.pack(side="left")
            cb.bind("<<ComboboxSelected>>", lambda e: self.on_drv_pick())

    def drv_pick(self):
        """The rating / skill choice as fleet.driver_pool wants it (None = take anyone)."""
        r = self.drv_rating.get()
        skills = {k: int(v.get() or 0) for k, v in self.drv_skill.items() if int(v.get() or 0)}
        pick = {"sort": self.drv_sort.get()}
        if r and r != "Any":
            pick["rating"] = float(r)
        if skills:
            pick["skills"] = skills
        return pick

    def pick_text(self):
        """'rating 2.5+, Long distance 3+' - what the picked drivers must have ('' = anyone)."""
        p = self.drv_pick()
        names = dict(fleet.SKILLS)
        parts = [f"rating {p['rating']:.1f}+"] if p.get("rating") else []
        parts += [f"{names[k]} {n}+" for k, n in (p.get("skills") or {}).items()]
        return ", ".join(parts)

    def on_drv_pick(self):
        self.state["drv_rating"] = self.drv_rating.get()
        self.state["drv_sort"] = self.drv_sort.get()
        self.state["drv_skills"] = {k: int(v.get() or 0) for k, v in self.drv_skill.items()}
        self.update_previews()

    def driver_lines(self, order):
        d = order.drivers
        if not d:
            return []
        g = self.save.game
        out = []
        if d.hires:
            out.append(f"Drivers: {len(d.hires)} hired at {money(g, fleet.DRIVER_HIRE_PRICE)} = "
                       f"{money(g, d.cost)}  ({self.hire_names(d.hires, 5)})")
        if d.ready:
            out.append(f"{d.ready} new truck(s) go to an idle driver already in that garage - no hire needed.")
        if d.short:
            out.append(f"NOTE: {d.short} truck(s) will sit idle without a driver - {self.short_reason()}.")
        return out

    def short_reason(self):
        """Why the pool ran out: '... no more women with rating 2.5+ left in the game's driver pool'."""
        who = {"F": "women", "M": "men"}.get(self.drv_gender.get(), "drivers")
        need = self.pick_text()
        if need or self.drv_gender.get():
            return (f"no more {who}{' with ' + need if need else ''} left in the game's pool or at the agencies "
                    "(lower the rating/skills or pick 'Anyone' to fill them)")
        return "every driver in the game is hired (pool and recruitment agencies are empty)"

    def hire_names(self, hires, n):
        """'Tina T. 2.5, Emma K. 1.7 and 3 more' for the first n hires."""
        names = [f"{fleet.driver_name(self.save, x)} {fleet.driver_rating(self.save, x):.1f}" for _, _, x in hires]
        return ", ".join(names[:n]) + (f" and {len(names) - n} more" if len(names) > n else "")

    def money_widgets(self, f):
        """The loan tick box (under the buy options) and the bank balance line that opens
        section 3 - both tabs get their own copies, sharing the same setting."""
        cb = ttk.Checkbutton(f, text="Take bank loans to cover what's missing (Charge mode)",
                             variable=self.use_loan, command=self.on_money_mode)
        cb.pack(anchor="w", pady=(4, 0))
        self.loan_boxes.append(cb)
        ttk.Label(f, text="3. Check and add", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        lbl = ttk.Label(f, style="Balance.TLabel")
        lbl.pack(anchor="w", pady=(0, 2))
        self.balance_lbls.append(lbl)

    def update_money_widgets(self):
        s = self.save
        owed = bank.owed(s)
        text = f"Your bank balance is: {money(s.game, s.money)}" + \
            (f"   (loans owed {money(s.game, owed)})" if owed else "")
        for lbl in self.balance_lbls:
            lbl.configure(text=text)
        for cb in self.loan_boxes:
            cb.state(["!disabled"] if self.charge.get() else ["disabled"])

    def build_copy_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        self.copy_src = None
        ttk.Label(f, text="1. Copy from another save (same game: any profile or slot)",
                  style="Head.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(2, 0))
        self.copy_choices = {}
        self.copy_pick = ttk.Combobox(row, state="readonly", width=58, postcommand=self.fill_copy_sources)
        self.copy_pick.pack(side="left")
        ttk.Button(row, text="Load", command=self.load_copy_source).pack(side="left", padx=4)
        ttk.Button(row, text="Browse folder...", command=self.browse_copy_source).pack(side="left")
        self.copy_status = ttk.Label(f, foreground="#666")
        self.copy_status.pack(anchor="w", pady=(2, 4))
        row = ttk.Frame(f)
        row.pack(anchor="w")
        self.copy_kind = tk.StringVar(value="truck")
        for text, val in (("Trucks", "truck"), ("Trailers (Ctrl/Shift-click several for a set)", "trailer")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.copy_kind,
                            command=self.on_copy_kind).pack(side="left", padx=(0, 10))
        box = ttk.Frame(f)
        box.pack(fill="x")
        self.copy_tvs = {}
        for kind in ("truck", "trailer"):
            holder = ttk.Frame(box)
            self.copy_tvs[kind] = self.template_tree(holder, kind, height=8, src=lambda: self.copy_src)
            self.copy_tvs[kind].holder = holder
        self.copy_tvs["truck"].holder.pack(fill="x")

        ttk.Label(f, text="2. How many", style="Head.TLabel").pack(anchor="w", pady=(8, 2))
        self.copy_truck_opts = ttk.Frame(f)
        self.copy_truck_opts.pack(anchor="w", fill="x")
        self.copy_mode = tk.StringVar(value="count")
        self.copy_count = tk.IntVar(value=5)
        self.copy_per = tk.IntVar(value=1)
        self.count_choices(self.copy_truck_opts, self.copy_mode, self.copy_count, self.copy_per)
        self.copy_trailer_opts = ttk.Frame(f)
        row = ttk.Frame(self.copy_trailer_opts)
        row.pack(anchor="w")
        self.copy_tper = tk.IntVar(value=1)
        ttk.Label(row, text="Per ticked garage:").pack(side="left")
        sp = ttk.Spinbox(row, from_=1, to=1000, width=7, textvariable=self.copy_tper, command=self.update_previews)
        sp.pack(side="left", padx=4)
        sp.bind("<KeyRelease>", lambda e: self.update_previews())
        self.region_widgets(self.copy_trailer_opts)
        self.copy_opts_anchor = ttk.Frame(f)
        self.copy_opts_anchor.pack(anchor="w")
        self.copy_buy = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Buy ticked garages I don't own (and upgrade small ones for trucks), when needed",
                        variable=self.copy_buy, command=self.update_previews).pack(anchor="w", pady=(6, 0))
        self.copy_hire_box = ttk.Frame(f)
        self.copy_hire_box.pack(anchor="w", fill="x")
        self.hire_widgets(self.copy_hire_box)
        self.money_widgets(f)
        self.copy_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.copy_preview.pack(anchor="w", fill="x")
        ttk.Button(f, text="Copy to the ticked garages", style="Big.TButton",
                   command=self.do_copy).pack(anchor="w", pady=8)
        return f

    def fill_copy_sources(self):
        """Every save slot of every profile of this game (this one marked)."""
        self.copy_choices = {}
        for prof in storage.find_profiles(self.save.game):
            for slot in prof.slots():
                mark = "   (this save)" if slot.resolve() == self.save.slot_dir.resolve() else ""
                label = f"{prof.name}  -  {storage.slot_label(slot).strip()}{mark}"
                self.copy_choices[label] = slot
        self.copy_pick.configure(values=list(self.copy_choices))

    def browse_copy_source(self):
        d = filedialog.askdirectory(title="Pick a save slot folder (it holds game.sii)")
        if d:
            self.load_copy_source(Path(d))

    def load_copy_source(self, path=None):
        if path is None:
            path = self.copy_choices.get(self.copy_pick.get())
            if path is None:
                messagebox.showinfo(APP, "Pick a save in the list first (or Browse folder...).")
                return
        try:
            with self.busy("Loading the other save..."):
                src = SaveGame(path, tool=self.save.tool)
        except Exception as e:
            messagebox.showerror(APP, f"Could not open that save:\n\n{e}")
            return
        if src.game != self.save.game:
            messagebox.showerror(APP, f"That is a {src.game} save - only {self.save.game} trucks and "
                                      "trailers can be copied into this one.")
            return
        self.copy_src = src
        prof = storage.profile_name_of(src.slot_dir)
        name = (src.info.get("name") or src.slot_dir.name).replace("@@noname_save_game@@", "Save")
        self.copy_status.configure(
            text=f"Loaded: {prof + '  -  ' if prof else ''}{name}   ({len(src.player.get_array('trucks'))} trucks, "
                 f"{len(src.player.get_array('trailers'))} trailers)   {src.slot_dir}", foreground="")
        for kind, tv in self.copy_tvs.items():
            tv.sort_col = None
            self.fill_templates(tv, kind)
        self.fill_motor()
        self.update_previews()

    def on_copy_kind(self):
        kind = self.copy_kind.get()
        for tv in self.copy_tvs.values():
            tv.holder.pack_forget()
        self.copy_tvs[kind].holder.pack(fill="x")
        if kind == "truck":
            self.copy_trailer_opts.pack_forget()
            self.copy_truck_opts.pack(anchor="w", fill="x", before=self.copy_opts_anchor)
            self.copy_hire_box.pack(anchor="w", fill="x", before=self.copy_preview)
        else:
            self.copy_truck_opts.pack_forget()
            self.copy_hire_box.pack_forget()
            self.copy_trailer_opts.pack(anchor="w", fill="x", before=self.copy_opts_anchor)
        self.update_previews()

    def plan_copy(self):
        src = self.copy_src
        if src is None or not self.ticked:
            return None
        kind = self.copy_kind.get()
        sel = self.picked_units(self.copy_tvs[kind])
        if not sel:
            return None
        if kind == "truck":
            count, per = self.count_choice(self.copy_mode, self.copy_count, self.copy_per)
            return self.with_drivers(fleet.plan_trucks(self.save, sel[0], self.ticked_list(), count,
                                                       self.copy_buy.get(), per_garage=per, source=src))
        return fleet.plan_trailers(self.save, sel if len(sel) > 1 else sel[0], self.ticked_list(),
                                   self._int(self.copy_tper, 1), self.copy_buy.get(), source=src,
                                   outside_region=self.region_out.get())

    def copy_mod_needs(self, order):
        """mods.copy_needs for this order (cached; the installed-mod scan once per game)."""
        src = order.source or self.save
        unk = fleet.unknown_parts(src, self.save, [u for u, _ in order.items], every=True)
        if not unk:
            return None
        key = (id(src), tuple(sorted(unk)))
        cache = self.__dict__.setdefault("_mod_needs", {})
        if key not in cache:
            inst = self.__dict__.setdefault("_mods_installed", {})
            if self.save.game not in inst:
                inst[self.save.game] = mods.installed_mods(self.save.game)
            cache[key] = mods.copy_needs(self.save, order.source, [u for u, _ in order.items],
                                         inst[self.save.game], unk)
        return cache[key]

    def copy_mod_lines(self, order):
        """Preview / warning text: which mods the copies need, which are already on."""
        return mods.copy_lines(self.save, order.source, self.copy_mod_needs(order))

    def do_copy(self):
        order = self.plan_copy()
        if self.copy_src is None:
            messagebox.showinfo(APP, "Load the save to copy from first (step 1).")
            return
        what = "trucks" if self.copy_kind.get() == "truck" else "trailers"
        self._apply(order, f"{what} from the other save")

    def ask_mods(self, order):
        """Before copying: if the copies use parts from mods that are off (or not installed), ask
        (ModDialog). Returns None = cancel, else the 'key|name' entries to switch on ([] = none)."""
        need = self.copy_mod_needs(order) if order is not None and order.count else None
        if not need:
            return []
        off = [k for k in need["found"] if k not in need["on"]]
        if not off and not need["missing"]:
            return []
        choice = ModDialog(self, self.copy_mod_lines(order),
                           can_enable=bool(off and need["profile"]), missing=bool(need["missing"]),
                           same_save=not order.source).result
        if choice is None:
            return None
        return [need["entries"][k] for k in off] if choice == "enable" else []

    def build_trailer_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        ttk.Label(f, text="1. Trailers to copy (buy and set them up in the game first)",
                  style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, text="Click one, or Ctrl/Shift-click several: each ticked garage gets the whole set.",
                  foreground="#666").pack(anchor="w")
        self.trailer_tv = self.template_tree(f, "trailer")
        self.trailer_each = tk.BooleanVar(value=False)
        self.trailer_each_cb = ttk.Checkbutton(f, variable=self.trailer_each, command=self.on_one_of_each,
                                               text="One of each kind I own")
        self.trailer_each_cb.pack(anchor="w", pady=(4, 0))
        self.trailer_tv.bind("<<TreeviewSelect>>", lambda e: self.on_trailer_select(), add="+")
        ttk.Label(f, text="2. How many", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        row = ttk.Frame(f)
        row.pack(anchor="w")
        self.trailer_per = tk.IntVar(value=2)
        ttk.Label(row, text="Per ticked garage:").pack(side="left")
        sp = ttk.Spinbox(row, from_=1, to=1000, width=7, textvariable=self.trailer_per,
                         command=self.update_previews)
        sp.pack(side="left", padx=4)
        sp.bind("<KeyRelease>", lambda e: self.update_previews())
        ttk.Label(row, text="(garages have no trailer limit)", foreground="#666").pack(side="left", padx=6)
        self.trailer_buy = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Buy ticked garages I don't own (as large)", variable=self.trailer_buy,
                        command=self.update_previews).pack(anchor="w", pady=(6, 0))
        self.region_widgets(f)
        self.money_widgets(f)
        self.trailer_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.trailer_preview.pack(anchor="w", fill="x")
        ttk.Button(f, text="Add trailers", style="Big.TButton", command=self.add_trailers).pack(anchor="w", pady=8)
        return f

    def build_used_trailer_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        ttk.Label(f, text="1. Used trailer to buy", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, foreground="#666", wraplength=int(620 * S), justify="left",
                  text="The game has no used-trailer market, so these offers are made by this app: each kind of "
                       "trailer you own, with km and worn-in wear on it, at the price the game would pay you for "
                       "it. They change every game day. In the game a used trailer shows fewer condition stars "
                       "and offers Total Restore.").pack(anchor="w")
        box = ttk.Frame(f)
        box.pack(fill="x")
        dist = "Miles" if self.save.game == "ATS" else "Km"
        cols = (("model", 290, "Trailer", "w"), ("price", 100, "Used price", "e"), ("new", 100, "New price", "e"),
                ("km", 90, dist, "e"), ("wear", 70, "Wear", "e"), ("restore", 100, "Total Restore", "e"),
                ("owned", 80, "You own", "e"))
        tv = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", height=9, selectmode="browse")
        self.ut_headings = {c: t for c, _, t, _ in cols}
        self.ut_sort, self.ut_desc = "model", False
        for c, w, t, a in cols:
            tv.heading(c, text=t, command=lambda c=c: self.sort_used_trailers(c))
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        self.ut_tv = tv
        self.ut_offers = {}
        self.ut_tip = HoverCard(tv, self.used_trailer_card)
        ttk.Label(f, text="Hover over a trailer for its details (body, axles, wear, sell value, restore price). "
                          "The game has no used trailers, so these are priced at what the game pays when you "
                          "sell one: they sell back for what they cost.",
                  foreground="#666", wraplength=int(640 * S), justify="left").pack(anchor="w")
        ttk.Label(f, text="2. How many", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        row = ttk.Frame(f)
        row.pack(anchor="w")
        self.ut_per = tk.IntVar(value=1)
        ttk.Label(row, text="Per ticked garage:").pack(side="left")
        sp = ttk.Spinbox(row, from_=1, to=1000, width=7, textvariable=self.ut_per, command=self.update_previews)
        sp.pack(side="left", padx=4)
        sp.bind("<KeyRelease>", lambda e: self.update_previews())
        ttk.Label(row, text="(each copy has the offer's km and wear; the offer stays)",
                  foreground="#666").pack(side="left", padx=6)
        self.ut_buy = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Buy ticked garages I don't own (as large)", variable=self.ut_buy,
                        command=self.update_previews).pack(anchor="w", pady=(6, 0))
        self.region_widgets(f)
        self.money_widgets(f)
        self.ut_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.ut_preview.pack(anchor="w", fill="x")
        ttk.Button(f, text="Buy used trailers", style="Big.TButton",
                   command=self.add_used_trailers).pack(anchor="w", pady=8)
        return f

    def fill_used_trailers(self):
        tv, s = self.ut_tv, self.save
        keep = tv.selection()
        tv.delete(*tv.get_children())
        offers = fleet.used_trailer_offers(s)
        self.ut_offers = {o.offer: o for o in offers}
        restore = {}  # one price per kind (the template's parts), not per offer
        for o in offers:
            if o.template not in restore:
                restore[o.template] = fleet.restore_price(s, o.template)
        self.ut_restore = restore
        key = {"model": lambda o: o.model.lower(), "price": lambda o: o.price, "new": lambda o: o.new_price,
               "km": lambda o: o.km, "wear": lambda o: o.worn, "restore": lambda o: restore[o.template],
               "owned": lambda o: o.owned}[self.ut_sort]
        offers = sorted(sorted(offers, key=lambda o: (o.model.lower(), o.km)), key=key, reverse=self.ut_desc)
        for c, t in self.ut_headings.items():
            tv.heading(c, text=t + ((" ▼" if self.ut_desc else " ▲") if c == self.ut_sort else ""))
        for o in offers:
            d = f"{round(o.km * 0.621371):,}" if s.game == "ATS" else f"{o.km:,}"
            tv.insert("", "end", iid=o.offer, values=(o.model, money(s.game, o.price), money(s.game, o.new_price),
                                                      d, f"{o.worn:.0%}", money(s.game, restore[o.template]),
                                                      f"{o.owned:,}"))
        if keep and tv.exists(keep[0]):
            tv.selection_set(keep[0])
        elif tv.get_children():
            tv.selection_set(tv.get_children()[0])

    def sort_used_trailers(self, col):
        if col == self.ut_sort:
            self.ut_desc = not self.ut_desc
        else:
            self.ut_sort, self.ut_desc = col, False
        self.fill_used_trailers()

    def used_trailer_card(self, offer):
        s, o = self.save, self.ut_offers.get(offer)
        if o is None or o.template not in s.doc:
            return None
        rows = [r for r in fleet.trailer_details(s, o.template) if r[0] not in ("Mileage", "Part wear", "Condition")]
        d = f"{round(o.km * 0.621371):,} mi" if s.game == "ATS" else f"{o.km:,} km"
        rows += [("Mileage", d), ("Worn-in wear", f"chassis, body and wheels {o.worn:.1%}"),
                 ("Condition", fleet.star_text(fleet.stars_for(o.km, o.worn))),
                 ("New price", money(s.game, o.new_price)),
                 ("Total Restore", f"{money(s.game, fleet.restore_price(s, o.template))} in the game "
                                   "(makes it like new)")]
        w = max(len(k) for k, _ in rows) + 2
        return "\n".join([f"{o.model}   -   {money(s.game, o.price)} used", ""]
                         + [f"{k + ':':<{w}}{v}" for k, v in rows])

    def plan_used_trailers(self):
        sel = self.ut_tv.selection()
        if not sel or not self.ticked or sel[0] not in self.ut_offers:
            return None
        try:
            per = max(1, int(self.ut_per.get()))
        except (tk.TclError, ValueError):
            return None
        return fleet.plan_used_trailer(self.save, self.ut_offers[sel[0]], self.ticked_list(), per, self.ut_buy.get(),
                                       outside_region=self.region_out.get())

    def add_used_trailers(self):
        self._apply(self.plan_used_trailers(), "used trailers")

    # ------------------------------------------------------------ swap parts
    def build_swap_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="1. Change:", style="Head.TLabel").pack(side="left")
        self.sw_kind = tk.StringVar(value="truck")
        for text, val in (("Trucks", "truck"), ("Trailers", "trailer"), ("Cars", "motor")):
            rb = ttk.Radiobutton(row, text=text, value=val, variable=self.sw_kind, command=self.on_swap_kind)
            rb.pack(side="left", padx=(8, 4))
        self.sw_motor_radio = rb  # "Cars" (ATS) / "Buses" (ETS2), set when a save loads
        ttk.Label(f, foreground="#666", wraplength=int(620 * S), justify="left",
                  text="Click, Ctrl-click or Shift-click (a group row = every one in it). A double or triple "
                       "trailer is changed on all its coupled trailers. Only parts the game's own rules "
                       "allow are offered, from the DLCs this save has.").pack(anchor="w")
        box = ttk.Frame(f)
        box.pack(fill="x")
        self.sw_tvs = {}
        for kind in ("truck", "trailer"):
            holder = ttk.Frame(box)
            self.sw_tvs[kind] = self.template_tree(holder, kind, multi=True, height=6)
            self.sw_tvs[kind].holder = holder
            self.sw_tvs[kind].auto_pick = False  # start with nothing highlighted
        # cars / buses: a plain list (no garages, no groups)
        holder = ttk.Frame(box)
        inner = ttk.Frame(holder)
        inner.pack(fill="x")
        cols = ("model", "price", "plate", "status")
        tv = ttk.Treeview(inner, columns=cols, show="headings", height=6, selectmode="extended")
        for c, title, w, a in (("model", "Vehicle", 280, "w"), ("price", "Price", 110, "e"),
                               ("plate", "Plate", 100, "w"), ("status", "", 140, "w")):
            tv.heading(c, text=title)
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(inner, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        tv.holder = holder
        self.sw_motor_tv = tv
        tv.tip = HoverCard(tv, lambda unit: self.motor_card(unit, self.save))
        self.sw_motor_slots = []  # [(slot, name)] for the highlighted cars / buses
        self.sw_tvs["truck"].holder.pack(fill="x")
        self.sw_tv = self.sw_tvs["truck"]
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(4, 0))
        self.sw_ticked_btn = ttk.Button(row, text="Highlight all in ticked garages",
                                        command=lambda: self.pick_ticked(self.sw_tv, self.sw_kind.get()))
        self.sw_ticked_btn.pack(side="left")
        ttk.Button(row, text="Highlight all", command=lambda: self.pick_all(self.sw_tv)).pack(side="left", padx=4)
        ttk.Button(row, text="Clear highlight", command=lambda: self.pick_none(self.sw_tv)).pack(side="left")
        ttk.Label(f, text="2. New part", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="Part to change:").pack(side="left")
        self.sw_slot = tk.StringVar(value="Engine")
        self.sw_slot_box = ttk.Combobox(row, textvariable=self.sw_slot, state="readonly", width=30,
                                        values=[t for _, t in fleet.SWAP_SLOTS])
        self.sw_slot_box.pack(side="left", padx=4)
        self.sw_slot_box.bind("<<ComboboxSelected>>", lambda e: self.update_previews())
        ttk.Label(row, text="Axles:").pack(side="left", padx=(12, 0))
        self.sw_axle = tk.StringVar(value=ALL_AXLES)
        self.sw_axle_box = ttk.Combobox(row, textvariable=self.sw_axle, state="disabled", width=24,
                                        values=[ALL_AXLES])
        self.sw_axle_box.pack(side="left", padx=4)
        self.sw_axle_box.bind("<<ComboboxSelected>>", lambda e: self.update_previews())
        self.sw_axles = {}  # label -> offset
        ttk.Label(row, text="Which trailer:").pack(side="left", padx=(12, 0))
        self.sw_which = tk.StringVar(value=WHOLE_SET)
        self.sw_which_box = ttk.Combobox(row, textvariable=self.sw_which, state="disabled", width=14,
                                         values=[WHOLE_SET])
        self.sw_which_box.pack(side="left", padx=4)
        self.sw_which_box.bind("<<ComboboxSelected>>", lambda e: self.update_previews())
        self.sw_whiches = {}  # label -> unit index in the set
        box = ttk.Frame(f)
        box.pack(fill="x", pady=(4, 0))
        cols = (("part", 300, "Part", "w"), ("price", 190, "Price", "e"), ("fits", 120, "Fits", "e"),
                ("dlc", 140, "DLC", "w"))
        tv = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", height=6, selectmode="browse")
        tv.titles = {c: t for c, _, t, _ in cols}
        for c, w, t, a in cols:
            tv.heading(c, text=t, command=lambda c=c: self.sort_swap_parts(c))
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "part"))
        self.sw_sort, self.sw_desc = None, False  # None: the list's own order
        self.sw_rows = {}  # part path -> (name, price, fits, dlc), the sort keys
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        self.sw_parts = tv
        self.sw_key = None  # (trucks, slot) the part list was made for
        ttk.Label(f, text="3. Check and swap", style="Head.TLabel").pack(anchor="w", pady=(10, 2))
        lbl = ttk.Label(f, style="Balance.TLabel")
        lbl.pack(anchor="w", pady=(0, 2))
        self.balance_lbls.append(lbl)
        self.sw_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.sw_preview.pack(anchor="w", fill="x")
        self.sw_btn = ttk.Button(f, text="Swap the part on these trucks", style="Big.TButton",
                                 command=self.swap_parts)
        self.sw_btn.pack(anchor="w", pady=8)
        return f

    def on_swap_kind(self):
        kind = self.sw_kind.get()
        for tv in list(self.sw_tvs.values()) + [self.sw_motor_tv]:
            tv.holder.pack_forget()
        self.sw_tv = self.sw_motor_tv if kind == "motor" else self.sw_tvs[kind]
        self.sw_tv.holder.pack(fill="x")
        self.sw_ticked_btn.state(["disabled"] if kind == "motor" else ["!disabled"])
        if kind == "motor":
            self.fill_motor_slots(self.picked_units(self.sw_tv))
        else:
            names = [t for _, t in fleet.swap_slots(kind)]
            self.sw_slot_box.configure(values=names)
            if self.sw_slot.get() not in names:
                self.sw_slot.set(names[0])
        self.sw_btn.configure(text=f"Swap the part on these {self.swap_noun()}")
        self.sw_key = None
        self.update_previews()

    def motor_word(self):
        """'car' (ATS) or 'bus' (ETS2): what the Cars / Buses choice lists."""
        kinds = {k for _, k in fleet.owned_motors(self.save)} if self.save else set()
        if len(kinds) == 1:
            return kinds.pop()
        return "car" if self.save is None or self.save.game == "ATS" else "bus"

    def swap_noun(self, n=2):
        kind = self.sw_kind.get()
        if kind == "motor":
            w = self.motor_word()
            return fleet.plural(w) if n != 1 else w
        return kind + ("s" if n != 1 else "")

    def fill_motor_slots(self, units):
        """The parts the highlighted cars / buses have (their wheel parts differ by model)."""
        if self.save is None:
            return
        pick = units or [u for u, _ in fleet.owned_motors(self.save)]
        self.sw_motor_slots = fleet.motor_swap_slots(self.save, pick) or list(fleet.MOTOR_SWAP_SLOTS)
        names = [t for _, t in self.sw_motor_slots]
        self.sw_slot_box.configure(values=names)
        if self.sw_slot.get() not in names:
            self.sw_slot.set(names[0])

    def slot_words(self):
        """The picked part in a sentence: 'front tyres', 'rims' (without a car list's model names)."""
        return self.sw_slot.get().split(" (")[0].lower()

    def swap_slot(self):
        kind = self.sw_kind.get()
        slots = (self.sw_motor_slots or list(fleet.MOTOR_SWAP_SLOTS)) if kind == "motor" else fleet.swap_slots(kind)
        return next((k for k, t in slots if t == self.sw_slot.get()), slots[0][0])

    def swap_which(self):
        """The unit of a trailer set picked (0 = first trailer), or None for the whole set."""
        return self.sw_whiches.get(self.sw_which.get()) if self.sw_kind.get() == "trailer" else None

    def fill_swap_which(self, trucks):
        """'Whole set / Trailer 1 / Dolly / Trailer 2' for trailer sets; greyed out otherwise."""
        names = fleet.unit_names(self.save, trucks) if self.sw_kind.get() == "trailer" and trucks else []
        self.sw_whiches = {label: i for i, label in names}
        self.sw_which_box.configure(values=[WHOLE_SET] + list(self.sw_whiches),
                                    state="readonly" if names else "disabled")
        if self.sw_which.get() not in self.sw_whiches:
            self.sw_which.set(WHOLE_SET)

    def swap_axle(self):
        """The wheel axle picked (an offset), or None for all axles / a part that isn't a wheel part."""
        return self.sw_axles.get(self.sw_axle.get()) if fleet.is_wheel_slot(self.swap_slot()) else None

    def fill_swap_axles(self, trucks):
        """Axles to pick from for wheel parts ('Front axle 2 (lift)'); greyed out for other parts."""
        slot = self.swap_slot()
        if not fleet.is_wheel_slot(slot) or not trucks:
            self.sw_axles = {}
            self.sw_axle.set(ALL_AXLES)
            self.sw_axle_box.configure(values=[ALL_AXLES], state="disabled")
            return
        names = fleet.axle_names(self.save, trucks, slot, self.swap_which())
        self.sw_axles = {label: off for off, label in names.items()}
        self.sw_axle_box.configure(values=[ALL_AXLES] + list(self.sw_axles), state="readonly")
        if self.sw_axle.get() not in self.sw_axles:
            self.sw_axle.set(ALL_AXLES)

    def fill_swap_parts(self, trucks):
        """The part list for the highlighted trucks and the chosen slot (made again only when those change)."""
        if self.sw_kind.get() == "motor" and (self.sw_key is None or tuple(trucks) != self.sw_key[0]):
            self.fill_motor_slots(trucks)
        slot, tv, s = self.swap_slot(), self.sw_parts, self.save
        key = (tuple(trucks), slot, self.sw_which.get(), self.sw_axle.get())
        if key == self.sw_key:
            return
        old = self.sw_key or (None,) * 4
        if key[0] != old[0]:
            self.fill_swap_which(trucks)
        if key[0] != old[0] or key[1:3] != old[1:3]:
            self.fill_swap_axles(trucks)
        body = slot == fleet.BODY_SLOT
        if body:  # a body goes on the whole set (one trailer definition per set)
            self.sw_which.set(WHOLE_SET)
            self.sw_which_box.configure(state="disabled")
        elif self.sw_whiches:
            self.sw_which_box.configure(state="readonly")
        key = (tuple(trucks), slot, self.sw_which.get(), self.sw_axle.get())
        self.sw_key = key
        axle, which = self.swap_axle(), self.swap_which()
        keep = tv.selection()
        tv.delete(*tv.get_children())
        self.sw_rows = {}
        if not trucks:
            return
        if body:
            self.fill_body_list(trucks, keep)
            return
        current = Counter()
        for t in trucks:
            for a in fleet.truck_slots(s, t, axle, which).get(slot, [])[:1]:
                current[s.doc[a].get("data_path", "").strip('"')] += 1
        dlcs = {d.split("|")[1]: d.split("|")[-1].removeprefix("DLC - ")
                for d in s.info.get("dependencies", []) if d.count("|") >= 2}
        # a DLC truck's own parts come from its DLC - only name the DLC when it's another one
        own = {fleet.part_dlc(s.game, p) for t in trucks[:200] for p in fleet.truck_part_paths(s, t)
               if p.endswith("/data.sii")}
        # trailer sets: the game charges the part once per unit that has it (a dolly too), so the
        # Price column shows the whole set's price - checked in ETS2: a 28,000 paint costs 56,000
        # on a double / B-double and 84,000 on an HCT (trailer + dolly + trailer)
        times = {1}
        if self.sw_kind.get() == "trailer":
            seen = {}
            for t in trucks:
                k = fleet._swap_key(s, t)
                if k not in seen:
                    seen[k] = len(fleet.truck_slots(s, t, axle, which).get(slot, [])) or 1
            times = set(seen.values()) or {1}
        times = min(times) if len(times) == 1 else None  # None: the picked sets differ
        for path, n in fleet.swap_options(s, trucks, slot, axle, which):
            name = fleet.part_name(s.game, path)
            now = current.get(path, 0)
            if now:
                name += "   (fitted now" + (f" on {now})" if now < len(trucks) else ")")
            dlc = fleet.part_dlc(s.game, path)
            dlc = "" if dlc in own else dlcs.get(dlc, dlc)
            price = fleet.part_price(s.game, path) or 0
            if times is None:
                shown = money(s.game, price) + " each"
            elif times > 1:
                shown = f"{times} × {money(s.game, price)} = {money(s.game, price * times)}"
            else:
                shown = money(s.game, price)
            self.sw_rows[path] = (fleet.name_key(name), price * (times or 1), n, fleet.name_key(dlc))
            tv.insert("", "end", iid=path, values=(name, shown,
                                                   f"{n:,} of {len(trucks):,}", dlc))
        self.apply_swap_sort()
        if keep and tv.exists(keep[0]):
            tv.selection_set(keep[0])
            tv.see(keep[0])

    def fill_body_list(self, trailers, keep):
        """Body sets the highlighted trailer sets can change to (their own chassis layout's, as the
        game's trailer configurator offers them). Price = the bodies of one set (none on a dolly)."""
        s, g, tv = self.save, self.save.game, self.sw_parts
        dlcs = {d.split("|")[1]: d.split("|")[-1].removeprefix("DLC - ")
                for d in s.info.get("dependencies", []) if d.count("|") >= 2}
        own = {fleet.part_dlc(g, p) for t in trailers[:200] for p in fleet.truck_part_paths(s, t)
               if p.endswith("/data.sii")}
        opts = fleet.body_options(s, trailers)
        models = {k.split("|", 1)[0] for k in opts}
        for key, o in opts.items():
            name = fleet.body_set_name(g, key)
            if len(models) > 1:
                name += f"  ({fleet.trailer_model_name(g, key.split('|', 1)[0])})"
            if o["now"]:
                name += "   (fitted now" + (f" on {o['now']})" if o["now"] < len(trailers) else ")")
            totals = sorted({sum(p) for p in o["prices"]})
            if len(o["prices"]) == 1:
                p = next(iter(o["prices"]))
                shown = (f"{len(p)} × {money(g, p[0])} = {money(g, sum(p))}" if len(p) > 1 and len(set(p)) == 1
                         else money(g, sum(p)))
            else:  # sets of different lengths / layouts
                shown = f"{money(g, totals[0])} - {money(g, totals[-1])}"
            dlc = "" if o["dlc"] in own else dlcs.get(o["dlc"], o["dlc"])
            self.sw_rows[key] = (fleet.name_key(name), totals[-1], o["fits"], fleet.name_key(dlc))
            tv.insert("", "end", iid=key, values=(name, shown, f"{o['fits']:,} of {len(trailers):,}", dlc))
        self.apply_swap_sort()
        if keep and tv.exists(keep[0]):
            tv.selection_set(keep[0])
            tv.see(keep[0])

    def swap_new_name(self, order):
        g = self.save.game
        return fleet.body_set_name(g, order.new) if order.slot == fleet.BODY_SLOT else fleet.part_name(g, order.new)

    def describe_body(self, order):
        """Preview lines for a body swap: the new body and the extras that change with it."""
        g = self.save.game
        lines = [f"{order.count:,} trailer set{'s' if order.count != 1 else ''} get a new body: "
                 f"{self.swap_new_name(order)} (every trailer of a set; a dolly has none). The trailer type "
                 "changes with it (masses, volume, the cargo it can haul), as in the game's trailer shop."]
        slots = {"f_body": "front of the body", "rear_body": "rear of the body", "markers": "markers",
                 "trlr_cables": "cables", "r_banner": "rear banner", "r_bumper": "rear bumper",
                 "r_mudflap": "mudflaps"}
        extras = fleet.body_extras(self.save, order)
        if extras:
            merged = Counter()  # same name, different files (a moving-floor variant): one line
            for (how, slot, p), n in extras.items():
                merged[(how, (slot or "").split("/")[-1], fleet.part_name(g, p))] += n
            bits = []
            for (how, slot, name), n in sorted(merged.items(), key=lambda kv: -kv[1]):
                where = slots.get(slot, slot.replace("_", " "))
                what = {"on": "{} added", "off": "{} taken off", "changed": "becomes {}"}[how]
                bits.append(f"{where} {what.format(name)} (x {n:,})")
            lines.append("Extras that don't fit the new body change with it: " + "; ".join(bits) + ".")
            off = sorted({slots.get(slot, slot.replace("_", " ")) for how, slot, _ in merged if how == "off"})
            if off:
                lines.append(f"NOTE: what's taken off ({', '.join(off)}) is left empty - this app doesn't pick new "
                             "extras for you. The game's trailer configurator can add something in its place "
                             "(e.g. a toolbox or fire extinguisher where a reefer's cooling unit was).")
        if order.region_out:
            lines.append(f"{order.region_out:,} of these sets are parked outside the countries the new trailer "
                         "type is allowed in: the game itself wouldn't let you change their parts there.")
        return lines

    def describe_cab(self, order):
        """Preview lines for a cabin / chassis swap: the new part and what changes with it."""
        g = self.save.game
        what = order.slot
        lines = [f"{order.count:,} truck{'s get' if order.count != 1 else ' gets'} a new {what}: {self.swap_new_name(order)} "
                 f"({money(g, fleet.part_price(g, order.new))} each). As in the game's truck shop, parts that "
                 f"don't fit the new {what} change to its own (or come off when it has none for that place)."]
        extras = fleet.cab_extras(self.save, order)
        merged = Counter()
        axles = []
        for (how, slot, p), n in extras.items():
            if how.startswith("axle"):
                k = f"{p} {slot} axle{'s' if p != 1 else ''} {'added (same wheels as the one before it)' if how == 'axle on' else 'taken off'}"
                axles.append(f"{k} (x {n:,})")
                continue
            merged[(how, (slot or "").split("/")[-1], fleet.part_name(g, p))] += n
        bits = []
        for (how, slot, name), n in sorted(merged.items(), key=lambda kv: (kv[0][1] not in ("cabin", "chassis"), -kv[1])):
            where = slot.replace("_", " ")
            text = {"on": "{} added", "off": "{} taken off", "changed": "becomes {}"}[how]
            bits.append(f"{where} {text.format(name)} (x {n:,})")
        if bits:
            lines.append("Changes with it: " + "; ".join(bits) + ".")
        if axles:
            lines.append("Axles: " + "; ".join(axles) + ".")
        return lines

    def sort_swap_parts(self, col):
        """Click a heading to sort the part list by it (A-Z / lowest first); click again to reverse."""
        if col == self.sw_sort:
            self.sw_desc = not self.sw_desc
        else:
            self.sw_sort, self.sw_desc = col, False
        self.apply_swap_sort()

    def apply_swap_sort(self):
        tv, col = self.sw_parts, self.sw_sort
        if col:
            i = ("part", "price", "fits", "dlc").index(col)
            rows = self.sw_rows
            # ties keep A-Z by name; parts with no DLC named go last when sorting by DLC
            order = sorted(rows, key=lambda p: rows[p][0])
            if col == "dlc":
                named = sorted((p for p in order if rows[p][3]), key=lambda p: rows[p][3], reverse=self.sw_desc)
                order = named + [p for p in order if not rows[p][3]]
            else:
                order.sort(key=lambda p: rows[p][i], reverse=self.sw_desc)
            for pos, p in enumerate(order):
                tv.move(p, "", pos)
        for c, title in tv.titles.items():
            tv.heading(c, text=title + ((" ▼" if self.sw_desc else " ▲") if c == col else ""))

    def plan_swap(self):
        trucks = self.picked_units(self.sw_tv)
        self.fill_swap_parts(trucks)
        sel = self.sw_parts.selection()
        if not trucks or not sel:
            return None
        if self.swap_slot() == fleet.BODY_SLOT:
            return fleet.plan_body_swap(self.save, trucks, sel[0])
        return fleet.plan_swap(self.save, trucks, self.swap_slot(), sel[0], self.swap_axle(), self.swap_which())

    def describe_swap(self, order):
        s, g = self.save, self.save.game
        name = fleet.part_name(g, order.new)
        body = order.slot == fleet.BODY_SLOT
        cab = order.slot in fleet.CAB_SLOTS
        lines = self.describe_body(order) if body and order.count else []
        if cab and order.count:
            lines = self.describe_cab(order)
        if order.count and not body and not cab:
            where = f" on {self.sw_axle.get().lower()}" if order.axle is not None else \
                (" on every axle" if fleet.is_wheel_slot(order.slot) else "")
            if order.which is not None:
                where += f" of {self.sw_which.get().lower()} only"
            units = sum(1 for ch in order.changes.values() for p in ch.values() if p == order.new)
            each = f"{money(g, fleet.part_price(g, order.new))} each"
            if units != order.count:
                each += f", {units:,} axles in all" if fleet.is_wheel_slot(order.slot) else \
                    f", {units:,} in all - every trailer and dolly of a set has its own"
            sets = " (sets count once; every coupled trailer is changed)" if order.which is None \
                and self.sw_kind.get() == "trailer" and any(len(fleet.vehicle_units(s, t)) > 1 for t, _ in order.trucks) else ""
            lines.append(f"{order.count:,} {self.swap_noun(order.count)}{sets} {'gets' if order.count == 1 else 'get'} "
                         f"{self.slot_words()}"
                         f"{where}: {name} ({each}).")
            brought = {p for ch in order.changes.values() for p in ch.values()} - {order.new}
            if brought:
                lines.append("It brings its own " + ", ".join(sorted(
                    fleet.part_slot(p).split("/")[-1] for p in brought)) + " (switched with it, as in the game).")
        if order.count and self.sw_kind.get() == "trailer" and not body:
            where = {t: g.name for g in self.save.garages() for t in g.trailers}
            out = sum(1 for t, _ in order.trucks if t in where and fleet.region_problem(s, [t], where[t]))
            if out:
                lines.append(f"{out:,} of these trailer sets are parked outside the countries the game allows "
                             "them in: the game itself wouldn't let you change their parts there (this app can).")
        if order.skipped:
            why = Counter(r for _, r in order.skipped)
            lines.append("Left as they are: " + ", ".join(f"{n:,} x {r}" if n > 1 else r for r, n in why.items()))
        if order.count:
            if self.charge.get():
                t = order.total
                what = (f"costs {money(g, t)}" if t >= 0 else f"gives {money(g, -t)} back")
                share = int(fleet.swap_share(g) * 100)
                how = (f"new body and extras' price minus {share}% of the old ones' price - "
                       "as the game's trailer shop") if body else \
                    (f"new parts' price minus {share}% of the old parts' price - paint jobs "
                     "get nothing back - as the game's shops")
                lines.append(f"Money: Charge mode - {what} ({how}):  "
                             f"{money(g, s.money)}  ->  {money(g, s.money - t)}")
                if t > s.money:
                    lines.append("Not enough money in the bank for this.")
            else:
                lines.append("Money: Free - your bank balance is not changed.")
        return "\n".join(lines)

    def update_swap(self):
        trucks = self.picked_units(self.sw_tv)
        if not trucks:
            self.fill_swap_parts([])
            self.sw_preview.configure(text=f"Highlight the {self.swap_noun()} to change above.")
            return
        order = self.plan_swap()
        if order is None:
            self.sw_preview.configure(text="Pick the new part above." if self.sw_parts.get_children()
                                      else f"No {self.sw_slot.get().lower()} can be changed on these {self.swap_noun()}.")
        else:
            self.sw_preview.configure(text=self.describe_swap(order) or "Nothing to change.")

    def swap_parts(self):
        order = self.plan_swap()
        if order is None:
            messagebox.showinfo(APP, f"Highlight the {self.swap_noun()} and pick the new part first.")
            return
        if not order.count:
            messagebox.showinfo(APP, "Nothing to change:\n\n" + self.describe_swap(order))
            return
        charge = self.charge.get()
        if charge and order.total > self.save.money:
            messagebox.showwarning(APP, "Not enough money in the bank.\n\n" + self.describe_swap(order))
            return
        what = "body" if order.slot == fleet.BODY_SLOT else order.slot if order.slot in fleet.CAB_SLOTS else "part"
        if not messagebox.askyesno(APP, f"Swap the {what}?\n\n{self.describe_swap(order)}\n\n"
                                        "(Nothing is written to the save until you press Write save.)"):
            return
        with self.busy(f"Changing {order.count} {self.swap_noun(order.count)}..."):
            fleet.apply_swap(self.save, order, charge=charge)
        g = self.save.game
        paid = (f" (paid {money(g, order.total)})" if order.total >= 0 else f" (+{money(g, -order.total)})") \
            if charge else ""
        where = f" ({self.sw_axle.get().lower()})" if order.axle is not None else ""
        if order.which is not None:
            where += f" ({self.sw_which.get().lower()})"
        self.state["changes"].append(f"{self.slot_words()}{where} -> {self.swap_new_name(order)} on "
                                     f"{order.count} {self.swap_noun(order.count)}{paid}")
        self.sw_key = None
        self.refresh_all()

    def pick_ticked(self, tv, kind):
        if not self.ticked:
            messagebox.showinfo(APP, "Tick one or more garages on the left first.")
            return
        here = set()
        for g in self.save.garages():
            if g.name in self.ticked:
                here.update(g.vehicles if kind == "truck" else g.trailers)
        self.select_units(tv, here)
        self.update_previews()

    def pick_all(self, tv):
        tv.selection_set(tv.get_children())
        self.update_previews()

    def pick_none(self, tv):
        tv.selection_remove(tv.selection())
        self.update_previews()

    def build_sell_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="Sell:", style="Head.TLabel").pack(side="left")
        self.sell_kind = tk.StringVar(value="truck")
        for text, val in (("Trucks", "truck"), ("Trailers", "trailer"), ("Cars / buses", "motor")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.sell_kind,
                            command=self.on_sell_kind).pack(side="left", padx=(8, 4))
        ttk.Label(f, text="Click, Ctrl-click or Shift-click the ones to sell. Your own truck/trailer "
                          "and the one in use are never sold.", foreground="#666").pack(anchor="w", pady=(4, 0))
        self.sell_box = ttk.Frame(f)
        self.sell_box.pack(fill="x")
        self.sell_tvs = {}
        for kind in ("truck", "trailer"):
            holder = ttk.Frame(self.sell_box)
            self.sell_tvs[kind] = self.template_tree(holder, kind, multi=True, height=12, sells=True)
            self.sell_tvs[kind].holder = holder
        self.sell_tvs["truck"].holder.pack(fill="x")
        # cars / buses: no garage, so their own simple list (same columns as Cars & buses)
        holder = ttk.Frame(self.sell_box)
        cols = ("kind", "model", "value", "plate", "status")
        tv = ttk.Treeview(holder, columns=cols, show="headings", height=12, selectmode="extended")
        for c, title, w, a in (("kind", "Type", 50, "w"), ("model", "Vehicle", 260, "w"),
                               ("value", "Sells for", 130, "e"), ("plate", "Plate", 90, "w"),
                               ("status", "", 130, "w")):
            tv.heading(c, text=title)
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(holder, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        tv.holder = holder
        tv.tip = HoverCard(tv, lambda unit: self.motor_card(unit, self.save))
        self.sell_motor_tv = tv
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(4, 0))
        ttk.Button(row, text="Highlight all in ticked garages", command=self.sell_pick_ticked).pack(side="left")
        ttk.Button(row, text="Highlight all", command=self.sell_pick_all).pack(side="left", padx=4)
        ttk.Button(row, text="Clear highlight", command=self.sell_pick_none).pack(side="left")
        self.sell_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.sell_preview.pack(anchor="w", fill="x", pady=(8, 0))
        self.sell_btn = ttk.Button(f, text="Sell highlighted trucks", style="Big.TButton", command=self.sell)
        self.sell_btn.pack(anchor="w", pady=8)
        return f

    def sell_tv(self):
        k = self.sell_kind.get()
        return self.sell_motor_tv if k == "motor" else self.sell_tvs[k]

    def sell_word(self):
        k = self.sell_kind.get()
        return fleet.plural(self.motor_word()) if k == "motor" else k + "s"

    def on_sell_kind(self):
        for tv in list(self.sell_tvs.values()) + [self.sell_motor_tv]:
            tv.holder.pack_forget()
        self.sell_tv().holder.pack(fill="x")
        self.sell_btn.configure(text=f"Sell highlighted {self.sell_word()}")
        if self.sell_kind.get() == "motor":
            self.fill_sell_motor()
        self.update_previews()

    def fill_sell_motor(self):
        """The Sell tab's car / bus list: what each sells for (0 for ones added free)."""
        if not hasattr(self, "sell_motor_tv"):
            return
        from .savegame import _plate_text
        s, tv = self.save, self.sell_motor_tv
        keep = set(tv.selection())
        tv.delete(*tv.get_children())
        motors = fleet.owned_motors(s)
        value = fleet.sale_values(s, [u for u, _ in motors])
        free = fleet.free_units(s, [u for u, _ in motors])
        for u, kind in motors:
            status = fleet.motor_status(s, u)
            tv.insert("", "end", iid=u, values=(
                kind.capitalize(), fleet.truck_name(s, u),
                "-" if status == "parked on the map" else
                money(s.game, value[u]) + ("  (added free)" if u in free else ""),
                _plate_text(s.doc[u].get("license_plate")), status))
        sel = [u for u in keep if tv.exists(u)]
        if sel:
            tv.selection_set(sel)

    def sell_pick_ticked(self):
        if self.sell_kind.get() == "motor":
            messagebox.showinfo(APP, f"{fleet.plural(self.motor_word()).capitalize()} have no garage - use Highlight all, "
                                     "or click / Ctrl-click them.")
            return
        self.pick_ticked(self.sell_tv(), self.sell_kind.get())

    def sell_pick_all(self):
        self.pick_all(self.sell_tv())

    def sell_pick_none(self):
        self.pick_none(self.sell_tv())

    def plan_sell(self):
        units = self.picked_units(self.sell_tv())
        if not units:
            return None
        kind = self.sell_kind.get()
        if kind == "motor":   # one game has cars, the other buses
            kind = fleet.motor_kind(self.save, units[0]) or "car"
        return fleet.plan_sell(self.save, kind, units)

    def describe_sell(self, order):
        g, what = self.save.game, fleet.plural(order.kind)
        lines = []
        if order.count:
            lines.append(f"{order.count} {what if order.count > 1 else order.kind} to sell - sale value "
                         f"{money(g, order.total)} " + ("(what the game pays: the price without the paint job, less km "
                                                         "and wear)" if order.kind == "trailer" else
                                                         "(what the game pays: the price without the paint job, less km and wear)"))
        free = sum(1 for r in order.record.values() if r == "free")
        paid = sum(1 for r in order.record.values() if r == "paid")
        if free:
            lines.append(f"{free} of them were added FREE with this tool - they sell for {money(g, 0)}.")
        if paid:
            lines.append(f"{paid} were bought with this tool in Charge mode - they sell for "
                         "what the game pays for them.")
        if order.skipped:
            why = Counter(r for _, r in order.skipped)
            lines.append("Not sold: " + ", ".join(f"{n} x {r}" if n > 1 else r for r, n in why.items()))
        if order.drivers_left:
            lines.append(f"{order.drivers_left} AI driver(s) lose their truck - they stay in their garage "
                         "without one until you give them another.")
        if order.count:
            if self.charge.get():
                lines.append(f"Money: Charge mode - {money(g, order.total)} goes to the bank:  "
                             f"{money(g, self.save.money)}  ->  {money(g, self.save.money + order.total)}")
            else:
                lines.append("Money: Free - your bank balance is not changed (switch to 'Charge my bank "
                             "account' at the top to be paid for them).")
        return "\n".join(lines)

    def sell(self):
        order = self.plan_sell()
        if order is None:
            messagebox.showinfo(APP, f"Highlight the {self.sell_word()} to sell first.")
            return
        if not order.count:
            messagebox.showinfo(APP, "Nothing can be sold:\n\n" + self.describe_sell(order))
            return
        if not SellDialog(self, order, self.describe_sell(order)).result:
            return
        charge = self.charge.get()
        with self.busy(f"Selling {order.count} {order.kind}s..."):
            fleet.apply_sell(self.save, order, charge=charge)
        what = fleet.plural(order.kind) if order.count > 1 else order.kind
        paid = f" (+{money(self.save.game, order.total)})" if charge else ""
        self.state["changes"].append(f"sold {order.count} {what}{paid}")
        self.sell_tv().selection_remove(self.sell_tv().selection())
        self.refresh_all()

    # ------------------------------------------------------------ fleet repair
    def build_repair_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="Service:", style="Head.TLabel").pack(side="left")
        self.repair_mode = tk.StringVar(value="repair")
        for text, val in (("Repair (damage only, like the game's Repair all)", "repair"),
                          ("Replace (new parts: damage and worn-in wear)", "replace"),
                          ("Total Restore (also km for the stars)", "restore")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.repair_mode,
                            command=self.fill_repair).pack(side="left", padx=(8, 4))
        ttk.Label(f, foreground="#666", justify="left", wraplength=int(640 * S), text=(
            "Everything in your fleet that needs it: trucks, trailers (with their coupled units), cars and "
            "buses, at the game's service prices. Highlight some to do only those; with none highlighted "
            "the whole list is done.")).pack(anchor="w", pady=(4, 4))
        box = ttk.Frame(f)
        box.pack(fill="x")
        cols = ("kind", "model", "plate", "damage", "bill", "pay")
        tv = ttk.Treeview(box, columns=cols, show="headings", height=12, selectmode="extended")
        for c, title, w, a in (("kind", "Type", 60, "w"), ("model", "Vehicle", 260, "w"),
                               ("plate", "Plate", 90, "w"), ("damage", "Damage", 70, "e"),
                               ("bill", "Bill", 100, "e"), ("pay", "You pay", 100, "e")):
            tv.heading(c, text=title)
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        self.repair_tv = tv
        self.repair_tip = HoverCard(tv, self.repair_card)
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(4, 0))
        ttk.Button(row, text="Clear highlight",
                   command=lambda: tv.selection_remove(tv.selection())).pack(side="left")
        self.repair_preview = ttk.Label(f, justify="left", wraplength=int(640 * S))
        self.repair_preview.pack(anchor="w", fill="x", pady=(8, 0))
        self.repair_btn = ttk.Button(f, text="Service the fleet", style="Big.TButton", command=self.do_repair)
        self.repair_btn.pack(anchor="w", pady=8)
        return f

    def fill_repair(self):
        if not hasattr(self, "repair_tv"):
            return
        from .savegame import _plate_text
        s, tv = self.save, self.repair_tv
        keep = set(tv.selection())
        tv.delete(*tv.get_children())
        self.repair_order = fleet.plan_repair(s, self.repair_mode.get())
        for u, kind, bill, pay in self.repair_order.units:
            name = fleet.trailer_name(s, u) if kind == "trailer" else fleet.truck_name(s, u)
            dmg = fleet.service_prices(s, u).damage
            tv.insert("", "end", iid=u, values=(kind.capitalize(), name,
                                                _plate_text(s.doc[u].get("license_plate")) or "-",
                                                "" if dmg is None else f"{dmg}%",
                                                money(s.game, bill), money(s.game, pay)))
        sel = [u for u in keep if tv.exists(u)]
        if sel:
            tv.selection_set(sel)
        self.update_previews()

    def repair_card(self, unit):
        """The same card as the other tabs: truck / trailer from Buy, car / bus from Cars & buses
        (both end with the service screen's Repair / Replace rows)."""
        if not unit or unit not in self.save.doc:
            return None
        kind = str(self.repair_tv.set(unit, "kind")).lower()
        if kind in fleet.MOTOR_LISTS:
            return self.motor_card(unit, self.save)
        return self.vehicle_card(kind, unit)

    def plan_repair(self):
        order = getattr(self, "repair_order", None)
        if order is None:
            return None
        picked = set(self.repair_tv.selection())
        if not picked:
            return order
        part = fleet.RepairOrder(order.mode, [x for x in order.units if x[0] in picked], order.clean)
        return part

    def describe_repair(self, order):
        g = self.save.game
        if not order.count:
            return {"repair": "Nothing to repair - no damage anywhere in the fleet.",
                    "replace": "Nothing to replace - no damage or worn-in wear anywhere in the fleet.",
                    "restore": "Nothing to restore - every vehicle is like new (no wear, no km on its "
                               "condition)."}[order.mode]
        what = {"repair": "Repair", "replace": "Replace", "restore": "Total Restore"}[order.mode]
        lines = [f"{what}: {order.count} vehicle(s) / trailer set(s) - bill {money(g, order.bill)}"
                 + (f", you pay {money(g, order.total)} (coinsurance, per bill)" if order.total != order.bill else "")]
        lines.append({"repair": "Repair clears the damage; worn-in wear stays (as in the game).",
                      "replace": "Replace fits new parts in every worn group: damage and worn-in wear go to 0.",
                      "restore": "Total Restore, as in the game: all wear goes to 0 and the km the condition "
                                 "stars count start again (5 stars). The real odometer stays. No coinsurance."
                      }[order.mode])
        if self.charge.get():
            lines.append(f"Money: Charge mode - {money(g, order.total)} from the bank:  "
                         f"{money(g, self.save.money)}  ->  {money(g, self.save.money - order.total)}")
        else:
            lines.append("Money: Free - your bank balance is not changed.")
        return "\n".join(lines)

    def do_repair(self):
        order = self.plan_repair()
        if order is None or not order.count:
            messagebox.showinfo(APP, self.describe_repair(order) if order else "Load a save first.")
            return
        charge = self.charge.get()
        if charge and order.total > self.save.money:
            messagebox.showwarning(APP, f"Not enough money: the service costs {money(self.save.game, order.total)}, "
                                        f"the bank has {money(self.save.game, self.save.money)}.")
            return
        if not messagebox.askyesno(APP, self.describe_repair(order) + "\n\nGo ahead?"):
            return
        with self.busy(f"Servicing {order.count} vehicle(s)..."):
            fleet.apply_repair(self.save, order, charge=charge)
        what = {"repair": "repaired", "replace": "replaced worn parts on", "restore": "restored"}[order.mode]
        paid = f" (-{money(self.save.game, order.total)})" if charge and order.total else ""
        self.state["changes"].append(f"{what} {order.count} vehicle(s){paid}")
        self.refresh_all()

    # ------------------------------------------------------------ fleet overview
    FLEET_COLS = (("kind", "Type", 55, "w"), ("model", "Vehicle", 190, "w"), ("plate", "Plate", 80, "w"),
                  ("where", "Where", 95, "w"), ("km", "km", 70, "e"), ("stars", "Condition", 80, "w"),
                  ("damage", "Damage", 60, "e"), ("repair", "Repair", 80, "e"), ("sells", "Sells for", 110, "e"),
                  ("restore", "Total Restore", 95, "e"), ("price", "New price", 90, "e"),
                  ("profit", "Profit", 95, "e"))

    def build_fleet_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        self.fleet_tab = f
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="Show:", style="Head.TLabel").pack(side="left")
        self.fleet_show = tk.StringVar(value="all")
        for text, val in (("Everything", "all"), ("Trucks", "truck"), ("Trailers", "trailer"),
                          ("Cars & buses", "motor"), ("Damaged (Repair)", "damaged"),
                          ("Worn or has km (Total Restore)", "worn"), ("Below 5 stars", "stars")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.fleet_show,
                            command=self.show_fleet).pack(side="left", padx=(8, 4))
        ttk.Label(f, foreground="#666", justify="left", wraplength=int(760 * S), text=(
            "Every truck, trailer set, car and bus you own, with the numbers the other tabs show: condition "
            "stars, damage, the repair bill, what it sells for, the Total Restore price. Click a heading to "
            "sort (again to reverse); hover a row for its card.")).pack(anchor="w", pady=(4, 0))
        ttk.Label(f, foreground="#666", justify="left", wraplength=int(760 * S), text=(
            "Repair and Total Restore are different, as in the game: Repair fixes crash DAMAGE only (the "
            "Damage and Repair columns) - a truck that never crashed has nothing to repair. Total Restore "
            "makes it like new: damage, the wear from driving and the km its condition counts (its stars "
            "and sale value). The game offers it for any vehicle, so every row has a Total Restore price; "
            "'like new' means it would change nothing.")).pack(anchor="w", pady=(2, 4))
        # under the list (packed first from the bottom so the list can take the rest)
        bottom = ttk.Frame(f)
        bottom.pack(side="bottom", fill="x")
        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        tv = ttk.Treeview(box, columns=[c for c, *_ in self.FLEET_COLS], show="headings", selectmode="extended")
        for c, title, w, a in self.FLEET_COLS:
            tv.heading(c, text=title, command=lambda c=c: self.sort_fleet(c))
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        hs = ttk.Scrollbar(box, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=sb.set, xscrollcommand=hs.set)
        hs.pack(side="bottom", fill="x")     # for a narrow window: the right-hand columns
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.fleet_tv = tv
        self.fleet_tip = HoverCard(tv, self.fleet_card)
        tv.bind("<<TreeviewSelect>>", lambda e: self.fleet_picked_text())
        self.fleet_sum = ttk.Label(bottom, justify="left", wraplength=int(760 * S))
        self.fleet_sum.pack(anchor="w", fill="x", pady=(8, 0))
        self.fleet_pick = ttk.Label(bottom, justify="left", wraplength=int(760 * S), foreground="#1a5fb4")
        self.fleet_pick.pack(anchor="w", fill="x", pady=(6, 0))
        row = ttk.Frame(bottom)
        row.pack(anchor="w", pady=(6, 2))
        ttk.Label(row, text="Highlighted:").pack(side="left")
        for text, cmd in (("Repair", lambda: self.fleet_service("repair")),
                          ("Replace worn parts", lambda: self.fleet_service("replace")),
                          ("Total Restore", lambda: self.fleet_service("restore")),
                          ("Sell...", self.fleet_sell)):
            ttk.Button(row, text=text, command=cmd).pack(side="left", padx=(6, 0))
        ttk.Button(row, text="Clear highlight",
                   command=lambda: tv.selection_remove(tv.selection())).pack(side="left", padx=(16, 0))
        ttk.Button(row, text="Export list to CSV...", command=self.fleet_export).pack(side="left", padx=(16, 0))
        ttk.Button(row, text="Open fleet map", command=self.fleet_map).pack(side="left", padx=(6, 0))
        ttk.Button(row, text="Download offline street map...", command=self.street_map_dialog).pack(side="left", padx=(6, 0))
        self.fleet_rows, self.fleet_for = None, None   # the rows and the save state they were built for
        self.fleet_sort, self.fleet_desc = None, False
        return f

    def fill_fleet(self, force=False):
        """(Re)build the rows if the tab is showing and the save changed since."""
        if not hasattr(self, "tabs") or self.tabs.select() != str(self.fleet_tab):
            return
        stamp = (id(self.save), getattr(self, "fleet_gen", 0))   # fleet_gen: +1 on every refresh_all
        if force or self.fleet_for != stamp:
            with self.busy("Reading the fleet..."):
                self.fleet_rows = fleet.fleet_rows(self.save)
                self.fleet_kind = {r.unit: r.kind for r in self.fleet_rows}
            self.fleet_for = stamp
        self.show_fleet()

    def sort_fleet(self, col):
        self.fleet_desc = (not self.fleet_desc) if self.fleet_sort == col else False
        self.fleet_sort = col
        self.show_fleet()

    def show_fleet(self):
        if self.fleet_rows is None:
            return
        g, show = self.save.game, self.fleet_show.get()
        rows = [r for r in self.fleet_rows if
                show == "all" or r.kind == show or (show == "motor" and r.kind in fleet.MOTOR_LISTS)
                or (show == "damaged" and r.repair) or (show == "worn" and not r.like_new)
                or (show == "stars" and r.stars < 5)]
        col = self.fleet_sort
        if col:
            attr = {"kind": "kind", "model": "name"}.get(col, col)
            key = lambda r: (getattr(r, attr) is None, getattr(r, attr) or 0) \
                if attr not in ("kind", "name", "plate", "where") else str(getattr(r, attr)).lower()
            rows = sorted(rows, key=key, reverse=self.fleet_desc)
            if attr not in ("kind", "name", "plate", "where"):   # no value (a trailer's damage, no profit log): last
                rows = [r for r in rows if getattr(r, attr) is not None] + [r for r in rows if getattr(r, attr) is None]
        self.fleet_shown = rows   # what Export saves: this filter, this order
        tv = self.fleet_tv
        keep = set(tv.selection())
        tv.delete(*tv.get_children())
        dist = (lambda km: f"{km:,}") if g == "ETS2" else (lambda km: f"{round(km * 0.621371):,}")
        tv.heading("km", text="km" if g == "ETS2" else "miles")
        for r in rows:
            tv.insert("", "end", iid=r.unit, values=(
                r.kind.capitalize(), r.name, r.plate or "-", r.where or "-", dist(r.km),
                fleet.star_text(r.stars), "" if r.damage is None else f"{r.damage}%",
                money(g, r.repair) if r.repair else "-", money(g, r.sells) + ("  (added free)" if r.free else ""),
                "like new" if r.like_new else money(g, r.restore), money(g, r.price),
                "-" if r.profit is None else money(g, r.profit)))
        sel = [u for u in keep if tv.exists(u)]
        if sel:
            tv.selection_set(sel)
        n = lambda k: sum(1 for r in rows if r.kind == k)
        counts = ", ".join(f"{n(k)} {fleet.plural(k) if n(k) != 1 else k}" for k in
                           ("truck", "trailer", *fleet.MOTOR_LISTS) if n(k))
        empty = {"damaged": "Nothing is damaged. Damage comes from crashes, and Repair fixes only that. "
                            "Wear from driving and km are what Total Restore fixes: see 'Worn or has km'.",
                 "worn": "Everything is like new: no damage, no wear, no km on its condition.",
                 "stars": "Everything has 5 stars."}
        if not rows and show in empty:
            self.fleet_sum.configure(text=empty[show])
            return
        worn = [r for r in rows if not r.like_new]
        earning = [r for r in rows if r.profit is not None]
        profit = (f"\nProfit of the {len(earning)} truck(s) with a record in the game's profit log: "
                  f"{money(g, sum(r.profit for r in earning))}   (hover a truck for its revenue and costs)"
                  if earning else "")
        self.fleet_sum.configure(text=(
            f"{len(rows)} shown ({counts or 'none'})\n"
            f"Sells for {money(g, sum(r.sells for r in rows))} in all   -   new price "
            f"{money(g, sum(r.price for r in rows))}\n"
            f"Damaged (Repair): {sum(1 for r in rows if r.repair)}, {money(g, sum(r.repair for r in rows))} "
            f"before any coinsurance   -   not like new (Total Restore): {len(worn)}, "
            f"{money(g, sum(r.restore for r in worn))}   -   below 5 stars: {sum(1 for r in rows if r.stars < 5)}"
            + profit))

    def street_map_dialog(self):
        """The Offline street map window (one at a time; it stays open while it downloads)."""
        dlg = getattr(self, "_street_dlg", None)
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return
        self._street_dlg = StreetMapDialog(self)

    def fleet_map(self):
        """Every garage on a map, in the browser (one page in the app's cache folder; works offline)."""
        from . import fleetmap
        try:
            with self.busy("Drawing the fleet map..."):
                fleetmap.open_map(self.save, self.fleet_rows)
        except OSError as e:
            messagebox.showerror(APP, f"Couldn't write the map page:\n{e}")

    def fleet_export(self):
        """Save the rows the list shows (its filter and order) as a CSV for Excel / Sheets."""
        rows = getattr(self, "fleet_shown", None)
        if not rows:
            messagebox.showinfo(APP, "The list is empty - pick another 'Show' choice first.")
            return
        path = filedialog.asksaveasfilename(
            title="Export the fleet list", defaultextension=".csv",
            initialdir=str(storage._documents()), initialfile=fleet.fleet_csv_name(self.save),
            filetypes=[("CSV (Excel, Google Sheets)", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            n = fleet.write_fleet_csv(self.save, rows, path)
        except OSError as e:   # e.g. the file is open in Excel
            messagebox.showerror(APP, f"Couldn't write the file:\n{e}\n\nIf it is open in Excel, close it and try again.")
            return
        messagebox.showinfo(APP, f"Saved {n} rows to:\n{path}")

    def fleet_picked(self):
        """[(unit, kind)] of the highlighted rows."""
        kinds = getattr(self, "fleet_kind", {})
        return [(u, kinds[u]) for u in self.fleet_tv.selection() if u in kinds and u in self.save.doc]

    def fleet_picked_text(self):
        picked = self.fleet_picked()
        if not picked:
            self.fleet_pick.configure(text="Click, Ctrl-click or Shift-click rows, then pick what to do with them.")
            return
        g, rows = self.save.game, {r.unit: r for r in self.fleet_rows or []}
        sel = [rows[u] for u, _ in picked if u in rows]
        dmg = [r for r in sel if r.repair]
        worn = [r for r in sel if not r.like_new]
        self.fleet_pick.configure(text=(
            f"{len(sel)} highlighted - Repair: {len(dmg)} damaged, {money(g, sum(r.repair for r in dmg))} bill   -   "
            f"Total Restore: {len(worn)} not like new, {money(g, sum(r.restore for r in worn))}   -   "
            f"they sell for {money(g, sum(r.sells for r in sel))}"))

    def fleet_service(self, mode):
        """Repair / Replace / Total Restore the highlighted rows: the Repair tab's plan and prices."""
        picked = self.fleet_picked()
        if not picked:
            messagebox.showinfo(APP, "Highlight the vehicles first (click, Ctrl-click or Shift-click rows).")
            return
        order = fleet.plan_repair(self.save, mode, picked)
        if not order.count:
            why = {"repair": "None of them is damaged - Repair fixes crash damage only. For wear and km "
                             "use Total Restore.",
                   "replace": "None of them has damage or worn-in wear.",
                   "restore": "They are all like new already."}[mode]
            messagebox.showinfo(APP, why)
            return
        text = self.describe_repair(order)
        if order.clean:
            text += f"\n{order.clean} highlighted one(s) need nothing and are left as they are."
        charge = self.charge.get()
        if charge and order.total > self.save.money:
            messagebox.showwarning(APP, f"Not enough money: it costs {money(self.save.game, order.total)}, "
                                        f"the bank has {money(self.save.game, self.save.money)}.")
            return
        if not messagebox.askyesno(APP, text + "\n\nGo ahead?"):
            return
        with self.busy(f"Servicing {order.count} vehicle(s)..."):
            fleet.apply_repair(self.save, order, charge=charge)
        what = {"repair": "repaired", "replace": "replaced worn parts on", "restore": "restored"}[mode]
        paid = f" (-{money(self.save.game, order.total)})" if charge and order.total else ""
        self.state["changes"].append(f"{what} {order.count} vehicle(s){paid}")
        self.refresh_all()
        self.fleet_picked_text()

    def fleet_sell(self):
        """Sell the highlighted rows: one Sell warning per kind (trucks, trailers, cars, buses)."""
        picked = self.fleet_picked()
        if not picked:
            messagebox.showinfo(APP, "Highlight the vehicles to sell first.")
            return
        by_kind = {}
        for u, k in picked:
            by_kind.setdefault(k, []).append(u)
        charge, sold = self.charge.get(), False
        for kind, units in by_kind.items():
            order = fleet.plan_sell(self.save, kind, units)
            if not order.count:
                messagebox.showinfo(APP, "Nothing can be sold:\n\n" + self.describe_sell(order))
                continue
            if not SellDialog(self, order, self.describe_sell(order)).result:
                continue
            with self.busy(f"Selling {order.count} {fleet.plural(kind)}..."):
                fleet.apply_sell(self.save, order, charge=charge)
            what = fleet.plural(kind) if order.count > 1 else kind
            paid = f" (+{money(self.save.game, order.total)})" if charge else ""
            self.state["changes"].append(f"sold {order.count} {what}{paid}")
            sold = True
        if sold:
            self.refresh_all()
            self.fleet_picked_text()

    def fleet_card(self, unit):
        if not unit or unit not in self.save.doc:
            return None
        kind = getattr(self, "fleet_kind", {}).get(unit)
        if kind in fleet.MOTOR_LISTS:
            return self.motor_card(unit, self.save)
        return self.vehicle_card(kind, unit) if kind else None

    # ------------------------------------------------------------ cars and buses
    def build_motor_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="List:", style="Head.TLabel").pack(side="left")
        self.motor_from = tk.StringVar(value="this")
        for text, val in (("This save", "this"), ("The save loaded on Copy from save", "other")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.motor_from,
                            command=self.fill_motor).pack(side="left", padx=(8, 4))
        ttk.Label(f, foreground="#666", justify="left", wraplength=int(640 * S), text=(
            "Your cars (ATS) and buses (ETS2). They have no garage slot: new ones wait at the car / coach "
            "garage, where you pick which one to drive. Click, Ctrl-click or Shift-click to pick several."
        )).pack(anchor="w", pady=(4, 4))
        box = ttk.Frame(f)
        box.pack(fill="x")
        cols = ("kind", "model", "price", "value", "plate", "status")
        tv = ttk.Treeview(box, columns=cols, show="headings", height=10, selectmode="extended")
        for c, title, w, a in (("kind", "Type", 50, "w"), ("model", "Vehicle", 240, "w"),
                               ("price", "Price", 100, "e"), ("value", "Sells for", 130, "e"),
                               ("plate", "Plate", 90, "w"),
                               ("status", "", 130, "w")):
            tv.heading(c, text=title)
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "model"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_previews())
        self.motor_tv = tv
        self.motor_tip = HoverCard(tv, self.motor_card)
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(8, 0))
        ttk.Label(row, text="Copies of each:").pack(side="left")
        self.motor_copies = tk.StringVar(value="1")
        ttk.Spinbox(row, from_=1, to=50, width=5, textvariable=self.motor_copies,
                    command=self.update_previews).pack(side="left", padx=4)
        self.motor_copies.trace_add("write", lambda *a: self.update_previews())
        self.motor_preview = ttk.Label(f, justify="left", wraplength=int(640 * S))
        self.motor_preview.pack(anchor="w", fill="x", pady=(8, 0))
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=8)
        ttk.Button(row, text="Add the copies", style="Big.TButton", command=self.add_motor).pack(side="left")
        self.motor_sell_btn = ttk.Button(row, text="Sell highlighted", command=self.sell_motor)
        self.motor_sell_btn.pack(side="left", padx=12)
        return f

    def motor_src(self):
        """The save the Cars & buses list shows (None: the other save isn't loaded)."""
        return self.save if self.motor_from.get() == "this" else self.copy_src

    def fill_motor(self):
        if not hasattr(self, "motor_tv"):
            return
        tv, src = self.motor_tv, self.motor_src()
        keep = set(tv.selection())
        tv.delete(*tv.get_children())
        if src is not None:
            from .savegame import _plate_text
            motors = fleet.owned_motors(src)
            value = fleet.sale_values(src, [u for u, _ in motors])
            free = fleet.free_units(src, [u for u, _ in motors])
            for u, kind in motors:
                status = fleet.motor_status(src, u) if src is self.save else ""
                tv.insert("", "end", iid=u, values=(kind.capitalize(), fleet.truck_name(src, u),
                                                    money(src.game, src.price(u)),
                                                    money(src.game, value[u]) + ("  (added free)" if u in free else ""),
                                                    _plate_text(src.doc[u].get("license_plate")), status))
            sel = [u for u in keep if tv.exists(u)]
            if sel:
                tv.selection_set(sel)
        self.motor_sell_btn.state(["!disabled"] if src is self.save else ["disabled"])
        self.fill_swap_motors()
        self.update_previews()

    def motor_card(self, unit, s=None):
        """Hover card for a car / bus: the same details as a truck's card."""
        from .savegame import _plate_text
        s = s or self.motor_src()
        if s is None or unit not in s.doc:
            return None
        rows = [("Plate", _plate_text(s.doc[unit].get("license_plate")) or "-")]
        status = fleet.motor_status(s, unit) if s is self.save else ""
        if status:
            rows.append(("Where", status))
        rows += fleet.truck_details(s, unit, None) + service_rows(s, unit)
        if fleet.free_units(s, [unit]):
            rows.append(("Sells for", f"{money(s.game, 0)}  (added FREE with this tool - the game would pay "
                                      f"{money(s.game, fleet.sell_value(s, unit))})"))
        else:
            rows.append(("Sells for", money(s.game, fleet.sale_values(s, [unit])[unit])))
        w = max(len(k) for k, _ in rows) + 2
        return "\n".join([f"{fleet.truck_name(s, unit)}   -   {money(s.game, s.price(unit))}", ""]
                         + [f"{(k + ':') if k else '':<{w}}{v}" for k, v in rows])

    def fill_swap_motors(self):
        """The Swap parts tab's car / bus list (this save's)."""
        if not hasattr(self, "sw_motor_tv") or self.save is None:
            return
        from .savegame import _plate_text
        tv, s = self.sw_motor_tv, self.save
        word = self.motor_word()
        self.sw_motor_radio.configure(text=fleet.plural(word).capitalize())
        if self.sw_kind.get() == "motor":
            self.sw_btn.configure(text=f"Swap the part on these {fleet.plural(word)}")
        keep = set(tv.selection())
        tv.delete(*tv.get_children())
        for u, kind in fleet.owned_motors(s):
            tv.insert("", "end", iid=u, values=(fleet.truck_name(s, u), money(s.game, s.price(u)),
                                                _plate_text(s.doc[u].get("license_plate")),
                                                fleet.motor_status(s, u)))
        sel = [u for u in keep if tv.exists(u)]
        if sel:
            tv.selection_set(sel)
        self.sw_key = None

    def plan_motor(self):
        """(order, message): an Order for the highlighted cars / buses, or None and why not."""
        src = self.motor_src()
        if src is None:
            return None, "Load a save on the Copy from save tab first (step 1 there)."
        units = list(self.motor_tv.selection())
        if not units:
            what = "cars or buses" if fleet.owned_motors(src) else "cars or buses (this save has none)"
            return None, f"Highlight the {what} to copy or sell above."
        kinds = {fleet.motor_kind(src, u) for u in units}
        if len(kinds) > 1:
            return None, "Pick cars or buses, not both at once."
        copies = max(1, min(50, self._int(self.motor_copies, 1)))
        order = fleet.plan_motor(self.save, units, copies, source=None if src is self.save else src)
        return order, None

    def update_motor(self):
        order, why = self.plan_motor()
        if order is None:
            self.motor_preview.configure(text=why)
            return
        what = fleet.plural(order.kind)
        self.motor_preview.configure(text="\n".join([self.describe(order, what)] + self.copy_mod_lines(order)))

    def add_motor(self):
        order, why = self.plan_motor()
        if order is None:
            messagebox.showinfo(APP, why)
            return
        self._apply(order, fleet.plural(order.kind))

    def sell_motor(self):
        order, why = self.plan_motor()
        if order is None:
            messagebox.showinfo(APP, why)
            return
        so = fleet.plan_sell(self.save, order.kind, [u for u, _ in order.items])
        if not so.count:
            messagebox.showinfo(APP, "Nothing can be sold:\n\n" + self.describe_sell(so))
            return
        if not SellDialog(self, so, self.describe_sell(so)).result:
            return
        charge = self.charge.get()
        fleet.apply_sell(self.save, so, charge=charge)
        what = so.kind if so.count == 1 else fleet.plural(so.kind)
        paid = f" (+{money(self.save.game, so.total)})" if charge else ""
        self.state["changes"].append(f"sold {so.count} {what}{paid}")
        self.motor_tv.selection_remove(self.motor_tv.selection())
        self.refresh_all()

    def build_driver_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        ttk.Label(f, text="AI drivers for the ticked garages", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=int(620 * S), justify="left", foreground="#666", text=(
            "Tick garages on the left. Drivers work from the garage their truck is in. The game has a "
            "fixed set of 354 drivers - hiring takes them from its pool of unhired drivers and the "
            "recruitment agencies (best first, as picked below), so a very big fleet can't have a driver in every truck.")).pack(anchor="w", pady=(2, 6))
        self.driver_status = ttk.Label(f, justify="left")
        self.driver_status.pack(anchor="w", pady=(0, 6))
        self.drv_pair = tk.BooleanVar(value=True)
        self.drv_across = tk.BooleanVar(value=True)
        self.drv_hire = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Give idle drivers (no truck) a truck that has no driver - free",
                        variable=self.drv_pair, command=self.update_previews).pack(anchor="w")
        ttk.Checkbutton(f, text="    ...also from another ticked garage (the truck moves to the driver's garage)",
                        variable=self.drv_across, command=self.update_previews).pack(anchor="w")
        ttk.Checkbutton(f, text=f"Hire drivers for the trucks still without one "
                                f"({money(self.save.game, fleet.DRIVER_HIRE_PRICE)} each in Charge mode)",
                        variable=self.drv_hire, command=self.update_previews).pack(anchor="w", pady=(2, 0))
        row = ttk.Frame(f)
        row.pack(anchor="w", padx=(24, 0))
        ttk.Label(row, text="Hire:").pack(side="left")
        for text, val in (("Anyone", ""), ("Women only", "F"), ("Men only", "M")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.drv_gender,
                            command=self.on_drv_gender).pack(side="left", padx=(8, 0))
        self.pick_widgets(f)
        self.driver_preview = ttk.Label(f, justify="left", wraplength=int(620 * S))
        self.driver_preview.pack(anchor="w", fill="x", pady=(10, 0))
        ttk.Button(f, text="Sort out drivers", style="Big.TButton", command=self.do_drivers).pack(anchor="w", pady=8)
        self.hired_head = ttk.Label(f, style="Head.TLabel")
        self.hired_head.pack(anchor="w", pady=(6, 2))
        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        cols = [("name", 92, "Driver", "w"), ("garage", 92, "Garage", "w"), ("truck", 120, "Truck", "w"),
                ("rating", 60, "Rating", "e")]
        short = {"long_dist": "Long", "heavy": "Valu", "fragile": "Frag", "urgent": "JIT",
                 "mechanical": "Eco", "adr": "ADR"}
        cols += [(k, 37, short[k], "center") for k, _ in fleet.SKILLS]
        cols += [("xp", 66, "XP", "e"), ("profit", 90, "Profit", "e"), ("train", 86, "Training", "w")]
        tv = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", height=8, selectmode="extended")
        self.hired_titles = {c: t for c, _, t, _ in cols}
        self.hired_sort, self.hired_desc = "rating", True
        for c, w, t, a in cols:
            tv.heading(c, text=t, command=lambda c=c: self.sort_hired(c))
            tv.column(c, width=int(w * S), anchor=a, stretch=(c == "truck"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        tv.pack(side="left", fill="both", expand=True)
        self.hired_tv = tv
        tv.bind("<<TreeviewSelect>>", lambda e: self.update_hired_buttons())
        ttk.Label(f, foreground="#666", wraplength=int(620 * S), justify="left", text=(
            "Skills 0-6 as the game shows them: Long distance, Valuable cargo, Fragile cargo, Just-in-time, "
            "Eco-driving, ADR classes. Training = skill training priority. Ctrl/Shift-click to pick several.")
                  ).pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(6, 0))
        self.hired_sel_lbl = ttk.Label(row, text="Selected: none")
        self.hired_sel_lbl.pack(side="left", padx=(0, 10))
        self.dismiss_btn = ttk.Button(row, text="Dismiss", command=self.do_dismiss)
        self.dismiss_btn.pack(side="left")
        ttk.Label(row, text="  Relocate to:").pack(side="left")
        self.relocate_to = tk.StringVar()
        self.relocate_cb = ttk.Combobox(row, textvariable=self.relocate_to, width=20, state="readonly")
        self.relocate_cb.pack(side="left", padx=(4, 2))
        self.relocate_btn = ttk.Button(row, text="Move", command=self.do_relocate)
        self.relocate_btn.pack(side="left")
        ttk.Label(row, text="  Training:").pack(side="left")
        self.training_to = tk.StringVar(value="Balanced")
        ttk.Combobox(row, textvariable=self.training_to, width=18, state="readonly",
                     values=list(fleet.TRAINING.values())).pack(side="left", padx=(4, 2))
        self.training_btn = ttk.Button(row, text="Set", command=self.do_training)
        self.training_btn.pack(side="left")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(4, 0))
        ttk.Label(row, text="Skill training for every driver hired from now on (game's setting):").pack(side="left")
        self.hire_train = tk.StringVar()
        ttk.Combobox(row, textvariable=self.hire_train, width=20, state="readonly",
                     values=list(fleet.TRAINING.values())).pack(side="left", padx=(4, 2))
        ttk.Button(row, text="Set", command=self.do_hire_training).pack(side="left")
        ttk.Label(f, foreground="#666", wraplength=int(620 * S), justify="left", text=(
            "Idle drivers only. Dismissed drivers go back to the pool (hire them again any time); moved "
            "drivers take a free seat there, a truck without a driver first. Their old truck stays behind.")
                  ).pack(anchor="w")
        return f

    def hired_selection(self):
        return [d for d in self.hired_tv.selection() if d in self.save.doc]

    def update_hired_buttons(self):
        sel = self.hired_selection()
        busy = [d for d in sel if fleet.can_change_driver(self.save, d)]
        text = f"Selected: {len(sel)}" if sel else "Selected: none"
        if busy:
            text += f" ({len(busy)} on a job)"
        self.hired_sel_lbl.configure(text=text)
        state = "normal" if sel else "disabled"
        for b in (self.dismiss_btn, self.relocate_btn, self.training_btn):
            b.configure(state=state)
        # garages you own with free driver seats, most free first
        opts = []
        for g in self.save.garages():
            if g.owned:
                n = len(fleet.driver_slots(self.save, g.name))
                if n:
                    opts.append((g.label, n, g.name))
        opts.sort(key=lambda o: (-o[1], fleet.name_key(o[0])))
        self._relocate_opts = {f"{lbl} ({n} free)": name for lbl, n, name in opts}
        self.relocate_cb.configure(values=list(self._relocate_opts))
        if self.relocate_to.get() not in self._relocate_opts:
            self.relocate_to.set("")

    def _check_idle(self, sel, what):
        busy = [d for d in sel if fleet.can_change_driver(self.save, d)]
        if busy:
            names = ", ".join(fleet.driver_name(self.save, d) for d in busy[:5])
            messagebox.showinfo(APP, f"Can't {what} {len(busy)} of the selected driver(s) - they're on a job "
                                     f"right now ({names}). Let them finish, or select only idle drivers.")
            return False
        return True

    def do_dismiss(self):
        sel = self.hired_selection()
        if not sel or not self._check_idle(sel, "dismiss"):
            return
        names = ", ".join(fleet.driver_name(self.save, d) for d in sel[:8]) + (
            f" and {len(sel) - 8} more" if len(sel) > 8 else "")
        if not messagebox.askyesno(APP, f"Dismiss {len(sel)} driver(s)?\n\n{names}\n\nThey go back to the game's "
                                        "driver pool; their trucks stay without a driver.\n\n"
                                        "(Nothing is written to the save until you press Write save.)"):
            return
        fleet.dismiss_drivers(self.save, sel)
        self.state["changes"].append(f"{len(sel)} drivers dismissed")
        self.refresh_all()

    def do_relocate(self):
        sel = self.hired_selection()
        target = getattr(self, "_relocate_opts", {}).get(self.relocate_to.get())
        if not sel:
            return
        if not target:
            messagebox.showinfo(APP, "Pick the garage to move them to first.")
            return
        if not self._check_idle(sel, "move"):
            return
        label = self.save.garage(target).label
        try:
            n = fleet.relocate_drivers(self.save, sel, target)
        except ValueError as e:
            messagebox.showwarning(APP, str(e))
            return
        self.state["changes"].append(f"{n} drivers moved to {label}")
        self.refresh_all()

    def do_hire_training(self):
        code = next((k for k, v in fleet.TRAINING.items() if v == self.hire_train.get()), None)
        if code is None or code == fleet.hire_training(self.save):
            return
        fleet.set_hire_training(self.save, code)
        self.state["changes"].append(f"new drivers get skill training {self.hire_train.get()}")
        self.refresh_all()

    def do_training(self):
        sel = self.hired_selection()
        code = next(k for k, v in fleet.TRAINING.items() if v == self.training_to.get())
        if not sel:
            return
        fleet.set_training(self.save, sel, code)
        self.state["changes"].append(f"skill training {self.training_to.get()} for {len(sel)} drivers")
        self.refresh_all()

    def sort_hired(self, col):
        if self.hired_sort == col:
            self.hired_desc = not self.hired_desc
        else:
            self.hired_sort, self.hired_desc = col, col in ("rating", "xp", "profit") or col in dict(fleet.SKILLS)
        self.fill_hired()

    def fill_hired(self):
        """The hired-driver list: the ticked garages, or every garage when none is ticked."""
        tv = self.hired_tv
        keep = set(tv.selection())
        tv.delete(*tv.get_children())
        rows = fleet.hired_drivers(self.save, self.ticked or None)
        names = {}
        earned = stats.driver_earnings(self.save)
        for r in rows:
            e = earned.get(r["driver"])
            r["profit"] = e.profit if e and e.days else None
            r["glabel"] = self.save.garage(r["garage"]).label
            t = r["truck"]
            if t and t not in names:
                try:
                    names[t] = fleet.truck_name(self.save, t)
                except Exception:
                    names[t] = t
            r["tname"] = names.get(t, "(no truck)")
            p = self.save.doc[r["driver"]].get("training_policy", "")
            r["train"] = {"Long Distance": "Long dist.", "High Value Cargo": "High value", "Fragile Cargo": "Fragile",
                          "Just-In-Time Delivery": "Just-in-time"}.get(fleet.TRAINING.get(p), fleet.TRAINING.get(p, f"? ({p})"))
        col = self.hired_sort
        key = {"name": lambda r: r["name"].lower(), "garage": lambda r: fleet.name_key(r["glabel"]),
               "truck": lambda r: r["tname"].lower(), "rating": lambda r: (r["rating"], r["xp"]),
               "xp": lambda r: r["xp"], "train": lambda r: r["train"],
               "profit": lambda r: (r["profit"] is not None, r["profit"] or 0)}.get(col, lambda r: (r["skills"].get(col, 0), r["rating"]))
        rows.sort(key=key, reverse=self.hired_desc)
        for r in rows:
            tv.insert("", "end", iid=r["driver"], values=[r["name"], r["glabel"], r["tname"], f"{r['rating']:.1f}"]
                      + [r["skills"][k] for k, _ in fleet.SKILLS]
                      + [f"{r['xp']:,}", "-" if r["profit"] is None else money(self.save.game, r["profit"]),
                         r["train"]])
        tv.selection_set([r["driver"] for r in rows if r["driver"] in keep])
        for c, t in self.hired_titles.items():
            tv.heading(c, text=t + ((" ▼" if self.hired_desc else " ▲") if c == col else ""))
        where = f"in the {len(self.ticked)} ticked garage(s)" if self.ticked else "in all garages (tick some to narrow it)"
        self.hired_head.configure(text=f"Your drivers - {len(rows)} {where}")
        self.hire_train.set(fleet.TRAINING.get(fleet.hire_training(self.save) or "", ""))
        self.update_hired_buttons()

    def plan_drivers(self):
        if not self.ticked:
            return None
        return fleet.plan_drivers(self.save, self.ticked, self.drv_pair.get(), self.drv_hire.get(),
                                  self.drv_across.get(), self.drv_gender.get() or None, self.drv_pick())

    def on_drv_gender(self):
        self.state["drv_gender"] = self.drv_gender.get()
        self.update_previews()

    def describe_drivers(self, order):
        g = self.save.game
        lines = []
        moved = sum(1 for src, _, dst, _ in order.moves if src != dst)
        if order.moves:
            lines.append(f"{len(order.moves)} idle driver(s) get a truck"
                         + (f" ({moved} truck(s) move to another garage)" if moved else "") + " - free")
        if order.hires:
            cities = Counter(n for n, _, _ in order.hires)
            where = ", ".join(f"{self.save.garage(n).label} +{c}" for n, c in list(cities.items())[:6])
            more = f" and {len(cities) - 6} more garages" if len(cities) > 6 else ""
            lines.append(f"{len(order.hires)} driver(s) hired: {where}{more}")
            lines.append("   " + self.hire_names(order.hires, 8) + "   (name and driver's rating)")
        if order.short:
            lines.append(f"{order.short} truck(s) stay without a driver - {self.short_reason()}.")
        if not order.count:
            return "\n".join(lines) or "Nothing to do - every truck in the ticked garages has a driver."
        if order.hires:
            if self.charge.get():
                lines.append(f"Hiring fee: {money(g, order.cost)}     Bank now {money(g, self.save.money)}  ->  "
                             f"after {money(g, self.save.money - order.cost)}")
                if order.cost > self.save.money:
                    lines.append(f"Not enough money - {money(g, order.cost - self.save.money)} short!")
            else:
                lines.append("Money: Free - your bank balance is not changed.")
        return "\n".join(lines)

    def update_driver_status(self):
        c = fleet.driver_counts(self.save)
        t = fleet.driver_counts(self.save, self.ticked) if self.ticked else None
        text = (f"Drivers hired: {c['hired']}     Can be hired: {c['hireable']} "
                f"({c['pool']} in the game's pool + {c['offers']} at recruitment agencies; "
                f"{c['pool_f']} {'woman' if c['pool_f'] == 1 else 'women'}, "
                f"{c['hireable'] - c['pool_f']} {'man' if c['hireable'] - c['pool_f'] == 1 else 'men'})")
        need = self.pick_text()
        if need or self.drv_gender.get():
            who = {"F": "women", "M": "men"}.get(self.drv_gender.get(), "drivers")
            n = len(fleet.driver_pool(self.save, self.drv_gender.get() or None, self.drv_pick()))
            text += f"  -  {n} {who}{' with ' + need if need else ''}"
        if t:
            text += (f"\nIn the ticked garages: {t['no_driver']} truck(s) without a driver, "
                     f"{t['no_truck']} idle driver(s) without a truck")
        self.driver_status.configure(text=text)

    def do_drivers(self):
        order = self.plan_drivers()
        if order is None:
            messagebox.showinfo(APP, "Tick one or more garages on the left first.")
            return
        if not order.count:
            messagebox.showinfo(APP, self.describe_drivers(order))
            return
        charge = self.charge.get() and bool(order.hires)
        if charge and order.cost > self.save.money:
            messagebox.showwarning(APP, "You can't pay the hiring fee.\n\n" + self.describe_drivers(order))
            return
        if not messagebox.askyesno(APP, f"Sort out these drivers?\n\n{self.describe_drivers(order)}\n\n"
                                        "(Nothing is written to the save until you press Write save.)"):
            return
        with self.busy("Sorting out drivers..."):
            fleet.apply_drivers(self.save, order, charge=charge)
        parts = []
        if order.moves:
            parts.append(f"{len(order.moves)} drivers given trucks")
        if order.hires:
            parts.append(f"{len(order.hires)} drivers hired"
                         + (f" (paid {money(self.save.game, order.cost)})" if charge else ""))
        self.state["changes"].append(", ".join(parts))
        self.refresh_all()

    # ------------------------------------------------------------ mods (read only)
    def build_mods_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        self.mods_tab = f
        self._mod_infos, self._mod_thumbs, self._mod_big = {}, {}, None
        ttk.Label(f, text="Mods for this profile", style="Head.TLabel").pack(anchor="w")
        self.mods_lbl = ttk.Label(f, foreground="#555", justify="left", wraplength=int(900 * S))
        self.mods_lbl.pack(anchor="w", fill="x", pady=(2, 6))
        f.bind("<Configure>", lambda e: self.mods_lbl.configure(wraplength=max(200, e.width - 30)), add="+")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 4))
        ttk.Label(row, text="Show:").pack(side="left")
        self.mods_show = ttk.Combobox(row, state="readonly", width=22,
                                      values=["All installed", "On in this profile", "Off", "Separators",
                                              "Problems", "Clashes", "Fits this game version"])
        self.mods_show.set("All installed")
        self.mods_show.pack(side="left", padx=(2, 10))
        self.mods_show.bind("<<ComboboxSelected>>", lambda e: self.fill_mods())
        ttk.Label(row, text="Find:").pack(side="left")
        self.mods_find = tk.StringVar()
        ttk.Entry(row, textvariable=self.mods_find, width=26).pack(side="left", padx=(2, 10))
        self.mods_find.trace_add("write", lambda *a: self.fill_mods())
        ttk.Button(row, text="Read the mods again", command=lambda: self.load_mods(force=True)).pack(side="left")
        self.mods_newest = tk.BooleanVar(value=bool(mods.setting("mods_newest_first", False)))
        ttk.Checkbutton(row, text="Newest installed first (mods not on)", variable=self.mods_newest,
                        command=self.on_mods_newest).pack(side="left", padx=(12, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 4))
        self.steam_var = tk.BooleanVar(value=mods.steam_settings()["on"])
        ttk.Checkbutton(row, text="Check mod names on the Steam Workshop", variable=self.steam_var,
                        command=self.on_steam_names).pack(side="left")
        self.steam_lbl = ttk.Label(row, foreground="#666", text="(connects to Steam once for each new mod - "
                                   "sends only the Workshop item numbers, no account details)")
        self.steam_lbl.pack(side="left", padx=(6, 0))
        self._steam_busy = False
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 4))
        for text, cmd in (("Switch on / off", self.mod_toggle), ("▲ Up", lambda: self.mod_move("up")),
                          ("▼ Down", lambda: self.mod_move("down")), ("To the top", lambda: self.mod_move("top")),
                          ("To the bottom", lambda: self.mod_move("bottom"))):
            ttk.Button(row, text=text, command=cmd).pack(side="left", padx=(0, 4))
        self.mods_section = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Move separators with their section", variable=self.mods_section
                        ).pack(side="left", padx=(6, 0))
        ttk.Button(row, text="Copy list from another profile...",
                   command=self.mod_copy_from).pack(side="left", padx=(12, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(0, 6))
        ttk.Button(row, text="Save mod list", style="Big.TButton", command=self.mod_save).pack(side="left")
        ttk.Button(row, text="Discard changes", command=self.mod_discard).pack(side="left", padx=6)
        ttk.Button(row, text="Restore a mod-list backup...", command=self.mod_restore).pack(side="left")
        ttk.Button(row, text="Suggest an order", command=self.mod_suggest).pack(side="left", padx=(12, 0))
        self.mods_dirty_lbl = ttk.Label(row, foreground="#c00000", font=("Segoe UI", 10, "bold"))
        self.mods_dirty_lbl.pack(side="left", padx=12)
        self.clash_lbl = ttk.Label(row, foreground="#a05a00")
        self.clash_lbl.pack(side="left")
        self._clashes, self._clash_set, self._clash_busy = {}, None, False

        style = ttk.Style()
        style.configure("Mods.Treeview", rowheight=int(38 * S))
        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        cols = ("pos", "name", "category", "version", "build", "source", "installed", "status")
        tv = ttk.Treeview(box, columns=cols, show="tree headings", height=9, style="Mods.Treeview",
                          selectmode="browse")
        tv.column("#0", width=int(70 * S), minwidth=int(70 * S), stretch=False)
        for c, title, w, anchor in (("pos", "#", 34, "e"), ("name", "Mod", 250, "w"),
                                    ("category", "Category", 100, "w"), ("version", "Version", 55, "w"),
                                    ("build", "Build loaded", 70, "w"), ("source", "From", 62, "w"),
                                    ("installed", "Installed", 70, "w"), ("status", "Status", 110, "w")):
            tv.heading(c, text=title)
            tv.column(c, width=int(w * S), anchor=anchor, stretch=(c == "name"))
        tv.tag_configure("marker", background="#e3ebf7", font=("Segoe UI", 9, "bold"))
        tv.tag_configure("divider", background="#ececec", foreground="#444", font=("Segoe UI", 9, "bold"))
        tv.tag_configure("missing", foreground="#c00000")
        tv.tag_configure("problem", foreground="#a05a00")
        tv.tag_configure("off", foreground="#666")
        tv.tag_configure("clash", foreground="#a05a00")
        sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        tv.bind("<<TreeviewSelect>>", lambda e: self.show_mod_details())
        tv.bind("<Double-1>", lambda e: self.mod_toggle() if tv.identify_row(e.y) else None)
        self.mods_tv = tv

        det = ttk.Frame(f, padding=(0, 8, 0, 0))
        det.pack(fill="x")
        self.mod_icon_lbl = ttk.Label(det)
        self.mod_icon_lbl.pack(side="left", anchor="n", padx=(0, 10))
        right = ttk.Frame(det)
        right.pack(side="left", fill="both", expand=True)
        self.mod_name_lbl = ttk.Label(right, style="Head.TLabel", wraplength=int(620 * S), justify="left")
        self.mod_name_lbl.pack(anchor="w")
        self.mod_meta_lbl = ttk.Label(right, justify="left", wraplength=int(620 * S))
        self.mod_meta_lbl.pack(anchor="w", pady=(2, 4))
        tbox = ttk.Frame(right)
        tbox.pack(fill="both", expand=True)
        self.mod_desc = tk.Text(tbox, height=6, wrap="word", relief="flat", background="#f7f7f7",
                                font=("Segoe UI", 9))
        dsb = ttk.Scrollbar(tbox, orient="vertical", command=self.mod_desc.yview)
        self.mod_desc.configure(yscrollcommand=dsb.set, state="disabled")
        self.mod_desc.pack(side="left", fill="both", expand=True)
        dsb.pack(side="left", fill="y")
        self.mods_lbl.configure(text="Open this tab to read your mods.")
        return f

    def load_mods(self, force=False):
        """Read every installed mod (once per game, or again on request) and this profile's list."""
        game = self.save.game
        if force or game not in self._mod_infos:
            with self.busy("Reading your mods (names, icons, which build the game loads)..."):
                self._mod_infos[game] = mods.all_mod_info(game)
                self._mod_version = mods.game_version(game)
                self._mod_thumbs = {}
                self.__dict__.pop("_mods_installed", None)  # Copy from save looks them up again
                self._clash_set = None  # check the clashes again too
        prof = mods.profile_dir(self.save)
        self._mod_profile = prof
        fresh = list(reversed(mods.active_mods(prof, self.save.tool))) if prof else []  # top first
        if self.mods_dirty():  # keep the user's edits; take what changed on disk (e.g. Write save)
            have = {e.split("|", 1)[0] for e in self._mod_active}
            old = {e.split("|", 1)[0] for e in self._mod_orig}
            self._mod_active = [e for e in fresh if e.split("|", 1)[0] not in have | old] + self._mod_active
        else:
            self._mod_active = list(fresh)
        self._mod_orig = list(fresh)
        self.fill_mods()
        if self.steam_var.get():
            self.steam_fetch()

    def on_mods_newest(self):
        """The 'Newest installed first' box: remembered for next time."""
        try:
            mods.set_setting("mods_newest_first", self.mods_newest.get())
        except OSError:
            pass  # can't save it: it still works for this session
        self.fill_mods()

    def on_steam_names(self):
        """The 'Check mod names on the Steam Workshop' box: on = look up the mods not asked about
        yet (in the background) and show the Steam titles; off = never connect, names from this PC."""
        on = self.steam_var.get()
        try:
            mods.set_steam_lookup(on)
        except OSError as e:
            messagebox.showerror(APP, f"Couldn't save the setting:\n{e}")
        if self.save is None or self.save.game not in self._mod_infos:
            return
        if on:
            mods.apply_steam_names(self._mod_infos[self.save.game])
            self.fill_mods()
            self.steam_fetch()
        else:
            self.steam_lbl.configure(text="(off - names come from this PC only)")
            self.load_mods(force=True)  # back to the names found on this PC

    def steam_fetch(self):
        """Ask Steam about the Workshop mods it hasn't been asked about (in the background)."""
        game = self.save.game
        infos = self._mod_infos.get(game, {})
        todo = mods.steam_todo(infos)
        n_ws = sum(1 for i in infos.values() if i.workshop_id)
        if not todo:
            self.steam_lbl.configure(text=f"(all {n_ws} Workshop mods checked on Steam)")
            return
        if self._steam_busy:
            return
        self._steam_busy = True
        self.steam_lbl.configure(text=f"(asking Steam about {len(todo)} mod(s)...)")
        result = {}

        def work():
            try:
                result["n"] = mods.fetch_steam_names(todo)
            except OSError as e:
                result["error"] = str(getattr(e, "reason", e))

        def done():
            if thread.is_alive():
                self.after(200, done)
                return
            self._steam_busy = False
            if "error" in result:
                self.steam_lbl.configure(text=f"(couldn't reach Steam: {result['error']} - names from this PC; "
                                              "untick and tick to try again)")
                return
            infos = self._mod_infos.get(game, {})
            mods.apply_steam_names(infos)
            left = len(mods.steam_todo(infos))
            self.steam_lbl.configure(text=f"(checked {len(todo) - left} mod(s) on Steam, {result['n']} with a title"
                                          + (f"; {left} not answered" if left else "") + ")")
            if self.save is not None and self.save.game == game:
                self.fill_mods()

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.after(200, done)

    def mod_thumb(self, key, big=False):
        """The mod's icon as a Tk image (small for the list, big for the details), or None."""
        info = self._mod_infos.get(self.save.game, {}).get(key)
        if info is None or not info.icon:
            return None
        if not big and key in self._mod_thumbs:
            return self._mod_thumbs[key]
        try:
            import io
            from PIL import Image, ImageTk
            img = Image.open(io.BytesIO(info.icon)).convert("RGB")
            size = (int(276 * S), int(162 * S)) if big else (int(60 * S), int(35 * S))
            img.thumbnail(size)
            tkimg = ImageTk.PhotoImage(img)
        except Exception:
            tkimg = None
        if not big:
            self._mod_thumbs[key] = tkimg
        return tkimg

    def fill_mods(self):
        tv = self.mods_tv
        tv.delete(*tv.get_children())
        game = self.save.game
        infos = self._mod_infos.get(game)
        if infos is None:
            return
        active = getattr(self, "_mod_active", [])  # top of the game's list (wins) first
        queued = set(getattr(self.save, "mods_pending", None) or {})
        show = self.mods_show.get()
        find = self.mods_find.get().strip().lower()
        on_keys = [e.split("|", 1)[0] for e in active]
        orig_keys = {e.split("|", 1)[0] for e in getattr(self, "_mod_orig", [])}

        clash_n = {}  # key -> how many other mods it shares files with (only mods that are on)
        if self._clash_set == frozenset(on_keys):
            for a, b in self._clashes:
                clash_n[a] = clash_n.get(a, 0) + 1
                clash_n[b] = clash_n.get(b, 0) + 1

        def wanted(info, name, status, clash):
            if find and find not in f"{name} {info.author if info else ''} {info.key if info else ''}".lower():
                return False
            if show == "Separators":
                return bool(info and info.marker)
            if show == "Problems":
                return status.replace(" (not saved)", "") not in ("On", "Off", "On after Write save")
            if show == "Clashes":
                return bool(clash)
            if show == "Fits this game version":   # hides mods made for other game versions
                return bool(info) and not mods.wrong_version(info)
            return True

        def add(iid, pos, key, fallback, status):
            info = infos.get(key)
            name = info.name if info else fallback
            clash = clash_n.get(key, 0) if iid.startswith("on:") else 0
            if not wanted(info, name, status, clash):
                return
            tags = []
            if info and info.marker:
                name, tags = f"————  {name}  ————", ["marker"]
            elif status == "Not installed":
                tags = ["missing"]
            elif status.replace(" (not saved)", "") not in ("On", "Off", "On after Write save"):
                tags = ["problem"]
            elif status.startswith("Off"):
                tags = ["off"]
            if clash:
                tags = tags or ["clash"]
                status += f" ⚠{clash}"  # clashes with that many other mods (details: click it)
            img = self.mod_thumb(key) if info else None
            build = info.build if info and info.builds > 1 else ""
            tv.insert("", "end", iid=iid, image=img or "", tags=tags, values=(
                pos, name, mod_category(info), info.version if info else "",
                build, info.source if info else "", mod_date(info), status))

        n_on = 0
        if show in ("All installed", "On in this profile", "Separators", "Problems", "Clashes",
                    "Fits this game version"):
            for i, entry in enumerate(active):
                key, _, ename = entry.partition("|")
                info = infos.get(key)
                status = ("Not installed" if info is None
                          else info.problem if info.problem and not info.problem.startswith("locked") else "On")
                if key not in orig_keys:
                    status += " (not saved)"
                add(f"on:{key}", i + 1, key, mods.unescape(ename) or key, status)
                n_on += 1
        off = [k for k in infos if k not in set(on_keys)]
        newest = self.mods_newest.get()
        if newest:  # just installed at the top (the 'on' list keeps the game's load order)
            off.sort(key=lambda k: (-infos[k].installed, infos[k].name.lower()))
        else:
            off.sort(key=lambda k: (not infos[k].marker, infos[k].name.lower()))
        if show in ("All installed", "Off", "Separators", "Problems", "Fits this game version"):
            rows = []
            for k in off:
                info = infos[k]
                status = ("On after Write save" if k in queued else
                          f"Off - {info.problem}" if info.problem and not info.problem.startswith("locked")
                          else "Off")
                if k in orig_keys:
                    status += " (not saved)"
                if wanted(info, k, status, 0):
                    rows.append((k, status))
            # the divider between the mods that are on and those that aren't, counting what is shown
            if show in ("All installed", "Fits this game version") and n_on and rows:
                tv.insert("", "end", iid="div", tags=["divider"],
                          values=("", f"Installed but not on in this profile ({len(rows)})"
                                  + (", newest first" if newest else ""), "", "", "", "", "", ""))
            for k, status in rows:
                add(f"off:{k}", "", k, k, status)
        prof = getattr(self, "_mod_profile", None)
        pname = storage.profile_name_of(self.save.slot_dir) if prof else None
        missing = sum(e.split("|", 1)[0] not in infos for e in active)
        markers = sum(1 for k in on_keys if k in infos and infos[k].marker)
        txt = (f"{storage.GAMES[game]['title']} {getattr(self, '_mod_version', None) or ''}   |   "
               + (f"Profile {pname}: {len(active)} mods on ({markers} separators)" if prof
                  else "This save isn't in a profile folder - showing the installed mods only")
               + f"   |   {len(infos)} installed on this PC"
               + (f"   |   {missing} on but NOT installed" if missing else "")
               + "\nThe list is in the game's order: #1 is the top of the Mod Manager list and wins over the "
                 "ones below it. Moving a separator moves its whole section (the mods under it) unless you "
                 "untick that. Double-click to switch a mod on (it goes to the top; a separator to the "
                 "bottom) or off. Close the game before saving.")
        self.mods_lbl.configure(text=txt)
        dirty = self.mods_dirty()
        self.mods_dirty_lbl.configure(text="Mod list changed - not saved yet" if dirty else "")
        if self._clash_set == frozenset(on_keys):
            n = len(self._clashes)
            self.clash_lbl.configure(text=f"⚠ {n} clash(es) between mods that are on (Show: Clashes)"
                                     if n else "No clashes between the mods that are on")
        elif not self._clash_busy:
            self.find_clashes()
        self.show_mod_details()

    def find_clashes(self):
        """Look (in the background) for mods that are on and replace the same files. Runs again
        by itself whenever the set of mods that are on changes; the order only decides who wins."""
        game = self.save.game
        infos = self._mod_infos.get(game, {})
        items = list(self._mod_active)
        want = frozenset(e.split("|", 1)[0] for e in items)
        self._clash_busy = True
        state = {"msg": "Checking the mods that are on for clashes..."}
        self.clash_lbl.configure(text=state["msg"])

        def progress(i, n, name):
            state["msg"] = f"Checking for clashes: {i + 1}/{n} {name[:30]}"

        def work():
            try:
                state["result"] = mods.find_clashes(items, infos, game, progress)
            except Exception as e:  # a broken mod must not stop the tab
                state["error"] = str(e)

        def done():
            if thread.is_alive():
                self.clash_lbl.configure(text=state["msg"])
                self.after(250, done)
                return
            self._clash_busy = False
            if self.save is None or self.save.game != game:
                return
            if "error" in state:
                self._clashes, self._clash_set = {}, want
                self.clash_lbl.configure(text=f"Couldn't check for clashes: {state['error']}")
                return
            self._clashes, self._clash_set = state["result"], want
            self.fill_mods()  # shows the result; checks again if the list changed meanwhile

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.after(250, done)

    def mods_dirty(self):
        return getattr(self, "_mod_active", None) is not None and \
            getattr(self, "_mod_active", []) != getattr(self, "_mod_orig", [])

    def _mod_selected(self):
        """(key, on?) of the highlighted row, or (None, None)."""
        sel = self.mods_tv.selection()
        if not sel or ":" not in sel[0]:
            return None, None
        where, key = sel[0].split(":", 1)
        return key, where == "on"

    def _mod_reselect(self, key, on):
        iid = f"{'on' if on else 'off'}:{key}"
        if self.mods_tv.exists(iid):
            self.mods_tv.selection_set(iid)
            self.mods_tv.see(iid)

    def _mod_ready(self):
        if getattr(self, "_mod_profile", None) is None:
            messagebox.showinfo(APP, "This save isn't in a profile folder, so there is no mod list to change.")
            return False
        return True

    def mod_toggle(self):
        key, on = self._mod_selected()
        if key is None or not self._mod_ready():
            return
        infos = self._mod_infos.get(self.save.game, {})
        if on:
            self._mod_active = [e for e in self._mod_active if e.split("|", 1)[0] != key]
        else:
            info = infos.get(key)
            e = mods.entry(key, info.name if info else key)
            if info and info.marker:  # at the bottom it starts as an empty section
                self._mod_active.append(e)
            else:
                self._mod_active.insert(0, e)
        self.fill_mods()
        self._mod_reselect(key, not on)

    def _mod_is_marker(self, j):
        info = self._mod_infos.get(self.save.game, {}).get(self._mod_active[j].split("|", 1)[0])
        return bool(info and info.marker)

    def mod_move(self, where):
        key, on = self._mod_selected()
        if key is None or not self._mod_ready():
            return
        if not on:
            messagebox.showinfo(APP, "Only mods that are on have a place in the list - switch it on first.")
            return
        L = self._mod_active
        i = next(n for n, e in enumerate(L) if e.split("|", 1)[0] == key)
        marks = [self._mod_is_marker(j) for j in range(len(L))]
        self._mod_active = mods.move_in_list(L, i, where, marks, self.mods_section.get())
        self.fill_mods()
        self._mod_reselect(key, True)

    def mod_copy_from(self):
        if not self._mod_ready():
            return
        here = Path(self._mod_profile).resolve()
        profs = [pr for pr in storage.find_profiles(self.save.game) if pr.folder.resolve() != here]
        if not profs:
            messagebox.showinfo(APP, "There is no other profile of this game on this PC.")
            return
        choice = ProfileListDialog(self, profs).result
        if not choice:
            return
        prof, how = choice
        infos = self._mod_infos.get(self.save.game, {})
        theirs = list(reversed(mods.active_mods(prof.folder, self.save.tool)))  # top first
        ok = [e for e in theirs if e.split("|", 1)[0] in infos]
        skipped = len(theirs) - len(ok)
        if how == "replace":
            self._mod_active = ok
            added = len(ok)
        else:
            have = {e.split("|", 1)[0] for e in self._mod_active}
            new = [e for e in ok if e.split("|", 1)[0] not in have]
            self._mod_active = new + self._mod_active
            added = len(new)
        self.fill_mods()
        messagebox.showinfo(APP, f"{'Copied' if how == 'replace' else 'Added'} {added} mod(s) from {prof.name}"
                                 + (f" ({skipped} skipped: not installed on this PC)" if skipped else "")
                                 + ".\n\nNothing is changed until you press Save mod list.")

    def mod_suggest(self):
        """Sort the working list into the suggested order (by group, under matching separators).
        Nothing is saved: Save mod list keeps it, Discard changes goes back."""
        if not self._mod_ready():
            return
        infos = self._mod_infos.get(self.save.game, {})
        if not self._mod_active:
            messagebox.showinfo(APP, "No mods are on in this profile.")
            return
        add = []
        extra = mods.missing_markers(self._mod_active, infos)
        if extra:
            names = "\n".join(f"   {mods.GROUP_TITLES.get(g, g)}:  {infos[k].name}" for g, k in extra.items())
            ans = messagebox.askyesnocancel(
                APP, "Some of your mods have no separator switched on for their kind, but you have one "
                     f"installed:\n\n{names}\n\nSwitch these separators on too, so those mods get their "
                     "own section?\n\nYes = switch them on   No = sort without them   Cancel = do nothing")
            if ans is None:
                return
            if ans:
                add = list(extra.values())
        new, rep_ = mods.suggest_order(self._mod_active, infos, add)
        if new == self._mod_active:
            messagebox.showinfo(APP, "Your mod list is already in the suggested order.")
            return
        self._mod_active = new
        self.fill_mods()
        lines = [f"Moved {rep_['moved']} mod(s)."]
        if rep_["added_markers"]:
            lines.append("Separators switched on: " + ", ".join(rep_["added_markers"]))
        if rep_["unmatched"]:
            lines.append("No separator for these, so they went to the closest kind:")
            for g, where in rep_["unmatched"].items():
                for sep, n in where.items():
                    lines.append(f"   {mods.GROUP_TITLES.get(g, g)} ({n}) -> under {sep}")
        if rep_["hints"]:
            lines.append("Following the mods' own notes: " + "; ".join(rep_["hints"]))
        lines.append("")
        lines.append("Order used, top (wins) to bottom: " + ", ".join(mods.GROUP_TITLES[g] for g in mods.GROUPS)
                     + ". Separators keep your order; fixes/patches go above their group; mods not "
                       "installed go to the bottom.")
        lines.append("")
        lines.append("Nothing is saved yet: look it over, then Save mod list - or Discard changes to go back. "
                     "It's a suggestion: it can't see two mods that really clash.")
        messagebox.showinfo(APP, "\n".join(lines))

    def mod_save(self):
        if not self._mod_ready():
            return
        if not self.mods_dirty():
            messagebox.showinfo(APP, "The mod list hasn't changed.")
            return
        if storage.game_running(self.save.game) and not self.app.force:
            messagebox.showwarning(APP, f"{storage.GAMES[self.save.game]['title']} is running.\n\n"
                                        "Close the game first - it writes its own mod list when it exits.")
            return
        try:
            with self.busy("Saving the mod list (and a backup of profile.sii)..."):
                bak = mods.save_active(self.save.game, self._mod_profile, list(reversed(self._mod_active)),
                                       self.save.tool)
        except Exception as e:
            messagebox.showerror(APP, f"Saving the mod list failed - nothing was changed:\n\n{e}")
            return
        self._mod_orig = list(self._mod_active)
        self.__dict__.pop("_mod_needs", None)  # Copy from save checks which mods are on again
        self.fill_mods()
        messagebox.showinfo(APP, f"Mod list saved: {len(self._mod_active)} mods on.\n\n"
                                 f"Backup of the old profile.sii: {bak}\n\nStart the game to use it.")

    def mod_discard(self):
        if self.mods_dirty() and messagebox.askyesno(APP, "Forget the changes to the mod list?"):
            self._mod_active = list(self._mod_orig)
            self.fill_mods()

    def mod_restore(self):
        if not self._mod_ready():
            return
        bks = mods.profile_backups(self.save.game, self._mod_profile)
        if not bks:
            messagebox.showinfo(APP, "There are no mod-list backups of this profile yet.")
            return
        pick = PickDialog(self, "Restore a mod-list backup", "Backups of this profile's mod list (newest first):",
                          [f"{b.name[:4]}-{b.name[4:6]}-{b.name[6:8]}  {b.name[9:11]}:{b.name[11:13]}:{b.name[13:15]}"
                           f"   ({len(mods.active_mods(b))} mods on)" for b in bks]).result
        if pick is None:
            return
        if storage.game_running(self.save.game) and not self.app.force:
            messagebox.showwarning(APP, "Close the game first.")
            return
        if not messagebox.askyesno(APP, "Put that mod list back?\n\n(The profile.sii there now is backed up first.)"):
            return
        mods.restore_profile(self.save.game, bks[pick], self._mod_profile)
        self._mod_orig = self._mod_active = []
        self.load_mods()
        messagebox.showinfo(APP, "Mod list restored.")

    def show_mod_details(self):
        tv = self.mods_tv
        sel = tv.selection()
        iid = sel[0] if sel else None
        key = iid.split(":", 1)[1] if iid and ":" in iid else None
        info = self._mod_infos.get(self.save.game, {}).get(key) if key else None
        self.mod_desc.configure(state="normal")
        self.mod_desc.delete("1.0", "end")
        if key is None:
            self.mod_name_lbl.configure(text="Click a mod to see its details.")
            self.mod_meta_lbl.configure(text="")
            self.mod_icon_lbl.configure(image="")
            self.mod_desc.configure(state="disabled")
            return
        vals = tv.item(iid, "values")
        if info is None:
            self.mod_name_lbl.configure(text=vals[1])
            self.mod_meta_lbl.configure(text=f"{key}\nThis profile has it switched on, but it isn't installed on "
                                             "this PC (unsubscribed or deleted). The game skips it.")
            self.mod_icon_lbl.configure(image="")
            self.mod_desc.configure(state="disabled")
            return
        self._mod_big = self.mod_thumb(key, big=True)
        self.mod_icon_lbl.configure(image=self._mod_big or "")
        self.mod_name_lbl.configure(text=info.name)
        lines = []
        bits = [f"by {info.author}" if info.author else "", f"version {info.version}" if info.version else "",
                ("category: " + mod_category(info)) if mod_category(info) else ""]
        if any(bits):
            lines.append("   ".join(b for b in bits if b))
        lines.append((f"Workshop item {info.workshop_id}" if info.workshop_id else f"Local mod: {info.key}")
                     + (f"   |   installed {mod_date(info)}" if info.installed else ""))
        if info.local_name:
            lines.append(f"Name from the Steam Workshop. On this PC it's called: {info.local_name}")
        if info.tags:
            lines.append("Workshop tags: " + ", ".join(info.tags))
        if vals[0]:
            lines.append(f"Position {vals[0]} of {len(self._mod_active)} in this profile (1 = top, wins)")
        else:
            lines.append(f"Not on in this profile ({vals[-1]}) - double-click to switch it on (it goes to the top)")
        if info.builds > 1:
            lines.append(f"{info.builds} builds (one per game update): the game "
                         f"{getattr(self, '_mod_version', '') or ''} loads '{info.build}'")
        if info.marker:
            lines.append("Separator: no game content - it only labels a section of the Mod Manager list.")
        if info.problem.startswith("locked"):
            lines.append("Locked mod: the game loads it, but its files can't be read here (no details or icon).")
        elif info.problem:
            lines.append(f"Problem: {info.problem}")
        lines.append(f"Folder: {info.path}")
        self.mod_meta_lbl.configure(text="\n".join(lines))
        self.mod_desc.insert("1.0", self.clash_text(key) + (mods.plain_description(info.description)
                                                             or "(no description)"))
        self.mod_desc.configure(state="disabled")

    def clash_text(self, key):
        """The clash part of the details: which other mods that are on share files with this one,
        and whose copy the game uses (the higher one)."""
        on_keys = [e.split("|", 1)[0] for e in self._mod_active]
        if key not in on_keys or self._clash_set != frozenset(on_keys):
            return ""
        others = mods.clashes_of(key, self._clashes)
        if not others:
            return ""
        infos = self._mod_infos.get(self.save.game, {})
        pos = {k: i + 1 for i, k in enumerate(on_keys)}
        out = [f"⚠ CLASHES - this mod and {len(others)} other mod(s) that are on have the same files. "
               "The game uses the copy from the mod higher in the list (smaller #):", ""]
        for other, files in others:
            wins = mods.clash_winner(self._mod_active, key, other) == key
            kinds = Counter(mods.file_kind(f) for f in files)
            what = ", ".join(f"{n} {k}" for k, n in kinds.most_common())
            out.append(f"• #{pos[other]} {infos[other].name}: {len(files)} file(s) ({what}) - "
                       + ("THIS mod's copy is used (it's higher)." if wins else
                          f"that mod's copy is used, not this one's (it's higher). Move this mod above "
                          f"#{pos[other]} if you want this one to win."))
            out += [f"      {f}" for f in files[:4]] + ([f"      ... and {len(files) - 4} more"]
                                                        if len(files) > 4 else [])
        out += ["", "A clash is fine when a mod is meant to change another (a fix or add-on above "
                "what it changes). Otherwise pick which one should win, or switch one off.", "", "—" * 20, ""]
        return "\n".join(out)

    def build_unlock_tab(self, nb):
        f = ttk.Frame(nb, padding=10)
        ttk.Label(f, text="Truck and trailer dealers", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=int(620 * S), justify="left", text=(
            "On a new profile the online truck and trailer dealers stay greyed out until you drive "
            "to a dealer. This unlocks those screens and marks every city's dealer as found. "
            "Other locked screens are left alone - the game unlocks them when you buy your first "
            "truck or garage.")).pack(anchor="w", pady=(2, 8))
        self.unlock_lbl = ttk.Label(f)
        self.unlock_lbl.pack(anchor="w")
        self.unlock_btn = ttk.Button(f, text="Unlock dealers", style="Big.TButton", command=self.unlock)
        self.unlock_btn.pack(anchor="w", pady=8)

        ttk.Separator(f).pack(fill="x", pady=10)
        ttk.Label(f, text="Recruitment agencies", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=int(620 * S), justify="left", text=(
            "On a new profile the driver screens stay greyed out until you visit a recruitment "
            "agency. This unlocks them and marks every agency on the map as found, so you can hire "
            "drivers anywhere.")).pack(anchor="w", pady=(2, 8))
        self.recruit_lbl = ttk.Label(f)
        self.recruit_lbl.pack(anchor="w")
        self.recruit_btn = ttk.Button(f, text="Unlock recruitment agencies", style="Big.TButton",
                                      command=self.unlock_recruit)
        self.recruit_btn.pack(anchor="w", pady=8)

        ttk.Separator(f).pack(fill="x", pady=10)
        ttk.Label(f, text="Cities", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=int(620 * S), justify="left", text=(
            "Marks every city on the map as visited, the same as the unlock mod does for new "
            "profiles. It does not uncover the roads on the map - those still show as you drive "
            "them.")).pack(anchor="w", pady=(2, 8))
        self.cities_lbl = ttk.Label(f)
        self.cities_lbl.pack(anchor="w")
        self.cities_btn = ttk.Button(f, text="Visit all cities", style="Big.TButton", command=self.visit_cities)
        self.cities_btn.pack(anchor="w", pady=8)

        ttk.Separator(f).pack(fill="x", pady=10)
        ttk.Label(f, text="Bank", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=int(620 * S), justify="left", text=(
            "On a new profile the bank screen is locked and lends nothing. This opens it with the "
            "normal loan limit. Taking a loan in Charge mode opens it automatically.")).pack(anchor="w", pady=(2, 8))
        self.bank_lbl = ttk.Label(f)
        self.bank_lbl.pack(anchor="w")
        self.bank_btn = ttk.Button(f, text="Open the bank", style="Big.TButton", command=self.open_bank)
        self.bank_btn.pack(anchor="w", pady=8)
        return f

    # ------------------------------------------------------------ career
    def build_career_tab(self, nb):
        """Your own money, level and skills (the economy unit), your day and the quick fixes.
        Scrolls: with the Coaches DLC box it is taller than a smaller window."""
        outer, f = scroll_area(nb)
        f.configure(padding=10)
        self._career_outer = outer
        ttk.Label(f, wraplength=int(760 * S), justify="left", text=(
            "Your own career: what the game shows on your profile and skills screen. Change the "
            "values, press Apply, then Write save. These changes are the same in Free and Charge "
            "mode.")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        left = ttk.LabelFrame(f, text="Money and level", padding=8)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        right = ttk.Frame(f)
        right.grid(row=1, column=1, sticky="nsew")

        self.c_money, self.c_xp, self.c_level = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.c_bus_xp, self.c_bus_level = tk.StringVar(), tk.StringVar()

        def money_row(parent, r, text, var):
            ttk.Label(parent, text=text).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Entry(parent, textvariable=var, width=18).grid(row=r, column=1, sticky="w", pady=2)

        def level_rows(parent, r, xp_var, lv_var, kind):
            """XP field and a level spin box that keep each other in step."""
            ttk.Label(parent, text="Level").grid(row=r, column=0, sticky="w", pady=2)
            sp = ttk.Spinbox(parent, from_=0, to=100000, width=8, textvariable=lv_var,
                             command=lambda: self.career_level_changed(kind))
            sp.grid(row=r, column=1, sticky="w", pady=2)
            sp.bind("<KeyRelease>", lambda e: self.career_level_changed(kind))
            ttk.Label(parent, text="Experience (XP)").grid(row=r + 1, column=0, sticky="w", pady=2)
            en = ttk.Entry(parent, textvariable=xp_var, width=18)
            en.grid(row=r + 1, column=1, sticky="w", pady=2)
            en.bind("<KeyRelease>", lambda e: self.career_xp_changed(kind))
            lbl = ttk.Label(parent, foreground="#666", wraplength=int(330 * S), justify="left")
            lbl.grid(row=r + 2, column=0, columnspan=3, sticky="w")
            return lbl

        money_row(left, 0, "Bank balance", self.c_money)
        self.c_level_lbl = level_rows(left, 1, self.c_xp, self.c_level, "truck")

        ttk.Label(left, text="Skills", style="Head.TLabel").grid(row=4, column=0, sticky="w", pady=(10, 2))
        self.c_skill = {}
        for i, (field, name) in enumerate(career.TRUCK_SKILLS):
            ttk.Label(left, text=name).grid(row=5 + i, column=0, sticky="w")
            v = self.c_skill[field] = tk.StringVar()
            ttk.Spinbox(left, from_=0, to=career.TRUCK_MAX, width=4, textvariable=v,
                        command=self.career_points).grid(row=5 + i, column=1, sticky="w", pady=1)
        ttk.Label(left, text="Hazardous Cargo (ADR classes)").grid(row=10, column=0, sticky="nw", pady=(4, 0))
        adr = ttk.Frame(left)
        adr.grid(row=10, column=1, columnspan=2, sticky="w", pady=(4, 0))
        self.c_adr = []
        for i, (num, name) in enumerate(career.ADR_CLASSES):
            v = tk.BooleanVar()
            self.c_adr.append(v)
            ttk.Checkbutton(adr, text=f"{num} - {name}", variable=v, command=self.career_points
                            ).grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 8))
        self.c_points_lbl = ttk.Label(left, foreground="#666", wraplength=int(440 * S), justify="left")
        self.c_points_lbl.grid(row=11, column=0, columnspan=3, sticky="w", pady=(4, 0))
        row = ttk.Frame(left)
        row.grid(row=12, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Button(row, text="All skills to max", command=self.career_max_skills).pack(side="left")
        ttk.Button(row, text="Undo edits", command=self.fill_career).pack(side="left", padx=6)

        area = ttk.Frame(right)       # the coach box, or a note when the save has no coaches
        area.pack(fill="x")
        self.c_coach_box = box = ttk.LabelFrame(area, text="Coaches DLC", padding=8)
        self.c_bus_level_lbl = level_rows(box, 0, self.c_bus_xp, self.c_bus_level, "bus")
        self.c_coach = {}
        for i, (field, name) in enumerate(career.COACH_SKILLS):
            ttk.Label(box, text=name).grid(row=3 + i, column=0, sticky="w")
            v = self.c_coach[field] = tk.StringVar()
            ttk.Spinbox(box, from_=0, to=career.COACH_MAX, width=4, textvariable=v
                        ).grid(row=3 + i, column=1, sticky="w", pady=1)
        self.c_coach_none = ttk.Label(area, foreground="#666", wraplength=int(380 * S), justify="left")

        ttk.Button(f, text="Apply", style="Big.TButton", command=self.career_apply
                   ).grid(row=2, column=0, sticky="w", pady=10)

        day = ttk.LabelFrame(right, text="Your day", padding=8)
        day.pack(fill="x", pady=(10, 0))
        self.c_day = {}
        self.c_clock = tk.StringVar(value=f"{career.CLOCK_CHOICES[0][0]} ({career.CLOCK_CHOICES[0][1]:02d}:00)")
        self.c_hq = tk.StringVar()
        for i, (key, text, cmd) in enumerate((("rest", "Rest", self.career_rest),
                                              ("police", "Clear police record", self.career_clear_record),
                                              ("clock", "Move clock to", self.career_clock),
                                              ("hq", "Move headquarters to", self.career_hq))):
            r = ttk.Frame(day)
            r.pack(fill="x", pady=(6 if i else 0, 0))
            b = ttk.Button(r, text=text, width=20, command=cmd)
            b.pack(side="left")
            if key == "clock":
                ttk.Combobox(r, textvariable=self.c_clock, state="readonly", width=16,
                             values=[f"{n} ({h:02d}:00)" for n, h in career.CLOCK_CHOICES]
                             ).pack(side="left", padx=6)
            elif key == "hq":
                self.c_hq_box = ttk.Combobox(r, textvariable=self.c_hq, state="readonly", width=22)
                self.c_hq_box.pack(side="left", padx=6)
            lbl = ttk.Label(day, foreground="#666", wraplength=int(320 * S), justify="left")
            lbl.pack(anchor="w")
            self.c_day[key] = (b, lbl)

        fx = ttk.LabelFrame(f, text="Quick fixes", padding=8)   # under Apply: the right column is full
        fx.grid(row=3, column=0, sticky="nw")
        jb = ttk.LabelFrame(f, text="Current job", padding=8)
        jb.grid(row=4, column=0, sticky="nw", pady=(8, 0))
        self.c_job_lbl = ttk.Label(jb, wraplength=int(440 * S), justify="left")
        self.c_job_lbl.pack(anchor="w")
        r = ttk.Frame(jb)
        r.pack(anchor="w", pady=(6, 0))
        self.c_job_cancel = ttk.Button(r, text="Cancel the job (no fee)", command=self.career_cancel_job)
        self.c_job_cancel.pack(side="left")
        self.c_job_deadline = ttk.Button(r, text="Remove the deadline", command=self.career_job_deadline)
        self.c_job_deadline.pack(side="left", padx=(6, 0))
        self.c_job_note = ttk.Label(jb, foreground="#666", wraplength=int(440 * S), justify="left")
        self.c_job_note.pack(anchor="w", pady=(4, 0))
        self.c_fix = {}
        for key, text, cmd in (("loans", "Pay off all loans", self.career_pay_loans),
                               ("fuel", "Refuel all your vehicles", self.career_refuel),
                               ("cargo", "Clear cargo damage", self.career_clear_cargo),
                               ("screens", "Unlock earned game screens", self.career_unlock_screens),
                               ("travel", "Free quick travel on load", self.career_quick_travel)):
            r = ttk.Frame(fx)
            r.pack(fill="x", pady=2)
            b = ttk.Button(r, text=text, width=26, command=cmd)
            b.pack(side="left")
            lbl = ttk.Label(r, foreground="#666")
            lbl.pack(side="left", padx=8)
            self.c_fix[key] = (b, lbl)
            if key == "fuel":   # how full: Full, or 150% (tested in game by another editor)
                self.c_fuel = tk.StringVar(value=career.FUEL_LEVELS[0][0])
                cb = ttk.Combobox(r, textvariable=self.c_fuel, state="readonly", width=18,
                                  values=[n for n, _ in career.FUEL_LEVELS])
                cb.pack(side="left", padx=(6, 0), before=lbl)
                cb.bind("<<ComboboxSelected>>", lambda e: self._career_fuel_status())
        ttk.Label(fx, foreground="#666", wraplength=int(440 * S), justify="left", text=(
            "Loans: in Charge mode what is still owed comes off your bank balance. Fuel and cargo "
            "are free in both modes. Game screens: the game keeps a screen greyed out (Skills, Truck "
            "Manager...) until you earn it while playing; a level, truck, trailer, driver or agency "
            "added by an editor doesn't count. Write save always unlocks the ones you've earned; "
            "this button is for a save with nothing else to change. Quick travel: when the save "
            "loads, the game shows its own quick travel map for your truck (and coach), and you "
            "pick any city you've visited, free.")).pack(anchor="w", pady=(4, 0))
        return outer

    def _career_num(self, var, what, top=10 ** 15):
        """The whole number typed in a field ('1,000,000' is fine); ValueError names the field."""
        text = var.get().replace(",", "").replace(" ", "").replace("_", "")
        try:
            v = int(text)
        except ValueError:
            raise ValueError(f"{what}: '{var.get()}' is not a whole number") from None
        if not 0 <= v <= top:
            raise ValueError(f"{what}: must be 0 to {top:,}")
        return v

    def _career_vars(self, kind):
        return ((self.c_xp, self.c_level, self.c_level_lbl) if kind == "truck"
                else (self.c_bus_xp, self.c_bus_level, self.c_bus_level_lbl))

    def career_level_text(self, kind, xp):
        t = career.level_table(self.save.game, kind)
        if not t:
            return ""
        lv, into, need = career.level_of(xp, t)
        return f"Level {lv} - {career.rank_name(lv, t)}   ({into:,} of {need:,} XP to level {lv + 1})"

    def career_level_changed(self, kind):
        xp_var, lv_var, lbl = self._career_vars(kind)
        t = career.level_table(self.save.game, kind)
        try:
            lv = self._career_num(lv_var, "Level", 100000)
        except ValueError:
            return
        xp_var.set(f"{career.xp_for_level(lv, t):,}")
        lbl.configure(text=self.career_level_text(kind, career.xp_for_level(lv, t)))

    def career_xp_changed(self, kind):
        xp_var, lv_var, lbl = self._career_vars(kind)
        try:
            xp = self._career_num(xp_var, "XP", 2 * 10 ** 9)
        except ValueError:
            lbl.configure(text="(type a whole number)")
            return
        t = career.level_table(self.save.game, kind)
        lv_var.set(str(career.level_of(xp, t)[0]))
        lbl.configure(text=self.career_level_text(kind, xp))

    def career_points(self):
        n = sum(int(v.get() or 0) if v.get().isdigit() else 0 for v in self.c_skill.values())
        n += sum(v.get() for v in self.c_adr)
        try:
            lv = int(self.c_level.get())
        except ValueError:
            lv = 0
        self.c_points_lbl.configure(text=f"Skill points in use: {n} of the 36 the skills can take "
                                         f"(the game gives one per level; level {lv}). "
                                         "Write save also unlocks the game's Skills screen, which the game "
                                         "otherwise opens only at your first level-up in the game.")

    def career_max_skills(self):
        for v in self.c_skill.values():
            v.set(str(career.TRUCK_MAX))
        for v in self.c_adr:
            v.set(True)
        if career.has_coach(self.save):
            for v in self.c_coach.values():
                v.set(str(career.COACH_MAX))
        self.career_points()

    def fill_career(self):
        """Show the save's values (also: Undo edits)."""
        s = self.save
        c = career.career(s)
        self.c_money.set(f"{c['money']:,}")
        self.c_xp.set(f"{c['xp']:,}")
        self.career_xp_changed("truck")
        for field, v in c["skills"].items():
            self.c_skill[field].set(str(v))
        for i, v in enumerate(self.c_adr):
            v.set(bool(c["adr"] >> i & 1))
        coach = c["bus_xp"] is not None
        if coach:
            self.c_bus_xp.set(f"{c['bus_xp']:,}")
            self.career_xp_changed("bus")
            for field, v in c["coach"].items():
                self.c_coach[field].set(str(v))
            self.c_coach_none.pack_forget()
            self.c_coach_box.pack(fill="x")
        else:
            self.c_coach_box.pack_forget()
            self.c_coach_none.configure(text=(
                "Coach level and skills: ETS2 only, in saves from game 1.62 on (Coaches DLC)."))
            self.c_coach_none.pack(anchor="w")
        self.career_points()
        g = s.game
        owed = bank.owed(s)
        n_loans = len(s.bank.get_array("loans"))
        self._career_fix("loans", f"{n_loans} loan(s), {money(g, owed)} still owed" if n_loans else "No loans")
        self._career_fuel_status()
        why = career.quick_travel_problem(s)
        if why:
            self._career_fix("travel", why)
            self.c_fix["travel"][0].state(["disabled"])
        else:
            self._career_fix("travel", "All set: the game offers it when the save loads"
                             if career.quick_travel_set(s) else "Pick a city on the game's map")
        n = len(career.damaged_cargo(s))
        self._career_fix("cargo", f"{n} trailer(s) with damaged cargo" if n else "No cargo damage")
        self._career_job()
        lk = career.locked_earned(s)
        self._career_fix("screens", "Still greyed out in the game: " + ", ".join(lk) if lk
                         else "No earned screen locked")
        # Your day
        m = career.tired_minutes(s)
        self._career_day("rest", f"Driving since your last sleep: {m // 60} h {m % 60:02d} min", bool(m),
                         "Rested (no driving since the last sleep)")
        n, fines = career.offences(s)
        self._career_day("police", f"{n} offence(s) on your record (fines paid: {money(g, fines)}). "
                                   "Your bank is not changed.", bool(n), "Clean record")
        day, wd, hm = career.clock(s)
        job = "   On a job: moving the clock can make it late!" if career.on_job(s) else ""
        self._career_day("clock", f"Now: day {day}, {wd} {hm}. The clock only moves forward.{job}", True, "")
        self.c_day["clock"][1].configure(foreground="#b00020" if job else "#666")
        ch = career.hq_choices(s)
        free = sorted((c for c, why in ch.items() if not why), key=lambda c: fleet.name_key(city_name(g, c)))
        self.c_hq_cities = {city_name(g, c): c for c in free}
        self.c_hq_box.configure(values=list(self.c_hq_cities))
        if self.c_hq.get() not in self.c_hq_cities:
            self.c_hq.set(next(iter(self.c_hq_cities), ""))
        blocked = len(ch) - len(free)
        hq = s.player.get("hq_city")
        self._career_day("hq", f"Now: {city_name(g, hq) if hq else '-'}. Your seat and your truck move "
                               "with it, into an empty slot there."
                         + (f" {blocked} garage(s) have no empty slot." if blocked else ""),
                         bool(free), f"Now: {city_name(g, hq) if hq else '-'}. No other garage of yours "
                                     "has an empty slot (no truck, no driver).")

    def _career_day(self, key, text, active, done_text):
        b, lbl = self.c_day[key]
        lbl.configure(text=text if active else done_text, foreground="#666" if active else "#1a7f37")
        b.state(["!disabled"] if active else ["disabled"])

    def career_rest(self):
        if career.rest(self.save):
            self.state["changes"].append("rested")
            self.refresh_all()
            messagebox.showinfo(APP, "Rested, as after a sleep.\n\nPress Write save to keep it.")

    def career_clear_record(self):
        n = career.clear_record(self.save)
        if n:
            self.state["changes"].append(f"police record cleared ({n} offence(s))")
            self.refresh_all()
            messagebox.showinfo(APP, f"Cleared {n} offence(s) from your record.\n\nPress Write save to keep it.")

    def career_clock(self):
        name = self.c_clock.get().split(" (")[0]
        hour = dict(career.CLOCK_CHOICES)[name]
        if career.on_job(self.save) and not messagebox.askyesno(
                APP, "You are on a job. Moving the clock forward uses up its time and can make it "
                     "late.\n\nMove the clock anyway?"):
            return
        skipped = career.skip_to(self.save, hour)
        day, wd, hm = career.clock(self.save)
        self.state["changes"].append(f"clock -> day {day}, {wd} {hm}")
        self.refresh_all()
        messagebox.showinfo(APP, f"The clock moved {skipped // 60} h {skipped % 60:02d} min forward, to "
                                 f"day {day}, {wd} {hm}.\n\nPress Write save to keep it.")

    def career_hq(self):
        label = self.c_hq.get()
        city = getattr(self, "c_hq_cities", {}).get(label)
        if not city:
            return
        try:
            career.set_hq(self.save, city)
        except ValueError as e:
            messagebox.showwarning(APP, f"Can't move the headquarters: {e}.")
            return
        self.state["changes"].append(f"headquarters -> {label}")
        self.refresh_all()
        messagebox.showinfo(APP, f"Your headquarters is now {label}; your seat and your truck "
                                 "moved there.\n\nPress Write save to keep it.")

    def _career_fix(self, key, text):
        b, lbl = self.c_fix[key]
        done = text.startswith(("No ", "All "))
        lbl.configure(text=text, foreground="#1a7f37" if done else "#666")
        b.state(["disabled"] if done else ["!disabled"])

    def career_apply(self):
        s = self.save
        try:
            new = {"money": self._career_num(self.c_money, "Bank balance"),
                   "xp": self._career_num(self.c_xp, "XP", 2 * 10 ** 9),
                   "skills": {f: self._career_num(v, n, career.TRUCK_MAX)
                              for (f, n), v in zip(career.TRUCK_SKILLS, self.c_skill.values())},
                   "adr": sum(1 << i for i, v in enumerate(self.c_adr) if v.get())}
            if career.has_coach(s):
                new["bus_xp"] = self._career_num(self.c_bus_xp, "Coach XP", 2 * 10 ** 9)
                new["coach"] = {f: self._career_num(v, n, career.COACH_MAX)
                                for (f, n), v in zip(career.COACH_SKILLS, self.c_coach.values())}
        except ValueError as e:
            messagebox.showwarning(APP, str(e))
            return
        changes = career.apply(s, new)
        if not changes:
            messagebox.showinfo(APP, "Nothing changed.")
            return
        self.state["changes"].append("career: " + ", ".join(changes))
        self.refresh_all()
        messagebox.showinfo(APP, "Changed:\n  " + "\n  ".join(changes) + "\n\nPress Write save to keep it.")

    def career_pay_loans(self):
        s, charge = self.save, self.charge.get()
        owed = bank.owed(s)
        how = (f"{money(s.game, owed)} comes off your bank balance (Charge mode)." if charge
               else "Free mode: the loans are removed and your bank balance stays as it is.")
        if not messagebox.askyesno(APP, f"Pay off all loans?\n\n{how}"):
            return
        try:
            n, owed = career.pay_off_loans(s, charge)
        except ValueError as e:
            messagebox.showwarning(APP, f"Can't pay off the loans: {e}.")
            return
        self.state["changes"].append(f"{n} loan(s) paid off" + (f" ({money(s.game, owed)})" if charge else ""))
        self.refresh_all()
        messagebox.showinfo(APP, f"{n} loan(s) paid off.\n\nPress Write save to keep it.")

    def _fuel_level(self):
        return dict(career.FUEL_LEVELS).get(self.c_fuel.get(), 1.0)

    def _career_fuel_status(self):
        lv = self._fuel_level()
        n = len(career.needs_fuel(self.save, lv))
        to = "full" if lv == 1.0 else f"at {lv:.0%}"
        self._career_fix("fuel", f"{n} vehicle(s) not {to}" if n else f"All tanks {to}")

    def career_refuel(self):
        lv = self._fuel_level()
        n = career.refuel(self.save, lv)
        to = "full" if lv == 1.0 else f"{lv:.0%}"
        self.state["changes"].append(f"{n} vehicle(s) refuelled to {to}")
        self.refresh_all()
        messagebox.showinfo(APP, f"Filled the tanks of {n} vehicle(s) to {to}.\n\nPress Write save to keep it.")

    def career_unlock_screens(self):
        labels = career.unlock_earned_screens(self.save)
        if labels:
            self.state["changes"].append("game screens unlocked: " + ", ".join(labels))
            self.refresh_all()
            messagebox.showinfo(APP, "Unlocked in the game: " + ", ".join(labels)
                                + ".\n\nPress Write save to keep it.")

    def _career_job(self):
        s = self.save
        job = career.current_job(s)
        on = ["!disabled"] if job is not None else ["disabled"]
        self.c_job_cancel.state(on)
        self.c_job_deadline.state(on)
        if job is None:
            other = (s.player.get("current_car_job") or "null") != "null"
            self.c_job_lbl.configure(text="A car job (ATS): not handled here." if other else "You're not on a job.")
            self.c_job_note.configure(text="")
            return
        j = career.job_summary(s, job)
        left = ("no deadline" if j["left"] is None else
                f"{j['left'] // 60} h {j['left'] % 60:02d} min left" if j["left"] > 0 else "late")
        dist = f"{j['km']:,} km" if s.game == "ETS2" else f"{round(j['km'] * 0.621371):,} mi"
        self.c_job_lbl.configure(text=f"{career.JOB_KINDS[j['kind']]}: {j['cargo']}\n"
                                      f"From {j['from']} to {j['to']}, {dist}, {left}")
        if j["left"] is None:
            self.c_job_deadline.state(["disabled"])
        self.c_job_note.configure(text=(
            "Cancel: the job and the company trailer are removed, your truck stays where it is "
            "(tested in game by Leon Larsson's truck-save-editor)." if j["kind"] == "freight" else
            "Cancel: the game itself cancels it when the save loads (\"Game change detected\", no "
            "penalty) and shows its free quick travel map, where you pick a city."))

    def career_cancel_job(self):
        if not messagebox.askyesno(APP, "Cancel the job you're on? There's no fee.\n\n"
                                   "Nothing changes until you press Write save."):
            return
        try:
            how = career.cancel_job(self.save)
        except ValueError as e:
            return messagebox.showwarning(APP, str(e))
        self.state["changes"].append("current job cancelled" + (" (by the game's quick travel)"
                                                                 if how == "quick travel" else ""))
        self.refresh_all()
        if how == "quick travel":
            messagebox.showinfo(APP, "Press Write save, then load the save in the game. It will say "
                                "\"Game change detected\", cancel the job without penalty and show "
                                "its quick travel map: pick any city you've visited, free.")
        else:
            messagebox.showinfo(APP, "Job cancelled: the company trailer is gone, your truck stays "
                                "where it is.\n\nPress Write save to keep it.")

    def career_job_deadline(self):
        try:
            career.remove_deadline(self.save)
        except ValueError as e:
            return messagebox.showwarning(APP, str(e))
        self.state["changes"].append("deadline of the current job removed")
        self.refresh_all()
        messagebox.showinfo(APP, "The job has no deadline now, like an external contract.\n\n"
                            "Press Write save to keep it.")

    def career_quick_travel(self):
        try:
            career.schedule_quick_travel(self.save)
        except ValueError as e:
            return messagebox.showwarning(APP, str(e))
        self.state["changes"].append("free quick travel when the save loads")
        self.refresh_all()
        messagebox.showinfo(APP, "Done. Press Write save, then load the save in the game.\n\n"
                            "The game will say \"Game change detected\", move your vehicles to a "
                            "safe place and show its quick travel map (once for your truck, once "
                            "for a coach if you have one). Pick any city you've visited; it's free.")

    def career_clear_cargo(self):
        n = career.clear_cargo_damage(self.save)
        self.state["changes"].append(f"cargo damage cleared on {n} trailer(s)")
        self.refresh_all()
        messagebox.showinfo(APP, f"Cleared the cargo damage on {n} trailer(s).\n\nPress Write save to keep it.")

    # ------------------------------------------------------------ planning
    def _int(self, var, default):
        try:
            v = int(var.get())
            return v if v > 0 else default
        except (tk.TclError, ValueError):
            return default

    def plan_trucks(self):
        sel = self.picked_units(self.truck_tv)  # a group row: any of its (identical) trucks
        if not sel or not self.ticked:
            return None
        count, per = self.count_choice(self.truck_mode, self.truck_count, self.truck_per)
        return self.with_drivers(fleet.plan_trucks(self.save, sel[0], self.ticked_list(), count,
                                                   self.truck_buy.get(), per_garage=per))

    def count_choices(self, f, mode, count, per):
        """'How many' for trucks: in total (spread over the garages), per garage, or fill."""
        for value, text, var, top in (("count", "This many in total:", count, 100000),
                                      ("per", "This many per garage:", per, 5)):
            row = ttk.Frame(f)
            row.pack(anchor="w")
            ttk.Radiobutton(row, text=text, value=value, variable=mode, width=22,
                            command=self.update_previews).pack(side="left")
            sp = ttk.Spinbox(row, from_=1, to=top, width=7, textvariable=var,
                             command=lambda m=mode, v=value: (m.set(v), self.update_previews()))
            sp.pack(side="left", padx=4)
            sp.bind("<KeyRelease>", lambda e, m=mode, v=value: (m.set(v), self.update_previews()))
            hint = ("spread over the ticked garages (5 = one each in 5 garages)" if value == "count"
                    else "each ticked garage gets this many (a large garage holds 5)")
            ttk.Label(row, text=hint, foreground="#666").pack(side="left", padx=6)
        ttk.Radiobutton(f, text="Fill every free slot in the ticked garages", value="fill",
                        variable=mode, command=self.update_previews).pack(anchor="w")

    def count_choice(self, mode, count, per):
        """(count, per_garage) for fleet.plan_trucks from the 'How many' choice."""
        m = mode.get()
        if m == "fill":
            return None, None
        if m == "per":
            return None, max(1, min(5, self._int(per, 1)))
        return self._int(count, 1), None

    def on_one_of_each(self):
        """Tick: highlight one trailer of every configuration you own (the set to copy)."""
        tv = self.trailer_tv
        if self.trailer_each.get():
            kinds = fleet.one_of_each(self.save, self.save.templates("trailer"))
            self._each_units = [t.unit for t, _ in kinds]
            self.select_units(tv, [u for u in self._each_units if tv.exists(u)])
            self._each_rows = set(tv.selection())
            if self._each_rows:
                tv.see(tv.selection()[0])
        self.update_previews()

    def on_trailer_select(self):
        """Picking rows by hand while 'One of each kind' is ticked unticks it."""
        if self.trailer_each.get() and set(self.trailer_tv.selection()) != getattr(self, "_each_rows", set()):
            self.trailer_each.set(False)

    def region_widgets(self, parent):
        """'Also outside the countries the game allows' - one switch shared by every trailer tab."""
        if not hasattr(self, "region_out"):
            self.region_out = tk.BooleanVar(value=False)
        ttk.Checkbutton(parent, variable=self.region_out, command=self.on_region_out,
                        text="Also put trailer sets in garages outside the countries the game allows them in"
                        ).pack(anchor="w", pady=(6, 0))

    def on_region_out(self):
        if self.region_out.get() and not messagebox.askyesno(
                APP, "Some trailer sets are only allowed in certain countries (an HCT set: Finland and "
                     "Sweden; many doubles: a few countries).\n\nPlaced outside them they work fine on the road, "
                     "but the game won't let you change their parts or paint in that garage "
                     "(\"cannot be purchased in the current garage\"). This app's Swap parts tab still can.\n\n"
                     "Put them there anyway?"):
            self.region_out.set(False)
        self.update_previews()

    def trailer_set(self):
        """The highlighted trailers, in list order."""
        return self.picked_units(self.trailer_tv)

    def plan_trailers(self):
        sel = self.trailer_set()
        if not sel or not self.ticked:
            return None
        return fleet.plan_trailers(self.save, sel if len(sel) > 1 else sel[0], self.ticked_list(),
                                   self._int(self.trailer_per, 1), self.trailer_buy.get(),
                                   outside_region=self.region_out.get())

    def describe(self, order, what):
        g = self.save.game
        if order.kind in fleet.MOTOR_LISTS:
            src = order.source or self.save
            names = ", ".join(f"{fleet.truck_name(src, u)} ({money(g, p)})" for u, p in order.items)
            lines = [f"{order.count} {what if order.count != 1 else order.kind}: {names}"
                     + (f" - {len(order.placements)} of each" if len(order.placements) > 1 else "")
                     + f" - value {money(g, order.total)}",
                     f"They join your {what}; in the game they wait at the "
                     f"{'coach' if order.kind == 'bus' else 'car'} garage until you pick one."]
            return "\n".join(lines + self.money_lines(order))
        if order.kind == "truck":
            per = Counter(n for n, _ in order.placements)
        else:
            per = Counter({n: c * len(order.items) for n, c in Counter(order.placements).items()})
        if len(order.items) > 1:
            n = len(order.items)
            lines = [f"{order.count} {what}: a set of {n} different trailers ({money(g, order.set_price)} "
                     f"a set) x {len(order.placements)} - value {money(g, order.total)}"]
        else:
            lines = [f"{order.count} {what} at {money(g, order.unit_price)} each - "
                     f"value {money(g, order.total)}"]
        parts = []
        for n, c in per.items():
            city = self.garages[n].label
            extra = " (buy)" if n in order.buy else " (upgrade)" if n in order.upgrade else ""
            parts.append(f"{city} +{c}{extra}")
        if parts:
            lines.append(", ".join(parts[:12]) + (f" ... and {len(parts) - 12} more garages" if len(parts) > 12 else ""))
        if order.buy or order.upgrade:
            lines.append(f"Garages bought: {len(order.buy)}, upgraded to large: {len(order.upgrade)}")
        if order.shortfall:
            buy = (self.copy_buy if order.source else self.used_buy if order.used_offer
                   else self.ut_buy if order.used_trailer else self.truck_buy if order.kind == "truck" else self.trailer_buy)
            hint = "" if buy.get() else " Tick more garages or allow buying/upgrading."
            n = order.shortfall
            lines.append(f"{n} {order.kind}{'s' if n != 1 else ''} {'don' if n != 1 else 'doesn'}'t fit "
                         f"in the ticked garages!{hint}")
        for what_, gs in (("Left out", order.region_skipped), ("Placed anyway", order.region_outside)):
            if gs:
                where = Counter(w for _, w in gs)
                names = ", ".join(self.garages[n].label for n, _ in gs[:6]) + (" ..." if len(gs) > 6 else "")
                lines.append(f"{what_}: {len(gs)} garage{'s' if len(gs) != 1 else ''} outside the countries "
                             f"this trailer set is allowed in ({'; '.join(where)}): {names}" +
                             (" - the game won't let you customise it there." if what_ == "Placed anyway" else
                              " - tick 'Also put trailer sets ... outside' to place them anyway."))
        from_defs, unknown = 0, []
        for unit, _ in order.items:
            _, fd, unk = (order.source or self.save).price_detail(unit)
            from_defs += fd
            unknown += unk
        if order.used_offer:
            o = next((x for x in fleet.used_offers(self.save) if x.offer == order.used_offer), None)
            if o and not order.as_new:
                d = f"{round(o.km * 0.621371):,} miles" if g == "ATS" else f"{o.km:,} km"
                lines.append(f"Each copy as it is: {d}, wear {o.wear:.0%}. The offer leaves the market.")
            elif o:
                lines.append(f"Each copy as new: 0 km, no wear, at the new price "
                             f"(used price was {money(g, o.price)}). The offer stays on the market.")
        elif order.used_trailer:
            km, worn = order.used_trailer
            d = f"{round(km * 0.621371):,} miles" if g == "ATS" else f"{km:,} km"
            lines.append(f"Each copy used: {d}, worn-in wear {worn:.1%} (new price "
                         f"{money(g, self.save.price(order.template))}).")
        elif from_defs:
            lines.append(f"(Price from the game's part list: {from_defs} part(s) have no price in the save - "
                         "the game does that for a vehicle bought as-is from a dealer.)")
        if unknown:
            lines.append(f"{len(unknown)} part(s) have no known price and count as {money(g, 0)} (mod parts?)! "
                         f"{', '.join(p.rsplit('/', 2)[-2] + '/' + p.rsplit('/', 1)[-1] for p in unknown[:3])}")
        lines += self.driver_lines(order)
        lines += self.money_lines(order)
        return "\n".join(lines)

    def money_lines(self, order):
        g, s = self.save.game, self.save
        if not self.charge.get():
            return ["Money: Free - your bank balance is not changed."]
        out = []
        if order.garage_cost:
            out.append(f"Garages: {money(g, order.garage_cost)}  "
                       f"({len(order.buy)} x {money(g, fleet.GARAGE_BUY_PRICE + fleet.GARAGE_UPGRADE_PRICE)} "
                       f"to buy as large, {len(order.upgrade)} x {money(g, fleet.GARAGE_UPGRADE_PRICE)} to upgrade)")
        missing = fleet.shortfall_money(s, order)
        loans = self.loans_for(order)
        borrowed = sum(o[0] for o in loans or [])
        out.append(f"Total to pay: {money(g, order.grand_total)}     Bank now {money(g, s.money)}"
                   f"  ->  after {money(g, s.money + borrowed - order.grand_total)}")
        if loans:
            out.append(f"Bank loan: {bank.describe(loans, lambda n: money(g, n))}"
                       f" = {money(g, borrowed)} borrowed"
                       + ("" if bank.is_open(s) else " (the bank is unlocked too)"))
        elif missing:
            room = bank.loan_room(s)
            if self.use_loan.get():
                why = (f"the bank only lends {money(g, room)} more" if room else
                       "the bank won't lend more (loan limit reached)")
                out.append(f"Not enough money - {money(g, missing)} short, and {why}! Buy fewer, or switch to Free.")
            else:
                out.append(f"Not enough money - {money(g, missing)} short! Buy fewer, tick 'Take bank loans', "
                           "or switch to Free.")
        return out

    def loans_for(self, order):
        """The loans that would cover this order (Charge mode, loans ticked), else None."""
        if not (self.charge.get() and self.use_loan.get()):
            return None
        missing = fleet.shortfall_money(self.save, order)
        return bank.plan_loans(self.save, missing) if missing else None

    def on_money_mode(self):
        self.state["charge"] = self.charge.get()
        self.state["loan"] = self.use_loan.get()
        self.update_previews()

    def update_previews(self):
        if not hasattr(self, "ut_preview"):
            return
        self.update_money_widgets()
        if hasattr(self, "driver_preview"):
            self.update_driver_status()
            self.fill_hired()
            order = self.plan_drivers()
            self.driver_preview.configure(text=self.describe_drivers(order) if order else
                                          "Tick one or more garages on the left.")
        if hasattr(self, "sw_preview"):
            self.update_swap()
        if hasattr(self, "motor_preview"):
            self.update_motor()
        if hasattr(self, "repair_preview"):
            order = self.plan_repair()
            self.repair_preview.configure(text=self.describe_repair(order) if order else "")
        if hasattr(self, "sell_preview"):
            order = self.plan_sell()
            self.sell_preview.configure(text=self.describe_sell(order) if order else
                                        f"Highlight the {self.sell_word()} to sell above.")
        if hasattr(self, "copy_preview"):
            if self.copy_src is None:
                self.copy_preview.configure(text="Load the save to copy from (step 1).")
            elif not self.ticked:
                self.copy_preview.configure(text="Tick one or more garages on the left.")
            else:
                order = self.plan_copy()
                what = "trucks" if self.copy_kind.get() == "truck" else "trailers"
                if order is None:
                    self.copy_preview.configure(text=f"Pick the {what[:-1]} to copy above.")
                elif not order.count:
                    self.copy_preview.configure(text="Nothing fits in the ticked garages. Allow buying/upgrading "
                                                     "garages, or tick others.")
                else:
                    self.copy_preview.configure(text="\n".join([self.describe(order, what)]
                                                               + self.copy_mod_lines(order)))
        for plan, lbl, what in ((self.plan_trucks, self.truck_preview, "trucks"),
                                (self.plan_used, self.used_preview, "used trucks"),
                                (self.plan_trailers, self.trailer_preview, "trailers"),
                                (self.plan_used_trailers, self.ut_preview, "used trailers")):
            if not self.ticked:
                lbl.configure(text="Tick one or more garages on the left.")
                continue
            order = plan()
            if order is None:
                lbl.configure(text=f"Pick the {what[:-1]} to buy above." if what.startswith("used")
                              else f"Pick the {what[:-1]} to copy above.")
            elif not order.count:
                lbl.configure(text="Nothing fits in the ticked garages."
                              + (" Tick owned garages, or allow buying." if what.endswith("trailers")
                                 else " Allow buying/upgrading garages, or tick others."))
            else:
                lbl.configure(text="\n".join([self.describe(order, what)] + self.copy_mod_lines(order)))

    # ------------------------------------------------------------ actions
    @contextlib.contextmanager
    def busy(self, text):
        """Busy cursor + a message in the bottom bar while a long action runs (big saves)."""
        old = self.changes_lbl.cget("text"), self.changes_lbl.cget("foreground")
        self.changes_lbl.configure(text=text + "  please wait", foreground="#1a5fb4")
        self.app.configure(cursor="watch")
        self.app.update_idletasks()
        try:
            yield
        finally:
            self.app.configure(cursor="")
            self.changes_lbl.configure(text=old[0], foreground=old[1])
    def _apply(self, order, label):
        if order is None or not order.count:
            messagebox.showinfo(APP, "Nothing to add - check the preview text.")
            return
        msg = self.describe(order, label)
        charge = self.charge.get()
        loans = self.loans_for(order)
        if charge and fleet.shortfall_money(self.save, order) and not loans:
            messagebox.showwarning(APP, f"You can't pay for these {label}.\n\n{msg}")
            return
        switch_on = self.ask_mods(order)
        if switch_on is None:
            return
        if not messagebox.askyesno(APP, f"Add these {label}?\n\n{msg}\n\n"
                                        "(Nothing is written to the save until you press Write save.)"):
            return
        if loans:
            got = bank.take_loans(self.save, loans)
            self.state["changes"].append(f"loan {money(self.save.game, got)}")
        # name it first: buying a used truck as it is removes the offer (and its truck) from the save
        if order.used_offer:
            name = fleet.truck_name(self.save, order.template)
        elif len(order.items) > 1:
            name = f"{fleet.plural(order.kind)} ({len(order.items)} kinds)"
        else:
            name = (fleet.trailer_name if order.kind == "trailer" else fleet.truck_name)(
                order.source or self.save, order.template)
        if order.source:
            name += " (from another save)"
        if order.used_trailer:
            name = f"used {name} ({order.used_trailer[0]:,} km)"
        if order.used_offer:
            name = f"used {name}" + (" (as new)" if order.as_new else "")
        with self.busy(f"Adding {order.count} {label}..."):
            fleet.apply(self.save, order, self.state["cloner"], charge=charge)
        paid = f" (paid {money(self.save.game, order.grand_total)})" if charge else ""
        hired = f" + {len(order.drivers.hires)} drivers" if order.drivers and order.drivers.hires else ""
        self.state["changes"].append(f"+{order.count} {name}{hired}{paid}")
        if switch_on:
            mods.queue(self.save, switch_on)
            self.state["changes"].append("switch on mod(s) for this profile: "
                                         + ", ".join(e.split("|", 1)[-1] for e in switch_on))
            self.__dict__.pop("_mod_needs", None)
        self.refresh_all()

    def add_trucks(self):
        self._apply(self.plan_trucks(), "trucks")

    def add_trailers(self):
        self._apply(self.plan_trailers(), "trailers")

    def unlock(self):
        screens, cities = unlocks.unlock_dealers(self.save)
        if not screens and not cities:
            messagebox.showinfo(APP, "Dealers are already unlocked in this save.")
            return
        self.state["changes"].append("dealers unlocked")
        self.refresh_all()
        messagebox.showinfo(APP, f"Unlocked {screens} dealer screen(s) and {cities} dealer cities.\n\n"
                                 "Press Write save to keep it.")

    def unlock_recruit(self):
        if not unlocks.agency_cities(self.save):
            messagebox.showwarning(APP, "The list of recruitment agency cities is missing - run "
                                        "tools\\build_price_table.py.")
            return
        screens, cities = unlocks.unlock_recruitments(self.save)
        if not screens and not cities:
            messagebox.showinfo(APP, "Recruitment agencies are already unlocked in this save.")
            return
        self.state["changes"].append("recruitment agencies unlocked")
        self.refresh_all()
        messagebox.showinfo(APP, f"Unlocked {screens} driver screen(s) and {cities} recruitment agencies.\n\n"
                                 "Press Write save to keep it.")

    def visit_cities(self):
        added = unlocks.visit_all_cities(self.save)
        if not added:
            messagebox.showinfo(APP, "Every city is already visited in this save.")
            return
        self.state["changes"].append("all cities visited")
        self.refresh_all()
        messagebox.showinfo(APP, f"Marked {added} more cities as visited.\n\nPress Write save to keep it.")

    def open_bank(self):
        if not bank.open_bank(self.save):
            messagebox.showinfo(APP, "The bank is already open in this save.")
            return
        self.state["changes"].append("bank opened")
        self.refresh_all()
        messagebox.showinfo(APP, "The bank screen is unlocked, with a loan limit of "
                                 f"{money(self.save.game, bank.loan_limit(self.save))}.\n\nPress Write save to keep it.")

    def write_new(self):
        """Write as a new save: a new slot of this profile, the original slot left as it is."""
        if storage.is_cloud(self.save.slot_dir):
            messagebox.showwarning(APP, "Write as new save doesn't work with Steam Cloud saves.\n\n"
                                        "This profile uses Steam Cloud sync, and the game only lists cloud "
                                        "saves it wrote itself, so a new save made by this app would never "
                                        "show up in the game. Nothing was written.\n\n"
                                        "Write as new save needs a profile with Steam Cloud sync turned "
                                        "off. You can turn it off for this profile in the game: edit the "
                                        "profile, Connectivity, untick \"Steam cloud synchronisation\" "
                                        "(or untick it when creating a new profile). Then close the game, "
                                        "open the save here again and try once more.\n\n"
                                        "With this cloud profile you can still keep the original: make a "
                                        "spare save in the game, close the game, open that spare save here "
                                        "and use the normal Write save button on it (a backup is made first).")
            return
        self.write(new_slot=True)

    def write(self, new_slot=False):
        if not self.state["changes"]:
            messagebox.showinfo(APP, "Nothing to write yet.")
            return
        if storage.game_running(self.save.game) and not self.app.force:
            messagebox.showwarning(APP, f"{storage.GAMES[self.save.game]['title']} is running.\n\n"
                                        "Close the game first, otherwise it overwrites (or ignores) the edit.")
            return
        new = [p for p in fleet.validate(self.save) if p not in self.state["baseline"]]
        if new:
            messagebox.showerror(APP, "The edit failed its checks - nothing was written:\n\n- "
                                 + "\n- ".join(new[:12]))
            return
        try:
            if new_slot:
                with self.busy("Writing the edit as a new save..."):
                    out = storage.write_new_slot(self.save) / "game.sii"
                dest = "none needed: the original save is untouched"
            else:
                with self.busy("Writing the save (and a backup of the original)..."):
                    dest = storage.backup(self.save)
                    out = storage.write_save(self.save)
        except (OSError, ValueError) as e:
            messagebox.showerror(APP, f"Writing failed:\n\n{e}")
            return
        done = ", ".join(self.state["changes"])
        self.state["changes"].clear()
        self.__dict__.pop("_mod_needs", None)
        if self.save.game in getattr(self, "_mod_infos", {}):
            self.load_mods()
        self.refresh_all()
        extra = ""
        mw = getattr(self.save, "mods_written", None)
        if isinstance(mw, Exception):
            messagebox.showerror(APP, f"The save is written, but switching the mods on in profile.sii "
                                      f"failed:\n\n{mw}\n\nSwitch them on in the game's Mod Manager.")
        elif mw:
            added, pbak = mw
            if added:
                extra = (f"\n\nMods switched on for this profile (top of its mod list): "
                         + ", ".join(e.split("|", 1)[-1] for e in added)
                         + f"\nBackup of profile.sii: {pbak}")
        sc = getattr(self.save, "screens_unlocked", None)
        if sc:
            extra += "\n\nGame screens unlocked (earned, but the game still had them greyed out): " + ", ".join(sc)
        if new_slot:
            extra += (f"\n\nNew save: \"{storage.save_name(self.save)}\" (slot {self.save.slot_dir.name}). "
                      "From now on Write save writes to this new save.")
        messagebox.showinfo(APP, f"Saved: {done}\n\nWritten: {out}\nBackup of the original: {dest}{extra}\n\n"
                                 "Start the game and load this save.")

    def restore(self):
        bks = storage.list_backups(self.save)
        if not bks:
            messagebox.showinfo(APP, "There are no backups of this save slot yet.")
            return
        RestoreDialog(self, bks)

    def do_restore(self, backup):
        if self.app.unsaved() and not messagebox.askyesno(APP, "Discard the changes you haven't written?"):
            return
        if not messagebox.askyesno(APP, f"Put backup {backup.name} back into\n{self.save.slot_dir}?\n\n"
                                        "This replaces the save files there now."):
            return
        storage.restore(backup, self.save.slot_dir)
        self.app.state["changes"] = []
        self.app.load(self.save.slot_dir, self.save.game)

    def other_save(self):
        if self.app.unsaved() and not messagebox.askyesno(APP, "Discard the changes you haven't written?"):
            return
        self.app.state = None
        self.app.show(PickerFrame(self.app))

    # ------------------------------------------------------------ refresh
    def refresh_all(self):
        s = self.save
        pl = s.player
        name = (s.info.get("name") or s.slot_dir.name).replace("@@noname_save_game@@", "Save")
        prof = storage.profile_name_of(s.slot_dir)
        self.title_lbl.configure(text=f"{storage.GAMES[s.game]['title']}  -  "
                                      + (f"{prof}  -  " if prof else "") + name)
        owned = sum(1 for g in s.garages() if g.owned)
        self.info_lbl.configure(text=(
            f"Bank {money(s.game, s.money)}{f' (loans owed {money(s.game, bank.owed(s))})' if bank.owed(s) else ''}     Garages owned {owned}     Trucks {len(pl.get_array('trucks'))}"
            f"     Trailers {len(pl.get_array('trailers'))}     Drivers {len(pl.get_array('drivers'))}"
            + "".join(f"     {k.capitalize()} {len(pl.get_array(k))}" for k in fleet.MOTOR_LISTS.values()
                      if pl.get_array(k)) +
            f"     ({s.slot_dir})"))
        warns = []
        w = s.version_warning()
        if w:
            warns.append(w)
        if self.state["baseline"]:
            warns.append(f"This save already had {len(self.state['baseline'])} oddity(ies) before any change "
                         "- they are left as they are.")
        self.warn_lbl.configure(text="   ".join(warns))
        # Unlocks tab: "already done" when everything is unlocked, else how far along it is
        cities = unlocks.all_cities(s)
        total = len(cities)
        locked = set(s.economy.get_array("screen_access_list")) & set(unlocks.DEALER_SCREENS)
        found = len(set(s.economy.get_array("unlocked_dealers")) & set(cities))
        done = not locked and found >= total
        self.unlock_lbl.configure(
            text="Already unlocked: online dealers open, all dealer cities found." if done else
            f"Online dealers: {'locked' if locked else 'open'}   |   dealer cities found: {found} of {total}",
            foreground="#1a7f37" if done else "")
        self.unlock_btn.state(["disabled"] if done else ["!disabled"])
        agencies = unlocks.agency_cities(s)
        rlocked = set(s.economy.get_array("screen_access_list")) & set(unlocks.RECRUIT_SCREENS)
        rfound = len(set(s.economy.get_array("unlocked_recruitments")) & set(agencies))
        done = bool(agencies) and not rlocked and rfound >= len(agencies)
        self.recruit_lbl.configure(
            text=f"Already unlocked: driver screens open, all {len(agencies)} agencies found." if done else
            f"Driver screens: {'locked' if rlocked else 'open'}   |   agencies found: {rfound} of {len(agencies)}",
            foreground="#1a7f37" if done else "")
        self.recruit_btn.state(["disabled"] if done else ["!disabled"])
        visited = len(set(s.economy.get_array("visited_cities")) & set(cities))
        done = visited >= total
        self.cities_lbl.configure(text=f"Already done: all {total} cities visited." if done else
                                  f"Cities visited: {visited} of {total}", foreground="#1a7f37" if done else "")
        self.cities_btn.state(["disabled"] if done else ["!disabled"])
        done = bank.is_open(s)
        self.bank_lbl.configure(text=(f"Already open   |   loan limit {money(s.game, bank.loan_limit(s))}"
                                      f"   |   owed {money(s.game, bank.owed(s))}") if done else "Bank: locked",
                                foreground="#1a7f37" if done else "")
        self.bank_btn.state(["disabled"] if done else ["!disabled"])
        self.fill_career()
        self.fill_templates(self.truck_tv, "truck")
        self.fill_templates(self.trailer_tv, "trailer")
        for kind, tv in self.sell_tvs.items():
            self.fill_templates(tv, kind)
        self.fill_sell_motor()
        for kind, tv in self.sw_tvs.items():
            self.fill_templates(tv, kind)
        self.fill_used()
        self.fill_used_trailers()
        self.fill_motor()
        self.fill_repair()
        self.fleet_gen = getattr(self, "fleet_gen", 0) + 1
        self.fill_fleet()
        self.fill_garages()
        ch = self.state["changes"]
        self.changes_lbl.configure(text=changes_text(ch), foreground="#b00020" if ch else "")


class DiagnoseDialog(tk.Toplevel):
    """The Diagnose report (diagnose.py) in a window, to copy into a bug report."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Diagnose - for a bug report")
        self.geometry(f"{int(900 * S)}x{int(600 * S)}")
        ttk.Label(self, padding=(10, 8), wraplength=int(860 * S), justify="left", text=(
            "Paste this into your bug report on GitHub. Your Windows user name, Steam account "
            "number and profile names are already taken out.")).pack(anchor="w")
        box = ttk.Frame(self, padding=(10, 0))
        box.pack(fill="both", expand=True)
        txt = tk.Text(box, wrap="none", font=("Consolas", 9))
        sb = ttk.Scrollbar(box, orient="vertical", command=txt.yview)
        hs = ttk.Scrollbar(box, orient="horizontal", command=txt.xview)
        txt.configure(yscrollcommand=sb.set, xscrollcommand=hs.set)
        hs.pack(side="bottom", fill="x")
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        from . import diagnose
        try:
            self.report = diagnose.report()
        except Exception as e:     # say what failed rather than show nothing
            self.report = f"The report itself failed: {e}"
        txt.insert("1.0", self.report)
        txt.configure(state="disabled")
        row = ttk.Frame(self, padding=10)
        row.pack(fill="x")
        self.done_lbl = ttk.Label(row, foreground="#1a7f37")
        ttk.Button(row, text="Copy to clipboard", command=self.copy).pack(side="left")
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")
        self.done_lbl.pack(side="left", padx=10)

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append("```\n" + self.report + "\n```")   # a code block on GitHub
        self.done_lbl.configure(text="Copied. Paste it into your bug report.")


def scroll_area(parent):
    """(outer, inner): put widgets in `inner`; `outer` scrolls it up and down when it's taller than
    the window (scrollbar, or the mouse wheel while the pointer is over it)."""
    outer = ttk.Frame(parent)
    canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0,
                       background=ttk.Style().lookup("TFrame", "background") or None)
    sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    inner = ttk.Frame(canvas)
    win = canvas.create_window(0, 0, window=inner, anchor="nw")

    def fit(_=None):
        canvas.configure(scrollregion=(0, 0, inner.winfo_reqwidth(), inner.winfo_reqheight()))
        canvas.itemconfigure(win, width=max(canvas.winfo_width(), inner.winfo_reqwidth()))
        if inner.winfo_reqheight() <= canvas.winfo_height():
            sb.pack_forget()
        elif not sb.winfo_ismapped():
            sb.pack(side="right", fill="y", before=canvas)

    inner.bind("<Configure>", fit)
    canvas.bind("<Configure>", fit)

    def wheel(e):
        if inner.winfo_reqheight() > canvas.winfo_height():
            canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    def hover(on):
        # the wheel goes to this area only while the pointer is over it (lists elsewhere keep theirs)
        if on:
            outer.bind_all("<MouseWheel>", wheel)
        else:
            outer.unbind_all("<MouseWheel>")
    outer.bind("<Enter>", lambda e: hover(True))
    outer.bind("<Leave>", lambda e: hover(False))
    return outer, inner


def changes_text(ch, limit=400):
    """The bottom bar's line: every change if it fits in about two lines, else the newest ones
    and how many more (the Write save dialog still lists them all)."""
    if not ch:
        return "No unsaved changes."
    full = "; ".join(ch)
    if len(full) <= limit:
        return "Not written yet: " + full
    shown = []
    for c in reversed(ch):                          # newest first
        if len("; ".join(shown + [c])) > limit and shown:
            break
        shown.append(c if len(c) <= limit else c[:limit - 3] + "...")
    more = len(ch) - len(shown)
    return (f"Not written yet ({len(ch)} changes), newest: " + "; ".join(shown)
            + (f"; and {more} more" if more else ""))


def mod_date(info):
    """The Installed column: today's / yesterday's mods say so, older ones show the date."""
    if info is None or not info.installed:
        return ""
    import datetime
    d = datetime.date.fromtimestamp(info.installed)
    days = (datetime.date.today() - d).days
    return "today" if days == 0 else "yesterday" if days == 1 else d.isoformat()


def mod_category(info):
    """The Category column: the manifest's categories, else (in brackets) what the files show."""
    if info is None:
        return ""
    if info.categories and set(info.categories) != {"other"}:
        return ", ".join(info.categories)
    if info.content:
        return f"({mods.GROUP_TITLES.get(info.content, info.content).lower()})"
    g = mods.tag_group(info.tags)
    if g:
        return f"({mods.GROUP_TITLES.get(g, g).lower()}, tag)"
    return ", ".join(info.categories)


class StreetMapDialog(tk.Toplevel):
    """Download the fleet map's offline street maps (streetmaps.py): pick what, see the size,
    then download with a progress bar. Stays open (not modal) while it downloads."""

    BASE_MB = {"ATS": 240, "ETS2": 470}

    def __init__(self, main):
        super().__init__(main)
        from . import streetmaps
        self.sm = streetmaps
        self.main, self.save, self.game = main, main.save, main.save.game
        self.title(f"Offline street map - {self.game}")
        self.transient(main)
        self.resizable(False, False)
        self.plans, self.busy, self.stop, self.closing = None, False, False, False
        self.note, self.prog = "", (0, 1)
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Offline street map for the fleet map", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=int(580 * S), justify="left", foreground="#555", text=(
            "With these downloaded, the fleet map's Street map works without internet: roads and towns "
            "everywhere, and every street with its name around your garage towns. They come from "
            "OpenStreetMap (via Protomaps' daily world map) - only your game's region is downloaded. "
            "Without them, Street map uses OpenStreetMap online.")).pack(anchor="w", pady=(2, 8))
        hv = ttk.Frame(f)
        hv.pack(anchor="w")
        ttk.Label(hv, text="You have:").pack(side="left", anchor="n", padx=(0, 8))
        self.have = ttk.Label(hv, justify="left")
        self.have.pack(side="left")
        box = ttk.LabelFrame(f, text="Download", padding=8)
        box.pack(fill="x", pady=8)
        self.want_base = tk.BooleanVar(value=streetmaps.installed(self.game) is None)
        self.want_detail = tk.BooleanVar(value=True)
        region = "the western and central US" if self.game == "ATS" else "all of Europe"
        ttk.Checkbutton(box, variable=self.want_base, command=self.changed, text=(
            f"Street map: roads and towns of {region} (about {self.BASE_MB[self.game]} MB)")).pack(anchor="w")
        ttk.Checkbutton(box, variable=self.want_detail, command=self.changed,
                        text="Street names around garage towns:").pack(anchor="w", pady=(6, 0))
        sub = ttk.Frame(box, padding=(22, 2, 0, 0))
        sub.pack(anchor="w")
        prof = storage.profile_name_of(self.save.slot_dir) or "this save"
        self.whose = tk.StringVar(value="this")
        for text, val in ((f"{prof}'s garage towns ({len(streetmaps.towns_of(self.save))})", "this"),
                          ("the garage towns of every profile of this game (their newest saves are read)", "all")):
            ttk.Radiobutton(sub, text=text, value=val, variable=self.whose, command=self.changed).pack(anchor="w")
        self.level = tk.StringVar(value="standard")
        for text, val in (("Standard: every street and its name, 16 km around each town", "standard"),
                          ("Full: sharper when zoomed right in, 35 km around each town (about 4x bigger)", "full")):
            ttk.Radiobutton(sub, text=text, value=val, variable=self.level, command=self.changed).pack(
                anchor="w", pady=(4 if val == "standard" else 0, 0))
        self.msg = ttk.Label(f, justify="left", wraplength=int(580 * S))
        self.msg.pack(anchor="w", fill="x")
        self.bar = ttk.Progressbar(f, mode="determinate", maximum=1000)
        self.bar.pack(fill="x", pady=6)
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.close_btn = ttk.Button(row, text="Close", command=self.close)
        self.close_btn.pack(side="right")
        self.go_btn = ttk.Button(row, text="Download", command=self.download, state="disabled")
        self.go_btn.pack(side="right", padx=8)
        self.check_btn = ttk.Button(row, text="Check size", command=self.check)
        self.check_btn.pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.show_have()
        self.changed()

    @staticmethod
    def mb(n):
        return f"{n / 1e6:,.0f} MB"

    def show_have(self):
        base, det = self.sm.installed(self.game), self.sm.installed(self.game, detail=True)
        lines = ["Street map: " + (f"downloaded {base['downloaded']}, {self.mb(base['bytes'])}" if base
                                   else "not downloaded")]
        if det:
            towns = f", {len(det['towns'])} towns" if det.get("towns") else ""
            lines.append(f"Street names: downloaded {det['downloaded']}, {self.mb(det['bytes'])}{towns}")
        else:
            lines.append("Street names: not downloaded")
        self.have.configure(text="\n".join(lines))

    def changed(self):
        self.plans = None
        self.go_btn.configure(state="disabled")
        if not self.busy:
            self.msg.configure(text="Press Check size to see how big the download is (nothing is downloaded yet).")
            self.bar.configure(value=0)

    def run(self, work, done):
        """work() on a thread; done(result, error) back on the window's thread; self.note and
        self.prog shown meanwhile."""
        self.busy = True
        result = {}

        def body():
            try:
                result["value"] = work()
            except BaseException as e:      # shown in the window, never lost
                result["error"] = e

        def poll():
            if thread.is_alive():
                if self.note:
                    self.msg.configure(text=self.note)
                done_b, total = self.prog
                self.bar.configure(value=1000 * done_b / max(total, 1))
                self.after(200, poll)
                return
            self.busy = False
            for b in (self.check_btn, self.close_btn):
                b.configure(state="normal")
            if self.closing:
                self.destroy()
                return
            done(result.get("value"), result.get("error"))

        thread = threading.Thread(target=body, daemon=True)
        thread.start()
        self.after(200, poll)

    def check(self):
        if not (self.want_base.get() or self.want_detail.get()):
            self.msg.configure(text="Tick what to download first.")
            return
        self.check_btn.configure(state="disabled")
        self.go_btn.configure(state="disabled")
        self.note, self.prog = "Reading the map index (a few seconds to a minute)...", (0, 1)
        base, detail, whose, level = self.want_base.get(), self.want_detail.get(), self.whose.get(), self.level.get()

        def work():
            url = self.sm.latest_build()
            plans = []
            if base:
                self.note = "Reading the map index for the street map..."
                plans.append(self.sm.plan_base(self.game, url=url))
            if detail:
                if whose == "this":
                    towns = self.sm.towns_of(self.save)
                else:
                    towns = self.sm.towns_all_profiles(self.game, progress=lambda s: setattr(self, "note", s))
                if not towns:
                    raise ValueError("no owned garages found, so there are no garage towns to get street names for")
                self.note = f"Reading the map index for {len(towns)} garage towns..."
                plans.append(self.sm.plan_detail(self.game, towns, level, url=url))
            return plans

        def done(plans, err):
            if err:
                self.msg.configure(text=f"Couldn't check: {getattr(err, 'reason', err)}\n"
                                        "(The download needs internet; the street map itself won't.)")
                return
            self.plans = plans
            parts = []
            for p in plans:
                parts.append(f"Street names: {self.mb(p.size)} for {len(p.towns)} towns" if p.detail
                             else f"Street map: {self.mb(p.size)}")
            text = "   ".join(parts) + f"\nTotal: {self.mb(sum(p.size for p in plans))}."
            old = self.sm.installed(self.game, detail=True)
            new = next((p for p in plans if p.detail), None)
            if new and old and old.get("towns"):
                lost = set(old["towns"]) - set(new.towns)
                if lost:
                    text += (f"\nThis replaces your street names file, which also covers {len(lost)} town(s) "
                             f"this one won't (e.g. {', '.join(sorted(lost)[:4])}). Pick 'every profile' to keep them.")
            elif new and old:
                text += "\nThis replaces the street names file you have (it may cover other towns too)."
            self.msg.configure(text=text)
            self.go_btn.configure(state="normal")

        self.run(work, done)

    def download(self):
        plans = self.plans
        if not plans:
            return
        for b in (self.check_btn, self.go_btn):
            b.configure(state="disabled")
        self.stop = False
        self.close_btn.configure(text="Stop")
        total = sum(p.size for p in plans)
        self.prog = (0, total)
        self.note = f"Downloading... 0 of {self.mb(total)}"

        def work():
            base = 0
            for p in plans:
                def progress(d, t, base=base):
                    self.prog = (base + d, total)
                    self.note = f"Downloading... {self.mb(base + d)} of {self.mb(total)}"
                self.sm.download(p, progress=progress, cancel=lambda: self.stop)
                base += p.size

        def done(_, err):
            self.close_btn.configure(text="Close")
            self.plans = None
            self.show_have()
            if isinstance(err, self.sm.Cancelled):
                self.msg.configure(text="Stopped. A file not finished was not saved; your old one is kept.")
                self.bar.configure(value=0)
            elif err:
                self.msg.configure(text=f"The download failed: {getattr(err, 'reason', err)}\n"
                                        "Files not finished were not saved. Try again later.")
            else:
                self.bar.configure(value=1000)
                self.msg.configure(text="Done. Open the fleet map again (Open fleet map) to use it.")

        self.run(work, done)

    def close(self):
        if self.busy:
            if self.close_btn.cget("text") == "Stop":
                self.stop = True
                self.note = "Stopping..."
                return
            self.closing = True        # still checking: close when that's done
            self.note = "Closing when the check is done..."
            return
        self.destroy()


class PickDialog(tk.Toplevel):
    """Pick one line from a list. result: its index, or None."""

    def __init__(self, main, title, text, lines):
        super().__init__(main)
        self.result = None
        self.title(title)
        self.transient(main)
        ttk.Label(self, text=text, padding=10).pack(anchor="w")
        self.lb = tk.Listbox(self, height=min(14, max(4, len(lines))), width=60)
        for ln in lines:
            self.lb.insert("end", ln)
        self.lb.pack(padx=10, fill="both", expand=True)
        self.lb.selection_set(0)
        self.lb.bind("<Double-1>", lambda e: self.go())
        row = ttk.Frame(self, padding=10)
        row.pack(fill="x")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(row, text="OK", command=self.go).pack(side="right", padx=8)
        self.grab_set()
        self.wait_window()

    def go(self):
        sel = self.lb.curselection()
        self.result = sel[0] if sel else None
        self.destroy()


class ProfileListDialog(tk.Toplevel):
    """Copy a mod list: pick the profile, then Replace or Add. result: (Profile, how) or None."""

    def __init__(self, main, profiles):
        super().__init__(main)
        self.result = None
        self.profiles = profiles
        self.title("Copy the mod list from another profile")
        self.transient(main)
        ttk.Label(self, text="Take the mod list of:", padding=10).pack(anchor="w")
        self.lb = tk.Listbox(self, height=min(12, max(4, len(profiles))), width=60)
        for pr in profiles:
            n = len(mods.active_mods(pr.folder, main.save.tool))
            self.lb.insert("end", f"{pr.name}   ({n} mods on{', Steam Cloud' if pr.cloud else ''})")
        self.lb.pack(padx=10, fill="both", expand=True)
        self.lb.selection_set(0)
        ttk.Label(self, padding=(10, 6), foreground="#555", wraplength=int(520 * S), justify="left", text=(
            "Replace: this profile gets exactly that list (same order).\nAdd the missing ones: its mods that "
            "aren't on here go to the top, in its order; yours stay as they are.\nMods not installed on this "
            "PC are skipped. Nothing changes until you press Save mod list.")).pack(anchor="w")
        row = ttk.Frame(self, padding=10)
        row.pack(fill="x")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(row, text="Add the missing ones", command=lambda: self.go("add")).pack(side="right", padx=8)
        ttk.Button(row, text="Replace this list", command=lambda: self.go("replace")).pack(side="right")
        self.grab_set()
        self.wait_window()

    def go(self, how):
        sel = self.lb.curselection()
        if sel:
            self.result = (self.profiles[sel[0]], how)
        self.destroy()


class ModDialog(tk.Toplevel):
    """Copy from save: the copies need mods. result: "enable", "copy" or None (cancel)."""

    def __init__(self, main, lines, can_enable, missing, same_save=False):
        super().__init__(main)
        self.result = None
        self.title("These vehicles use mods")
        self.transient(main)
        self.resizable(False, False)
        box = ttk.Frame(self, padding=16)
        box.pack(fill="both", expand=True)
        head = ("⚠  This vehicle has parts from a mod that is no longer switched on" if same_save
                else "⚠  The copies use parts from mods")
        ttk.Label(box, text=head, style="Head.TLabel").pack(anchor="w")
        ttk.Label(box, text="\n".join(lines), justify="left", wraplength=int(600 * S)).pack(anchor="w", pady=(8, 8))
        hints = []
        if can_enable:
            hints.append("Switch on and copy: the mods are added at the top of this profile's mod list "
                         "(profile.sii is backed up first) when you press Write save.")
        if same_save:
            hints.append("Copy without them: your choice - in the game's truck shop those parts show as "
                         "\"Missing MOD\" and are refunded (a mod paint job goes back to a plain one).")
        else:
            hints.append("Copy without them: your choice - the game may show the copies broken or drop them.")
        if missing:
            hints.append("Some parts are in no mod on this PC: install that mod first, or the game can't show them.")
        ttk.Label(box, text="\n".join(hints), foreground="#555", justify="left",
                  wraplength=int(600 * S)).pack(anchor="w")
        row = ttk.Frame(self, padding=(16, 0, 16, 14))
        row.pack(fill="x")
        cancel = ttk.Button(row, text="Cancel - change nothing", command=self.destroy)
        cancel.pack(side="right")
        ttk.Button(row, text="Copy without them", command=lambda: self.pick("copy")).pack(side="right", padx=8)
        first = cancel
        if can_enable:
            first = ttk.Button(row, text="Switch them back on and copy" if same_save else "Switch them on and copy",
                               command=lambda: self.pick("enable"))
            first.pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        first.focus_set()
        self.grab_set()
        self.wait_window()

    def pick(self, what):
        self.result = what
        self.destroy()


class SellDialog(tk.Toplevel):
    """The 'are you sure' for selling: a big bold red warning, Cancel is the default button."""

    def __init__(self, main, order, details):
        super().__init__(main)
        self.result = False
        self.title("Sell - are you sure?")
        self.transient(main)
        self.resizable(False, False)
        what = fleet.plural(order.kind) if order.count > 1 else order.kind
        box = tk.Frame(self, bg="#fde8e8", padx=20, pady=16, highlightthickness=3,
                       highlightbackground="#c00000")
        box.pack(fill="both", expand=True, padx=10, pady=10)
        tk.Label(box, text="⚠  WARNING  ⚠", bg="#fde8e8", fg="#c00000",
                 font=("Segoe UI", 18, "bold")).pack()
        tk.Label(box, text=f"You are about to SELL {order.count} {what.upper()}!", bg="#fde8e8",
                 fg="#c00000", font=("Segoe UI", 15, "bold")).pack(pady=(6, 2))
        tk.Label(box, text="They will be gone from your fleet. The game can't undo a sale -\n"
                           "only Restore a backup can bring them back once the save is written.",
                 bg="#fde8e8", fg="#7a0000", font=("Segoe UI", 10, "bold"), justify="center").pack(pady=(0, 10))
        tk.Label(box, text=details, bg="#fde8e8", justify="left", wraplength=int(560 * S)).pack(anchor="w")
        tk.Label(box, text="(Nothing is written to the save until you press Write save.)", bg="#fde8e8",
                 fg="#555").pack(anchor="w", pady=(8, 0))
        row = ttk.Frame(self, padding=(10, 0, 10, 10))
        row.pack(fill="x")
        cancel = ttk.Button(row, text="Cancel - keep them", command=self.destroy)
        cancel.pack(side="right")
        tk.Button(row, text=f"Yes, sell {order.count} {what}", bg="#c00000", fg="white",
                  activebackground="#900000", activeforeground="white", font=("Segoe UI", 10, "bold"),
                  padx=12, pady=4, command=self.go).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        cancel.focus_set()
        self.grab_set()
        self.wait_window()

    def go(self):
        self.result = True
        self.destroy()


class RestoreDialog(tk.Toplevel):
    def __init__(self, main, backups):
        super().__init__(main)
        self.title("Restore a backup")
        self.transient(main)
        self.main, self.backups = main, backups
        ttk.Label(self, text="Backups of this save slot (newest first):", padding=10).pack(anchor="w")
        self.lb = tk.Listbox(self, height=12, width=50)
        for b in backups:
            n = b.name
            self.lb.insert("end", f"{n[:4]}-{n[4:6]}-{n[6:8]}  {n[9:11]}:{n[11:13]}:{n[13:15]}"
                           if len(n) >= 15 else n)
        self.lb.pack(padx=10, fill="both", expand=True)
        self.lb.selection_set(0)
        row = ttk.Frame(self, padding=10)
        row.pack(fill="x")
        ttk.Button(row, text="Restore", command=self.go).pack(side="right")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.grab_set()

    def go(self):
        sel = self.lb.curselection()
        if sel:
            b = self.backups[sel[0]]
            self.destroy()
            self.main.do_restore(b)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=APP)
    ap.add_argument("--save", help="save slot folder (or game.sii) to open directly")
    ap.add_argument("--game", choices=list(storage.GAMES))
    ap.add_argument("--force", action="store_true", help="write even if the game is running")
    args = ap.parse_args(argv)
    App(args.save, args.game, args.force).mainloop()
    return 0
