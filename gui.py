#!/usr/bin/env python3
"""GUI (PyQt6) для username_search.

Запуск:
    python gui.py

Файлы username_search.py и sites.json должны лежать в той же папке.
"""
from __future__ import annotations

import json
import queue
import signal
import sys
import threading
from dataclasses import asdict
from string import Template

from PyQt6.QtCore import QObject, QSettings, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import username_search as core

# ------------------------------------------------------------------ темы ----

PALETTES = {
    "dark": {
        "bg": "#0d1117", "panel": "#161b22", "btn": "#21262d", "btn_hover": "#30363d",
        "btn_press": "#282e36", "border": "#30363d", "text": "#e6edf3",
        "muted": "#8b949e", "dim": "#6e7681", "alt": "#11161d", "select": "#1f2a3a",
        "accent": "#2f81f7", "sel_text": "#1f6feb", "green": "#3fb950", "red": "#f85149",
        "orange": "#d29922", "link": "#58a6ff",
        "pri_bg": "#238636", "pri_bd": "#2ea043", "pri_hover": "#2ea043",
        "pri_dis_bg": "#1a3a24", "pri_text": "#ffffff",
        "dng_bg": "#3b1219", "dng_bd": "#6e2330", "dng_text": "#ffa198", "dng_hover": "#5a1a24",
    },
    "light": {
        "bg": "#ffffff", "panel": "#f6f8fa", "btn": "#f3f4f6", "btn_hover": "#eaeef2",
        "btn_press": "#dde2e8", "border": "#d0d7de", "text": "#1f2328",
        "muted": "#57606a", "dim": "#8c959f", "alt": "#f6f8fa", "select": "#ddf4ff",
        "accent": "#0969da", "sel_text": "#b6e3ff", "green": "#1a7f37", "red": "#cf222e",
        "orange": "#9a6700", "link": "#0969da",
        "pri_bg": "#1f883d", "pri_bd": "#1a7f37", "pri_hover": "#1a7f37",
        "pri_dis_bg": "#94d3a2", "pri_text": "#ffffff",
        "dng_bg": "#ffebe9", "dng_bd": "#ffcecb", "dng_text": "#cf222e", "dng_hover": "#ffd8d3",
    },
}

QSS_TEMPLATE = Template("""
QMainWindow, QWidget { background: $bg; color: $text;
    font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 13px; }
QLabel#title { font-size: 20px; font-weight: 700; }
QLabel#subtitle, QLabel#hint { color: $muted; }
QLineEdit, QSpinBox, QDoubleSpinBox { background: $panel; border: 1px solid $border;
    border-radius: 8px; padding: 7px 10px; selection-background-color: $sel_text; }
QLineEdit#username { font-size: 15px; padding: 9px 12px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: $accent; }
QPushButton { background: $btn; border: 1px solid $border; border-radius: 8px;
    padding: 8px 16px; }
QPushButton:hover { background: $btn_hover; }
QPushButton:pressed { background: $btn_press; }
QPushButton:disabled { color: $dim; background: $panel; }
QPushButton#primary { background: $pri_bg; border-color: $pri_bd; color: $pri_text;
    font-weight: 600; padding: 9px 22px; }
QPushButton#primary:hover { background: $pri_hover; }
QPushButton#primary:disabled { background: $pri_dis_bg; border-color: $pri_dis_bg; color: $dim; }
QPushButton#danger { background: $dng_bg; border-color: $dng_bd; color: $dng_text; }
QPushButton#danger:hover { background: $dng_hover; }
QPushButton#danger:disabled { background: $panel; border-color: $border; color: $dim; }
QPushButton#theme { padding: 6px 14px; }
QTableWidget { background: $bg; alternate-background-color: $alt;
    border: 1px solid $border; border-radius: 10px; outline: 0; }
QTableWidget::item { padding: 6px 8px; border: none; }
QTableWidget::item:selected { background: $select; color: $text; }
QHeaderView::section { background: $panel; color: $muted; border: none;
    border-bottom: 1px solid $border; padding: 9px 8px; font-weight: 600; }
QProgressBar { background: $panel; border: 1px solid $border; border-radius: 8px;
    text-align: center; min-height: 18px; color: $text; }
QProgressBar::chunk { background: $accent; border-radius: 7px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid $border;
    border-radius: 4px; background: $panel; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background: $panel; color: $text; border: 1px solid $border; padding: 4px; }
""")

