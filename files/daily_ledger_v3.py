"""
Daily Ledger v3 - sidebar + cards UI (CustomTkinter)
daily_ledger.py ke saath same folder mein rakho (DB + sync wahi use hoga).
Install:  pip install customtkinter
Run:      python daily_ledger_v3.py
"""
import csv
import json
import os
import threading
import tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from daily_ledger import (AUTO_SYNC_MS, BASE_DIR, CATEGORIES, CONFIG_PATH, DB, DB_PATH,
                          MODES, load_config, run_sync)

F = "Segoe UI"
SIDE, SIDE_HOVER, ACCENT = "#0e2a38", "#17405a", "#0f7b5f"
BG, PANEL, BORDER = "#f7f3ee", "#fbf8f4", "#e5dfd6"
GREEN, RED, TEXT, MUTED = "#15803d", "#d6302b", "#1f2937", "#6b7280"
CARDS = {"credit": ("#e3f1ea", "🪙"), "debit": ("#fbe4df", "💳"),
         "net": ("#e3f1ea", "⚖"), "bal": ("#e3f1ea", "👛")}


UI_PATH = os.path.join(BASE_DIR, "ui_settings.json")
DEFAULT_UI = {"table_size": 12, "family": "Segoe UI", "zoom": 100}
FAMILIES = ["Segoe UI", "Calibri", "Arial", "Verdana", "Tahoma", "Consolas"]
ZOOMS = [100, 110, 125, 150]


