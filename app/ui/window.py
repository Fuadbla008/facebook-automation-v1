"""
window.py
---------
Main window with navigation tabs.

Tabs:
  • Control  — Start/Stop/Pause/Resume + counters + live workers
  • Numbers  — input textarea + DB list (status/remove) + export/retry
  • Browser  — URL + chromium dir + session + concurrency + selectors + delays
  • Console  — live log
"""
import queue
import time
from tkinter import filedialog, messagebox

import customtkinter as ctk

from ..config_manager import ConfigManager
from ..database import Database
from ..core import AutomationCore
from . import theme


class AutomationApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Chromium Automation Control Panel")
        self.geometry("1220x880")
        self.configure(fg_color=theme.BG_ROOT)
        ctk.set_appearance_mode("dark")

        # ---- Backend ----
        self.config_mgr = ConfigManager()
        self.db = Database()
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.core = AutomationCore(log=self._enqueue_log, database=self.db)

        # ---- UI ----
        self._build_nav()
        self._build_control_tab()
        self._build_numbers_tab()
        self._build_browser_tab()
        self._build_console_tab()

        self._fill_browser_form()
        self._refresh_numbers_list()

        self._poll_logs()
        self._poll_state()

    # ============================================================
    # Logging
    # ============================================================
    def _enqueue_log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.log_queue.put(f"[{ts}] {msg}")

    # ============================================================
    # Navigation (tabs)
    # ============================================================
    def _build_nav(self):
        self.tabview = ctk.CTkTabview(
            self,
            fg_color=theme.BG_PANEL,
            segmented_button_fg_color=theme.BG_PANEL2,
            segmented_button_selected_color=theme.NEON_PURPLE,
            segmented_button_selected_hover_color=theme.NEON_PURPLE,
            segmented_button_unselected_color=theme.BG_PANEL2,
            segmented_button_unselected_hover_color=theme.BG_INPUT,
            text_color=theme.TEXT_PRIMARY,
        )
        self.tabview.pack(fill="both", expand=True, padx=14, pady=14)

        self.tab_control = self.tabview.add("Control")
        self.tab_numbers = self.tabview.add("Numbers")
        self.tab_browser = self.tabview.add("Browser")
        self.tab_console = self.tabview.add("Console")

    # ============================================================
    # TAB 1: Control
    # ============================================================
    def _build_control_tab(self):
        parent = self.tab_control

        # --- buttons ---
        btn_frame = ctk.CTkFrame(parent, fg_color=theme.BG_PANEL2, corner_radius=10)
        btn_frame.pack(fill="x", padx=8, pady=8)

        self._neon_btn(btn_frame, "▶  START",  theme.NEON_GREEN,  self._on_start)
        self._neon_btn(btn_frame, "⏸  PAUSE",  theme.NEON_YELLOW, self._on_pause)
        self._neon_btn(btn_frame, "▶  RESUME", theme.NEON_BLUE,   self._on_resume)
        self._neon_btn(btn_frame, "⏹  STOP",   theme.NEON_RED,    self._on_stop)

        # --- counters ---
        cnt = ctk.CTkFrame(parent, fg_color="transparent")
        cnt.pack(fill="x", padx=8, pady=8)

        self.lbl_total      = self._counter(cnt, "Total",      "0", theme.NEON_PURPLE)
        self.lbl_pending    = self._counter(cnt, "Pending",    "0", theme.NEON_YELLOW)
        self.lbl_processing = self._counter(cnt, "Processing", "0", theme.NEON_BLUE)
        self.lbl_done       = self._counter(cnt, "Done",       "0", theme.NEON_GREEN)
        self.lbl_error      = self._counter(cnt, "Error",      "0", theme.NEON_RED)

        # --- workers ---
        self.lbl_workers = ctk.CTkLabel(
            parent, text="LIVE WORKERS  (0)",
            font=(theme.FONT_UI, 12, "bold"),
            text_color=theme.NEON_BLUE,
        )
        self.lbl_workers.pack(anchor="w", padx=12, pady=(10, 4))

        self.workers_container = ctk.CTkScrollableFrame(
            parent, fg_color=theme.BG_PANEL2)
        self.workers_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self.worker_rows: dict[int, dict] = {}

    def _neon_btn(self, parent, text, color, cmd):
        btn = ctk.CTkButton(
            parent, text=text, command=cmd,
            fg_color=theme.BG_INPUT, hover_color=color,
            text_color=color, border_color=color, border_width=2,
            font=(theme.FONT_UI, 13, "bold"),
            width=140, height=42, corner_radius=8,
        )
        btn.pack(side="left", padx=6, pady=8)
        return btn

    def _counter(self, parent, title, value, color):
        card = ctk.CTkFrame(parent, fg_color=theme.BG_PANEL2, corner_radius=8)
        card.pack(side="left", padx=4, fill="x", expand=True)
        ctk.CTkLabel(card, text=title,
                     font=(theme.FONT_UI, 10),
                     text_color=theme.TEXT_SECONDARY).pack(padx=8, pady=(6, 0))
        lbl = ctk.CTkLabel(card, text=value,
                           font=(theme.FONT_UI, 22, "bold"),
                           text_color=color)
        lbl.pack(padx=8, pady=(0, 8))
        return lbl

        # ============================================================
    # TAB 2: Numbers (UPDATED — DB live, filters, selection, import/export)
    # ============================================================
    def _build_numbers_tab(self):
        parent = self.tab_numbers

        # ---------- Input area ----------
        input_card = ctk.CTkFrame(parent, fg_color=theme.BG_PANEL2, corner_radius=10)
        input_card.pack(fill="x", padx=8, pady=8)

        ctk.CTkLabel(
            input_card, text="PASTE NUMBERS  (one per line)",
            font=(theme.FONT_UI, 11, "bold"),
            text_color=theme.NEON_PURPLE,
        ).pack(anchor="w", padx=10, pady=(8, 2))

        self.txt_numbers = ctk.CTkTextbox(
            input_card, fg_color="#0e0e0e",
            text_color=theme.TEXT_PRIMARY,
            border_color=theme.BORDER, border_width=1,
            font=(theme.FONT_MONO, 11), height=110,
        )
        self.txt_numbers.pack(fill="x", padx=10, pady=4)
        self.txt_numbers.bind("<KeyRelease>", self._update_input_count)

        row = ctk.CTkFrame(input_card, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(4, 10))

        self._mini_btn(row, "＋  ADD", theme.NEON_GREEN,
                       self._on_add_numbers).pack(side="left", padx=4)
        self._mini_btn(row, "CLEAR INPUT", theme.NEON_YELLOW,
                       lambda: self.txt_numbers.delete("1.0", "end")).pack(side="left", padx=4)
        self._mini_btn(row, "📥  IMPORT TXT", theme.NEON_BLUE,
                       self._on_import_txt).pack(side="left", padx=4)

        self.lbl_input_count = ctk.CTkLabel(
            row, text="0 numbers in input",
            font=(theme.FONT_MONO, 10),
            text_color=theme.TEXT_SECONDARY,
        )
        self.lbl_input_count.pack(side="right", padx=8)

        # ---------- Stats bar ----------
        stats = ctk.CTkFrame(parent, fg_color=theme.BG_PANEL2, corner_radius=10)
        stats.pack(fill="x", padx=8, pady=(0, 6))

        self.lbl_db_stats = ctk.CTkLabel(
            stats, text="DATABASE: 0 total",
            font=(theme.FONT_MONO, 11, "bold"),
            text_color=theme.TEXT_PRIMARY,
        )
        self.lbl_db_stats.pack(side="left", padx=10, pady=8)

        self._mini_btn(stats, "🗑 CLEAR ALL", theme.NEON_RED,
                       self._on_clear_db).pack(side="right", padx=4, pady=8)
        self._mini_btn(stats, "↻ RETRY FAILED", theme.NEON_YELLOW,
                       self._on_retry_failed).pack(side="right", padx=4, pady=8)

        # ---------- Filter / selection toolbar ----------
        toolbar = ctk.CTkFrame(parent, fg_color=theme.BG_PANEL2, corner_radius=10)
        toolbar.pack(fill="x", padx=8, pady=(0, 6))

        ctk.CTkLabel(toolbar, text="FILTER:",
                     font=(theme.FONT_UI, 10, "bold"),
                     text_color=theme.TEXT_SECONDARY).pack(side="left", padx=(10, 4), pady=8)

        self.opt_filter = ctk.CTkOptionMenu(
            toolbar,
            values=["all", "pending", "processing", "done", "error"],
            command=self._on_filter_change,
            fg_color=theme.BG_INPUT, button_color=theme.BG_INPUT,
            button_hover_color=theme.NEON_PURPLE,
            text_color=theme.TEXT_PRIMARY,
            dropdown_fg_color=theme.BG_PANEL2,
            dropdown_text_color=theme.TEXT_PRIMARY,
            font=(theme.FONT_UI, 11), width=130, height=30,
        )
        self.opt_filter.pack(side="left", padx=4, pady=8)
        self.opt_filter.set("all")

        self.lbl_filter_count = ctk.CTkLabel(
            toolbar, text="0 shown",
            font=(theme.FONT_MONO, 10),
            text_color=theme.TEXT_MUTED)
        self.lbl_filter_count.pack(side="left", padx=8)

        # right-side actions
        self._mini_btn(toolbar, "📤 EXPORT CURRENT", theme.NEON_GREEN,
                       self._on_export_filtered).pack(side="right", padx=2, pady=8)
        self._mini_btn(toolbar, "↺ RESET SELECTED", theme.NEON_YELLOW,
                       self._reset_selected).pack(side="right", padx=2, pady=8)
        self._mini_btn(toolbar, "☐ DESELECT ALL", theme.TEXT_SECONDARY,
                       self._deselect_all).pack(side="right", padx=2, pady=8)
        self._mini_btn(toolbar, "☑ SELECT ALL", theme.NEON_BLUE,
                       self._select_all).pack(side="right", padx=2, pady=8)

        # ---------- List ----------
        self.numbers_container = ctk.CTkScrollableFrame(
            parent, fg_color=theme.BG_PANEL2)
        self.numbers_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        # state
        self.number_rows: dict[int, dict] = {}
        self.selected_ids: set[int] = set()

    # ---------------- helpers ----------------
    def _mini_btn(self, parent, text, color, cmd):
        return ctk.CTkButton(
            parent, text=text, command=cmd,
            fg_color=theme.BG_INPUT, hover_color=color,
            text_color=color, border_color=color, border_width=2,
            font=(theme.FONT_UI, 10, "bold"),
            height=28, corner_radius=8,
        )

    def _update_input_count(self, event=None):
        lines = [l.strip() for l in self.txt_numbers.get("1.0", "end").split("\n") if l.strip()]
        self.lbl_input_count.configure(text=f"{len(lines)} numbers in input")

    def _status_color(self, status: str) -> str:
        return {
            "pending":    theme.NEON_YELLOW,
            "processing": theme.NEON_BLUE,
            "done":       theme.NEON_GREEN,
            "error":      theme.NEON_RED,
        }.get(status, theme.TEXT_SECONDARY)

    def _format_counts(self, counts: dict) -> str:
        total = sum(counts.values())
        return (f"DATABASE: {total} total  |  "
                f"{counts.get('pending', 0)} pending  |  "
                f"{counts.get('processing', 0)} processing  |  "
                f"{counts.get('done', 0)} done  |  "
                f"{counts.get('error', 0)} error")

    # ---------------- input handlers ----------------
    def _on_add_numbers(self):
        text = self.txt_numbers.get("1.0", "end")
        nums = [l.strip() for l in text.split("\n") if l.strip()]
        if not nums:
            messagebox.showinfo("Empty", "No numbers to add")
            return
        added, skipped = self.db.add_numbers(nums)
        self._enqueue_log(f"[DB] +{added} added, {skipped} duplicates skipped")
        self.txt_numbers.delete("1.0", "end")
        self._update_input_count()
        self._refresh_numbers_list(force=True)

    def _on_import_txt(self):
        path = filedialog.askopenfilename(
            title="Select numbers file",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            added, skipped = self.db.import_from_txt(path)
            self._enqueue_log(f"[DB] Imported: +{added}, dup {skipped} from {path}")
            self._refresh_numbers_list(force=True)
            messagebox.showinfo(
                "Import complete",
                f"Added: {added}\nDuplicates skipped: {skipped}")
        except Exception as e:
            messagebox.showerror("Import failed", str(e))

    # ---------------- toolbar handlers ----------------
    def _on_filter_change(self, _value=None):
        self._refresh_numbers_list(force=True)

    def _on_export_filtered(self):
        current = self.opt_filter.get()
        initial = "numbers_all.csv" if current == "all" else f"numbers_{current}.csv"
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile=initial,
        )
        if not path:
            return
        n = self.db.export_by_status(current, path)
        self._enqueue_log(f"[DB] Exported {n} rows ({current}) → {path}")
        messagebox.showinfo("Exported", f"Saved {n} rows to:\n{path}")

    def _select_all(self):
        for nid, w in self.number_rows.items():
            w["var"].set(True)
            self.selected_ids.add(nid)

    def _deselect_all(self):
        for nid, w in self.number_rows.items():
            w["var"].set(False)
        self.selected_ids.clear()

    def _on_select_toggle(self, num_id, is_selected):
        if is_selected:
            self.selected_ids.add(num_id)
        else:
            self.selected_ids.discard(num_id)

    def _reset_selected(self):
        if not self.selected_ids:
            messagebox.showinfo("No selection", "Tick checkboxes first")
            return

        # skip currently-processing ones (they are being worked on)
        all_rows = self.db.get_all()
        processing = {r[0] for r in all_rows if r[2] == "processing"}
        targets = [i for i in self.selected_ids if i not in processing]

        if not targets:
            messagebox.showinfo("Nothing to reset",
                                "All selected are processing")
            return

        n = self.db.reset_to_pending(targets)
        skipped = len(self.selected_ids) - len(targets)
        msg = f"[DB] {n} numbers → pending"
        if skipped:
            msg += f" ({skipped} processing skipped)"
        self._enqueue_log(msg)

        self.selected_ids.clear()
        self._refresh_numbers_list(force=True)

    # ---------------- row management ----------------
    def _create_number_row(self, num_id, number, status, err):
        row = ctk.CTkFrame(self.numbers_container,
                           fg_color=theme.BG_PANEL, corner_radius=6)
        row.pack(fill="x", padx=4, pady=2)

        # checkbox (selection state preserved)
        var = ctk.BooleanVar(value=(num_id in self.selected_ids))
        cb = ctk.CTkCheckBox(
            row, text="", width=24, variable=var,
            fg_color=theme.NEON_BLUE, hover_color=theme.NEON_BLUE,
            border_color=theme.BORDER, border_width=2,
            checkbox_width=18, checkbox_height=18,
            command=lambda i=num_id, v=var: self._on_select_toggle(i, v.get()),
        )
        cb.pack(side="left", padx=(8, 2))

        ctk.CTkLabel(row, text=f"#{num_id}", width=46,
                     font=(theme.FONT_MONO, 10),
                     text_color=theme.TEXT_MUTED).pack(side="left", padx=4)

        ctk.CTkLabel(row, text=number, width=170,
                     font=(theme.FONT_MONO, 11, "bold"),
                     text_color=theme.TEXT_PRIMARY,
                     anchor="w").pack(side="left", padx=4)

        lbl_status = ctk.CTkLabel(
            row, text=status.upper(), width=100,
            font=(theme.FONT_UI, 10, "bold"),
            text_color=self._status_color(status))
        lbl_status.pack(side="left", padx=4)

        lbl_err = ctk.CTkLabel(
            row, text=(err[:55] if err else ""),
            font=(theme.FONT_MONO, 9),
            text_color=theme.TEXT_MUTED, anchor="w")
        lbl_err.pack(side="left", padx=4, fill="x", expand=True)

        ctk.CTkButton(
            row, text="✕", width=28, height=24,
            fg_color=theme.BG_INPUT, hover_color=theme.NEON_RED,
            text_color=theme.NEON_RED,
            font=(theme.FONT_UI, 11, "bold"),
            command=lambda i=num_id, n=number: self._on_remove_number(i, n),
        ).pack(side="right", padx=4)

        return {
            "row": row, "var": var,
            "lbl_status": lbl_status, "lbl_err": lbl_err,
            "last_status": status, "last_err": err,
        }

    def _refresh_numbers_list(self, force: bool = False):
        """
        Incremental refresh — only updates changed rows.
        force=True → rebuild everything from scratch.
        """
        current_filter = self.opt_filter.get()
        rows = self.db.get_by_status(current_filter)
        visible_ids = {r[0] for r in rows}

        # ---- stats (cheap, always) ----
        counts = self.db.get_counts()
        self.lbl_db_stats.configure(text=self._format_counts(counts))
        self.lbl_filter_count.configure(text=f"{len(rows)} shown")

        # ---- force rebuild ----
        if force:
            for w in self.number_rows.values():
                w["row"].destroy()
            self.number_rows.clear()

        # ---- remove rows no longer visible ----
        for nid in list(self.number_rows.keys()):
            if nid not in visible_ids:
                self.number_rows.pop(nid)["row"].destroy()

        # ---- add new / update changed ----
        for i, (num_id, number, status, err, _updated) in enumerate(rows):
            if num_id not in self.number_rows:
                self.number_rows[num_id] = self._create_number_row(
                    num_id, number, status, err)
            else:
                w = self.number_rows[num_id]
                # only touch widgets if something actually changed
                if w["last_status"] != status:
                    w["lbl_status"].configure(
                        text=status.upper(),
                        text_color=self._status_color(status))
                    w["last_status"] = status
                if w["last_err"] != err:
                    w["lbl_err"].configure(text=(err[:55] if err else ""))
                    w["last_err"] = err

            # yield UI control periodically during large renders
            if i > 0 and i % 50 == 0:
                self.update_idletasks()

    # ---------------- row actions ----------------
    def _on_remove_number(self, num_id, number):
        self.db.remove_number(num_id)
        self.selected_ids.discard(num_id)
        self._enqueue_log(f"[DB] Removed {number}")
        self._refresh_numbers_list(force=True)

    def _on_clear_db(self):
        if messagebox.askyesno("Confirm", "Delete ALL numbers?"):
            self.db.clear_all()
            self.selected_ids.clear()
            self._enqueue_log("[DB] Cleared all")
            self._refresh_numbers_list(force=True)

    def _on_retry_failed(self):
        self.db.reset_errors_to_pending()
        self._enqueue_log("[DB] Errors → pending")
        self._refresh_numbers_list(force=True)

    # ============================================================
    # TAB 3: Browser settings
    # ============================================================
    def _build_browser_tab(self):
        scroll = ctk.CTkScrollableFrame(self.tab_browser, fg_color=theme.BG_PANEL2)
        scroll.pack(fill="both", expand=True, padx=8, pady=8)

        # Target
        self._section(scroll, "🎯  TARGET")
        g1 = self._grid(scroll, 1)
        self.ent_url = self._entry(g1, "Target URL", 0, 0, colspan=2)
        self.ent_chromium = self._entry(g1, "Chromium Directory (blank = default)", 1, 0, colspan=2)

        # Session, concurrency, close mode
        self._section(scroll, "🔧  SESSION, CONCURRENCY & CLOSE")
        g2 = self._grid(scroll, 3)
        self.opt_session = self._dropdown(g2, "Session Mode", ["fresh", "continue"], 0, 0)
        self.ent_max_concurrent = self._entry(g2, "Max Concurrent Browsers", 0, 1)
        self.ent_timeout = self._entry(g2, "Timeout (ms)", 0, 2)

        # NEW: close_mode dropdown
        self.opt_close_mode = self._dropdown(
            g2, "Page Close Mode", ["auto", "manual"], 1, 0
        )
        self.ent_user_dir = self._entry(g2, "User Data Dir (continue mode)", 1, 1)
        self.chk_headless = ctk.CTkCheckBox(
            g2, text="Headless",
            fg_color=theme.NEON_PURPLE, hover_color=theme.NEON_PURPLE,
            text_color=theme.TEXT_PRIMARY,
            border_color=theme.BORDER,
        )
        self.chk_headless.grid(row=1, column=2, padx=6, pady=6, sticky="w")

        # ---- SELECTOR SECTION REMOVED ----
        # selectors config.json theke pora hoy (process.py), UI te lagbe na

        # Delays
        self._section(scroll, "⏱  DELAYS (ms)")
        g4 = self._grid(scroll, 3)
        self.ent_after_goto = self._entry(g4, "After Page Load", 0, 0)
        self.ent_after_fill = self._entry(g4, "After Fill", 0, 1)
        self.ent_after_click = self._entry(g4, "After Submit Click", 0, 2)

        # Save
        sr = ctk.CTkFrame(scroll, fg_color="transparent")
        sr.pack(fill="x", padx=12, pady=16)
        ctk.CTkButton(
            sr, text="💾  SAVE SETTINGS", command=self._on_save_browser,
            fg_color=theme.BG_INPUT, hover_color=theme.NEON_PURPLE,
            text_color=theme.NEON_PURPLE,
            border_color=theme.NEON_PURPLE, border_width=2,
            font=(theme.FONT_UI, 13, "bold"),
            height=42, corner_radius=8,
        ).pack(side="left", padx=4)
        self.lbl_save_status = ctk.CTkLabel(
            sr, text="", font=(theme.FONT_MONO, 10),
            text_color=theme.NEON_GREEN)
        self.lbl_save_status.pack(side="left", padx=12)

    def _section(self, parent, title):
        ctk.CTkLabel(parent, text=title,
                     font=(theme.FONT_UI, 13, "bold"),
                     text_color=theme.NEON_PURPLE
                     ).pack(anchor="w", padx=12, pady=(14, 6))

    def _grid(self, parent, cols):
        g = ctk.CTkFrame(parent, fg_color="transparent")
        g.pack(fill="x", padx=12, pady=4)
        g.grid_columnconfigure(tuple(range(cols)), weight=1)
        return g

    def _entry(self, parent, label, row, col, colspan=1):
        cell = ctk.CTkFrame(parent, fg_color="transparent")
        cell.grid(row=row, column=col, columnspan=colspan,
                  padx=4, pady=4, sticky="ew")
        ctk.CTkLabel(cell, text=label, font=(theme.FONT_UI, 10),
                     text_color=theme.TEXT_SECONDARY).pack(anchor="w")
        e = ctk.CTkEntry(cell, fg_color=theme.BG_INPUT,
                         text_color=theme.TEXT_PRIMARY,
                         border_color=theme.BORDER, border_width=1,
                         font=(theme.FONT_UI, 11), height=32)
        e.pack(fill="x", pady=(2, 0))
        return e

    def _dropdown(self, parent, label, options, row, col):
        cell = ctk.CTkFrame(parent, fg_color="transparent")
        cell.grid(row=row, column=col, padx=4, pady=4, sticky="ew")
        ctk.CTkLabel(cell, text=label, font=(theme.FONT_UI, 10),
                     text_color=theme.TEXT_SECONDARY).pack(anchor="w")
        dd = ctk.CTkOptionMenu(
            cell, values=options,
            fg_color=theme.BG_INPUT, button_color=theme.BG_INPUT,
            button_hover_color=theme.NEON_PURPLE,
            text_color=theme.TEXT_PRIMARY,
            dropdown_fg_color=theme.BG_PANEL2,
            dropdown_text_color=theme.TEXT_PRIMARY,
            font=(theme.FONT_UI, 11), height=32,
        )
        dd.pack(fill="x", pady=(2, 0))
        return dd

    def _fill_browser_form(self):
        c = self.config_mgr.get()
        def se(e, v): e.delete(0, "end"); e.insert(0, str(v) if v is not None else "")

        se(self.ent_url, c["target_url"])
        se(self.ent_chromium, c.get("chromium_directory", ""))
        se(self.ent_user_dir, c.get("user_data_dir", "./user_data"))
        se(self.ent_max_concurrent, c.get("max_concurrent", 3))
        se(self.ent_timeout, c.get("timeout_ms", 30000))
        se(self.ent_after_goto, c["delays"].get("after_goto", 2000))
        se(self.ent_after_fill, c["delays"].get("after_fill", 500))
        se(self.ent_after_click, c["delays"].get("after_click", 1500))

        self.opt_session.set(c.get("session_mode", "fresh"))
        self.opt_close_mode.set(c.get("close_mode", "auto"))   # NEW

        if c.get("headless", False):
            self.chk_headless.select()
        else:
            self.chk_headless.deselect()

    def _read_browser_form(self):
        def ti(v, d=0):
            try: return int(v)
            except Exception: return d

        # selectors UI te nei, tai existing config theke preserve koro
        existing_selectors = self.config_mgr.get().get("selectors", {})

        return {
            "target_url": self.ent_url.get().strip(),
            "chromium_directory": self.ent_chromium.get().strip(),
            "user_data_dir": self.ent_user_dir.get().strip() or "./user_data",
            "session_mode": self.opt_session.get(),
            "close_mode": self.opt_close_mode.get(),           # NEW
            "max_concurrent": ti(self.ent_max_concurrent.get(), 3),
            "headless": bool(self.chk_headless.get()),
            "timeout_ms": ti(self.ent_timeout.get(), 30000),
            "selectors": existing_selectors,                    # preserved
            "delays": {
                "after_goto": ti(self.ent_after_goto.get(), 2000),
                "after_fill": ti(self.ent_after_fill.get(), 500),
                "after_click": ti(self.ent_after_click.get(), 1500),
            },
        }

    def _on_save_browser(self):
        self.config_mgr.update(**self._read_browser_form())
        self._enqueue_log("[UI] Browser settings saved ✔")
        self.lbl_save_status.configure(text="✔ Saved")
        self.after(2000, lambda: self.lbl_save_status.configure(text=""))

    # ============================================================
    # TAB 4: Console
    # ============================================================
    def _build_console_tab(self):
        parent = self.tab_console

        head = ctk.CTkFrame(parent, fg_color="transparent")
        head.pack(fill="x", padx=8, pady=(8, 4))
        ctk.CTkLabel(head, text="📜  LIVE CONSOLE",
                     font=(theme.FONT_UI, 12, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(side="left", padx=4)
        ctk.CTkButton(head, text="CLEAR", command=self._clear_log,
                      fg_color=theme.BG_INPUT, hover_color=theme.NEON_RED,
                      text_color=theme.TEXT_SECONDARY,
                      font=(theme.FONT_UI, 10, "bold"),
                      width=70, height=26, corner_radius=6).pack(side="right", padx=4)

        self.console = ctk.CTkTextbox(
            parent, fg_color="#0e0e0e",
            text_color=theme.NEON_GREEN,
            border_color=theme.BORDER, border_width=1,
            font=(theme.FONT_MONO, 11))
        self.console.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _clear_log(self):
        self.console.delete("1.0", "end")

    # ============================================================
    # Control handlers
    # ============================================================
    def _on_start(self):
        # save current browser settings first
        self._on_save_browser()
        cfg = self.config_mgr.get()
        self._enqueue_log("[UI] START clicked")
        self.core.start(cfg)

    def _on_pause(self):  self.core.pause()
    def _on_resume(self): self.core.resume()
    def _on_stop(self):   self.core.stop()

    # ============================================================
    # Polling
    # ============================================================
    def _poll_logs(self):
        while not self.log_queue.empty():
            self.console.insert("end", self.log_queue.get() + "\n")
            self.console.see("end")
        self.after(100, self._poll_logs)

    def _poll_state(self):
        # DB counters
        c = self.db.get_counts()
        self.lbl_total.configure(text=str(sum(c.values())))
        self.lbl_pending.configure(text=str(c.get("pending", 0)))
        self.lbl_processing.configure(text=str(c.get("processing", 0)))
        self.lbl_done.configure(text=str(c.get("done", 0)))
        self.lbl_error.configure(text=str(c.get("error", 0)))

        # Workers
        snap = self.core.get_snapshot()
        self.lbl_workers.configure(text=f"LIVE WORKERS  ({len(snap)})")

        active = {s[0] for s in snap}
        for wid in list(self.worker_rows.keys()):
            if wid not in active:
                self.worker_rows.pop(wid)["row"].destroy()

        for (wid, number, status) in snap:
            if wid not in self.worker_rows:
                self.worker_rows[wid] = self._create_worker_row(wid)
            w = self.worker_rows[wid]
            w["lbl_num"].configure(text=number)
            w["lbl_status"].configure(text=status.upper())
            
        try:
            if self.tabview.get() == "Numbers":
                self._refresh_numbers_list()   # incremental, cheap
        except Exception:
            pass
        
        self.after(500, self._poll_state)

    def _create_worker_row(self, wid):
        row = ctk.CTkFrame(self.workers_container,
                           fg_color=theme.BG_PANEL, corner_radius=6)
        row.pack(fill="x", padx=4, pady=2)

        ctk.CTkLabel(row, text=f"Worker {wid}", width=80,
                     font=(theme.FONT_MONO, 11, "bold"),
                     text_color=theme.NEON_PURPLE).pack(side="left", padx=8)

        lbl_num = ctk.CTkLabel(row, text="-", width=200,
                               font=(theme.FONT_MONO, 11),
                               text_color=theme.TEXT_PRIMARY,
                               anchor="w")
        lbl_num.pack(side="left", padx=8)

        lbl_status = ctk.CTkLabel(row, text="IDLE", width=100,
                                  font=(theme.FONT_UI, 10, "bold"),
                                  text_color=theme.NEON_BLUE)
        lbl_status.pack(side="right", padx=8)

        return {"row": row, "lbl_num": lbl_num, "lbl_status": lbl_status}