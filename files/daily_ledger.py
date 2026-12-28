"""
Daily Ledger - Credit/Debit tracker with Google Sheet sync
Run: python daily_ledger.py
Files (same folder as this script):
    ledger.db         - local data
    sync_config.json  - Sheet URL + secret (Sync setup button se banta hai)
"""
import csv
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
import tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "ledger.db")
CONFIG_PATH = os.path.join(BASE_DIR, "sync_config.json")
CATEGORIES = ["Income", "Food", "Travel", "Bills", "Recharge", "Shopping", "Rent", "Health", "Other"]
MODES = ["Cash", "UPI", "Bank", "Card"]
AUTO_SYNC_MS = 60_000


def now_ms():
    return int(time.time() * 1000)


# ---------------------------------------------------------------- database
class DB:
    def __init__(self, path):
        self.con = sqlite3.connect(path, timeout=10)
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,          -- YYYY-MM-DD
                details TEXT,
                category TEXT,
                mode TEXT,
                credit REAL DEFAULT 0,
                debit REAL DEFAULT 0
            )"""
        )
        self.con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        self._migrate()
        self.con.commit()

    def _migrate(self):
        have = {r[1] for r in self.con.execute("PRAGMA table_info(entries)")}
        for name, ddl in (("uid", "TEXT"), ("updated", "INTEGER DEFAULT 0"),
                          ("deleted", "INTEGER DEFAULT 0"), ("dirty", "INTEGER DEFAULT 0")):
            if name not in have:
                self.con.execute(f"ALTER TABLE entries ADD COLUMN {name} {ddl}")
        # purani entries (sync se pehle ki) ko UID do aur push ke liye mark karo
        for (eid,) in self.con.execute("SELECT id FROM entries WHERE uid IS NULL OR uid=''").fetchall():
            self.con.execute("UPDATE entries SET uid=?, updated=?, dirty=1 WHERE id=?",
                             (str(uuid.uuid4()), now_ms(), eid))
        self.con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_entries_uid ON entries(uid)")

    def get_meta(self, k, default=None):
        r = self.con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else default

    def set_meta(self, k, v):
        self.con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)", (k, str(v)))
        self.con.commit()

    def add(self, d, details, cat, mode, credit, debit):
        self.con.execute(
            "INSERT INTO entries(date,details,category,mode,credit,debit,uid,updated,deleted,dirty) "
            "VALUES(?,?,?,?,?,?,?,?,0,1)",
            (d, details, cat, mode, credit, debit, str(uuid.uuid4()), now_ms()),
        )
        self.con.commit()

    def update(self, eid, d, details, cat, mode, credit, debit):
        self.con.execute(
            "UPDATE entries SET date=?,details=?,category=?,mode=?,credit=?,debit=?,updated=?,dirty=1 WHERE id=?",
            (d, details, cat, mode, credit, debit, now_ms(), eid),
        )
        self.con.commit()

    def delete(self, eid):
        # soft delete, taaki sync mein dusre jagah bhi delete ho jaye
        self.con.execute("UPDATE entries SET deleted=1, updated=?, dirty=1 WHERE id=?", (now_ms(), eid))
        self.con.commit()

    def all(self):
        return self.con.execute(
            "SELECT id,date,details,category,mode,credit,debit FROM entries WHERE deleted=0 ORDER BY date, id"
        ).fetchall()


# -------------------------------------------------------------------- sync
def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg.get("url") and cfg.get("token"):
            return cfg
    except (OSError, ValueError):
        pass
    return None


def run_sync(cfg, db_path=DB_PATH):
    """Push local changes, pull remote changes. Returns (pushed, pulled, skipped)."""
    db = DB(db_path)  # worker thread ka apna connection
    try:
        since = int(db.get_meta("since", "0"))
        dirty = db.con.execute(
            "SELECT uid,date,details,category,mode,credit,debit,updated,deleted FROM entries WHERE dirty=1"
        ).fetchall()
        entries = [
            {"uid": u, "date": d, "details": det or "", "category": c or "", "mode": m or "",
             "credit": cr or 0, "debit": dr or 0, "updated": up, "deleted": bool(de)}
            for (u, d, det, c, m, cr, dr, up, de) in dirty
        ]
        body = json.dumps({"token": cfg["token"], "since": since, "entries": entries}).encode("utf-8")
        req = urllib.request.Request(cfg["url"], data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as ex:
            raise RuntimeError(f"HTTP {ex.code} - check the URL or deployment access")
        except urllib.error.URLError as ex:
            raise RuntimeError(f"Network error: {getattr(ex, 'reason', ex)}")
        try:
            resp = json.loads(raw)
        except ValueError:
            raise RuntimeError("No JSON from Sheet - does the URL end in /exec? Is access set to 'Anyone'?")
        if not resp.get("ok"):
            raise RuntimeError(resp.get("error", "unknown error"))

        pulled = skipped = 0
        with db.con:
            for (u, *_rest, up, _de) in dirty:
                db.con.execute("UPDATE entries SET dirty=0 WHERE uid=? AND updated=?", (u, up))
            for e in resp.get("entries", []):
                try:
                    uid = str(e["uid"])
                    datetime.strptime(e["date"], "%Y-%m-%d")
                    vals = (e["date"], str(e.get("details", "")), str(e.get("category", "")),
                            str(e.get("mode", "")), float(e.get("credit") or 0),
                            float(e.get("debit") or 0), int(e["updated"]), 1 if e.get("deleted") else 0)
                except (KeyError, ValueError, TypeError):
                    skipped += 1
                    continue
                cur = db.con.execute("SELECT updated FROM entries WHERE uid=?", (uid,)).fetchone()
                if cur is None:
                    db.con.execute(
                        "INSERT INTO entries(date,details,category,mode,credit,debit,updated,deleted,uid,dirty) "
                        "VALUES(?,?,?,?,?,?,?,?,?,0)", vals + (uid,))
                    if not vals[7]:
                        pulled += 1
                elif vals[6] > cur[0]:
                    db.con.execute(
                        "UPDATE entries SET date=?,details=?,category=?,mode=?,credit=?,debit=?,updated=?,"
                        "deleted=?,dirty=0 WHERE uid=?", vals + (uid,))
                    pulled += 1
        db.set_meta("since", int(resp.get("server_rev", since)))
        return len(dirty), pulled, skipped
    finally:
        db.con.close()


# ---------------------------------------------------------------------- UI
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Daily Ledger - Cr/Dr")
        self.geometry("1000x650")
        self.db = DB(DB_PATH)
        self.editing_id = None
        self.rows = []
        self.syncing = False
        self.sync_result = None
        self.sync_manual = False
        self.sync_timer = None

        self.v_date = tk.StringVar(value=date.today().strftime("%d-%m-%Y"))
        self.v_details = tk.StringVar()
        self.v_cat = tk.StringVar(value=CATEGORIES[1])
        self.v_mode = tk.StringVar(value=MODES[0])
        self.v_type = tk.StringVar(value="Dr")
        self.v_amount = tk.StringVar()
        self.v_month = tk.StringVar(value="All")
        self.v_search = tk.StringVar()
        self.v_status = tk.StringVar(value="Sync: off (open Sync setup)")

        self._build()
        self.refresh()
        self.after(500, self.start_sync)
        self.after(AUTO_SYNC_MS, self._periodic)

    # ---------- UI ----------
    def _build(self):
        form = ttk.LabelFrame(self, text="Entry")
        form.pack(fill="x", padx=10, pady=8)
        for i, t in enumerate(["Date (DD-MM-YYYY)", "Details", "Category", "Mode", "Type", "Amount"]):
            ttk.Label(form, text=t).grid(row=0, column=i, padx=4, pady=2, sticky="w")

        ttk.Entry(form, textvariable=self.v_date, width=14).grid(row=1, column=0, padx=4, pady=4)
        self.e_details = ttk.Entry(form, textvariable=self.v_details, width=30)
        self.e_details.grid(row=1, column=1, padx=4)
        ttk.Combobox(form, textvariable=self.v_cat, values=CATEGORIES, width=12).grid(row=1, column=2, padx=4)
        ttk.Combobox(form, textvariable=self.v_mode, values=MODES, width=8, state="readonly").grid(row=1, column=3, padx=4)
        ttk.Combobox(form, textvariable=self.v_type, values=["Cr", "Dr"], width=5, state="readonly").grid(row=1, column=4, padx=4)
        e_amt = ttk.Entry(form, textvariable=self.v_amount, width=12)
        e_amt.grid(row=1, column=5, padx=4)
        e_amt.bind("<Return>", lambda e: self.save())
        self.btn_save = ttk.Button(form, text="Add", command=self.save)
        self.btn_save.grid(row=1, column=6, padx=6)
        ttk.Button(form, text="Clear", command=self.clear_form).grid(row=1, column=7)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=10)
        ttk.Label(bar, text="Month:").pack(side="left")
        self.cb_month = ttk.Combobox(bar, textvariable=self.v_month, width=10, state="readonly")
        self.cb_month.pack(side="left", padx=4)
        self.cb_month.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        ttk.Label(bar, text="Search:").pack(side="left", padx=(12, 0))
        s = ttk.Entry(bar, textvariable=self.v_search, width=20)
        s.pack(side="left", padx=4)
        s.bind("<KeyRelease>", lambda e: self.refresh())
        ttk.Button(bar, text="Export CSV", command=self.export_csv).pack(side="right")
        ttk.Button(bar, text="Sync setup", command=self.open_setup).pack(side="right", padx=4)
        ttk.Button(bar, text="Sync now", command=lambda: self.start_sync(manual=True)).pack(side="right")
        ttk.Button(bar, text="Delete", command=self.delete_sel).pack(side="right", padx=(0, 12))
        ttk.Button(bar, text="Edit", command=self.edit_sel).pack(side="right")

        cols = ("date", "details", "category", "mode", "credit", "debit", "balance")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", selectmode="browse")
        for c, w in zip(cols, (95, 280, 100, 70, 95, 95, 110)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w, anchor="e" if c in ("credit", "debit", "balance") else "w")
        self.tree.tag_configure("cr", foreground="#1a7f37")
        self.tree.tag_configure("dr", foreground="#cf222e")
        self.tree.pack(fill="both", expand=True, padx=10, pady=8)
        self.tree.bind("<Double-1>", lambda e: self.edit_sel())

        self.summary = ttk.Label(self, font=("Segoe UI", 11, "bold"))
        self.summary.pack(fill="x", padx=10, pady=(0, 4))
        self.cat_summary = ttk.Label(self, foreground="#555")
        self.cat_summary.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Label(self, textvariable=self.v_status, foreground="#555").pack(fill="x", padx=10, pady=(0, 8))

    # ---------- helpers ----------
    @staticmethod
    def _to_iso(s):
        return datetime.strptime(s.strip(), "%d-%m-%Y").strftime("%Y-%m-%d")

    @staticmethod
    def _to_disp(s):
        return datetime.strptime(s, "%Y-%m-%d").strftime("%d-%m-%Y")

    def clear_form(self):
        self.editing_id = None
        self.btn_save.config(text="Add")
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
                self.btn_save.config(text="Update")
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
            for row in self.rows:
                w.writerow(row)
        messagebox.showinfo("Export", f"Saved: {path}")

    def refresh(self):
        data = self.db.all()
        # balance poori history ka hai, filter sirf dikhne wali rows ko badalta hai
        bal, full = 0.0, []
        for id_, d, det, cat, mode, cr, dr in data:
            bal += (cr or 0) - (dr or 0)
            full.append((id_, d, det, cat, mode, cr or 0, dr or 0, bal))

        months = sorted({r[1][:7] for r in full}, reverse=True)
        self.cb_month["values"] = ["All"] + months
        m, q = self.v_month.get(), self.v_search.get().strip().lower()
        shown = [r for r in full
                 if (m == "All" or r[1].startswith(m))
                 and (not q or q in (r[2] or "").lower() or q in (r[3] or "").lower())]

        self.tree.delete(*self.tree.get_children())
        self.rows = []
        tot_cr = tot_dr = 0.0
        by_cat = {}
        for id_, d, det, cat, mode, cr, dr, b in shown:
            tot_cr += cr
            tot_dr += dr
            if dr:
                by_cat[cat] = by_cat.get(cat, 0) + dr
            vals = (self._to_disp(d), det, cat, mode, f"{cr:,.2f}" if cr else "",
                    f"{dr:,.2f}" if dr else "", f"{b:,.2f}")
            self.rows.append(vals)
            self.tree.insert("", "end", iid=str(id_), values=vals, tags=("cr" if cr else "dr",))
        if self.tree.get_children():
            self.tree.see(self.tree.get_children()[-1])

        self.summary.config(
            text=f"Credit: {tot_cr:,.2f}   |   Debit: {tot_dr:,.2f}   |   Net: {tot_cr - tot_dr:,.2f}   |   Current Balance: {bal:,.2f}")
        top = sorted(by_cat.items(), key=lambda x: -x[1])
        self.cat_summary.config(text="Expense by category: " + ("  ".join(f"{k}: {v:,.0f}" for k, v in top) or "-"))

    # ---------- sync ----------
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
        self.syncing = True
        self.sync_manual = manual
        self.sync_result = None
        self.v_status.set("Syncing...")
        threading.Thread(target=self._sync_worker, args=(cfg,), daemon=True).start()
        self.after(300, self._poll_sync)

    def _sync_worker(self, cfg):
        try:
            self.sync_result = ("ok", run_sync(cfg))
        except Exception as ex:  # noqa: BLE001 - UI ko message dikhana hai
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
            msg = f"Synced {t}  (up: {pushed}, down: {pulled})"
            if skipped:
                msg += f"  - {skipped} Sheet rows skipped (invalid date?)"
            self.v_status.set(msg)
            if pulled:
                self.refresh()
        else:
            self.v_status.set(f"Sync error {t}: {val[:140]}")
            if self.sync_manual:
                messagebox.showerror("Sync", val)

    def open_setup(self):
        cfg = load_config() or {}
        win = tk.Toplevel(self)
        win.title("Sync setup")
        win.resizable(False, False)
        url, tok = tk.StringVar(value=cfg.get("url", "")), tk.StringVar(value=cfg.get("token", ""))
        ttk.Label(win, text="Apps Script Web App URL (/exec)").grid(row=0, column=0, sticky="w", padx=10, pady=(10, 0))
        ttk.Entry(win, textvariable=url, width=70).grid(row=1, column=0, padx=10)
        ttk.Label(win, text="Secret token (SECRET from Code.gs)").grid(row=2, column=0, sticky="w", padx=10, pady=(8, 0))
        ttk.Entry(win, textvariable=tok, width=70, show="*").grid(row=3, column=0, padx=10)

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

        ttk.Button(win, text="Save & Sync", command=save).grid(row=4, column=0, pady=10)
        win.grab_set()


if __name__ == "__main__":
    App().mainloop()