STATUS_TEXT = {
    core.FOUND: "Найден",
    core.NOT_FOUND: "Не найден",
    core.UNKNOWN: "Не удалось проверить",
    core.ERROR: "Ошибка сети",
    core.SKIPPED: "Пропущен",
}


# ---------------------------------------------------------------- воркер ----

class Worker(QObject):
    """Выполняет проверки в фоновых потоках, чтобы окно не зависало.

    Потоки «демонические»: они не мешают закрытию программы, поэтому окно
    закрывается сразу, даже если какие-то запросы ещё в пути.
    """

    row_result = pyqtSignal(int, object)       # поиск: (строка, core.Result)
    row_test = pyqtSignal(int, object, str)    # самотест: (строка, True/False/None, детали)
    progress = pyqtSignal(int, int)            # (сделано, всего)
    done = pyqtSignal(bool)                    # True, если остановлено

    def __init__(self, mode, sites, username, workers, timeout, delay):
        super().__init__()
        self.mode = mode
        self.sites = sites
        self.username = username
        self.workers = workers
        self.timeout = timeout
        self.delay = delay

        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._done_sent = False
        self._finished = 0
        self._total = 0
        self._active = 0
        self._queue: queue.Queue = queue.Queue()
        self.session = None
        self.limiter = None

    # --- управление ---
    def start(self) -> None:
        items = list(self.sites.items())
        self._total = len(items)
        if not items:
            self._emit_done_once()
            return
        self.session = core.make_session()
        self.limiter = core.DomainLimiter(self.delay)
        for i, (name, cfg) in enumerate(items):
            self._queue.put((i, name, cfg))
        n = max(1, min(self.workers, self._total))
        self._active = n
        for _ in range(n):
            threading.Thread(target=self._loop, daemon=True).start()

    def cancel(self) -> None:
        """Остановка кнопкой «Стоп»: окно получает сигнал done сразу."""
        self._cancel.set()
        self._emit_done_once()

    def shutdown(self) -> None:
        """Остановка при закрытии окна: ничего не отправляем в интерфейс."""
        with self._lock:
            self._done_sent = True
        self._cancel.set()

    def _emit_done_once(self) -> None:
        with self._lock:
            if self._done_sent:
                return
            self._done_sent = True
        self.done.emit(self._cancel.is_set())

    # --- задачи ---
    def _search_job(self, name, cfg):
        try:
            return core.check_site(self.session, name, cfg, self.username,
                                   self.timeout, self.limiter)
        except Exception as e:  # поток не должен падать молча
            return core.Result(name, core.ERROR, cfg.get("url", ""), type(e).__name__)

    def _test_job(self, name, cfg):
        if "exists" not in cfg or "missing" not in cfg:
            return (None, "нет тестовых ников (exists / missing)")
        try:
            a = core.check_site(self.session, name, cfg, cfg["exists"], self.timeout, self.limiter)
            b = core.check_site(self.session, name, cfg, cfg["missing"], self.timeout, self.limiter)
        except Exception as e:
            return (False, f"исключение: {type(e).__name__}")
        ok = a.status == core.FOUND and b.status == core.NOT_FOUND
        details = (f"существующий → {a.status} {a.note}".rstrip()
                   + f"; несуществующий → {b.status} {b.note}".rstrip())
        return (ok, details)

    def _loop(self) -> None:
        job = self._search_job if self.mode == "search" else self._test_job
        try:
            while not self._cancel.is_set():
                try:
                    idx, name, cfg = self._queue.get_nowait()
                except queue.Empty:
                    break
                payload = job(name, cfg)
                if self._cancel.is_set():  # после стопа результаты отбрасываем
                    break
                with self._lock:
                    self._finished += 1
                    finished = self._finished
                if self.mode == "search":
                    self.row_result.emit(idx, payload)
                else:
                    self.row_test.emit(idx, payload[0], payload[1])
                self.progress.emit(finished, self._total)
        finally:
            with self._lock:
                self._active -= 1
                last = self._active == 0
            if last:
                if self.session:
                    self.session.close()
                self._emit_done_once()