def load_ui():
    ui = dict(DEFAULT_UI)
    try:
        with open(UI_PATH, encoding="utf-8") as f:
            d = json.load(f)
        ui["table_size"] = max(9, min(20, int(d.get("table_size", 12))))
        ui["zoom"] = int(d.get("zoom", 100)) if int(d.get("zoom", 100)) in ZOOMS else 100
        if d.get("family") in FAMILIES:
            ui["family"] = d["family"]
    except (OSError, ValueError, TypeError):
        pass
    return ui


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("light")
        self.ui = load_ui()
        ctk.set_widget_scaling(self.ui["zoom"] / 100)
        self.title("Daily Ledger - Cr/Dr")
        self.geometry("1240x760")
        self.minsize(1050, 640)
        self.configure(fg_color=BG)

        self.db = DB(DB_PATH)
        self.editing_id = None
        self.rows = []
        self.syncing = False
        self.sync_result = None
        self.sync_manual = False
        self.sync_timer = None
        self.status = ("Not set up", MUTED, "#ece8e1")

        self.v_date = tk.StringVar(value=date.today().strftime("%d-%m-%Y"))
        self.v_details = tk.StringVar()
        self.v_cat = tk.StringVar(value="Other")
        self.v_mode = tk.StringVar(value=MODES[0])
        self.v_type = tk.StringVar(value="Dr")
        self.v_amount = tk.StringVar()
        self.v_month = tk.StringVar(value="All")
        self.v_search = tk.StringVar()
        self.v_show = tk.StringVar(value="All")

        self._build()
        self._style_trees()
        self.refresh()
        self.after(50, lambda: self.state("zoomed"))  # full screen mein khule, kuch kate nahi
        self.after(500, self.start_sync)
        self.after(AUTO_SYNC_MS, self._periodic)

    # ---------------------------------------------------------- widgets
    def _btn(self, parent, text, cmd, color=TEXT, **kw):
        return ctk.CTkButton(parent, text=text, command=cmd, height=34, corner_radius=8, fg_color="white",
                             hover_color="#f1ece4", text_color=color, border_width=1, border_color=color,
                             font=(F, 12), **kw)

    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ---- sidebar
        side = ctk.CTkFrame(self, fg_color=SIDE, corner_radius=0, width=200)
        side.grid(row=0, column=0, sticky="ns")
        side.grid_propagate(False)
        logo = ctk.CTkFrame(side, fg_color=ACCENT, width=44, height=44, corner_radius=12)
        logo.pack(anchor="w", padx=20, pady=(24, 8))
        logo.pack_propagate(False)
        ctk.CTkLabel(logo, text="▤", font=(F, 22, "bold"), text_color="white").pack(expand=True)
        ctk.CTkLabel(side, text="Daily Ledger", font=(F, 18, "bold"), text_color="white").pack(anchor="w", padx=20)
        ctk.CTkLabel(side, text="Personal Ledger", font=(F, 12), text_color="#9db4c0").pack(anchor="w", padx=20, pady=(0, 24))
        self.nav = {}
        for name, icon in (("Ledger", "📒"), ("Reports", "📊"), ("Sync", "🔄"), ("Settings", "⚙"), ("Help", "❓")):
            b = ctk.CTkButton(side, text=f"  {icon}   {name}", anchor="w", height=40, corner_radius=8,
                              fg_color="transparent", hover_color=SIDE_HOVER, text_color="white",
                              font=(F, 13), command=lambda n=name: self.go(n))
            b.pack(fill="x", padx=12, pady=2)
            self.nav[name] = b

        # ---- content
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=0, column=1, sticky="nsew", padx=22, pady=16)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(content, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkFrame(head, fg_color=ACCENT, width=4, height=44, corner_radius=2).pack(side="left", padx=(0, 10))
        t = ctk.CTkFrame(head, fg_color="transparent")
        t.pack(side="left")
        ctk.CTkLabel(t, text="Daily Ledger", font=(F, 26, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(t, text="Personal Cash Ledger", font=(F, 12), text_color=MUTED).pack(anchor="w")
        self.pill = ctk.CTkFrame(head, corner_radius=16, fg_color="#ece8e1")
        self.pill.pack(side="right", pady=4)
        self.lbl_pill = ctk.CTkLabel(self.pill, text="", font=(F, 12))
        self.lbl_pill.pack(padx=14, pady=5)

        host = ctk.CTkFrame(content, fg_color="transparent")
        host.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.pages = {"Ledger": self._ledger_page(host), "Reports": self._reports_page(host)}
        for p in self.pages.values():
            p.grid(row=0, column=0, sticky="nsew")
        self.go("Ledger")

    def _ledger_page(self, host):
        page = ctk.CTkFrame(host, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # summary cards
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.grid(row=0, column=0, sticky="ew")
        row.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="c")
        self.cv = {}
        for i, (key, title) in enumerate((("cur", "Monthly expense"), ("prev", "Previous month"),
                                           ("tot", "Total expense"), ("bal", "Current Balance"))):
            bg, icon = CARDS[{"cur": "debit", "prev": "net", "tot": "debit", "bal": "bal"}[key]]
            c = ctk.CTkFrame(row, fg_color=bg, corner_radius=14, border_width=1, border_color=BORDER)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 7, 0 if i == 3 else 7))
            ic = ctk.CTkFrame(c, fg_color="white", width=44, height=44, corner_radius=22)
            ic.pack(side="left", padx=14, pady=14)
            ic.pack_propagate(False)
            ctk.CTkLabel(ic, text=icon, font=(F, 18)).pack(expand=True)
            col = ctk.CTkFrame(c, fg_color="transparent")
            col.pack(side="left")
            lbl = ctk.CTkLabel(col, text=title, font=(F, 12), text_color=TEXT)
            lbl.pack(anchor="w")
            self.cv[key] = ctk.CTkLabel(col, text="0.00", font=(F, 22, "bold"), text_color=GREEN)
            self.cv[key].pack(anchor="w")
            if key == "cur":
                self.lbl_cur = lbl
                nav = ctk.CTkFrame(c, fg_color="transparent")
                nav.pack(side="right", padx=8)
                for txt, step in (("◀", -1), ("▶", 1)):
                    self._btn(nav, txt, lambda s=step: self.shift_month(s), width=30).pack(side="left", padx=1)
            elif key == "prev":
                self.lbl_prev = lbl

        # add transaction
        form = ctk.CTkFrame(page, fg_color=PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        form.grid(row=1, column=0, sticky="ew", pady=12)
        form.grid_columnconfigure(1, weight=1)
        h = ctk.CTkFrame(form, fg_color="transparent")
        h.grid(row=0, column=0, columnspan=8, sticky="w", padx=14, pady=(10, 0))
        ctk.CTkFrame(h, fg_color=ACCENT, width=4, height=18, corner_radius=2).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(h, text="Add Transaction", font=(F, 15, "bold"), text_color=TEXT).pack(side="left")
        for i, t in enumerate(["Date (DD-MM-YYYY)", "Details", "Category", "Mode", "Type", "Amount"]):
            ctk.CTkLabel(form, text=t, font=(F, 11), text_color=MUTED).grid(row=1, column=i, sticky="w", padx=8, pady=(8, 0))
        p = dict(padx=8, pady=(2, 14))
        ctk.CTkEntry(form, textvariable=self.v_date, width=130, fg_color="white").grid(row=2, column=0, **p)
        self.e_details = ctk.CTkEntry(form, textvariable=self.v_details, fg_color="white", width=240)
        self.e_details.grid(row=2, column=1, sticky="ew", **p)
        ctk.CTkOptionMenu(form, variable=self.v_cat, values=CATEGORIES, width=120, fg_color="white",
                          text_color=TEXT, button_color="white", button_hover_color="#eee").grid(row=2, column=2, **p)
        ctk.CTkOptionMenu(form, variable=self.v_mode, values=MODES, width=90, fg_color="white",
                          text_color=TEXT, button_color="white", button_hover_color="#eee").grid(row=2, column=3, **p)
        ctk.CTkOptionMenu(form, variable=self.v_type, values=["Dr", "Cr"], width=80, fg_color="white",
                          text_color=TEXT, button_color="white", button_hover_color="#eee").grid(row=2, column=4, **p)
        e_amt = ctk.CTkEntry(form, textvariable=self.v_amount, width=120, fg_color="white")
        e_amt.grid(row=2, column=5, **p)
        e_amt.bind("<Return>", lambda e: self.save())
        self.e_details.bind("<Return>", lambda e: e_amt.focus_set())
        self.btn_save = ctk.CTkButton(form, text="Add", width=80, height=34, fg_color=ACCENT,
                                      hover_color="#0b5f4a", command=self.save)
        self.btn_save.grid(row=2, column=6, padx=8, pady=(2, 14))
        self._btn(form, "Clear", self.clear_form, width=70).grid(row=2, column=7, padx=(0, 12), pady=(2, 14))

        # toolbar
        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(bar, text="Month:", font=(F, 12), text_color=TEXT).pack(side="left")
        self.cb_month = ctk.CTkOptionMenu(bar, variable=self.v_month, values=["All"], width=100, fg_color="white",
                                          text_color=TEXT, button_color="white", button_hover_color="#eee",
                                          command=lambda _: self.refresh())
        self.cb_month.pack(side="left", padx=(6, 16))
        ctk.CTkLabel(bar, text="Type:", font=(F, 12), text_color=TEXT).pack(side="left", padx=(0, 6))
        ctk.CTkOptionMenu(bar, variable=self.v_show, values=["All", "Income", "Expense"], width=100,
                          fg_color="white", text_color=TEXT, button_color="white", button_hover_color="#eee",
                          command=lambda _: self.refresh()).pack(side="left", padx=(0, 12))
        ctk.CTkLabel(bar, text="Search:", font=(F, 12), text_color=TEXT).pack(side="left")
        s = ctk.CTkEntry(bar, textvariable=self.v_search, width=130, fg_color="white", placeholder_text="🔍")
        s.pack(side="left", padx=6)
        s.bind("<KeyRelease>", lambda e: self.refresh())
        for text, cmd, color in (("Export CSV", self.export_csv, TEXT), ("Sync setup", self.open_setup, TEXT),
                                 ("Sync now", lambda: self.start_sync(manual=True), ACCENT),
                                 ("Delete", self.delete_sel, RED), ("Edit", self.edit_sel, TEXT)):
            self._btn(bar, text, cmd, color, width=92).pack(side="right", padx=(0, 8))

        # table
        box = ctk.CTkFrame(page, fg_color="white", corner_radius=12, border_width=1, border_color=BORDER)
        box.grid(row=3, column=0, sticky="nsew")
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        cols = ("date", "details", "category", "mode", "type", "credit", "debit", "balance")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", selectmode="browse", style="L.Treeview")
        spec = {"date": (95, "w"), "details": (260, "w"), "category": (100, "w"), "mode": (80, "w"),
                "type": (70, "w"), "credit": (100, "e"), "debit": (100, "e"), "balance": (110, "e")}
        for c in cols:
            w, a = spec[c]
            self.tree.heading(c, text=c.capitalize(), anchor=a)
            self.tree.column(c, width=w, anchor=a, stretch=(c == "details"))
        sb = ctk.CTkScrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=6)
        sb.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=6)
        self.tree.bind("<Double-1>", lambda e: self.edit_sel())

        # footer
        foot = ctk.CTkFrame(page, fg_color=PANEL, corner_radius=10, border_width=1, border_color=BORDER)
        foot.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.foot = {}
        left = ctk.CTkFrame(foot, fg_color="transparent")
        left.pack(side="left", padx=14, pady=8)
        for i, (k, t) in enumerate((("credit", "Credit"), ("debit", "Debit"), ("net", "Net"), ("bal", "Current Balance"))):
            if i:
                ctk.CTkLabel(left, text="|", text_color=MUTED).pack(side="left", padx=8)
            ctk.CTkLabel(left, text=f"{t}:", font=(F, 12, "bold"), text_color=TEXT).pack(side="left")
            self.foot[k] = ctk.CTkLabel(left, text="0.00", font=(F, 12, "bold"))
            self.foot[k].pack(side="left", padx=(4, 0))
        self.lbl_cat = ctk.CTkLabel(foot, text="", font=(F, 11), text_color=MUTED)
        self.lbl_cat.pack(side="right", padx=14)
        self.lbl_foot_sync = ctk.CTkLabel(page, text="", font=(F, 11), text_color=MUTED)
        self.lbl_foot_sync.grid(row=5, column=0, sticky="w", pady=(6, 0))
        return page

    def _reports_page(self, host):
        page = ctk.CTkFrame(host, fg_color="transparent")
        page.grid_columnconfigure(0, weight=3)
        page.grid_columnconfigure(1, weight=2)
        page.grid_rowconfigure(0, weight=1)
        box = ctk.CTkFrame(page, fg_color="white", corner_radius=12, border_width=1, border_color=BORDER)
        box.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(box, text="Monthly summary", font=(F, 15, "bold"), text_color=TEXT).pack(anchor="w", padx=14, pady=(12, 4))
        self.rtree = ttk.Treeview(box, columns=("m", "c", "d", "n"), show="headings", style="L.Treeview")
        for c, t, a in (("m", "Month", "w"), ("c", "Credit", "e"), ("d", "Debit", "e"), ("n", "Net", "e")):
            self.rtree.heading(c, text=t, anchor=a)
            self.rtree.column(c, anchor=a, width=110)
        self.rtree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.rcat = ctk.CTkFrame(page, fg_color="white", corner_radius=12, border_width=1, border_color=BORDER)
        self.rcat.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        return page

    def _style_trees(self):
        st = ttk.Style()
        st.theme_use("clam")
        size = round(self.ui["table_size"] * self.ui["zoom"] / 100)
        fam = self.ui["family"]
        st.configure("L.Treeview", background="white", fieldbackground="white", foreground=TEXT,
                     rowheight=int(size * 2.7), borderwidth=0, font=(fam, size))
        st.configure("L.Treeview.Heading", background="#eef0ee", foreground=TEXT, relief="flat",
                     font=(fam, size, "bold"), padding=(6, 6))
        st.map("L.Treeview", background=[("selected", ACCENT)], foreground=[("selected", "white")])
        st.map("L.Treeview.Heading", background=[("active", "#eef0ee")])
        self.tree.tag_configure("cr", foreground=GREEN)
        self.tree.tag_configure("dr", foreground=RED)
        self.tree.tag_configure("odd", background="#fbf6f1")
        self.tree.tag_configure("even", background="white")
        self.rtree.tag_configure("neg", foreground=RED)
        self.rtree.tag_configure("pos", foreground=GREEN)

    # ---------------------------------------------------------- nav
    def go(self, name):
        if name == "Sync":
            return self.start_sync(manual=True)
        if name == "Settings":
            return self.open_settings()
        if name == "Help":
            return messagebox.showinfo(
                "Help", "Double-click row = edit\nEnter (Details) -> Amount, Enter (Amount) = save\n"
                        "Auto sync runs every 60 sec.")
        for n, b in self.nav.items():
            b.configure(fg_color=ACCENT if n == name else "transparent")
        if name == "Reports":
            self.refresh_reports()
        self.pages[name].tkraise()

    # ---------------------------------------------------------- helpers
    @staticmethod
    def _to_iso(s):
        return datetime.strptime(s.strip(), "%d-%m-%Y").strftime("%Y-%m-%d")

    @staticmethod
    def _to_disp(s):
        return datetime.strptime(s, "%Y-%m-%d").strftime("%d-%m-%Y")

    def clear_form(self):
        self.editing_id = None
        self.btn_save.configure(text="Add")
        self.v_details.set("")
        self.v_amount.set("")
        self.e_details.focus_set()

    def save(self):
        try:
            d = self._to_iso(self.v_date.get())
        except ValueError:
            return messagebox.showerror("Date", "Date must be in DD-MM-YYYY format (e.g. 26-11-2026)")
        try:
            amt = float(self.v_amount.get().replace(",", ""))
            if amt <= 0:
                raise ValueError
        except ValueError:
            return messagebox.showerror("Amount", "Enter a valid amount greater than 0")
        credit, debit = (amt, 0) if self.v_type.get() == "Cr" else (0, amt)
        args = (d, self.v_details.get().strip(), self.v_cat.get(), self.v_mode.get(), credit, debit)
        if self.editing_id:
            self.db.update(self.editing_id, *args)
        else:
            self.db.add(*args)
        self.clear_form()
        self.refresh()
        self.schedule_sync()

    def selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def edit_sel(self):
        eid = self.selected_id()
        if not eid:
            return
        for r in self.db.all():
            if r[0] == eid:
                self.editing_id = eid
                self.v_date.set(self._to_disp(r[1]))
                self.v_details.set(r[2] or "")
                self.v_cat.set(r[3] or "Other")
                self.v_mode.set(r[4] or "Cash")
                self.v_type.set("Cr" if r[5] else "Dr")
                self.v_amount.set(f"{(r[5] or r[6]):g}")
                self.btn_save.configure(text="Update")
                break

    def delete_sel(self):
        eid = self.selected_id()
        if eid and messagebox.askyesno("Delete", "Delete this entry?"):
            if self.editing_id == eid:
                self.clear_form()
            self.db.delete(eid)
            self.refresh()
            self.schedule_sync()

    def export_csv(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="ledger_export.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Date", "Details", "Category", "Mode", "Credit", "Debit", "Balance"])
            w.writerows(self.rows)
        messagebox.showinfo("Export", f"Saved: {path}")

    # ---------------------------------------------------------- refresh
    @staticmethod
    def _sign_color(v):
        return GREEN if v >= 0 else RED

    @staticmethod
    def _add_month(m, step):
        y, mo = divmod(int(m[:4]) * 12 + int(m[5:7]) - 1 + step, 12)
        return f"{y:04d}-{mo + 1:02d}"

    def _panel_month(self):
        m = self.v_month.get()
        return date.today().strftime("%Y-%m") if m == "All" else m

    def shift_month(self, step):
        self.v_month.set(self._add_month(self._panel_month(), step))
        self.refresh()

    def refresh(self):
        bal, full = 0.0, []
        for id_, d, det, cat, mode, cr, dr in self.db.all():
            bal += (cr or 0) - (dr or 0)
            full.append((id_, d, det, cat, mode, cr or 0, dr or 0, bal))
        months = sorted({r[1][:7] for r in full}, reverse=True)
        if self.v_month.get() != "All":
            months = sorted(set(months) | {self.v_month.get()}, reverse=True)
        self.cb_month.configure(values=["All"] + months)
        m, q = self.v_month.get(), self.v_search.get().strip().lower()
        kind = self.v_show.get()
        shown = [r for r in full if (m == "All" or r[1].startswith(m))
                 and (kind == "All" or bool(r[5]) == (kind == "Income"))
                 and (not q or q in (r[2] or "").lower() or q in (r[3] or "").lower())]

        self.tree.delete(*self.tree.get_children())
        self.rows = []
        tot_cr = tot_dr = 0.0
        by_cat = {}
        for n, (id_, d, det, cat, mode, cr, dr, b) in enumerate(shown):
            tot_cr += cr
            tot_dr += dr
            if dr:
                by_cat[cat] = by_cat.get(cat, 0) + dr
            vals = (self._to_disp(d), det, cat, mode, "Cr" if cr else "Dr",
                    f"{cr:,.2f}" if cr else "", f"{dr:,.2f}" if dr else "", f"{b:,.2f}")
            self.tree.insert("", "end", iid=str(id_), values=vals,
                             tags=("cr" if cr else "dr", "odd" if n % 2 else "even"))
            self.rows.append((vals[0], det, cat, mode, vals[5], vals[6], vals[7]))
        kids = self.tree.get_children()
        if kids:
            self.tree.see(kids[-1])

        net = tot_cr - tot_dr
        for k, v, col in (("credit", tot_cr, GREEN), ("debit", tot_dr, RED),
                          ("net", net, self._sign_color(net)), ("bal", bal, self._sign_color(bal))):
            self.foot[k].configure(text=f"{v:,.2f}", text_color=col)

        cur = self._panel_month()
        prev = self._add_month(cur, -1)

        def spent(prefix):
            return sum(r[6] for r in full if r[1].startswith(prefix))

        def name(m):
            return date(int(m[:4]), int(m[5:7]), 1).strftime("%b %Y")

        self.lbl_cur.configure(text=f"{name(cur)} expense")
        self.lbl_prev.configure(text=f"{name(prev)} (previous)")
        for k, v, col in (("cur", spent(cur), RED), ("prev", spent(prev), TEXT),
                          ("tot", spent(""), RED), ("bal", bal, self._sign_color(bal))):
            self.cv[k].configure(text=f"{v:,.2f}", text_color=col)
        top = sorted(by_cat.items(), key=lambda x: -x[1])
        self.lbl_cat.configure(text="Expense by category: " + ("  ".join(f"{k}: {v:,.0f}" for k, v in top) or "-"))

    def refresh_reports(self):
        self.rtree.delete(*self.rtree.get_children())
        mon, cats = {}, {}
        for _id, d, _det, cat, _m, cr, dr in self.db.all():
            a = mon.setdefault(d[:7], [0.0, 0.0])
            a[0] += cr or 0
            a[1] += dr or 0
            if dr:
                cats[cat] = cats.get(cat, 0) + dr
        for k in sorted(mon, reverse=True):
            c, d = mon[k]
            self.rtree.insert("", "end", values=(k, f"{c:,.2f}", f"{d:,.2f}", f"{c - d:,.2f}"),
                              tags=("pos" if c - d >= 0 else "neg",))
        for w in self.rcat.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.rcat, text="Total expense by category", font=(F, 15, "bold"),
                     text_color=TEXT).pack(anchor="w", padx=14, pady=(12, 8))
        tot = sum(cats.values())
        for name, v in sorted(cats.items(), key=lambda x: -x[1]):
            r = ctk.CTkFrame(self.rcat, fg_color="transparent")
            r.pack(fill="x", padx=14, pady=(4, 0))
            ctk.CTkLabel(r, text=name, font=(F, 12), text_color=TEXT).pack(side="left")
            ctk.CTkLabel(r, text=f"{v:,.0f}", font=(F, 12, "bold"), text_color=RED).pack(side="right")
            pb = ctk.CTkProgressBar(self.rcat, height=6, progress_color=ACCENT)
            pb.set(v / tot if tot else 0)
            pb.pack(fill="x", padx=14)

    # ---------------------------------------------------------- sync
    def _set_status(self, icon, text, fg, bg):
        self.pill.configure(fg_color=bg)
        self.lbl_pill.configure(text=f"{icon}  {text}", text_color=fg)
        self.lbl_foot_sync.configure(text=f"{icon} {text}")

    def schedule_sync(self):
        if not load_config():
            return
        if self.sync_timer:
            self.after_cancel(self.sync_timer)
        self.sync_timer = self.after(1500, self.start_sync)

    def _periodic(self):
        self.start_sync()
        self.after(AUTO_SYNC_MS, self._periodic)

    def start_sync(self, manual=False):
        self.sync_timer = None
        cfg = load_config()
        if not cfg:
            if manual:
                self.open_setup()
            return
        if self.syncing:
            return
        self.syncing, self.sync_manual, self.sync_result = True, manual, None
        self._set_status("⟳", "Syncing...", "#b45309", "#fdf0d8")
        threading.Thread(target=self._sync_worker, args=(cfg,), daemon=True).start()
        self.after(300, self._poll_sync)

    def _sync_worker(self, cfg):
        try:
            self.sync_result = ("ok", run_sync(cfg))
        except Exception as ex:  # noqa: BLE001
            self.sync_result = ("err", str(ex))

    def _poll_sync(self):
        if self.sync_result is None:
            self.after(300, self._poll_sync)
            return
        kind, val = self.sync_result
        self.syncing = False
        t = datetime.now().strftime("%H:%M:%S")
        if kind == "ok":
            pushed, pulled, skipped = val
            msg = f"Synced Today {t}"
            if skipped:
                msg += f" ({skipped} row skip)"
            self._set_status("✔", msg, GREEN, "#e3f1ea")
            self.lbl_foot_sync.configure(text=f"✔ Synced {t}  (up: {pushed}, down: {pulled})")
            if pulled:
                self.refresh()
        else:
            self._set_status("✖", f"Sync error {t}", RED, "#fbe4df")
            self.lbl_foot_sync.configure(text=f"✖ {val[:140]}")
            if self.sync_manual:
                messagebox.showerror("Sync", val)

    def _save_ui(self):
        try:
            with open(UI_PATH, "w", encoding="utf-8") as f:
                json.dump(self.ui, f)
        except OSError:
            pass

    def open_settings(self):
        old = getattr(self, "_settings_win", None)
        if old is not None and old.winfo_exists():
            return old.focus()
        win = self._settings_win = ctk.CTkToplevel(self)
        win.title("Settings")
        win.geometry("440x440")
        win.resizable(False, False)
        win.configure(fg_color=BG)
        win.after(150, win.lift)
        lab = dict(font=(F, 13), text_color=TEXT)
        ctk.CTkLabel(win, text="Font settings", font=(F, 18, "bold"), text_color=TEXT).pack(anchor="w", padx=22, pady=(18, 2))
        ctk.CTkLabel(win, text="Changes apply instantly and are saved.", font=(F, 11), text_color=MUTED).pack(anchor="w", padx=22)

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(18, 0))
        ctk.CTkLabel(row, text="Table font size", **lab).pack(side="left")
        lbl_size = ctk.CTkLabel(row, text=str(self.ui["table_size"]), font=(F, 13, "bold"), text_color=ACCENT)
        lbl_size.pack(side="right")

        def on_size(v):
            self.ui["table_size"] = int(round(v))
            lbl_size.configure(text=str(self.ui["table_size"]))
            self._style_trees()
            self._save_ui()

        sl = ctk.CTkSlider(win, from_=9, to=20, number_of_steps=11, command=on_size, progress_color=ACCENT)
        sl.set(self.ui["table_size"])
        sl.pack(fill="x", padx=22, pady=(6, 0))

        ctk.CTkLabel(win, text="Table font style", **lab).pack(anchor="w", padx=22, pady=(18, 4))

        def on_family(v):
            self.ui["family"] = v
            self._style_trees()
            self._save_ui()

        ctk.CTkOptionMenu(win, values=FAMILIES, command=on_family, width=180, fg_color="white",
                          text_color=TEXT, button_color="white", button_hover_color="#eee"
                          ).pack(anchor="w", padx=22)
        # OptionMenu ki current value set karo
        win.winfo_children()[-1].set(self.ui["family"])

        ctk.CTkLabel(win, text="App size (zoom)", **lab).pack(anchor="w", padx=22, pady=(18, 4))

        def on_zoom(v):
            self.ui["zoom"] = int(v.rstrip("%"))
            ctk.set_widget_scaling(self.ui["zoom"] / 100)
            self._style_trees()
            self._save_ui()

        seg = ctk.CTkSegmentedButton(win, values=[f"{z}%" for z in ZOOMS], command=on_zoom, selected_color=ACCENT)
        seg.set(f"{self.ui['zoom']}%")
        seg.pack(anchor="w", padx=22)

        def reset():
            self.ui = dict(DEFAULT_UI)
            ctk.set_widget_scaling(1.0)
            self._style_trees()
            self._save_ui()
            win.destroy()
            self.open_settings()

        btns = ctk.CTkFrame(win, fg_color="transparent")
        btns.pack(fill="x", padx=22, pady=(28, 0))
        self._btn(btns, "Reset", reset, width=80).pack(side="left")
        self._btn(btns, "Sync setup", self.open_setup, width=100).pack(side="left", padx=8)
        ctk.CTkButton(btns, text="Done", width=80, height=34, fg_color=ACCENT, hover_color="#0b5f4a",
                      command=win.destroy).pack(side="right")

    def open_setup(self):
        cfg = load_config() or {}
        win = ctk.CTkToplevel(self)
        win.title("Sync setup")
        win.geometry("520x260")
        win.resizable(False, False)
        url, tok = tk.StringVar(value=cfg.get("url", "")), tk.StringVar(value=cfg.get("token", ""))
        ctk.CTkLabel(win, text="Apps Script Web App URL (/exec)").pack(anchor="w", padx=20, pady=(18, 2))
        ctk.CTkEntry(win, textvariable=url).pack(fill="x", padx=20)
        ctk.CTkLabel(win, text="Secret token (SECRET from Code.gs)").pack(anchor="w", padx=20, pady=(12, 2))
        ctk.CTkEntry(win, textvariable=tok, show="*").pack(fill="x", padx=20)

        def save():
            u, t = url.get().strip(), tok.get().strip()
            if not u.startswith("https://script.google.com/") or not u.endswith("/exec"):
                return messagebox.showerror("URL", "URL must look like https://script.google.com/.../exec", parent=win)
            if not t:
                return messagebox.showerror("Token", "Token cannot be empty", parent=win)
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump({"url": u, "token": t}, f)
            win.destroy()
            self.start_sync(manual=True)

        ctk.CTkButton(win, text="Save & Sync", command=save, fg_color=ACCENT).pack(pady=20)
        win.after(150, win.grab_set)


if __name__ == "__main__":
    App().mainloop()
