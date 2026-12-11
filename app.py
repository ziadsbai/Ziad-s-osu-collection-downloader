from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
import webbrowser

from core import (
    CollectError,
    Collection,
    download_collection,
    fetch_collection,
    load_config,
    save_config,
)

APP_NAME = "Ziad's osu collection downloader"
APP_VERSION = "1.0.0"

COLORS = {
    "bg": "#0B1020",
    "sidebar": "#0E1526",
    "panel": "#121B2E",
    "panel2": "#172239",
    "panel3": "#1B2943",
    "stroke": "#2A3956",
    "text": "#EFF3FF",
    "muted": "#97A6C3",
    "muted2": "#6F7F9F",
    "pink": "#F45B9B",
    "pink_hover": "#FF79B1",
    "green": "#52D8B2",
    "yellow": "#F2C879",
    "red": "#FF6B79",
    "blue": "#7EA5FF",
}

FONT = "Segoe UI"
MONO = "Cascadia Code"


def user_config_path() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return root / "ziads-osu-collection-downloader" / "config.json"


class OsuCollectApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME}  ·  {APP_VERSION}")
        self.geometry("1220x820")
        self.minsize(1040, 720)
        self.configure(bg=COLORS["bg"])
        self.option_add("*Font", (FONT, 10))

        self.config_path = user_config_path()
        self.config_data = load_config(self.config_path)
        self.events: queue.Queue[dict] = queue.Queue()
        self.collection: Collection | None = None
        self.is_inspecting = False
        self.is_downloading = False
        self.cancel_event: threading.Event | None = None
        self.current_page = "get"
        self.history: list[dict] = []
        self.log_lines: list[str] = []
        self.download_progress: dict = {}
        self.run_finished_summary: dict | None = None
        self.set_rows: dict[int, str] = {}
        self.set_statuses: dict[int, str] = {}

        self.collection_var = tk.StringVar(value=self.config_data.get("last_collection", ""))
        self.output_var = tk.StringVar(value=self.config_data.get("output_dir", ""))
        self.threads_var = tk.IntVar(value=self.config_data.get("threads", 8))
        self.include_video_var = tk.BooleanVar(value=self.config_data.get("include_video", True))
        self.overwrite_var = tk.BooleanVar(value=self.config_data.get("overwrite", False))
        self.auto_open_var = tk.BooleanVar(value=self.config_data.get("auto_open_folder", True))

        self._setup_styles()
        self._build_shell()
        self._show_page("get")
        self._poll_events()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI
    def _setup_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=COLORS["bg"])
        style.configure("Panel.TFrame", background=COLORS["panel"])
        style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=(FONT, 10))
        style.configure("Muted.TLabel", background=COLORS["bg"], foreground=COLORS["muted"], font=(FONT, 9))
        style.configure("Card.TLabel", background=COLORS["panel"], foreground=COLORS["text"], font=(FONT, 10))
        style.configure("CardMuted.TLabel", background=COLORS["panel"], foreground=COLORS["muted"], font=(FONT, 9))
        style.configure("Heading.TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=(FONT, 22, "bold"))
        style.configure("Subheading.TLabel", background=COLORS["bg"], foreground=COLORS["muted"], font=(FONT, 10))
        style.configure("Treeview", background=COLORS["panel2"], foreground=COLORS["text"], fieldbackground=COLORS["panel2"], rowheight=30, borderwidth=0, font=(FONT, 9))
        style.configure("Treeview.Heading", background=COLORS["panel3"], foreground=COLORS["muted"], relief="flat", font=(FONT, 9, "bold"))
        style.map("Treeview", background=[("selected", "#354465")], foreground=[("selected", "#FFFFFF")])
        style.configure("Horizontal.TProgressbar", troughcolor=COLORS["panel3"], background=COLORS["pink"], bordercolor=COLORS["panel3"], lightcolor=COLORS["pink"], darkcolor=COLORS["pink"], thickness=10)
        style.configure("TSpinbox", fieldbackground=COLORS["panel2"], foreground=COLORS["text"], background=COLORS["panel2"], arrowcolor=COLORS["muted"])
        style.configure("TEntry", fieldbackground=COLORS["panel2"], foreground=COLORS["text"], insertcolor=COLORS["text"], bordercolor=COLORS["stroke"], lightcolor=COLORS["stroke"], darkcolor=COLORS["stroke"], padding=9)
        style.configure("TCheckbutton", background=COLORS["panel"], foreground=COLORS["text"], focuscolor=COLORS["panel"], font=(FONT, 9))
        style.map("TCheckbutton", background=[("active", COLORS["panel"])], foreground=[("active", COLORS["text"])])

    def _build_shell(self) -> None:
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self.sidebar = tk.Frame(self, bg=COLORS["sidebar"], width=220)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        brand = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        brand.pack(fill="x", padx=20, pady=(24, 30))
        mark = tk.Canvas(brand, width=38, height=38, bg=COLORS["sidebar"], highlightthickness=0)
        mark.pack(side="left")
        mark.create_oval(2, 2, 36, 36, fill=COLORS["pink"], outline="")
        mark.create_text(19, 19, text="o!", fill="white", font=(FONT, 14, "bold"))
        brand_text = tk.Frame(brand, bg=COLORS["sidebar"])
        brand_text.pack(side="left", padx=(10, 0))
        tk.Label(brand_text, text="Ziad's osu", bg=COLORS["sidebar"], fg=COLORS["text"], font=(FONT, 14, "bold")).pack(anchor="w")
        tk.Label(brand_text, text="COLLECTION DOWNLOADER", bg=COLORS["sidebar"], fg=COLORS["muted2"], font=(FONT, 7, "bold")).pack(anchor="w", pady=(1, 0))

        tk.Label(self.sidebar, text="WORKSPACE", bg=COLORS["sidebar"], fg=COLORS["muted2"], font=(FONT, 8, "bold")).pack(anchor="w", padx=22, pady=(0, 10))
        self.nav_buttons: dict[str, tk.Button] = {}
        for key, icon, label in (("get", "↓", "Get maps"), ("downloads", "▤", "Downloads"), ("settings", "⚙", "Settings")):
            button = tk.Button(
                self.sidebar, text=f"  {icon}     {label}", anchor="w", bd=0,
                bg=COLORS["sidebar"], fg=COLORS["muted"], activebackground=COLORS["panel2"],
                activeforeground=COLORS["text"], font=(FONT, 10, "bold"), padx=14, pady=12,
                cursor="hand2", command=lambda page=key: self._show_page(page)
            )
            button.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[key] = button

        self.sidebar_spacer = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        self.sidebar_spacer.pack(fill="both", expand=True)
        side_bottom = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        side_bottom.pack(fill="x", padx=18, pady=18)
        tk.Frame(side_bottom, bg=COLORS["stroke"], height=1).pack(fill="x", pady=(0, 14))
        tk.Label(side_bottom, text="A cleaner way to collect maps.", bg=COLORS["sidebar"], fg=COLORS["muted"], font=(FONT, 8)).pack(anchor="w")
        tk.Label(side_bottom, text=f"Version {APP_VERSION}", bg=COLORS["sidebar"], fg=COLORS["muted2"], font=(FONT, 8)).pack(anchor="w", pady=(4, 0))

        self.content = tk.Frame(self, bg=COLORS["bg"])
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(1, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.topbar = tk.Frame(self.content, bg=COLORS["bg"], height=78)
        self.topbar.grid(row=0, column=0, sticky="ew", padx=34, pady=(22, 0))
        self.topbar.grid_columnconfigure(0, weight=1)
        self.page_title = tk.Label(self.topbar, text="Get maps", bg=COLORS["bg"], fg=COLORS["text"], font=(FONT, 22, "bold"))
        self.page_title.grid(row=0, column=0, sticky="w")
        self.page_subtitle = tk.Label(self.topbar, text="Download a collection and prepare it for osu!.", bg=COLORS["bg"], fg=COLORS["muted"], font=(FONT, 9))
        self.page_subtitle.grid(row=1, column=0, sticky="w", pady=(3, 0))
        self.api_pill = tk.Label(self.topbar, text="●  READY", bg=COLORS["panel2"], fg=COLORS["green"], font=(FONT, 8, "bold"), padx=12, pady=7)
        self.api_pill.grid(row=0, column=1, rowspan=2, sticky="e")

        self.page_host = tk.Frame(self.content, bg=COLORS["bg"])
        self.page_host.grid(row=1, column=0, sticky="nsew", padx=34, pady=(16, 28))
        self.page_host.grid_columnconfigure(0, weight=1)
        self.page_host.grid_rowconfigure(0, weight=1)

    def _show_page(self, page: str) -> None:
        self.current_page = page
        for key, button in self.nav_buttons.items():
            active = key == page
            button.configure(
                bg=COLORS["panel2"] if active else COLORS["sidebar"],
                fg=COLORS["pink"] if active else COLORS["muted"],
            )
        for child in self.page_host.winfo_children():
            child.destroy()
        titles = {
            "get": ("Get maps", "Download a collection and prepare it for osu!."),
            "downloads": ("Downloads", "Watch active jobs, completed sets, and failed maps."),
            "settings": ("Settings", "Tune the download experience and save your defaults."),
        }
        self.page_title.configure(text=titles[page][0])
        self.page_subtitle.configure(text=titles[page][1])
        if page == "get":
            self._build_get_page()
        elif page == "downloads":
            self._build_downloads_page()
        else:
            self._build_settings_page()

    def _card(self, parent: tk.Widget, padx: int = 18, pady: int = 16) -> tk.Frame:
        frame = tk.Frame(parent, bg=COLORS["panel"], highlightbackground=COLORS["stroke"], highlightthickness=1)
        frame.configure(padx=padx, pady=pady)
        return frame

    def _label(self, parent: tk.Widget, text: str, *, fg: str | None = None, size: int = 9, bold: bool = False, bg: str | None = None) -> tk.Label:
        return tk.Label(parent, text=text, bg=bg or COLORS["panel"], fg=fg or COLORS["text"], font=(FONT, size, "bold" if bold else "normal"))

    def _entry(self, parent: tk.Widget, variable: tk.StringVar, width: int | None = None) -> ttk.Entry:
        entry = ttk.Entry(parent, textvariable=variable, width=width or 40)
        entry.configure(style="TEntry")
        return entry

    def _button(self, parent: tk.Widget, text: str, command, *, primary: bool = False, compact: bool = False) -> tk.Button:
        bg = COLORS["pink"] if primary else COLORS["panel3"]
        active = COLORS["pink_hover"] if primary else "#263756"
        fg = "#FFFFFF" if primary else COLORS["text"]
        return tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg,
            activebackground=active, activeforeground="#FFFFFF", bd=0,
            padx=14 if compact else 18, pady=8 if compact else 11,
            font=(FONT, 9, "bold"), cursor="hand2",
            disabledforeground="#F9D7E4" if primary else COLORS["muted2"],
            highlightthickness=0, highlightbackground=bg,
            relief="flat", overrelief="flat",
        )

    # ----------------------------------------------------------- Get maps
    def _build_get_page(self) -> None:
        page = tk.Frame(self.page_host, bg=COLORS["bg"])
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        input_card = self._card(page, padx=20, pady=18)
        input_card.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        input_card.grid_columnconfigure(0, weight=1)
        title_row = tk.Frame(input_card, bg=COLORS["panel"])
        title_row.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._label(title_row, "COLLECTION SOURCE", fg=COLORS["pink"], size=8, bold=True).pack(side="left")
        self._label(title_row, "Paste a collection URL or its numeric ID", fg=COLORS["muted"], size=8).pack(side="right")
        self.collection_entry = self._entry(input_card, self.collection_var)
        self.collection_entry.grid(row=1, column=0, sticky="ew", pady=(12, 0), ipady=2)
        self.inspect_button = self._button(input_card, "Inspect collection  ↗", self._inspect_collection, compact=True)
        self.inspect_button.grid(row=1, column=1, padx=(12, 0), pady=(12, 0))
        self.collection_entry.bind("<Return>", lambda _event: self._inspect_collection())

        details_row = tk.Frame(page, bg=COLORS["bg"])
        details_row.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        details_row.grid_columnconfigure(0, weight=3)
        details_row.grid_columnconfigure(1, weight=2)

        details_card = self._card(details_row, padx=20, pady=16)
        details_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self._label(details_card, "COLLECTION DETAILS", fg=COLORS["muted"], size=8, bold=True).pack(anchor="w")
        self.collection_name_label = tk.Label(details_card, text="No collection loaded", bg=COLORS["panel"], fg=COLORS["text"], font=(FONT, 16, "bold"), anchor="w")
        self.collection_name_label.pack(fill="x", pady=(9, 4))
        self.collection_meta_label = tk.Label(details_card, text="Enter a collection ID or link, then press Inspect.", bg=COLORS["panel"], fg=COLORS["muted"], font=(FONT, 9), anchor="w", justify="left", wraplength=500)
        self.collection_meta_label.pack(fill="x")
        stats = tk.Frame(details_card, bg=COLORS["panel"])
        stats.pack(fill="x", pady=(15, 0))
        self.stat_sets = self._stat_tile(stats, "BEATMAPSETS", "—")
        self.stat_sets.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.stat_diffs = self._stat_tile(stats, "DIFFICULTIES", "—")
        self.stat_diffs.pack(side="left", fill="x", expand=True, padx=8)
        self.stat_favs = self._stat_tile(stats, "FAVOURITES", "—")
        self.stat_favs.pack(side="left", fill="x", expand=True, padx=(8, 0))

        settings_card = self._card(details_row, padx=18, pady=16)
        settings_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        self._label(settings_card, "DOWNLOAD OPTIONS", fg=COLORS["muted"], size=8, bold=True).pack(anchor="w")
        self._label(settings_card, "Save location", fg=COLORS["muted"], size=8).pack(anchor="w", pady=(12, 5))
        folder_row = tk.Frame(settings_card, bg=COLORS["panel"])
        folder_row.pack(fill="x")
        self.output_entry = ttk.Entry(folder_row, textvariable=self.output_var, style="TEntry")
        self.output_entry.pack(side="left", fill="x", expand=True, ipady=2)
        self._button(folder_row, "Browse", self._browse_output, compact=True).pack(side="left", padx=(7, 0))

        options_row = tk.Frame(settings_card, bg=COLORS["panel"])
        options_row.pack(fill="x", pady=(13, 0))
        self._label(options_row, "Parallel downloads", fg=COLORS["muted"], size=8).pack(side="left")
        self.threads_spin = ttk.Spinbox(options_row, from_=1, to=20, width=5, textvariable=self.threads_var, style="TSpinbox")
        self.threads_spin.pack(side="right")
        checks = tk.Frame(settings_card, bg=COLORS["panel"])
        checks.pack(fill="x", pady=(8, 0))
        ttk.Checkbutton(checks, text="Include videos when available", variable=self.include_video_var).pack(anchor="w", pady=3)
        ttk.Checkbutton(checks, text="Overwrite existing .osz files", variable=self.overwrite_var).pack(anchor="w", pady=3)

        lower = tk.Frame(page, bg=COLORS["bg"])
        lower.grid(row=2, column=0, sticky="nsew")
        lower.grid_columnconfigure(0, weight=1)
        lower.grid_rowconfigure(0, weight=1)
        preview_card = self._card(lower, padx=16, pady=12)
        preview_card.grid(row=0, column=0, sticky="nsew")
        preview_card.grid_rowconfigure(1, weight=1)
        preview_card.grid_columnconfigure(0, weight=1)
        header = tk.Frame(preview_card, bg=COLORS["panel"])
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._label(header, "BEATMAPSET PREVIEW", fg=COLORS["muted"], size=8, bold=True).pack(side="left")
        self.preview_note = self._label(header, "Waiting for collection details", fg=COLORS["muted2"], size=8)
        self.preview_note.pack(side="right")
        table_frame = tk.Frame(preview_card, bg=COLORS["panel"])
        table_frame.grid(row=1, column=0, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.preview_table = ttk.Treeview(table_frame, columns=("set", "diffs", "status"), show="headings", height=5)
        self.preview_table.heading("set", text="BEATMAPSET ID")
        self.preview_table.heading("diffs", text="DIFFICULTIES")
        self.preview_table.heading("status", text="STATUS")
        self.preview_table.column("set", width=150, anchor="w")
        self.preview_table.column("diffs", width=130, anchor="center")
        self.preview_table.column("status", width=180, anchor="w")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.preview_table.yview)
        self.preview_table.configure(yscrollcommand=scrollbar.set)
        self.preview_table.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        action_row = tk.Frame(page, bg=COLORS["bg"])
        action_row.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        action_row.grid_columnconfigure(0, weight=1)
        self.status_line = tk.Label(action_row, text="Ready when you are. Inspect a collection to begin.", bg=COLORS["bg"], fg=COLORS["muted"], font=(FONT, 9), anchor="w")
        self.status_line.grid(row=0, column=0, sticky="w")
        self.cancel_button = self._button(action_row, "Cancel run", self._cancel_download, compact=True)
        self.cancel_button.grid(row=0, column=1, padx=(0, 8))
        self.cancel_button.configure(state="disabled")
        self.download_button = self._button(action_row, "↓  Download collection", self._start_download, primary=True)
        self.download_button.grid(row=0, column=2)
        self.download_button.configure(state="normal" if self.collection and not self.is_downloading else "disabled")
        if self.collection:
            self._populate_collection_preview()

    def _populate_collection_preview(self) -> None:
        collection = self.collection
        if not collection:
            return
        if not hasattr(self, "preview_table") or not self.preview_table.winfo_exists():
            return
        self.collection_name_label.configure(text=collection.name)
        description = collection.description[:180] + ("…" if len(collection.description) > 180 else "")
        self.collection_meta_label.configure(
            text=f"by {collection.uploader}   ·   ID {collection.collection_id}   ·   {description or 'Ready to download.'}"
        )
        self._set_stat(self.stat_sets, str(collection.set_count))
        self._set_stat(self.stat_diffs, str(len(collection.checksums)))
        self._set_stat(self.stat_favs, f"{collection.favourites:,}")
        self.preview_note.configure(text=f"{collection.set_count} sets · {len(collection.checksums)} checksums")
        for row in self.preview_table.get_children():
            self.preview_table.delete(row)
        self.set_rows.clear()
        for item in collection.beatmapsets:
            status = self.set_statuses.get(item.set_id, "Ready")
            row_id = self.preview_table.insert("", "end", values=(item.set_id, len(item.beatmap_ids), status))
            self.set_rows[item.set_id] = row_id
        if hasattr(self, "download_button") and self.download_button.winfo_exists():
            self.download_button.configure(state="normal" if not self.is_downloading else "disabled")
        if hasattr(self, "status_line") and self.status_line.winfo_exists():
            missing = f" · {len(collection.unknown_checksums)} mapsets with unavailable checksums" if collection.unknown_checksums else ""
            self.status_line.configure(text=f"Collection loaded. {collection.set_count} beatmapsets ready to process{missing}.")

    def _stat_tile(self, parent: tk.Widget, heading: str, value: str) -> tk.Frame:
        tile = tk.Frame(parent, bg=COLORS["panel2"], padx=11, pady=8)
        tk.Label(tile, text=heading, bg=COLORS["panel2"], fg=COLORS["muted2"], font=(FONT, 7, "bold")).pack(anchor="w")
        value_label = tk.Label(tile, text=value, bg=COLORS["panel2"], fg=COLORS["text"], font=(FONT, 14, "bold"))
        value_label.pack(anchor="w", pady=(3, 0))
        tile.value_label = value_label  # type: ignore[attr-defined]
        return tile

    # ------------------------------------------------------------ Downloads
    def _build_downloads_page(self) -> None:
        page = tk.Frame(self.page_host, bg=COLORS["bg"])
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        summary = tk.Frame(page, bg=COLORS["bg"])
        summary.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        self.dl_total = self._stat_tile(summary, "TOTAL SETS", "0")
        self.dl_total.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.dl_done = self._stat_tile(summary, "DOWNLOADED", "0")
        self.dl_done.pack(side="left", fill="x", expand=True, padx=8)
        self.dl_skipped = self._stat_tile(summary, "SKIPPED", "0")
        self.dl_skipped.pack(side="left", fill="x", expand=True, padx=8)
        self.dl_failed = self._stat_tile(summary, "FAILED", "0")
        self.dl_failed.pack(side="left", fill="x", expand=True, padx=(8, 0))

        progress_card = self._card(page, padx=18, pady=16)
        progress_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        top = tk.Frame(progress_card, bg=COLORS["panel"])
        top.pack(fill="x")
        self._label(top, "CURRENT RUN", fg=COLORS["muted"], size=8, bold=True).pack(side="left")
        self.progress_text = self._label(top, "No active download", fg=COLORS["muted"], size=8)
        self.progress_text.pack(side="right", padx=(12, 0))
        self.cancel_button = self._button(top, "Cancel run", self._cancel_download, compact=True)
        self.cancel_button.pack(side="right")
        self.cancel_button.configure(state="normal" if self.is_downloading else "disabled")
        self.retry_button = self._button(top, "Retry missing / failed", self._retry_failed, compact=True)
        self.retry_button.pack(side="right", padx=(0, 8))
        self.retry_button.configure(state="normal" if self.collection and not self.is_downloading else "disabled")
        self.progress_bar = ttk.Progressbar(progress_card, mode="determinate", maximum=100, value=0, style="Horizontal.TProgressbar")
        self.progress_bar.pack(fill="x", pady=(13, 0))

        log_card = self._card(page, padx=16, pady=12)
        log_card.grid(row=2, column=0, sticky="nsew")
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)
        log_head = tk.Frame(log_card, bg=COLORS["panel"])
        log_head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._label(log_head, "ACTIVITY LOG", fg=COLORS["muted"], size=8, bold=True).pack(side="left")
        self._button(log_head, "Clear", self._clear_log, compact=True).pack(side="right")
        self.log_text = tk.Text(log_card, bg="#0B1220", fg="#C7D2E9", insertbackground=COLORS["text"], relief="flat", bd=0, font=(MONO, 9), wrap="word", padx=12, pady=12)
        self.log_text.grid(row=1, column=0, sticky="nsew")
        self.log_text.configure(state="disabled")
        if self.log_lines:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", "\n".join(self.log_lines[-1200:]) + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        else:
            self._append_log("Downloads will appear here when you start a run.")
        if self.download_progress:
            state = self.download_progress
            total = max(1, int(state.get("total", 1)))
            completed = int(state.get("completed", 0))
            self.progress_bar.configure(value=completed / total * 100)
            self.progress_text.configure(text=f"{completed} / {total} beatmapsets  ·  {completed / total * 100:.0f}%")
            self._set_stat(self.dl_total, str(state.get("total", 0)))
            self._set_stat(self.dl_done, str(state.get("downloaded", 0)))
            self._set_stat(self.dl_skipped, str(state.get("skipped", 0)))
            self._set_stat(self.dl_failed, str(state.get("failed", 0)))
        if self.run_finished_summary:
            self.progress_text.configure(text=f"Run complete · {self.run_finished_summary.get('downloaded', 0)} downloaded")

    # -------------------------------------------------------------- Settings
    def _build_settings_page(self) -> None:
        page = tk.Frame(self.page_host, bg=COLORS["bg"])
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)

        general = self._card(page, padx=22, pady=20)
        general.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        self._label(general, "GENERAL", fg=COLORS["pink"], size=8, bold=True).pack(anchor="w")
        self._label(general, "Default download folder", fg=COLORS["muted"], size=9).pack(anchor="w", pady=(16, 5))
        folder_row = tk.Frame(general, bg=COLORS["panel"])
        folder_row.pack(fill="x")
        self.settings_output_entry = ttk.Entry(folder_row, textvariable=self.output_var, style="TEntry")
        self.settings_output_entry.pack(side="left", fill="x", expand=True, ipady=3)
        self._button(folder_row, "Browse", self._browse_output, compact=True).pack(side="left", padx=(8, 0))

        values = tk.Frame(general, bg=COLORS["panel"])
        values.pack(fill="x", pady=(17, 0))
        self._label(values, "Default parallel downloads", fg=COLORS["muted"], size=9).pack(side="left")
        ttk.Spinbox(values, from_=1, to=20, width=6, textvariable=self.threads_var, style="TSpinbox").pack(side="right")

        options = self._card(page, padx=22, pady=20)
        options.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        self._label(options, "DOWNLOAD BEHAVIOUR", fg=COLORS["pink"], size=8, bold=True).pack(anchor="w")
        ttk.Checkbutton(options, text="Include beatmap videos when a mirror supports it", variable=self.include_video_var).pack(anchor="w", pady=(15, 7))
        ttk.Checkbutton(options, text="Overwrite existing .osz files", variable=self.overwrite_var).pack(anchor="w", pady=7)
        ttk.Checkbutton(options, text="Open the output folder when a run finishes", variable=self.auto_open_var).pack(anchor="w", pady=7)

        footer = tk.Frame(page, bg=COLORS["bg"])
        footer.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self._button(footer, "Save settings", self._save_settings, primary=True).pack(side="left")
        tk.Label(footer, text="Settings are also saved automatically when the app closes.", bg=COLORS["bg"], fg=COLORS["muted"], font=(FONT, 9)).pack(side="left", padx=14)

        about = self._card(page, padx=22, pady=18)
        about.grid(row=3, column=0, sticky="ew", pady=(18, 0))
        self._label(about, "ABOUT THIS BUILD", fg=COLORS["muted"], size=8, bold=True).pack(anchor="w")
        tk.Label(about, text="A desktop-first collection downloader inspired by the public osu!collect workflow.", bg=COLORS["panel"], fg=COLORS["text"], font=(FONT, 10), anchor="w").pack(fill="x", pady=(9, 3))
        tk.Label(about, text="Collection metadata comes from osu!collector. Beatmap files are fetched from public mirrors with automatic fallback.", bg=COLORS["panel"], fg=COLORS["muted"], font=(FONT, 9), anchor="w", justify="left", wraplength=800).pack(fill="x")
        link = tk.Label(about, text="Original project and documentation  ↗", bg=COLORS["panel"], fg=COLORS["pink"], font=(FONT, 9, "bold"), cursor="hand2")
        link.pack(anchor="w", pady=(10, 0))
        link.bind("<Button-1>", lambda _e: webbrowser.open("https://github.com/uwuclxdy/osu-collect"))

    # ----------------------------------------------------------- Operations
    def _browse_output(self) -> None:
        current = self.output_var.get().strip() or str(Path.home())
        selected = filedialog.askdirectory(initialdir=current, title="Choose your osu! collection folder")
        if selected:
            self.output_var.set(selected)
            self._persist_config()

    def _inspect_collection(self) -> None:
        if self.is_inspecting or self.is_downloading:
            return
        value = self.collection_var.get().strip()
        if not value:
            messagebox.showinfo("Collection required", "Paste an osu!collector URL or numeric collection ID first.")
            return
        self.is_inspecting = True
        self.inspect_button.configure(state="disabled", text="Inspecting…")
        self.download_button.configure(state="disabled")
        self.api_pill.configure(text="●  CONNECTING", fg=COLORS["yellow"])
        self.status_line.configure(text="Fetching collection details from osu!collector…")
        self._append_log(f"Inspecting collection: {value}")

        def task() -> None:
            try:
                collection = fetch_collection(value)
                self.events.put({"type": "inspect_done", "collection": collection})
            except Exception as exc:
                self.events.put({"type": "inspect_error", "error": str(exc)})

        threading.Thread(target=task, name="collection-inspect", daemon=True).start()

    def _start_download(self, *, retry: bool = False) -> None:
        if self.is_downloading or not self.collection:
            return
        output = self.output_var.get().strip()
        if not output:
            messagebox.showwarning("Choose a folder", "Select where the .osz files and collection.db should be saved.")
            return
        try:
            threads = max(1, min(20, int(self.threads_var.get())))
        except (ValueError, tk.TclError):
            messagebox.showwarning("Invalid thread count", "Parallel downloads must be between 1 and 20.")
            return
        self.threads_var.set(threads)
        collection = self.collection
        include_video = bool(self.include_video_var.get())
        run_overwrite = False if retry else bool(self.overwrite_var.get())
        self.is_downloading = True
        self.cancel_event = threading.Event()
        self.download_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.inspect_button.configure(state="disabled")
        self.status_line.configure(text="Download running · progress is shown in the Downloads tab.")
        self.api_pill.configure(text="●  DOWNLOADING", fg=COLORS["pink"])
        self._show_page("downloads")
        self._append_log(f"Started: {collection.name} · {len(collection.beatmapsets)} beatmapsets")
        self._append_log(f"Using {threads} parallel downloads · overwrite={run_overwrite} · video={include_video}")
        if retry:
            self._append_log("Retry mode: valid .osz files are kept; missing or invalid files are attempted again.")
        self._reset_download_stats(len(collection.beatmapsets))
        self._persist_config()

        cancel = self.cancel_event

        def on_progress(event: dict) -> None:
            self.events.put(event)

        def task() -> None:
            try:
                summary = download_collection(
                    collection,
                    output,
                    threads=threads,
                    overwrite=run_overwrite,
                    include_video=include_video,
                    cancel_event=cancel,
                    progress=on_progress,
                )
                self.events.put({"type": "run_result", "summary": summary})
            except Exception as exc:
                self.events.put({"type": "run_error", "error": str(exc)})

        threading.Thread(target=task, name="osu-download-run", daemon=True).start()

    def _retry_failed(self) -> None:
        if not self.collection or self.is_downloading:
            return
        # Reuse the collection and target folder. Successful valid archives are
        # skipped, so this pass naturally concentrates on anything still missing.
        self._show_page("get")
        self._start_download(retry=True)

    def _cancel_download(self) -> None:
        if self.cancel_event and self.is_downloading:
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled", text="Cancelling…")
            self._append_log("Cancellation requested. Active transfers will stop at the next safe read boundary.")

    def _reset_download_stats(self, total: int) -> None:
        self.download_progress = {"total": total, "completed": 0, "downloaded": 0, "skipped": 0, "failed": 0, "cancelled": 0}
        self.run_finished_summary = None
        self._set_stat(self.dl_total, str(total))
        self._set_stat(self.dl_done, "0")
        self._set_stat(self.dl_skipped, "0")
        self._set_stat(self.dl_failed, "0")
        self.progress_bar.configure(value=0)
        self.progress_text.configure(text=f"0 / {total} beatmapsets")

    def _set_stat(self, tile: tk.Frame, value: str) -> None:
        tile.value_label.configure(text=value)  # type: ignore[attr-defined]

    def _append_log(self, message: str) -> None:
        self.log_lines.append(str(message))
        if len(self.log_lines) > 2000:
            self.log_lines = self.log_lines[-1600:]
        if not hasattr(self, "log_text") or not self.log_text.winfo_exists():
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_lines.clear()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _persist_config(self) -> None:
        try:
            saved_threads = max(1, min(20, int(self.threads_var.get() or 8)))
        except (ValueError, tk.TclError):
            saved_threads = 8
        self.config_data.update({
            "output_dir": self.output_var.get().strip(),
            "threads": saved_threads,
            "include_video": bool(self.include_video_var.get()),
            "overwrite": bool(self.overwrite_var.get()),
            "auto_open_folder": bool(self.auto_open_var.get()),
            "last_collection": self.collection_var.get().strip(),
        })
        try:
            save_config(self.config_path, self.config_data)
        except OSError as exc:
            self._append_log(f"Could not save settings: {exc}")

    def _save_settings(self) -> None:
        self._persist_config()
        messagebox.showinfo("Settings saved", "Your download settings have been saved.")

    def _open_folder(self, path: str) -> None:
        try:
            folder = str(Path(path).resolve())
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as exc:
            messagebox.showwarning("Could not open folder", str(exc))

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event.get("type")
                if kind == "inspect_done":
                    self._on_inspect_done(event["collection"])
                elif kind == "inspect_error":
                    self.is_inspecting = False
                    if hasattr(self, "inspect_button") and self.inspect_button.winfo_exists():
                        self.inspect_button.configure(state="normal", text="Inspect collection  ↗")
                    self.api_pill.configure(text="●  CHECK INPUT", fg=COLORS["red"])
                    if hasattr(self, "status_line") and self.status_line.winfo_exists():
                        self.status_line.configure(text="Collection could not be loaded.")
                    self._append_log(f"Inspect failed: {event['error']}")
                    messagebox.showerror("Could not inspect collection", event["error"])
                elif kind == "log":
                    self._append_log(str(event.get("message", "")))
                elif kind == "progress":
                    self._on_progress(event)
                elif kind == "done":
                    self._append_log("Download worker finished processing the queue.")
                elif kind == "run_result":
                    self._on_run_done(event["summary"])
                elif kind == "run_error":
                    self._on_run_error(event["error"])
        except queue.Empty:
            pass
        self.after(120, self._poll_events)

    def _on_inspect_done(self, collection: Collection) -> None:
        self.collection = collection
        self.is_inspecting = False
        if self.current_page != "get":
            self._show_page("get")
        if hasattr(self, "inspect_button") and self.inspect_button.winfo_exists():
            self.inspect_button.configure(state="normal", text="Inspect collection  ↗")
        if hasattr(self, "download_button") and self.download_button.winfo_exists():
            self.download_button.configure(state="normal")
        self.api_pill.configure(text="●  COLLECTION LOADED", fg=COLORS["green"])
        self._populate_collection_preview()
        self._append_log(f"Loaded ‘{collection.name}’ · {collection.set_count} beatmapsets · {len(collection.checksums)} difficulty checksums")
        if collection.unknown_checksums:
            self._append_log(f"Note: {len(collection.unknown_checksums)} mapsets have unavailable checksums in the source data.")
        self._persist_config()

    def _on_progress(self, event: dict) -> None:
        if event.get("type") != "progress":
            return
        completed = int(event.get("completed", 0))
        total = max(1, int(event.get("total", 1)))
        self.download_progress = {
            "completed": completed, "total": total,
            "downloaded": int(event.get("downloaded", 0)),
            "skipped": int(event.get("skipped", 0)),
            "failed": int(event.get("failed", 0)),
            "cancelled": int(event.get("cancelled", 0)),
        }
        pct = completed / total * 100
        if hasattr(self, "progress_bar") and self.progress_bar.winfo_exists():
            self.progress_bar.configure(value=pct)
            self.progress_text.configure(text=f"{completed} / {total} beatmapsets  ·  {pct:.0f}%")
            self._set_stat(self.dl_done, str(event.get("downloaded", 0)))
            self._set_stat(self.dl_skipped, str(event.get("skipped", 0)))
            self._set_stat(self.dl_failed, str(event.get("failed", 0)))
        set_id = int(event.get("set_id", 0))
        status = str(event.get("status", ""))
        detail = str(event.get("detail", ""))
        if set_id and status:
            self.set_statuses[set_id] = {"downloaded": "Downloaded", "skipped": "Already exists", "failed": "Failed", "cancelled": "Cancelled"}.get(status, status.title())
        if set_id in self.set_rows and hasattr(self, "preview_table") and self.preview_table.winfo_exists():
            label = {"downloaded": "Downloaded", "skipped": "Already exists", "failed": "Failed", "cancelled": "Cancelled"}.get(status, status.title())
            try:
                self.preview_table.set(self.set_rows[set_id], "status", label)
            except tk.TclError:
                pass
        if status:
            self._append_log(f"[{status.upper():9}] {set_id}  ·  {detail}")

    def _on_run_done(self, summary: dict) -> None:
        self.is_downloading = False
        self.run_finished_summary = summary
        self.cancel_event = None
        if hasattr(self, "cancel_button") and self.cancel_button.winfo_exists():
            self.cancel_button.configure(state="disabled", text="Cancel run")
        if hasattr(self, "retry_button") and self.retry_button.winfo_exists():
            self.retry_button.configure(state="normal" if self.collection else "disabled")
        if hasattr(self, "inspect_button") and self.inspect_button.winfo_exists():
            self.inspect_button.configure(state="normal")
        if hasattr(self, "download_button") and self.download_button.winfo_exists():
            self.download_button.configure(state="normal" if self.collection else "disabled")
        self.api_pill.configure(text="●  RUN COMPLETE", fg=COLORS["green"] if not summary.get("failed") else COLORS["yellow"])
        if hasattr(self, "status_line") and self.status_line.winfo_exists():
            self.status_line.configure(text=f"Finished · {summary['downloaded']} downloaded · {summary['skipped']} skipped · {summary['failed']} failed.")
        self._append_log("—" * 54)
        self._append_log(f"Finished ‘{summary['name']}’ in {summary['elapsed_seconds']}s")
        self._append_log(f"Downloaded {summary['downloaded']} · skipped {summary['skipped']} · failed {summary['failed']} · cancelled {summary['cancelled']}")
        if summary.get("collection_db"):
            self._append_log(f"Collection database: {summary['collection_db']}")
        elif summary.get("collection_db_error"):
            self._append_log(f"Collection database error: {summary['collection_db_error']}")
        self.history.insert(0, summary)
        if self.current_page == "downloads" and hasattr(self, "progress_text") and self.progress_text.winfo_exists():
            self.progress_text.configure(text=f"Run complete · {summary['downloaded']} downloaded")
        if self.auto_open_var.get() and summary.get("output_dir"):
            self._open_folder(summary["output_dir"])
        self._persist_config()

    def _on_run_error(self, error: str) -> None:
        self.is_downloading = False
        self.cancel_event = None
        self.api_pill.configure(text="●  RUN ERROR", fg=COLORS["red"])
        self._append_log(f"Run failed: {error}")
        if hasattr(self, "cancel_button") and self.cancel_button.winfo_exists():
            self.cancel_button.configure(state="disabled", text="Cancel run")
        if hasattr(self, "retry_button") and self.retry_button.winfo_exists():
            self.retry_button.configure(state="normal" if self.collection else "disabled")
        if hasattr(self, "inspect_button") and self.inspect_button.winfo_exists():
            self.inspect_button.configure(state="normal")
        if hasattr(self, "download_button") and self.download_button.winfo_exists():
            self.download_button.configure(state="normal" if self.collection else "disabled")
        messagebox.showerror("Download failed", error)

    def _on_close(self) -> None:
        if self.is_downloading:
            if not messagebox.askyesno("Download still running", "A download is still active. Cancel it and close the app?"):
                return
            if self.cancel_event:
                self.cancel_event.set()
        self._persist_config()
        self.destroy()


def main() -> None:
    app = OsuCollectApp()
    app.mainloop()


if __name__ == "__main__":
    main()