# ----------------------------------------------------------------- окно ----

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Username Search")
        self.resize(900, 680)
        self.setMinimumSize(740, 540)

        self.settings = QSettings("UsernameSearch", "gui")
        theme = self.settings.value("theme", "dark")
        self.theme = theme if theme in PALETTES else "dark"
        self.pal = PALETTES[self.theme]

        self.worker: Worker | None = None
        self.mode = "search"
        self.results: list[core.Result | None] = []
        self.last_username = ""

        self._build_ui()
        self._apply_theme(self.theme, save=False)

    # --- интерфейс ---
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(12)

        # шапка с переключателем темы
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Username Search")
        title.setObjectName("title")
        subtitle = QLabel("Поиск аккаунтов по никнейму на разных сайтах")
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        head.addLayout(titles, 1)
        self.btn_theme = QPushButton()
        self.btn_theme.setObjectName("theme")
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.clicked.connect(self._toggle_theme)
        head.addWidget(self.btn_theme, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)
        layout.addSpacing(4)

        # строка ввода
        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setObjectName("username")
        self.input.setPlaceholderText("Введите никнейм, например ivan123")
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(lambda: self._start("search"))
        self.btn_search = QPushButton("Искать")
        self.btn_search.setObjectName("primary")
        self.btn_search.clicked.connect(lambda: self._start("search"))
        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_selftest = QPushButton("Самопроверка")
        self.btn_selftest.setToolTip("Проверить правила из sites.json на известных никах")
        self.btn_selftest.clicked.connect(lambda: self._start("selftest"))
        row.addWidget(self.input, 1)
        row.addWidget(self.btn_search)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_selftest)
        layout.addLayout(row)

        # настройки
        opts = QHBoxLayout()
        opts.setSpacing(8)
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 50)
        self.sp_workers.setValue(10)
        self.sp_timeout = QDoubleSpinBox()
        self.sp_timeout.setRange(1, 60)
        self.sp_timeout.setValue(8)
        self.sp_timeout.setSuffix(" с")
        self.sp_delay = QDoubleSpinBox()
        self.sp_delay.setRange(0, 10)
        self.sp_delay.setSingleStep(0.1)
        self.sp_delay.setValue(0.3)
        self.sp_delay.setSuffix(" с")
        for text, widget in (("Потоки", self.sp_workers),
                             ("Таймаут", self.sp_timeout),
                             ("Пауза на домен", self.sp_delay)):
            lbl = QLabel(text)
            lbl.setObjectName("hint")
            opts.addWidget(lbl)
            opts.addWidget(widget)
            opts.addSpacing(10)
        opts.addStretch(1)
        self.chk_found = QCheckBox("Только найденные")
        self.chk_found.toggled.connect(self._apply_filter)
        opts.addWidget(self.chk_found)
        layout.addLayout(opts)

        # таблица
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Сайт", "Статус", "Ссылка", "Заметка"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellClicked.connect(self._on_cell_clicked)
        layout.addWidget(self.table, 1)

        # прогресс
        self.progress = QProgressBar()
        self.progress.setFormat("%v / %m")
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        # низ
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.lbl_summary = QLabel("Введите никнейм и нажмите «Искать»")
        self.lbl_summary.setObjectName("hint")
        self.btn_copy = QPushButton("Копировать ссылки")
        self.btn_copy.clicked.connect(self._copy_links)
        self.btn_export = QPushButton("Экспорт в JSON")
        self.btn_export.clicked.connect(self._export)
        self.btn_copy.setEnabled(False)
        self.btn_export.setEnabled(False)
        bottom.addWidget(self.lbl_summary, 1)
        bottom.addWidget(self.btn_copy)
        bottom.addWidget(self.btn_export)
        layout.addLayout(bottom)

    # --- тема ---
    def _toggle_theme(self) -> None:
        self._apply_theme("light" if self.theme == "dark" else "dark")

    def _apply_theme(self, name: str, save: bool = True) -> None:
        self.theme = name
        self.pal = PALETTES[name]
        QApplication.instance().setStyleSheet(QSS_TEMPLATE.substitute(self.pal))
        self.btn_theme.setText("☀  Светлая тема" if name == "dark" else "🌙  Тёмная тема")
        self._recolor_table()
        if save:
            self.settings.setValue("theme", name)

    def _color(self, key) -> str:
        p = self.pal
        return {
            core.FOUND: p["green"],
            core.NOT_FOUND: p["muted"],
            core.UNKNOWN: p["orange"],
            core.ERROR: p["orange"],
            core.SKIPPED: p["dim"],
            "ok": p["green"],
            "fail": p["red"],
        }.get(key, p["muted"])

    def _recolor_table(self) -> None:
        """Перекрашивает уже заполненную таблицу после смены темы."""
        for r in range(self.table.rowCount()):
            status = self.table.item(r, 1)
            link = self.table.item(r, 2)
            note = self.table.item(r, 3)
            if status:
                status.setForeground(QColor(self._color(status.data(Qt.ItemDataRole.UserRole))))
            if link and link.text():
                link.setForeground(QColor(self.pal["link"]))
            if note:
                note.setForeground(QColor(self.pal["muted"]))

    # --- запуск / остановка ---
    def _start(self, mode: str) -> None:
        if self.worker is not None:
            return

        try:
            sites = core.load_sites(core.DEFAULT_SITES_FILE)
        except SystemExit as e:  # load_sites завершает программу при ошибке конфига
            QMessageBox.critical(self, "Ошибка sites.json", str(e))
            return

        username = ""
        if mode == "search":
            username = self.input.text().strip().lstrip("@")
            if not username:
                self.lbl_summary.setText("Сначала введите никнейм")
                self.input.setFocus()
                return

        self.mode = mode
        self.last_username = username
        self.results = [None] * len(sites)
        self._prepare_table(sites)
        self.progress.setMaximum(max(len(sites), 1))
        self.progress.setValue(0)
        self._set_running(True)
        self.lbl_summary.setText(
            f"Проверяю @{username}…" if mode == "search" else "Самопроверка правил…"
        )

        self.worker = Worker(
            mode, sites, username,
            self.sp_workers.value(), self.sp_timeout.value(), self.sp_delay.value(),
        )
        self.worker.row_result.connect(self._on_result)
        self.worker.row_test.connect(self._on_test)
        self.worker.progress.connect(lambda done, total: self.progress.setValue(done))
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _stop(self) -> None:
        if self.worker:
            self.worker.cancel()  # сразу вызывает _on_done(True)

    def _set_running(self, running: bool) -> None:
        self.btn_search.setEnabled(not running)
        self.btn_selftest.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.input.setEnabled(not running)
        for w in (self.sp_workers, self.sp_timeout, self.sp_delay):
            w.setEnabled(not running)
        if running:
            self.btn_copy.setEnabled(False)
            self.btn_export.setEnabled(False)

    # --- таблица ---
    def _item(self, text: str = "", key=None) -> QTableWidgetItem:
        it = QTableWidgetItem(text)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        it.setData(Qt.ItemDataRole.UserRole, key)
        it.setForeground(QColor(self._color(key)))
        return it

    def _prepare_table(self, sites: dict) -> None:
        self.table.setRowCount(0)
        self.table.setRowCount(len(sites))
        for r, name in enumerate(sites):
            name_item = self._item(name)
            name_item.setForeground(QColor(self.pal["text"]))
            self.table.setItem(r, 0, name_item)
            self.table.setItem(r, 1, self._item("Ожидание…"))
            self.table.setItem(r, 2, self._item())
            self.table.setItem(r, 3, self._item())
            self._apply_row_filter(r)

    def _apply_row_filter(self, row: int) -> None:
        item = self.table.item(row, 1)
        key = item.data(Qt.ItemDataRole.UserRole) if item else None
        hide = (
            self.chk_found.isChecked()
            and self.mode == "search"
            and key != core.FOUND
        )
        self.table.setRowHidden(row, hide)

    def _apply_filter(self) -> None:
        for r in range(self.table.rowCount()):
            self._apply_row_filter(r)

    def _on_result(self, row: int, res: core.Result) -> None:
        if row >= len(self.results):
            return
        self.results[row] = res
        status = self.table.item(row, 1)
        status.setText(STATUS_TEXT[res.status])
        status.setData(Qt.ItemDataRole.UserRole, res.status)
        status.setForeground(QColor(self._color(res.status)))

        link = self.table.item(row, 2)
        if res.status == core.FOUND:
            font = QFont(status.font())
            font.setBold(True)
            status.setFont(font)
            link.setText(res.url)
            link.setForeground(QColor(self.pal["link"]))
            lf = QFont(link.font())
            lf.setUnderline(True)
            link.setFont(lf)
            link.setToolTip("Клик — открыть в браузере")
        self.table.item(row, 3).setText(res.note)
        self._apply_row_filter(row)

        found = sum(1 for r in self.results if r and r.status == core.FOUND)
        self.lbl_summary.setText(f"Проверяю @{self.last_username}… найдено: {found}")

    def _on_test(self, row: int, ok, details: str) -> None:
        if row >= self.table.rowCount():
            return
        if ok is None:
            text, key = "—", "skip"
        elif ok:
            text, key = "OK", "ok"
        else:
            text, key = "FAIL", "fail"
        status = self.table.item(row, 1)
        status.setText(text)
        status.setData(Qt.ItemDataRole.UserRole, key)
        status.setForeground(QColor(self._color(key)))
        self.table.item(row, 3).setText(details)

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if col != 2:
            return
        url = self.table.item(row, 2).text()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    # --- завершение ---
    def _on_done(self, cancelled: bool) -> None:
        self.worker = None
        self._set_running(False)

        if self.mode == "search":
            done = [r for r in self.results if r is not None]
            found = sum(r.status == core.FOUND for r in done)
            problems = sum(r.status in (core.UNKNOWN, core.ERROR) for r in done)
            text = f"@{self.last_username}: найдено {found} из {len(self.results)}"
            if problems:
                text += f" · не удалось проверить: {problems}"
            if cancelled:
                text += " · остановлено"
            self.lbl_summary.setText(text)
            self.btn_export.setEnabled(bool(done))
            self.btn_copy.setEnabled(found > 0)
        else:
            fails = sum(
                1 for r in range(self.table.rowCount())
                if self.table.item(r, 1).text() == "FAIL"
            )
            text = f"Самопроверка завершена · провалено: {fails}"
            if cancelled:
                text += " · остановлено"
            self.lbl_summary.setText(text)

    # --- экспорт ---
    def _found_urls(self) -> list[str]:
        return [r.url for r in self.results if r and r.status == core.FOUND]

    def _copy_links(self) -> None:
        urls = self._found_urls()
        if urls:
            QGuiApplication.clipboard().setText("\n".join(urls))
            self.lbl_summary.setText(f"Скопировано ссылок: {len(urls)}")

    def _export(self) -> None:
        done = [r for r in self.results if r is not None]
        if not done:
            return
        default = f"{self.last_username or 'result'}.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить результат", default, "JSON (*.json)"
        )
        if not path:
            return
        data = {"username": self.last_username, "results": [asdict(r) for r in done]}
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as e:
            QMessageBox.critical(self, "Ошибка сохранения", str(e))
            return
        self.lbl_summary.setText(f"Сохранено: {path}")

    def closeEvent(self, event) -> None:
        # Не ждём сетевые запросы: потоки демонические, процесс завершится сразу.
        if self.worker:
            worker, self.worker = self.worker, None
            worker.shutdown()
        super().closeEvent(event)


def main() -> int:
    # Ctrl+C в терминале сразу завершает программу, без трейсбэка KeyboardInterrupt
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())