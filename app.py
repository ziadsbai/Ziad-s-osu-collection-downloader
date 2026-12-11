from __future__ import annotations

import io
import json
import math
import os
import queue
import secrets
import subprocess
import sys
import threading
import tkinter as tk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from urllib.request import Request, urlopen
import webbrowser

from PIL import Image, ImageOps, ImageTk

from core import (
    CollectError,
    Collection,
    download_collection,
    fetch_collection,
    load_config,
    save_config,
)
from collector_browser import collection_id_from_url

APP_NAME = "Ziad's osu collection downloader"
APP_VERSION = "1.4.0"

COLORS = {
    "bg": "#080D19",
    "sidebar": "#0B1323",
    "panel": "#111B2E",
    "panel2": "#17253B",
    "panel3": "#20314B",
    "stroke": "#2B3F5E",
    "text": "#F4F6FF",
    "muted": "#A5B4D0",
    "muted2": "#7486A7",
    "pink": "#FF5F9F",
    "pink_hover": "#FF83B7",
    "green": "#58E3B8",
    "yellow": "#F4C97A",
    "red": "#FF6E81",
    "blue": "#87B0FF",
    "purple": "#B69CFF",
    "surface": "#0D1728",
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
        self.geometry("1340x880")
        self.minsize(1080, 740)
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
        self.download_rows: dict[int, str] = {}
        self.map_names: dict[int, str] = {}
        self.set_statuses: dict[int, str] = {}
        self.map_search_var = tk.StringVar(value="")
        self.map_sort_var = tk.StringVar(value="Artist A–Z")
        raw_collected_mapsets = self.config_data.get("collected_mapsets", [])
        if not isinstance(raw_collected_mapsets, (list, tuple, set)):
            raw_collected_mapsets = []
        self.collected_set_ids: set[int] = {
            int(value) for value in raw_collected_mapsets if str(value).isdigit()
        }
        self.selected_set_id: int | None = None
        self.cover_cache: dict[int, ImageTk.PhotoImage] = {}
        self.cover_requests: set[int] = set()
        self.reduce_motion_var = tk.BooleanVar(value=bool(self.config_data.get("reduce_motion", False)))
        self.collector_callback_server: ThreadingHTTPServer | None = None
        self.collector_callback_token = ""
        self.collector_browser_process: subprocess.Popen | None = None
        self.collector_request_lock = threading.Lock()
        self.collector_request_pending = False
        self.download_after_inspection = False
        self._animation_phase = 0.0
        self._activity_phase = 0

        self.collection_var = tk.StringVar(value=self.config_data.get("last_collection", ""))
        self.output_var = tk.StringVar(value=self.config_data.get("output_dir", ""))
        self.threads_var = tk.IntVar(value=self.config_data.get("threads", 8))
        self.include_video_var = tk.BooleanVar(value=self.config_data.get("include_video", True))
        self.overwrite_var = tk.BooleanVar(value=self.config_data.get("overwrite", False))
        self.auto_open_var = tk.BooleanVar(value=self.config_data.get("auto_open_folder", True))

        self._setup_styles()
        self._build_shell()
        self._show_page("get")
        self._animate_brand()
        self.bind_all("<Control-k>", self._focus_map_search)
        self.bind_all("<Control-K>", self._focus_map_search)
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
        style.configure("Heading.TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=(FONT, 24, "bold"))
        style.configure("Subheading.TLabel", background=COLORS["bg"], foreground=COLORS["muted"], font=(FONT, 10))

        style.configure(
            "Treeview",
            background=COLORS["surface"],
            foreground=COLORS["text"],
            fieldbackground=COLORS["surface"],
            rowheight=40,
            borderwidth=0,
            font=(FONT, 9),
            relief="flat",
        )
        style.configure(
            "Treeview.Heading",
            background=COLORS["panel3"],
            foreground=COLORS["muted"],
            relief="flat",
            borderwidth=0,
            padding=(10, 10),
            font=(FONT, 8, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#354C70")],
            foreground=[("selected", "#FFFFFF")],
        )
        style.map("TEntry", bordercolor=[("focus", COLORS["pink"])], lightcolor=[("focus", COLORS["pink"])])
        style.configure("TCombobox", fieldbackground=COLORS["surface"], foreground=COLORS["text"],
                        background=COLORS["panel2"], arrowcolor=COLORS["muted"], padding=8)
        style.map("TCombobox", fieldbackground=[("readonly", COLORS["surface"])],
                  foreground=[("readonly", COLORS["text"])])
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor=COLORS["panel3"],
            background=COLORS["pink"],
            bordercolor=COLORS["panel3"],
            lightcolor=COLORS["pink"],
            darkcolor=COLORS["pink"],
            thickness=12,
        )
        style.configure(
            "TSpinbox",
            fieldbackground=COLORS["surface"],
            foreground=COLORS["text"],
            background=COLORS["panel2"],
            arrowcolor=COLORS["muted"],
            padding=7,
        )
        style.configure(
            "TEntry",
            fieldbackground=COLORS["surface"],
            foreground=COLORS["text"],
            insertcolor=COLORS["text"],
            bordercolor=COLORS["stroke"],
            lightcolor=COLORS["stroke"],
            darkcolor=COLORS["stroke"],
            padding=10,
        )
        style.configure(
            "TCheckbutton",
            background=COLORS["panel"],
            foreground=COLORS["text"],
            focuscolor=COLORS["panel"],
            padding=4,
            font=(FONT, 9),
        )
        style.map(
            "TCheckbutton",
            background=[("active", COLORS["panel"])],
            foreground=[("active", COLORS["text"])],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=COLORS["panel3"],
            troughcolor=COLORS["panel"],
            bordercolor=COLORS["panel"],
            arrowcolor=COLORS["muted"],
        )

    def _build_shell(self) -> None:
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        # Sidebar: compact brand block, clear navigation hierarchy and a quiet footer.
        self.sidebar = tk.Frame(self, bg=COLORS["sidebar"], width=236)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        tk.Frame(self.sidebar, bg=COLORS["pink"], width=3).place(x=0, y=0, relheight=1)

        brand = tk.Frame(
            self.sidebar,
            bg=COLORS["panel"],
            highlightbackground=COLORS["stroke"],
            highlightthickness=1,
        )
        brand.pack(fill="x", padx=17, pady=(22, 28))
        brand_inner = tk.Frame(brand, bg=COLORS["panel"])
        brand_inner.pack(fill="x", padx=12, pady=13)

        mark = tk.Canvas(brand_inner, width=44, height=44, bg=COLORS["panel"], highlightthickness=0)
        mark.pack(side="left")
        self.brand_mark = mark
        self.brand_ring = mark.create_oval(2, 2, 42, 42, outline=COLORS["pink"], width=2)
        mark.create_oval(6, 6, 38, 38, fill=COLORS["pink"], outline="")
        mark.create_oval(9, 9, 35, 35, fill="#FF8AB9", outline="")
        mark.create_text(22, 22, text="o!", fill="#FFFFFF", font=(FONT, 15, "bold"))

        brand_text = tk.Frame(brand_inner, bg=COLORS["panel"])
        brand_text.pack(side="left", padx=(10, 0))
        tk.Label(
            brand_text,
            text="ZIAD'S OSU",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=(FONT, 12, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand_text,
            text="COLLECTION STUDIO",
            bg=COLORS["panel"],
            fg=COLORS["muted2"],
            font=(FONT, 7, "bold"),
        ).pack(anchor="w", pady=(3, 0))

        tk.Label(
            self.sidebar,
            text="WORKSPACE",
            bg=COLORS["sidebar"],
            fg=COLORS["muted2"],
            font=(FONT, 8, "bold"),
        ).pack(anchor="w", padx=21, pady=(0, 11))

        self.nav_buttons: dict[str, tk.Button] = {}
        self.nav_indicators: dict[str, tk.Frame] = {}
        for key, icon, label in (
            ("get", "＋", "Get maps"),
            ("downloads", "⇩", "Download center"),
            ("settings", "⚙", "Settings"),
        ):
            item = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
            item.pack(fill="x", padx=11, pady=3)
            indicator = tk.Frame(item, bg=COLORS["sidebar"], width=3, height=34)
            indicator.pack(side="left", padx=(0, 7))
            indicator.pack_propagate(False)
            button = tk.Button(
                item,
                text=f"{icon}    {label}",
                anchor="w",
                bd=0,
                bg=COLORS["sidebar"],
                fg=COLORS["muted"],
                activebackground=COLORS["panel2"],
                activeforeground=COLORS["text"],
                font=(FONT, 10, "bold"),
                padx=13,
                pady=11,
                cursor="hand2",
                command=lambda page=key: self._show_page(page),
                highlightthickness=0,
                relief="flat",
            )
            button.pack(side="left", fill="x", expand=True)
            self.nav_buttons[key] = button
            self.nav_indicators[key] = indicator

        self.sidebar_spacer = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        self.sidebar_spacer.pack(fill="both", expand=True)

        side_bottom = tk.Frame(
            self.sidebar,
            bg=COLORS["panel"],
            highlightbackground=COLORS["stroke"],
            highlightthickness=1,
        )
        side_bottom.pack(fill="x", padx=17, pady=18)
        tk.Label(
            side_bottom,
            text="MADE FOR YOUR MAP LIBRARY",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=(FONT, 7, "bold"),
        ).pack(anchor="w", padx=12, pady=(11, 3))
        tk.Label(
            side_bottom,
            text="One collection at a time.\nAll your maps in one place.",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=(FONT, 9),
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 9))
        tk.Label(
            side_bottom,
            text=f"VERSION {APP_VERSION}",
            bg=COLORS["panel"],
            fg=COLORS["muted2"],
            font=(FONT, 7, "bold"),
        ).pack(anchor="w", padx=12, pady=(0, 11))

        self.content = tk.Frame(self, bg=COLORS["bg"])
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(1, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.topbar = tk.Frame(self.content, bg=COLORS["bg"], height=82)
        self.topbar.grid(row=0, column=0, sticky="ew", padx=36, pady=(22, 0))
        self.topbar.grid_columnconfigure(0, weight=1)
        self.page_title = tk.Label(
            self.topbar,
            text="Get maps",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=(FONT, 24, "bold"),
        )
        self.page_title.grid(row=0, column=0, sticky="w")
        self.page_subtitle = tk.Label(
            self.topbar,
            text="Build your osu! map library from a collection.",
            bg=COLORS["bg"],
            fg=COLORS["muted"],
            font=(FONT, 9),
        )
        self.page_subtitle.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.api_pill = tk.Label(
            self.topbar,
            text="●  READY",
            bg=COLORS["panel2"],
            fg=COLORS["green"],
            font=(FONT, 8, "bold"),
            padx=14,
            pady=8,
            highlightbackground=COLORS["stroke"],
            highlightthickness=1,
        )
        self.api_pill.grid(row=0, column=1, rowspan=2, sticky="e")

        self.page_host = tk.Frame(self.content, bg=COLORS["bg"])
        self.page_host.grid(row=1, column=0, sticky="nsew", padx=36, pady=(16, 26))
        self.page_host.grid_columnconfigure(0, weight=1)
        self.page_host.grid_rowconfigure(0, weight=1)

    def _show_page(self, page: str) -> None:
        self.current_page = page
        for key, button in self.nav_buttons.items():
            active = key == page
            button.configure(
                bg=COLORS["panel2"] if active else COLORS["sidebar"],
                fg=COLORS["pink"] if active else COLORS["muted"],
                activebackground=COLORS["panel2"] if active else COLORS["sidebar"],
            )
            self.nav_indicators[key].configure(bg=COLORS["pink"] if active else COLORS["sidebar"])

        for child in self.page_host.winfo_children():
            child.destroy()

        titles = {
            "get": ("Get maps", "Build your osu! library from an osu!collector collection."),
            "downloads": ("Download center", "Track every beatmapset by its name, ID and download status."),
            "settings": ("Settings", "Set your preferred download location and behaviour."),
        }
        self.page_title.configure(text=titles[page][0])
        self.page_subtitle.configure(text=titles[page][1])
        if page == "get":
            self._build_get_page()
        elif page == "downloads":
            self._build_downloads_page()
        else:
            self._build_settings_page()
        self._animate_page_entry()

    def _animate_page_entry(self) -> None:
        """A short, restrained slide-in for each workspace page."""
        if self.reduce_motion_var.get():
            return
        children = self.page_host.winfo_children()
        if not children:
            return
        page = children[0]

        def step(frame: int = 0) -> None:
            try:
                if not page.winfo_exists():
                    return
                offset = max(0, 15 - frame * 3)
                page.grid_configure(padx=(offset, 0))
                if frame < 5:
                    self.after(18, lambda: step(frame + 1))
            except tk.TclError:
                return

        step()

    @staticmethod
    def _mix_color(start: str, end: str, amount: float) -> str:
        amount = max(0.0, min(1.0, amount))
        a = tuple(int(start[i:i + 2], 16) for i in (1, 3, 5))
        b = tuple(int(end[i:i + 2], 16) for i in (1, 3, 5))
        channels = tuple(round(x + (y - x) * amount) for x, y in zip(a, b))
        return "#" + "".join(f"{channel:02X}" for channel in channels)

    def _animate_brand(self) -> None:
        if self.reduce_motion_var.get():
            try:
                self.brand_mark.itemconfigure(self.brand_ring, outline=COLORS["pink"], width=2)
            except tk.TclError:
                pass
            return
        try:
            if not self.winfo_exists():
                return
            self._animation_phase = (self._animation_phase + 0.13) % (math.pi * 2)
            pulse = (math.sin(self._animation_phase) + 1) / 2
            tint = self._mix_color(COLORS["pink"], COLORS["purple"], pulse * 0.35)
            self.brand_mark.itemconfigure(self.brand_ring, outline=tint, width=1 + round(pulse * 2))
            self.after(90, self._animate_brand)
        except tk.TclError:
            return

    def _animate_activity(self) -> None:
        """Pulse the activity indicator gently while a download is running."""
        if not self.is_downloading:
            return
        try:
            self._activity_phase = 1 - self._activity_phase
            self.api_pill.configure(fg=COLORS["pink_hover"] if self._activity_phase else COLORS["pink"])
            self.after(520, self._animate_activity)
        except tk.TclError:
            return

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
        active = COLORS["pink_hover"] if primary else "#2A4161"
        fg = "#FFFFFF" if primary else COLORS["text"]
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=active,
            activeforeground="#FFFFFF",
            bd=0,
            padx=14 if compact else 19,
            pady=8 if compact else 11,
            font=(FONT, 9, "bold"),
            cursor="hand2",
            disabledforeground="#F9D7E4" if primary else COLORS["muted2"],
            highlightthickness=2,
            highlightbackground=COLORS["stroke"],
            highlightcolor=COLORS["pink"],
            takefocus=True,
            relief="flat",
            overrelief="flat",
        )
        button.bind("<FocusIn>", lambda _event: button.configure(highlightbackground=COLORS["pink"]))
        button.bind("<FocusOut>", lambda _event: button.configure(highlightbackground=COLORS["stroke"]))
        button.bind("<Enter>", lambda _event: button.configure(bg=active) if str(button["state"]) != "disabled" else None)
        button.bind("<Leave>", lambda _event: button.configure(bg=bg) if str(button["state"]) != "disabled" else None)
        return button

    # ----------------------------------------------------------- Get maps
    def _build_get_page(self) -> None:
        page = tk.Frame(self.page_host, bg=COLORS["bg"])
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        # Import card: clear title, one obvious input and a single primary action.
        input_card = self._card(page, padx=21, pady=17)
        input_card.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        input_card.grid_columnconfigure(0, weight=1)

        title_row = tk.Frame(input_card, bg=COLORS["panel"])
        title_row.grid(row=0, column=0, columnspan=2, sticky="ew")
        title_stack = tk.Frame(title_row, bg=COLORS["panel"])
        title_stack.pack(side="left", fill="x", expand=True)
        self._label(title_stack, "COLLECTION IMPORT", fg=COLORS["pink"], size=8, bold=True).pack(anchor="w")
        tk.Label(
            title_stack,
            text="Bring your next collection into osu!",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=(FONT, 15, "bold"),
        ).pack(anchor="w", pady=(5, 1))
        self._button(
            title_row,
            "Browse osu!collector  ↗",
            self._open_collector_browser,
            compact=True,
        ).pack(side="right", anchor="n")

        tk.Label(
            input_card,
            text="Paste a collection link or browse osu!collector above. Open a collection and click ‘Download collection’ once. It will start automatically.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=850,
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(9, 1))

        self.collection_entry = self._entry(input_card, self.collection_var)
        self.collection_entry.grid(row=2, column=0, sticky="ew", pady=(12, 0), ipady=3)
        self.inspect_button = self._button(
            input_card,
            "Inspect collection  ↗",
            self._inspect_collection,
            compact=False,
        )
        self.inspect_button.grid(row=2, column=1, padx=(12, 0), pady=(12, 0), ipady=1)
        self.collection_entry.bind("<Return>", lambda _event: self._inspect_collection())

        details_row = tk.Frame(page, bg=COLORS["bg"])
        details_row.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        details_row.grid_columnconfigure(0, weight=3)
        details_row.grid_columnconfigure(1, weight=2)

        details_card = self._card(details_row, padx=20, pady=16)
        details_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self._label(details_card, "COLLECTION OVERVIEW", fg=COLORS["muted"], size=8, bold=True).pack(anchor="w")
        self.collection_name_label = tk.Label(
            details_card,
            text="No collection loaded",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=(FONT, 17, "bold"),
            anchor="w",
            wraplength=560,
        )
        self.collection_name_label.pack(fill="x", pady=(9, 4))
        self.collection_meta_label = tk.Label(
            details_card,
            text="Paste a collection link above, then inspect it to see the map list.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=560,
        )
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
        self._label(settings_card, "DOWNLOAD OPTIONS", fg=COLORS["pink"], size=8, bold=True).pack(anchor="w")
        self._label(settings_card, "Save location", fg=COLORS["muted"], size=8).pack(anchor="w", pady=(12, 5))
        folder_row = tk.Frame(settings_card, bg=COLORS["panel"])
        folder_row.pack(fill="x")
        self.output_entry = ttk.Entry(folder_row, textvariable=self.output_var, style="TEntry")
        self.output_entry.pack(side="left", fill="x", expand=True, ipady=2)
        self._button(folder_row, "Browse", self._browse_output, compact=True).pack(side="left", padx=(7, 0))

        options_row = tk.Frame(settings_card, bg=COLORS["panel"])
        options_row.pack(fill="x", pady=(13, 0))
        self._label(options_row, "Parallel downloads", fg=COLORS["muted"], size=8).pack(side="left")
        self.threads_spin = ttk.Spinbox(
            options_row,
            from_=1,
            to=20,
            width=5,
            textvariable=self.threads_var,
            style="TSpinbox",
        )
        self.threads_spin.pack(side="right")
        checks = tk.Frame(settings_card, bg=COLORS["panel"])
        checks.pack(fill="x", pady=(8, 0))
        ttk.Checkbutton(checks, text="Include videos when available", variable=self.include_video_var).pack(anchor="w", pady=3)
        ttk.Checkbutton(checks, text="Overwrite existing .osz files", variable=self.overwrite_var).pack(anchor="w", pady=3)

        lower = tk.Frame(page, bg=COLORS["bg"])
        lower.grid(row=2, column=0, sticky="nsew")
        lower.grid_columnconfigure(0, weight=1)
        lower.grid_rowconfigure(0, weight=1)
        preview_card = self._card(lower, padx=16, pady=13)
        preview_card.grid(row=0, column=0, sticky="nsew")
        preview_card.grid_rowconfigure(2, weight=1)
        preview_card.grid_columnconfigure(0, weight=1)

        header = tk.Frame(preview_card, bg=COLORS["panel"])
        header.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        header_left = tk.Frame(header, bg=COLORS["panel"])
        header_left.pack(side="left", fill="x", expand=True)
        self._label(header_left, "COLLECTION LIBRARY", fg=COLORS["pink"], size=8, bold=True).pack(anchor="w")
        tk.Label(
            header_left,
            text="Find a map, inspect its details, then save it to your library",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=(FONT, 10, "bold"),
        ).pack(anchor="w", pady=(4, 0))
        self.preview_note = self._label(header, "Waiting for collection details", fg=COLORS["muted2"], size=8)
        self.preview_note.pack(side="right", anchor="e")

        filter_row = tk.Frame(preview_card, bg=COLORS["panel"])
        filter_row.grid(row=1, column=0, sticky="ew", pady=(0, 9))
        filter_row.grid_columnconfigure(1, weight=1)
        self._label(filter_row, "SEARCH", fg=COLORS["muted2"], size=7, bold=True).grid(
            row=0, column=0, sticky="w", padx=(0, 9)
        )
        self.map_search_entry = ttk.Entry(filter_row, textvariable=self.map_search_var, style="TEntry")
        self.map_search_entry.grid(row=0, column=1, sticky="ew", ipady=2)
        self.map_search_entry.configure(takefocus=True)
        self.map_search_entry.bind("<KeyRelease>", lambda _event: self._refresh_map_browser())
        self._label(filter_row, "SORT", fg=COLORS["muted2"], size=7, bold=True).grid(
            row=0, column=2, sticky="w", padx=(12, 7)
        )
        self.map_sort_combo = ttk.Combobox(
            filter_row,
            textvariable=self.map_sort_var,
            values=("Artist A–Z", "Title A–Z", "Most difficulties", "Set ID ↑", "Set ID ↓"),
            state="readonly",
            width=18,
        )
        self.map_sort_combo.grid(row=0, column=3, sticky="e")
        self.map_sort_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_map_browser())

        browser_body = tk.Frame(preview_card, bg=COLORS["panel"])
        browser_body.grid(row=2, column=0, sticky="nsew")
        browser_body.grid_columnconfigure(0, weight=7, minsize=350)
        browser_body.grid_columnconfigure(1, weight=5, minsize=250)
        browser_body.grid_rowconfigure(0, weight=1)

        table_frame = tk.Frame(
            browser_body, bg=COLORS["surface"],
            highlightbackground=COLORS["stroke"], highlightthickness=1,
        )
        table_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.preview_table = ttk.Treeview(
            table_frame,
            columns=("map", "mapper", "id", "diffs", "status"),
            show="headings",
            height=6,
            selectmode="browse",
        )
        self.preview_table.heading("map", text="ARTIST / TITLE")
        self.preview_table.heading("mapper", text="MAPPER")
        self.preview_table.heading("id", text="SET ID")
        self.preview_table.heading("diffs", text="DIFFS")
        self.preview_table.heading("status", text="STATUS")
        self.preview_table.column("map", width=260, minwidth=150, anchor="w")
        self.preview_table.column("mapper", width=105, minwidth=75, anchor="w")
        self.preview_table.column("id", width=78, minwidth=68, anchor="center")
        self.preview_table.column("diffs", width=65, minwidth=54, anchor="center")
        self.preview_table.column("status", width=90, minwidth=78, anchor="center")
        self.preview_table.tag_configure("ready", foreground=COLORS["muted"])
        self.preview_table.tag_configure("downloaded", foreground=COLORS["green"])
        self.preview_table.tag_configure("skipped", foreground=COLORS["blue"])
        self.preview_table.tag_configure("failed", foreground=COLORS["red"])
        self.preview_table.tag_configure("cancelled", foreground=COLORS["yellow"])
        self.preview_table.tag_configure("collected", foreground=COLORS["pink"])
        self.preview_table.tag_configure("skeleton", foreground=COLORS["muted2"])
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.preview_table.yview)
        self.preview_table.configure(yscrollcommand=scrollbar.set)
        self.preview_table.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.preview_table.bind("<<TreeviewSelect>>", self._on_map_selected)
        self.preview_table.bind("<Return>", lambda _event: self._on_map_selected())

        detail_card = tk.Frame(
            browser_body, bg=COLORS["panel2"],
            highlightbackground=COLORS["stroke"], highlightthickness=1,
        )
        detail_card.grid(row=0, column=1, sticky="nsew")
        detail_card.grid_columnconfigure(0, weight=1)
        self.detail_cover = tk.Label(
            detail_card, text="Select a beatmap to preview its cover",
            bg=COLORS["surface"], fg=COLORS["muted2"],
            font=(FONT, 8), height=5, anchor="center",
            highlightbackground=COLORS["stroke"], highlightthickness=1,
        )
        self.detail_cover.pack(fill="x", padx=10, pady=(10, 8))
        self.detail_title = tk.Label(
            detail_card, text="No map selected", bg=COLORS["panel2"],
            fg=COLORS["text"], font=(FONT, 11, "bold"),
            anchor="w", justify="left", wraplength=300,
        )
        self.detail_title.pack(fill="x", padx=11)
        self.detail_artist = tk.Label(
            detail_card, text="Artist —", bg=COLORS["panel2"],
            fg=COLORS["muted"], font=(FONT, 8), anchor="w",
        )
        self.detail_artist.pack(fill="x", padx=11, pady=(3, 0))
        self.detail_mapper = tk.Label(
            detail_card, text="Mapper —", bg=COLORS["panel2"],
            fg=COLORS["muted2"], font=(FONT, 8), anchor="w",
        )
        self.detail_mapper.pack(fill="x", padx=11, pady=(2, 0))
        self.detail_stats = tk.Frame(detail_card, bg=COLORS["panel2"])
        self.detail_stats.pack(fill="x", padx=9, pady=(8, 5))
        self.detail_star = self._detail_stat(self.detail_stats, "STARS", "—")
        self.detail_bpm = self._detail_stat(self.detail_stats, "BPM", "—")
        self.detail_length = self._detail_stat(self.detail_stats, "LENGTH", "—")
        self.detail_mods = tk.Label(
            detail_card, text="Mods: not provided", bg=COLORS["panel2"],
            fg=COLORS["muted2"], font=(FONT, 7), anchor="w",
        )
        self.detail_mods.pack(fill="x", padx=11, pady=(0, 4))
        self.detail_difficulties = tk.Text(
            detail_card, height=3, wrap="word", bg=COLORS["surface"],
            fg=COLORS["muted"], insertbackground=COLORS["text"],
            relief="flat", bd=0, font=(FONT, 8), padx=8, pady=6,
            highlightthickness=1, highlightbackground=COLORS["stroke"],
        )
        self.detail_difficulties.pack(fill="both", expand=True, padx=10, pady=(0, 7))
        self.detail_difficulties.configure(state="disabled")
        detail_actions = tk.Frame(detail_card, bg=COLORS["panel2"])
        detail_actions.pack(fill="x", padx=10, pady=(0, 10))
        self.detail_collect_button = self._button(
            detail_actions, "Collect map +", self._toggle_collected_map, primary=True, compact=True
        )
        self.detail_collect_button.pack(side="left", fill="x", expand=True)
        self.detail_open_button = self._button(
            detail_actions, "Open on osu! ↗", self._open_selected_on_osu, compact=True
        )
        self.detail_open_button.pack(side="left", padx=(7, 0))
        self.detail_collect_button.configure(state="disabled")
        self.detail_open_button.configure(state="disabled")

        action_row = tk.Frame(page, bg=COLORS["bg"])
        action_row.grid(row=3, column=0, sticky="ew", pady=(13, 0))
        action_row.grid_columnconfigure(0, weight=1)
        self.status_line = tk.Label(
            action_row,
            text="Ready when you are. Inspect a collection to begin.",
            bg=COLORS["bg"],
            fg=COLORS["muted"],
            font=(FONT, 9),
            anchor="w",
        )
        self.status_line.grid(row=0, column=0, sticky="w")
        self.cancel_button = self._button(action_row, "Cancel run", self._cancel_download, compact=True)
        self.cancel_button.grid(row=0, column=1, padx=(0, 8))
        self.cancel_button.configure(state="disabled")
        self.download_button = self._button(
            action_row,
            "↓  Download collection",
            self._start_download,
            primary=True,
        )
        self.download_button.grid(row=0, column=2)
        self.download_button.configure(state="normal" if self.collection and not self.is_downloading else "disabled")
        if self.collection:
            self._populate_collection_preview()
        else:
            self._refresh_map_browser()

    def _populate_collection_preview(self) -> None:
        collection = self.collection
        if not collection:
            self._refresh_map_browser()
            return
        if not hasattr(self, "preview_table") or not self.preview_table.winfo_exists():
            return

        self.collection_name_label.configure(text=collection.name)
        description = collection.description[:180] + ("…" if len(collection.description) > 180 else "")
        self.collection_meta_label.configure(
            text=f"by {collection.uploader}   ·   Collection ID {collection.collection_id}   ·   {description or 'Ready to download.'}"
        )
        self._set_stat(self.stat_sets, f"{collection.set_count:,}")
        self._set_stat(self.stat_diffs, f"{len(collection.checksums):,}")
        self._set_stat(self.stat_favs, f"{collection.favourites:,}")
        self._refresh_map_browser()
        if hasattr(self, "download_button") and self.download_button.winfo_exists():
            self.download_button.configure(state="normal" if not self.is_downloading else "disabled")
        if hasattr(self, "status_line") and self.status_line.winfo_exists():
            missing = f"  ·  {len(collection.unknown_checksums)} maps with unavailable checksums" if collection.unknown_checksums else ""
            self.status_line.configure(text=f"Collection loaded · {collection.set_count:,} beatmapsets ready{missing}.")

    def _refresh_map_browser(self, prefer_set_id: int | None = None) -> None:
        if not hasattr(self, "preview_table") or not self.preview_table.winfo_exists():
            return
        selected_id = prefer_set_id if prefer_set_id is not None else self.selected_set_id
        for row in self.preview_table.get_children():
            self.preview_table.delete(row)
        self.set_rows.clear()
        self.map_names = {}

        collection = self.collection
        if not collection:
            self.preview_note.configure(text="No collection loaded")
            self.preview_table.insert(
                "", "end",
                values=("Inspect a collection to see its beatmaps", "—", "—", "—", "Waiting"),
                tags=("skeleton",),
            )
            self._show_empty_map_detail("Your map details will appear here after you inspect a collection.")
            return

        query = self.map_search_var.get().strip().casefold() if hasattr(self, "map_search_var") else ""
        items = []
        for item in collection.beatmapsets:
            haystack = " ".join((
                item.artist, item.title, item.creator, str(item.set_id),
                " ".join(diff.version for diff in item.difficulties),
            )).casefold()
            if not query or query in haystack:
                items.append(item)

        sort_mode = self.map_sort_var.get() if hasattr(self, "map_sort_var") else "Artist A–Z"
        if sort_mode == "Title A–Z":
            items.sort(key=lambda item: (item.title.casefold(), item.artist.casefold(), item.set_id))
        elif sort_mode == "Most difficulties":
            items.sort(key=lambda item: (-len(item.beatmap_ids), item.display_name.casefold()))
        elif sort_mode == "Set ID ↑":
            items.sort(key=lambda item: item.set_id)
        elif sort_mode == "Set ID ↓":
            items.sort(key=lambda item: item.set_id, reverse=True)
        else:
            items.sort(key=lambda item: (item.artist.casefold(), item.title.casefold(), item.set_id))

        self.preview_note.configure(text=f"{len(items):,} of {collection.set_count:,} beatmapsets")
        if not items:
            self.preview_table.insert(
                "", "end",
                values=("No maps match this search", "—", "—", "—", "Try another term"),
                tags=("skeleton",),
            )
            self._show_empty_map_detail("No beatmaps match that search. Try an artist, title, mapper, or set ID.")
            return

        for item in items:
            status = self.set_statuses.get(item.set_id, "Ready")
            self.map_names[item.set_id] = item.display_name
            if status == "Downloaded":
                tag = "downloaded"
            elif status == "Failed":
                tag = "failed"
            elif item.set_id in self.collected_set_ids:
                tag = "collected"
            else:
                tag = "ready"
            row_id = self.preview_table.insert(
                "",
                "end",
                values=(
                    ("♥  " if item.set_id in self.collected_set_ids else "") + item.display_name,
                    item.creator or "—",
                    item.set_id,
                    len(item.beatmap_ids),
                    status,
                ),
                tags=(tag,),
            )
            self.set_rows[item.set_id] = row_id

        target = selected_id if selected_id in self.set_rows else items[0].set_id
        row_id = self.set_rows[target]
        self.preview_table.selection_set(row_id)
        self.preview_table.focus(row_id)
        self.preview_table.see(row_id)
        selected = next((item for item in items if item.set_id == target), items[0])
        self._show_map_detail(selected)

    def _set_preview_loading(self) -> None:
        if not hasattr(self, "preview_table") or not self.preview_table.winfo_exists():
            return
        for row in self.preview_table.get_children():
            self.preview_table.delete(row)
        self.set_rows.clear()
        for _ in range(4):
            self.preview_table.insert(
                "", "end",
                values=("Loading beatmap metadata…", "—", "—", "—", "Loading"),
                tags=("skeleton",),
            )
        self.preview_note.configure(text="Fetching collection metadata…")
        self._show_empty_map_detail("Loading map details. The rest of the app remains available.")

    def _detail_stat(self, parent: tk.Widget, heading: str, value: str) -> tk.Frame:
        tile = tk.Frame(
            parent, bg=COLORS["surface"], padx=8, pady=5,
            highlightbackground=COLORS["stroke"], highlightthickness=1,
        )
        tile.pack(side="left", fill="x", expand=True, padx=2)
        tk.Label(
            tile, text=heading, bg=COLORS["surface"], fg=COLORS["muted2"],
            font=(FONT, 6, "bold"),
        ).pack(anchor="w")
        value_label = tk.Label(
            tile, text=value, bg=COLORS["surface"], fg=COLORS["text"],
            font=(FONT, 9, "bold"),
        )
        value_label.pack(anchor="w", pady=(2, 0))
        tile.value_label = value_label  # type: ignore[attr-defined]
        return tile

    @staticmethod
    def _format_duration(seconds: int) -> str:
        minutes, remainder = divmod(max(0, int(seconds)), 60)
        return f"{minutes}:{remainder:02d}"

    @staticmethod
    def _format_range(values: list[float], suffix: str, decimals: int = 1) -> str:
        if not values:
            return "—"
        low, high = min(values), max(values)
        formatter = f"{{:.{decimals}f}}"
        if abs(high - low) < 0.0001:
            return f"{formatter.format(low)}{suffix}"
        return f"{formatter.format(low)}–{formatter.format(high)}{suffix}"

    def _show_empty_map_detail(self, message: str) -> None:
        if not hasattr(self, "detail_title") or not self.detail_title.winfo_exists():
            return
        self.selected_set_id = None
        self.detail_cover.configure(image="", text="osu! beatmap cover")
        self.detail_cover.image = None
        self.detail_title.configure(text="Select a beatmap")
        self.detail_artist.configure(text=message)
        self.detail_mapper.configure(text="Artist, mapper, and difficulty details")
        self.detail_star.value_label.configure(text="—")
        self.detail_bpm.value_label.configure(text="—")
        self.detail_length.value_label.configure(text="—")
        self.detail_mods.configure(text="Mods: not provided")
        self.detail_difficulties.configure(state="normal")
        self.detail_difficulties.delete("1.0", "end")
        self.detail_difficulties.insert("1.0", "Choose a map from the list to inspect its difficulties.")
        self.detail_difficulties.configure(state="disabled")
        self.detail_collect_button.configure(state="disabled", text="Collect map +")
        self.detail_open_button.configure(state="disabled")

    def _on_map_selected(self, _event=None) -> None:
        if not hasattr(self, "preview_table") or not self.preview_table.winfo_exists():
            return
        selection = self.preview_table.selection()
        if not selection:
            return
        values = self.preview_table.item(selection[0], "values")
        if not values or len(values) < 3:
            return
        try:
            set_id = int(values[2])
        except (TypeError, ValueError):
            return
        if not self.collection:
            return
        item = next((entry for entry in self.collection.beatmapsets if entry.set_id == set_id), None)
        if item is not None:
            self._show_map_detail(item)

    def _show_map_detail(self, item) -> None:
        self.selected_set_id = item.set_id
        self.detail_title.configure(text=item.title or item.display_name)
        self.detail_artist.configure(text=f"{item.artist or 'Artist not provided'}   ·   #{item.set_id}")
        self.detail_mapper.configure(text=f"Mapped by {item.creator or 'not provided'}")

        difficulties = list(item.difficulties)
        stars = [diff.stars for diff in difficulties if diff.stars is not None]
        bpms = [diff.bpm for diff in difficulties if diff.bpm is not None]
        lengths = [diff.length_seconds for diff in difficulties if diff.length_seconds is not None]
        self.detail_star.value_label.configure(text=self._format_range(stars, "★", 2))
        self.detail_bpm.value_label.configure(text=self._format_range(bpms, "", 0))
        length_text = "—"
        if lengths:
            ordered = sorted(lengths)
            length_text = self._format_duration(ordered[0])
            if ordered[-1] != ordered[0]:
                length_text += "–" + self._format_duration(ordered[-1])
        self.detail_length.value_label.configure(text=length_text)

        mods = sorted({mod for diff in difficulties for mod in diff.mods})
        self.detail_mods.configure(text="Mods: " + (", ".join(mods) if mods else "not specified by source"))
        self.detail_difficulties.configure(state="normal")
        self.detail_difficulties.delete("1.0", "end")
        if difficulties:
            for diff in difficulties:
                parts = [diff.version or f"Beatmap {diff.beatmap_id}"]
                if diff.stars is not None:
                    parts.append(f"{diff.stars:.2f}★")
                if diff.bpm is not None:
                    parts.append(f"{diff.bpm:g} BPM")
                if diff.length_seconds is not None:
                    parts.append(self._format_duration(diff.length_seconds))
                if diff.mode:
                    parts.append(diff.mode)
                if diff.mods:
                    parts.append("+".join(diff.mods))
                self.detail_difficulties.insert("end", " · ".join(parts) + "\n")
        elif item.beatmap_ids:
            self.detail_difficulties.insert(
                "1.0",
                f"{len(item.beatmap_ids)} difficulty entries are linked to this set. Names and stats were not included in the source response.",
            )
        else:
            self.detail_difficulties.insert("1.0", "Difficulty details are not available for this mapset.")
        self.detail_difficulties.configure(state="disabled")

        collected = item.set_id in self.collected_set_ids
        self.detail_collect_button.configure(
            state="normal", text="Collected ✓" if collected else "Collect map +"
        )
        self.detail_open_button.configure(state="normal")

        cached = self.cover_cache.get(item.set_id)
        if cached is not None:
            self.detail_cover.configure(image=cached, text="")
            self.detail_cover.image = cached
        else:
            self.detail_cover.configure(image="", text="Loading cover art…")
            self.detail_cover.image = None
            self._request_map_cover(item.set_id)

    def _request_map_cover(self, set_id: int) -> None:
        if set_id in self.cover_cache or set_id in self.cover_requests:
            return
        self.cover_requests.add(set_id)

        def task() -> None:
            try:
                request = Request(
                    f"https://assets.ppy.sh/beatmaps/{set_id}/covers/cover.jpg",
                    headers={"User-Agent": "Ziad-osu-collection-studio/1.4"},
                )
                with urlopen(request, timeout=12) as response:
                    payload = response.read(4 * 1024 * 1024 + 1)
                if len(payload) > 4 * 1024 * 1024:
                    raise ValueError("Cover image is larger than the 4 MiB limit.")
                with Image.open(io.BytesIO(payload)) as source:
                    cover = ImageOps.fit(
                        source.convert("RGB"), (280, 105),
                        method=Image.Resampling.LANCZOS,
                    )
                self.events.put({"type": "cover_loaded", "set_id": set_id, "image": cover})
            except Exception as exc:
                self.events.put({"type": "cover_error", "set_id": set_id, "error": str(exc)})

        threading.Thread(target=task, name=f"cover-{set_id}", daemon=True).start()

    def _toggle_collected_map(self) -> None:
        set_id = self.selected_set_id
        if set_id is None:
            return
        if set_id in self.collected_set_ids:
            self.collected_set_ids.remove(set_id)
        else:
            self.collected_set_ids.add(set_id)
        self._persist_config()
        self._refresh_map_browser(prefer_set_id=set_id)

    def _open_selected_on_osu(self) -> None:
        if self.selected_set_id is not None:
            webbrowser.open(f"https://osu.ppy.sh/beatmapsets/{self.selected_set_id}")

    def _focus_map_search(self, _event=None):
        if self.current_page == "get" and hasattr(self, "map_search_entry"):
            try:
                if self.map_search_entry.winfo_exists():
                    self.map_search_entry.focus_set()
                    self.map_search_entry.selection_range(0, "end")
                    return "break"
            except tk.TclError:
                pass
        return None

    def _stat_tile(self, parent: tk.Widget, heading: str, value: str) -> tk.Frame:
        tile = tk.Frame(
            parent,
            bg=COLORS["panel2"],
            padx=13,
            pady=10,
            highlightbackground=COLORS["stroke"],
            highlightthickness=1,
        )
        tk.Label(
            tile,
            text=heading,
            bg=COLORS["panel2"],
            fg=COLORS["muted2"],
            font=(FONT, 7, "bold"),
        ).pack(anchor="w")
        value_label = tk.Label(
            tile,
            text=value,
            bg=COLORS["panel2"],
            fg=COLORS["text"],
            font=(FONT, 16, "bold"),
        )
        value_label.pack(anchor="w", pady=(4, 0))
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
        self.dl_skipped = self._stat_tile(summary, "ALREADY THERE", "0")
        self.dl_skipped.pack(side="left", fill="x", expand=True, padx=8)
        self.dl_failed = self._stat_tile(summary, "FAILED", "0")
        self.dl_failed.pack(side="left", fill="x", expand=True, padx=(8, 0))

        progress_card = self._card(page, padx=18, pady=15)
        progress_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        top = tk.Frame(progress_card, bg=COLORS["panel"])
        top.pack(fill="x")
        progress_left = tk.Frame(top, bg=COLORS["panel"])
        progress_left.pack(side="left", fill="x", expand=True)
        self._label(progress_left, "DOWNLOAD PROGRESS", fg=COLORS["pink"], size=8, bold=True).pack(anchor="w")
        self.progress_text = self._label(progress_left, "Waiting for a download", fg=COLORS["muted"], size=9)
        self.progress_text.pack(anchor="w", pady=(4, 0))

        self.cancel_button = self._button(top, "Cancel run", self._cancel_download, compact=True)
        self.cancel_button.pack(side="right")
        self.cancel_button.configure(state="normal" if self.is_downloading else "disabled")
        self.retry_button = self._button(top, "Retry missing / failed", self._retry_failed, compact=True)
        self.retry_button.pack(side="right", padx=(0, 8))
        self.retry_button.configure(state="normal" if self.collection and not self.is_downloading else "disabled")
        self.progress_bar = ttk.Progressbar(
            progress_card,
            mode="determinate",
            maximum=100,
            value=0,
            style="Horizontal.TProgressbar",
        )
        self.progress_bar.pack(fill="x", pady=(13, 0))

        # Two-pane work area: the queue is actionable at a glance, logs stay nearby.
        work_area = tk.Frame(page, bg=COLORS["bg"])
        work_area.grid(row=2, column=0, sticky="nsew")
        work_area.grid_columnconfigure(0, weight=7)
        work_area.grid_columnconfigure(1, weight=5)
        work_area.grid_rowconfigure(0, weight=1)

        queue_card = self._card(work_area, padx=14, pady=12)
        queue_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        queue_card.grid_columnconfigure(0, weight=1)
        queue_card.grid_rowconfigure(1, weight=1)
        queue_head = tk.Frame(queue_card, bg=COLORS["panel"])
        queue_head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        queue_copy = tk.Frame(queue_head, bg=COLORS["panel"])
        queue_copy.pack(side="left", fill="x", expand=True)
        self._label(queue_copy, "BEATMAP QUEUE", fg=COLORS["muted"], size=8, bold=True).pack(anchor="w")
        tk.Label(
            queue_copy,
            text="Map title and set ID",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=(FONT, 10, "bold"),
        ).pack(anchor="w", pady=(4, 0))

        queue_frame = tk.Frame(queue_card, bg=COLORS["panel"])
        queue_frame.grid(row=1, column=0, sticky="nsew")
        queue_frame.grid_rowconfigure(0, weight=1)
        queue_frame.grid_columnconfigure(0, weight=1)
        self.download_table = ttk.Treeview(
            queue_frame,
            columns=("map", "id", "status"),
            show="headings",
            height=9,
        )
        self.download_table.heading("map", text="MAP / ARTIST — TITLE")
        self.download_table.heading("id", text="SET ID")
        self.download_table.heading("status", text="STATUS")
        self.download_table.column("map", width=330, minwidth=170, anchor="w")
        self.download_table.column("id", width=86, minwidth=76, anchor="center")
        self.download_table.column("status", width=112, minwidth=96, anchor="center")
        self.download_table.tag_configure("queued", foreground=COLORS["muted"])
        self.download_table.tag_configure("downloaded", foreground=COLORS["green"])
        self.download_table.tag_configure("skipped", foreground=COLORS["blue"])
        self.download_table.tag_configure("failed", foreground=COLORS["red"])
        self.download_table.tag_configure("cancelled", foreground=COLORS["yellow"])
        queue_scroll = ttk.Scrollbar(queue_frame, orient="vertical", command=self.download_table.yview)
        self.download_table.configure(yscrollcommand=queue_scroll.set)
        self.download_table.grid(row=0, column=0, sticky="nsew")
        queue_scroll.grid(row=0, column=1, sticky="ns")

        self.download_rows.clear()
        if self.collection:
            for item in self.collection.beatmapsets:
                status = self.set_statuses.get(item.set_id, "Queued" if self.is_downloading else "Ready")
                tag = {
                    "Downloaded": "downloaded",
                    "Already exists": "skipped",
                    "Failed": "failed",
                    "Cancelled": "cancelled",
                }.get(status, "queued")
                iid = self.download_table.insert(
                    "",
                    "end",
                    values=(item.display_name, item.set_id, status),
                    tags=(tag,),
                )
                self.download_rows[item.set_id] = iid
        else:
            self.download_table.insert("", "end", values=("Inspect a collection to see its maps", "—", "—"))

        log_card = self._card(work_area, padx=14, pady=12)
        log_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)
        log_head = tk.Frame(log_card, bg=COLORS["panel"])
        log_head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._label(log_head, "ACTIVITY LOG", fg=COLORS["muted"], size=8, bold=True).pack(side="left")
        self._button(log_head, "Clear", self._clear_log, compact=True).pack(side="right")
        self.log_text = tk.Text(
            log_card,
            bg=COLORS["surface"],
            fg="#D0DAED",
            insertbackground=COLORS["text"],
            relief="flat",
            bd=0,
            font=(MONO, 8),
            wrap="word",
            padx=11,
            pady=11,
            highlightthickness=1,
            highlightbackground=COLORS["stroke"],
        )
        self.log_text.grid(row=1, column=0, sticky="nsew")
        self.log_text.configure(state="disabled")
        if self.log_lines:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", "\n".join(self.log_lines[-1200:]) + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        else:
            self._append_log("Your download activity will appear here.")

        if self.download_progress:
            state = self.download_progress
            total = max(1, int(state.get("total", 1)))
            completed = int(state.get("completed", 0))
            pct = completed / total * 100
            self.progress_bar.configure(value=pct)
            self.progress_text.configure(text=f"{completed:,} / {total:,} beatmapsets  ·  {pct:.0f}%")
            self._set_stat(self.dl_total, f"{state.get('total', 0):,}")
            self._set_stat(self.dl_done, f"{state.get('downloaded', 0):,}")
            self._set_stat(self.dl_skipped, f"{state.get('skipped', 0):,}")
            self._set_stat(self.dl_failed, f"{state.get('failed', 0):,}")
        if self.run_finished_summary:
            summary = self.run_finished_summary
            self.progress_text.configure(
                text=f"Run complete  ·  {summary.get('downloaded', 0):,} downloaded"
            )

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
        ttk.Checkbutton(
            options, text="Reduce motion and animated transitions",
            variable=self.reduce_motion_var,
        ).pack(anchor="w", pady=7)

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

    def _start_collector_callback_server(self) -> tuple[int, str]:
        if self.collector_callback_server is not None:
            return self.collector_callback_server.server_address[1], self.collector_callback_token

        token = secrets.token_urlsafe(32)
        app = self

        class CollectorCallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args) -> None:
                return

            def _reply(self, status: int, payload: dict) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                if self.path != "/collector" or not secrets.compare_digest(
                    self.headers.get("X-Collector-Token", ""), token
                ):
                    self._reply(403, {"ok": False})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 1 or length > 8192:
                        raise ValueError("Invalid request size.")
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    kind = payload.get("type")
                    if kind == "download":
                        url = str(payload.get("url", ""))
                        collection_id = collection_id_from_url(url)
                        if collection_id is None:
                            self._reply(400, {"ok": False, "message": "Open an osu!collector collection page first."})
                            return
                        with app.collector_request_lock:
                            if app.collector_request_pending or app.is_inspecting or app.is_downloading:
                                self._reply(409, {"ok": False, "message": "The downloader is already busy. Finish the current task first."})
                                return
                            app.collector_request_pending = True
                            app.events.put({"type": "collector_download", "collection_id": collection_id})
                        self._reply(200, {"ok": True, "collection_id": collection_id, "message": "Preparing collection download…"})
                        return
                    if kind == "error":
                        app.events.put({
                            "type": "collector_browser_error",
                            "error": str(payload.get("message", "Browser failed"))[:1200],
                        })
                        self._reply(200, {"ok": True})
                        return
                    self._reply(400, {"ok": False})
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                    self._reply(400, {"ok": False, "message": "Invalid callback payload."})

        server = ThreadingHTTPServer(("127.0.0.1", 0), CollectorCallbackHandler)
        server.daemon_threads = True
        self.collector_callback_token = token
        self.collector_callback_server = server
        threading.Thread(
            target=server.serve_forever,
            name="collector-browser-callback",
            daemon=True,
        ).start()
        return server.server_address[1], token

    def _open_collector_browser(self) -> None:
        if self.is_downloading:
            messagebox.showinfo("Download running", "Wait for the current download to finish before importing another collection.")
            return
        if self.collector_browser_process is not None and self.collector_browser_process.poll() is None:
            messagebox.showinfo("Collector browser", "The osu!collector browser is already open.")
            return

        port, token = self._start_collector_callback_server()
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--collector-browser", str(port), token]
        else:
            command = [sys.executable, str(Path(__file__).resolve()), "--collector-browser", str(port), token]
        try:
            self.collector_browser_process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            self.status_line.configure(text="osu!collector opened. Open a collection and click ‘Download collection’ once.")
        except OSError as exc:
            messagebox.showerror("Could not open browser", str(exc))

    def _release_collector_request(self) -> None:
        with self.collector_request_lock:
            self.collector_request_pending = False

    def _on_collector_download_requested(self, collection_id: int) -> None:
        if collection_id <= 0:
            self._release_collector_request()
            return
        if self.is_downloading or self.is_inspecting:
            self._release_collector_request()
            messagebox.showinfo("Downloader busy", "Finish the current operation before starting another collection.")
            return

        collection_url = f"https://osucollector.com/collections/{collection_id}"
        self.collection_var.set(collection_url)
        self.download_after_inspection = True
        self._show_page("get")
        self.status_line.configure(text=f"Collection {collection_id} selected · loading maps before download…")
        self._append_log(f"One-click download requested for collection {collection_id}.")
        self._inspect_collection(auto_download=True)

    def _on_collector_browser_error(self, error: str) -> None:
        messagebox.showerror(
            "Collector browser could not start",
            "The built-in browser needs Microsoft Edge WebView2 Runtime. "
            "Install the Microsoft Edge WebView2 Runtime, then reopen the app.\\n\\n"
            f"Details: {error}",
        )

    def _inspect_collection(self, *, auto_download: bool = False) -> None:
        if self.is_inspecting or self.is_downloading:
            if auto_download:
                self.download_after_inspection = False
                self._release_collector_request()
            return
        self.download_after_inspection = bool(auto_download)
        value = self.collection_var.get().strip()
        if not value:
            messagebox.showinfo("Collection required", "Paste an osu!collector URL or numeric collection ID first.")
            return
        self.is_inspecting = True
        self.inspect_button.configure(state="disabled", text="Inspecting…")
        self.download_button.configure(state="disabled")
        self.api_pill.configure(text="●  CONNECTING", fg=COLORS["yellow"])
        self.status_line.configure(text="Fetching collection details from osu!collector…")
        self._set_preview_loading()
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
            self._release_collector_request()
            return
        output = self.output_var.get().strip()
        if not output:
            self._release_collector_request()
            messagebox.showwarning("Choose a folder", "Select where the .osz files and collection.db should be saved.")
            return
        try:
            threads = max(1, min(20, int(self.threads_var.get())))
        except (ValueError, tk.TclError):
            self._release_collector_request()
            messagebox.showwarning("Invalid thread count", "Parallel downloads must be between 1 and 20.")
            return
        self.threads_var.set(threads)
        collection = self.collection
        include_video = bool(self.include_video_var.get())
        run_overwrite = False if retry else bool(self.overwrite_var.get())
        self.is_downloading = True
        self.cancel_event = threading.Event()
        self._release_collector_request()
        self._animate_activity()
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

    def _start_download_from_browser(self) -> None:
        """Start the queue then bring its progress page to the foreground."""
        self._start_download()
        if self.is_downloading:
            try:
                self.deiconify()
                self.lift()
            except tk.TclError:
                pass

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
            "reduce_motion": bool(self.reduce_motion_var.get()),
            "collected_mapsets": sorted(self.collected_set_ids),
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
                    self.download_after_inspection = False
                    self._release_collector_request()
                    if hasattr(self, "inspect_button") and self.inspect_button.winfo_exists():
                        self.inspect_button.configure(state="normal", text="Inspect collection  ↗")
                    self.api_pill.configure(text="●  CHECK INPUT", fg=COLORS["red"])
                    if hasattr(self, "status_line") and self.status_line.winfo_exists():
                        self.status_line.configure(text="Collection could not be loaded.")
                    self._append_log(f"Inspect failed: {event['error']}")
                    if self.collection:
                        self._populate_collection_preview()
                    else:
                        self._refresh_map_browser()
                    messagebox.showerror("Could not inspect collection", event["error"])
                elif kind == "log":
                    self._append_log(str(event.get("message", "")))
                elif kind == "collector_download":
                    self._on_collector_download_requested(int(event.get("collection_id", 0)))
                elif kind == "collector_browser_error":
                    self._on_collector_browser_error(str(event.get("error", "Unknown browser error")))
                elif kind == "cover_loaded":
                    set_id = int(event.get("set_id", 0))
                    self.cover_requests.discard(set_id)
                    photo = ImageTk.PhotoImage(event["image"], master=self)
                    if len(self.cover_cache) >= 80 and set_id not in self.cover_cache:
                        oldest_id = next(iter(self.cover_cache))
                        self.cover_cache.pop(oldest_id, None)
                    self.cover_cache[set_id] = photo
                    if self.selected_set_id == set_id and hasattr(self, "detail_cover") and self.detail_cover.winfo_exists():
                        self.detail_cover.configure(image=photo, text="")
                        self.detail_cover.image = photo
                elif kind == "cover_error":
                    set_id = int(event.get("set_id", 0))
                    self.cover_requests.discard(set_id)
                    if self.selected_set_id == set_id and hasattr(self, "detail_cover") and self.detail_cover.winfo_exists():
                        self.detail_cover.configure(image="", text="Cover art unavailable")
                        self.detail_cover.image = None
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
        if self.download_after_inspection:
            self.download_after_inspection = False
            self._append_log("Collection metadata is ready. Starting the download automatically.")
            self.after(120, self._start_download_from_browser)

    def _on_progress(self, event: dict) -> None:
        if event.get("type") != "progress":
            return
        completed = int(event.get("completed", 0))
        total = max(1, int(event.get("total", 1)))
        downloaded = int(event.get("downloaded", 0))
        skipped = int(event.get("skipped", 0))
        failed = int(event.get("failed", 0))
        self.download_progress = {
            "completed": completed,
            "total": total,
            "downloaded": downloaded,
            "skipped": skipped,
            "failed": failed,
            "cancelled": int(event.get("cancelled", 0)),
        }
        pct = completed / total * 100
        if hasattr(self, "progress_bar") and self.progress_bar.winfo_exists():
            self.progress_bar.configure(value=pct)
            self.progress_text.configure(text=f"{completed:,} / {total:,} beatmapsets  ·  {pct:.0f}%")
            self._set_stat(self.dl_total, f"{total:,}")
            self._set_stat(self.dl_done, f"{downloaded:,}")
            self._set_stat(self.dl_skipped, f"{skipped:,}")
            self._set_stat(self.dl_failed, f"{failed:,}")

        set_id = int(event.get("set_id", 0))
        status = str(event.get("status", ""))
        detail = str(event.get("detail", ""))
        map_name = str(event.get("map_name") or self.map_names.get(set_id) or f"Beatmapset {set_id}")
        status_label = {
            "downloaded": "Downloaded",
            "skipped": "Already exists",
            "failed": "Failed",
            "cancelled": "Cancelled",
        }.get(status, status.title())
        tag = {
            "downloaded": "downloaded",
            "skipped": "skipped",
            "failed": "failed",
            "cancelled": "cancelled",
        }.get(status, "queued")

        if set_id and status:
            self.set_statuses[set_id] = status_label
        if set_id in self.set_rows and hasattr(self, "preview_table") and self.preview_table.winfo_exists():
            try:
                self.preview_table.set(self.set_rows[set_id], "status", status_label)
                self.preview_table.item(self.set_rows[set_id], tags=(tag,))
            except tk.TclError:
                pass
        if set_id in self.download_rows and hasattr(self, "download_table") and self.download_table.winfo_exists():
            try:
                self.download_table.item(
                    self.download_rows[set_id],
                    values=(map_name, set_id, status_label),
                    tags=(tag,),
                )
            except tk.TclError:
                pass
        if status:
            self._append_log(f"[{status.upper():9}] {map_name}  ·  ID {set_id}  ·  {detail}")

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
        if self.collector_callback_server is not None:
            try:
                self.collector_callback_server.shutdown()
                self.collector_callback_server.server_close()
            except OSError:
                pass
        if self.collector_browser_process is not None and self.collector_browser_process.poll() is None:
            try:
                self.collector_browser_process.terminate()
            except OSError:
                pass
        self.destroy()


def main() -> None:
    if len(sys.argv) >= 4 and sys.argv[1] == "--collector-browser":
        from collector_browser import run_browser
        run_browser(int(sys.argv[2]), sys.argv[3])
        return
    app = OsuCollectApp()
    app.mainloop()


if __name__ == "__main__":
    main()
