"""Simple tkinter window around :func:`ip_geo_locator.runner.run`.

Processing runs in a worker thread; the worker only puts messages into a
queue, and the main thread applies them to the widgets via ``after()``.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ip_geo_locator import __version__
from ip_geo_locator.config import (
    LOCAL_CONFIG_NAME, ConfigError, Settings, app_dir, default_config_path, describe_sources,
    ensure_local_config, load_settings,
)
from ip_geo_locator.models import IpResult

STATE_FILE = ".gui_state.json"
COLUMNS: List[Tuple[str, str, int]] = [
    ("ip", "IP", 200), ("provider", "Провайдер", 220), ("oblast", "Область", 150),
    ("oblast_p", "%", 50), ("city", "Місто", 160), ("city_p", "%", 50),
    ("notes", "Примітки", 260),
]


def open_path(path: Path) -> None:
    """Open a file or folder with the default application of the system."""
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])  # noqa: S603,S607
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603,S607


def load_state(directory: Path) -> Dict[str, Any]:
    """Read the small GUI state file (last selected input file)."""
    try:
        return json.loads((directory / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(directory: Path, state: Dict[str, Any]) -> None:
    """Write the GUI state file; failures are ignored."""
    try:
        (directory / STATE_FILE).write_text(json.dumps(state, ensure_ascii=False),
                                            encoding="utf-8")
    except OSError:
        pass


class QueueLogHandler(logging.Handler):
    """Forward log records from any thread into the GUI queue."""

    def __init__(self, messages: "queue.Queue[Tuple[str, Any]]") -> None:
        super().__init__(level=logging.WARNING)
        self.messages = messages

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.put(("log", record.getMessage()))


class App:
    """The main window."""

    def __init__(self, root: Any, config_path: Path) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.config_path = config_path
        self.messages: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: Optional[threading.Thread] = None
        self.output_dir: Optional[Path] = None
        self.csv_path: Optional[Path] = None
        self.short_path: Optional[Path] = None
        self.sort_desc: Dict[str, bool] = {}
        self.closing = False
        self.gazetteer: Any = None
        self.top_variants = 3
        self.state_dir = app_dir()
        state = load_state(self.state_dir)

        root.title(f"ip-geo-locator {__version__}")
        root.geometry("1100x680")
        root.minsize(800, 500)

        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Файл з IP:").pack(side="left")
        self.file_var = tk.StringVar(value=state.get("last_file", ""))
        ttk.Entry(top, textvariable=self.file_var).pack(side="left", fill="x", expand=True,
                                                         padx=6)
        ttk.Button(top, text="Огляд…", command=self.browse).pack(side="left")
        self.run_btn = ttk.Button(top, text="Запустити", command=self.start)
        self.run_btn.pack(side="left", padx=(12, 4))
        self.stop_btn = ttk.Button(top, text="Зупинити", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left")

        prog = ttk.Frame(root, padding=(8, 0))
        prog.pack(fill="x")
        self.progress = ttk.Progressbar(prog, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True)
        self.progress_var = tk.StringVar(value="")
        ttk.Label(prog, textvariable=self.progress_var, width=28).pack(side="left", padx=6)
        self.status_var = tk.StringVar(value="Готово до запуску")
        ttk.Label(root, textvariable=self.status_var, padding=(8, 2)).pack(fill="x")

        panes = ttk.PanedWindow(root, orient="vertical")
        panes.pack(fill="both", expand=True, padx=8, pady=4)
        table_frame = ttk.Frame(panes)
        self.tree = ttk.Treeview(table_frame, columns=[c[0] for c in COLUMNS], show="headings")
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title, command=lambda k=key: self.sort_by(k))
            self.tree.column(key, width=width, anchor="w", stretch=key in ("provider", "notes"))
        yscroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        xscroll = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        panes.add(table_frame, weight=4)

        log_frame = ttk.Frame(panes)
        self.log = tk.Text(log_frame, height=8, wrap="word", state="disabled")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="left", fill="y")
        panes.add(log_frame, weight=1)

        bottom = ttk.Frame(root, padding=8)
        bottom.pack(fill="x")
        self.open_dir_btn = ttk.Button(bottom, text="Відкрити папку з результатами",
                                       command=self.open_results, state="disabled")
        self.open_dir_btn.pack(side="left")
        self.open_csv_btn = ttk.Button(bottom, text="Відкрити result.csv",
                                       command=self.open_csv, state="disabled")
        self.open_csv_btn.pack(side="left", padx=6)
        self.open_short_btn = ttk.Button(bottom, text="Відкрити коротку таблицю",
                                         command=self.open_short, state="disabled")
        self.open_short_btn.pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="Мої налаштування (config.local.ini)",
                   command=self.edit_config).pack(side="left")

        handler = QueueLogHandler(self.messages)
        logging.getLogger("ip_geo_locator").addHandler(handler)
        self.show_sources()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    # ----------------------------------------------------------------- helpers
    def write_log(self, text: str) -> None:
        """Append a line to the log box."""
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def error(self, title: str, text: str) -> None:
        """Show an error dialog."""
        from tkinter import messagebox
        messagebox.showerror(title, text, parent=self.root)

    def load(self) -> Optional[Settings]:
        """Load settings, reporting problems in a dialog."""
        try:
            return load_settings(self.config_path)
        except ConfigError as exc:
            self.error("Помилка налаштувань", str(exc))
            return None

    def show_sources(self) -> None:
        """Write the list of enabled / disabled sources to the log."""
        settings = self.load()
        if settings is None:
            return
        self.write_log(f"Налаштування: {settings.config_path}" + (
            f" + {LOCAL_CONFIG_NAME}"
            if settings.config_path.with_name(LOCAL_CONFIG_NAME).is_file() else ""))
        self.write_log("Джерела:")
        for line in describe_sources(settings):
            self.write_log(line)

    # ----------------------------------------------------------------- actions
    def browse(self) -> None:
        """Pick the input file."""
        from tkinter import filedialog
        initial = Path(self.file_var.get()).parent if self.file_var.get() else app_dir()
        name = filedialog.askopenfilename(
            parent=self.root, title="Виберіть файл з IP-адресами", initialdir=str(initial),
            filetypes=[("Текстові файли", "*.txt"), ("Усі файли", "*.*")])
        if name:
            self.file_var.set(name)

    def start(self) -> None:
        """Validate the input and start the worker thread."""
        path = Path(self.file_var.get().strip())
        if not self.file_var.get().strip() or not path.is_file():
            self.error("Файл не знайдено", "Виберіть існуючий файл з IP-адресами.")
            return
        settings = self.load()
        if settings is None:
            return
        save_state(self.state_dir, {"last_file": str(path)})
        from ip_geo_locator.places import Gazetteer
        try:
            self.gazetteer = Gazetteer.load(settings.data_dir)
        except OSError:
            self.gazetteer = None
        self.top_variants = settings.top_variants
        self.tree.delete(*self.tree.get_children())
        self.stop_event.clear()
        self.run_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.status_var.set("Обробка…")
        self.write_log(f"Запуск: {path}")
        self.worker = threading.Thread(target=self._work, args=(path, settings), daemon=True)
        self.worker.start()

    def stop(self) -> None:
        """Ask the worker to stop after the current address."""
        self.stop_event.set()
        self.status_var.set("Зупиняю після поточної адреси…")

    def _work(self, path: Path, settings: Settings) -> None:
        """Worker thread: never touches widgets directly."""
        from ip_geo_locator import runner
        try:
            outcome = runner.run(
                path, settings,
                progress=lambda d, t, ip: self.messages.put(("progress", (d, t, ip))),
                stop_event=self.stop_event,
                on_result=lambda r: self.messages.put(("result", r)))
            self.messages.put(("done", outcome))
        except Exception as exc:  # noqa: BLE001 - show any failure in a dialog
            logging.getLogger(__name__).exception("run failed")
            self.messages.put(("failed", exc))

    def close(self) -> None:
        """Window closed: ask the worker to stop and leave the main loop at once."""
        if self.closing:
            return
        self.closing = True
        self.stop_event.set()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:  # noqa: BLE001 - the window may already be gone
            pass

    @property
    def busy(self) -> bool:
        """True while a worker thread is processing addresses."""
        return self.worker is not None and self.worker.is_alive()

    def poll(self) -> None:
        """Apply queued messages on the main thread."""
        if self.closing:
            return
        try:
            while True:
                kind, payload = self.messages.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def _handle(self, kind: str, payload: Any) -> None:
        if kind == "progress":
            done, total, ip = payload
            self.progress.configure(maximum=max(total, 1), value=done)
            self.progress_var.set(f"оброблено {done} з {total}")
            if ip:
                self.status_var.set(f"Обробка: {ip}")
        elif kind == "result":
            self.add_row(payload)
        elif kind == "log":
            self.write_log(str(payload))
        elif kind == "done":
            self.finish(payload)
        elif kind == "failed":
            self.run_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
            self.status_var.set("Помилка")
            self.error("Помилка", f"Обробку не завершено: {payload}")

    def add_row(self, result: IpResult) -> None:
        """Insert one result into the table."""
        from ip_geo_locator.report import row_for
        row = row_for(result, self.top_variants, self.gazetteer)
        self.tree.insert("", "end", values=(
            row["IP"], row["Провайдер"], row["Область"], row["Імовірність області, %"],
            row["Місто"], row["Імовірність міста, %"], row["Примітки"]))

    def finish(self, outcome: Any) -> None:
        """Run finished: enable buttons and summarise."""
        from ip_geo_locator.report import summary_lines
        self.run_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        # rows may have changed after the run (place of the /24 neighbours)
        self.tree.delete(*self.tree.get_children())
        for result in outcome.results:
            self.add_row(result)
        self.output_dir = outcome.output_dir
        self.csv_path = outcome.files.get("csv")
        self.open_dir_btn.configure(state="normal")
        if self.csv_path:
            self.open_csv_btn.configure(state="normal")
        self.short_path = outcome.files.get("short")
        if self.short_path:
            self.open_short_btn.configure(state="normal")
        for warning in outcome.warnings:
            self.write_log("Увага: " + warning)
        for line in summary_lines(outcome.summary):
            self.write_log(line)
        self.write_log(f"Результати: {outcome.output_dir}")
        self.status_var.set("Зупинено" if outcome.stopped else "Готово")
        if any("немає інтернету" in w for w in outcome.warnings):
            self.error("Немає інтернету", "Жоден онлайн-сервіс не відповів. "
                       "Перевірте підключення до інтернету.")

    def sort_by(self, column: str) -> None:
        """Sort the table by a column; numbers are sorted numerically."""
        desc = not self.sort_desc.get(column, False)
        self.sort_desc[column] = desc

        def key(item: str) -> Tuple[int, Any]:
            value = self.tree.set(item, column)
            try:
                return (0, float(value))
            except ValueError:
                return (1, value.lower())

        items = sorted(self.tree.get_children(""), key=key, reverse=desc)
        for index, item in enumerate(items):
            self.tree.move(item, "", index)

    def open_results(self) -> None:
        """Open the results folder."""
        if self.output_dir and self.output_dir.exists():
            open_path(self.output_dir)

    def open_csv(self) -> None:
        """Open result.csv in the default program (usually Excel)."""
        if self.csv_path and self.csv_path.exists():
            open_path(self.csv_path)

    def open_short(self) -> None:
        """Open result_short.txt (IP, provider, oblast, city) in the text editor."""
        if self.short_path and self.short_path.exists():
            open_path(self.short_path)

    def edit_config(self) -> None:
        """Open config.local.ini (created from a template) in the system editor.

        config.ini belongs to the program and is updated by ``git pull``; personal
        changes go to config.local.ini, which overrides it and is not in git.
        """
        try:
            local = ensure_local_config(self.config_path)
            open_path(local)
        except OSError as exc:
            self.error("Помилка", f"Не вдалося відкрити {LOCAL_CONFIG_NAME}: {exc}")


def main(argv: Optional[List[str]] = None) -> int:
    """Start the GUI."""
    try:
        import tkinter as tk
    except ImportError:
        print("Для графічного інтерфейсу потрібен tkinter "
              "(на Linux: sudo apt install python3-tk).", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.WARNING)
    root = tk.Tk()
    app = App(root, default_config_path())
    # Ctrl+C in the terminal closes the window as well
    signal.signal(signal.SIGINT, lambda *_: root.after(0, app.close))
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.close()
    if app.busy:
        # A request may still be waiting for its timeout (network, reverse DNS);
        # the results of an interrupted run are not needed, so exit right away.
        logging.shutdown()
        os._exit(0)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
