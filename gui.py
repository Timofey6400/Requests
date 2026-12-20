#!/usr/bin/env python3
"""GUI (PyQt6) для username_search.

Запуск:
    python gui.py

Рядом должны лежать: username_search.py, wmn.py, report.py и sites.json.
"""
from __future__ import annotations

import json
import queue
import re
import signal
import sys
import tempfile
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path
from string import Template

from PyQt6.QtCore import QObject, QPointF, QSettings, QStringListModel, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import report
import username_search as core
import wmn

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

def make_check_icon(color: str) -> str:
    """Рисует галочку нужного цвета в PNG-файл и возвращает путь (для QSS)."""
    folder = Path(tempfile.gettempdir()) / "username_search_icons"
    folder.mkdir(exist_ok=True)
    path = folder / f"check_{color.lstrip('#')}.png"
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(3.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(QPolygonF([QPointF(7, 17), QPointF(13.5, 23), QPointF(25, 9)]))
    painter.end()
    pm.save(str(path), "PNG")
    return path.as_posix()


QSS_TEMPLATE = Template("""
QMainWindow, QDialog, QWidget { background: $bg; color: $text;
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
QPushButton#small { padding: 6px 12px; }
QTableWidget, QTreeWidget { background: $bg; alternate-background-color: $alt;
    border: 1px solid $border; border-radius: 10px; outline: 0; }
QTableWidget::item { padding: 6px 8px; border: none; }
QTableWidget::item:selected, QTreeWidget::item:selected { background: $select; color: $text; }
QTreeWidget::item { padding: 3px 2px; }
QHeaderView::section { background: $panel; color: $muted; border: none;
    border-bottom: 1px solid $border; padding: 9px 8px; font-weight: 600; }
QProgressBar { background: $panel; border: 1px solid $border; border-radius: 8px;
    text-align: center; min-height: 18px; color: $text; }
QProgressBar::chunk { background: $accent; border-radius: 7px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator, QTreeView::indicator { width: 16px; height: 16px;
    border: 1px solid $border; border-radius: 4px; background: $panel; }
QCheckBox::indicator:checked, QTreeView::indicator:checked { background: $panel;
    border-color: $accent; image: url("$check_icon"); }
QTreeView::indicator:indeterminate { background: $muted; border-color: $muted; }
QMenu { background: $panel; border: 1px solid $border; padding: 4px; }
QMenu::item { padding: 6px 20px; border-radius: 4px; }
QMenu::item:selected { background: $select; }
QMenu::item:disabled { color: $dim; }
QListView { background: $panel; border: 1px solid $border; outline: 0; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolTip { background: $panel; color: $text; border: 1px solid $border; padding: 4px; }
""")

# статусы самопроверки (дополняют core.FOUND, core.NOT_FOUND и т. д.)
T_OK, T_FAIL, T_SKIP = "ok", "fail", "skip"

STATUS_TEXT = {
    core.FOUND: "Найден",
    core.NOT_FOUND: "Не найден",
    core.UNKNOWN: "Не удалось проверить",
    core.ERROR: "Ошибка сети",
    core.SKIPPED: "Пропущен",
    T_OK: "OK",
    T_FAIL: "FAIL",
    T_SKIP: "—",
}

C_NICK, C_SITE, C_CAT, C_STATUS, C_LINK, C_NOTE = range(6)
ROLE_KEY = Qt.ItemDataRole.UserRole.value        # ключ статуса в ячейке «Статус»
ROLE_JOB = Qt.ItemDataRole.UserRole.value + 1    # номер задачи в ячейке «Ник»
MANY_REQUESTS = 3000                             # после этого порога спрашиваем подтверждение


# ---------------------------------------------------------------- воркеры ----

class Worker(QObject):
    """Выполняет проверки в фоновых потоках, чтобы окно не зависало.

    Потоки «демонические»: они не мешают закрытию программы, поэтому окно
    закрывается сразу, даже если какие-то запросы ещё в пути.
    """

    row_result = pyqtSignal(int, object)   # (номер задачи, core.Result)
    progress = pyqtSignal(int, int)        # (сделано, всего)
    done = pyqtSignal(bool)                # True, если остановлено

    def __init__(self, mode, batch, workers, timeout, delay, proxy):
        super().__init__()
        self.mode = mode
        self.batch = batch  # список (job_id, название сайта, правило, ник)
        self.workers = workers
        self.timeout = timeout
        self.delay = delay
        self.proxy = proxy

        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._done_sent = False
        self._finished = 0
        self._active = 0
        self._queue: queue.Queue = queue.Queue()
        self.session = None
        self.limiter = None

    def start(self) -> None:
        if not self.batch:
            self._emit_done_once()
            return
        self.session = core.make_session(self.proxy)
        self.limiter = core.DomainLimiter(self.delay)
        for item in self.batch:
            self._queue.put(item)
        n = max(1, min(self.workers, len(self.batch)))
        self._active = n
        for _ in range(n):
            threading.Thread(target=self._loop, daemon=True).start()

    def cancel(self) -> None:
        """Остановка кнопкой «Стоп»: окно получает done сразу."""
        self._cancel.set()
        self._emit_done_once()

    def shutdown(self) -> None:
        """Остановка при закрытии окна: в интерфейс уже ничего не отправляем."""
        with self._lock:
            self._done_sent = True
        self._cancel.set()

    def _emit_done_once(self) -> None:
        with self._lock:
            if self._done_sent:
                return
            self._done_sent = True
        self.done.emit(self._cancel.is_set())

    def _run_job(self, name, cfg, nick):
        category = cfg.get("category", "")
        try:
            if self.mode == "search":
                return core.check_site(self.session, name, cfg, nick, self.timeout, self.limiter)
            ok, details = core.selftest_site(self.session, name, cfg, self.timeout, self.limiter)
            status = T_SKIP if ok is None else (T_OK if ok else T_FAIL)
            return core.Result(name, status, "", details, "", category)
        except Exception as e:  # поток не должен падать молча
            return core.Result(name, core.ERROR, cfg.get("url", ""), type(e).__name__, nick or "", category)

    def _loop(self) -> None:
        try:
            while not self._cancel.is_set():
                try:
                    job_id, name, cfg, nick = self._queue.get_nowait()
                except queue.Empty:
                    break
                res = self._run_job(name, cfg, nick)
                if self._cancel.is_set():  # после стопа результаты отбрасываем
                    break
                with self._lock:
                    self._finished += 1
                    finished = self._finished
                self.row_result.emit(job_id, res)
                self.progress.emit(finished, len(self.batch))
        finally:
            with self._lock:
                self._active -= 1
                last = self._active == 0
            if last:
                if self.session:
                    self.session.close()
                self._emit_done_once()


class WmnUpdater(QObject):
    """Скачивает и конвертирует базу WhatsMyName в фоне."""

    updated = pyqtSignal(int, str)  # (число сайтов, текст ошибки)

    def __init__(self, proxy):
        super().__init__()
        self.proxy = proxy

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            count = wmn.update(core.WMN_CACHE_FILE, proxy=self.proxy)
            self.updated.emit(count, "")
        except Exception as e:
            self.updated.emit(0, f"{type(e).__name__}: {e}")


# ------------------------------------------------------- выбор сайтов (окно) ----

class SitesDialog(QDialog):
    """Дерево «категория → сайты» с галочками и поиском."""

    def __init__(self, sites: dict, enabled: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Выбор сайтов")
        self.resize(540, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 14)
        lay.setSpacing(10)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию или категории…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        lay.addWidget(self.tree, 1)

        by_cat: dict[str, list[str]] = {}
        for name, cfg in sites.items():
            by_cat.setdefault(cfg.get("category") or "misc", []).append(name)

        self.leaves: list[QTreeWidgetItem] = []
        checked, unchecked = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        self.tree.blockSignals(True)
        for cat in sorted(by_cat, key=str.lower):
            names = sorted(by_cat[cat], key=str.lower)
            top = QTreeWidgetItem(self.tree, [f"{cat}  ({len(names)})"])
            top.setData(0, ROLE_KEY, cat)
            on = 0
            for name in names:
                leaf = QTreeWidgetItem(top, [name])
                leaf.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                              | Qt.ItemFlag.ItemIsUserCheckable)
                is_on = enabled.get(name, True)
                leaf.setCheckState(0, checked if is_on else unchecked)
                leaf.setData(0, ROLE_KEY, name)
                on += bool(is_on)
                self.leaves.append(leaf)
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            state = checked if on == len(names) else unchecked if on == 0 else Qt.CheckState.PartiallyChecked
            top.setCheckState(0, state)
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsAutoTristate)  # после выставления состояния
        self.tree.blockSignals(False)
        self.tree.itemChanged.connect(lambda *_: self._update_count())

        row = QHBoxLayout()
        btn_all = QPushButton("Выбрать все")
        btn_none = QPushButton("Снять все")
        btn_all.setObjectName("small")
        btn_none.setObjectName("small")
        btn_all.clicked.connect(lambda: self._set_visible(checked))
        btn_none.clicked.connect(lambda: self._set_visible(unchecked))
        self.lbl_count = QLabel()
        self.lbl_count.setObjectName("hint")
        row.addWidget(btn_all)
        row.addWidget(btn_none)
        row.addStretch(1)
        row.addWidget(self.lbl_count)
        lay.addLayout(row)

        hint = QLabel("«Выбрать все» и «Снять все» действуют на сайты, видимые после поиска.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Применить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update_count()

    def _filter(self, text: str) -> None:
        t = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            cat_match = bool(t) and t in str(top.data(0, ROLE_KEY)).lower()
            any_visible = False
            for j in range(top.childCount()):
                leaf = top.child(j)
                visible = (not t) or cat_match or t in leaf.text(0).lower()
                leaf.setHidden(not visible)
                any_visible = any_visible or visible
            top.setHidden(not any_visible)
            if t and any_visible:
                top.setExpanded(True)

    def _set_visible(self, state) -> None:
        self.tree.blockSignals(True)
        for leaf in self.leaves:
            if not leaf.isHidden() and not leaf.parent().isHidden():
                leaf.setCheckState(0, state)
        self.tree.blockSignals(False)
        self.tree.viewport().update()
        self._update_count()

    def _update_count(self) -> None:
        on = sum(1 for leaf in self.leaves if leaf.checkState(0) == Qt.CheckState.Checked)
        self.lbl_count.setText(f"Выбрано: {on} из {len(self.leaves)}")

    def selection(self) -> dict[str, bool]:
        return {leaf.data(0, ROLE_KEY): leaf.checkState(0) == Qt.CheckState.Checked
                for leaf in self.leaves}


# ------------------------------------------------------------ главное окно ----

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Username Search")
        self.resize(1080, 740)
        self.setMinimumSize(900, 580)

        self.settings = QSettings("UsernameSearch", "gui")
        theme = self.settings.value("theme", "dark")
        self.theme = theme if theme in PALETTES else "dark"
        self.pal = PALETTES[self.theme]

        self.site_prefs: dict[str, bool] = self._get_json("site_prefs", {})
        self.history: list[str] = self._get_json("history", [])

        self.worker: Worker | None = None
        self.updater: WmnUpdater | None = None
        self.mode = "search"
        self.jobs: dict[int, tuple] = {}       # job_id -> (сайт, правило, ник)
        self.results: dict[int, core.Result] = {}
        self.row_map: dict[int, int] = {}      # job_id -> строка таблицы (пока нет сортировки)
        self.counts: Counter = Counter()
        self.label = ""
        self._closing = False

        self._build_ui()
        self._apply_theme(self.theme, save=False)
        self._refresh_sites_info()

    # --- настройки ---
    def _get_json(self, key: str, default):
        try:
            value = json.loads(self.settings.value(key, ""))
        except (TypeError, ValueError):
            return default
        return value if isinstance(value, type(default)) else default

    def _save_settings(self) -> None:
        s = self.settings
        s.setValue("workers", self.sp_workers.value())
        s.setValue("timeout", self.sp_timeout.value())
        s.setValue("delay", self.sp_delay.value())
        s.setValue("proxy", self.proxy_edit.text().strip())
        s.setValue("variants", self.chk_variants.isChecked())
        s.setValue("use_wmn", self.chk_wmn.isChecked())
        s.setValue("found_only", self.chk_found.isChecked())
        s.setValue("site_prefs", json.dumps(self.site_prefs, ensure_ascii=False))
        s.setValue("history", json.dumps(self.history, ensure_ascii=False))

    # --- интерфейс ---
    def _build_ui(self) -> None:
        s = self.settings
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 18, 22, 14)
        layout.setSpacing(10)

        # шапка
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Username Search")
        title.setObjectName("title")
        subtitle = QLabel("Поиск аккаунтов по никнейму на сотнях сайтов")
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        head.addLayout(titles, 1)
        self.btn_theme = QPushButton()
        self.btn_theme.setObjectName("small")
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.clicked.connect(self._toggle_theme)
        head.addWidget(self.btn_theme, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        # ввод
        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setObjectName("username")
        self.input.setPlaceholderText("Никнейм (можно несколько через пробел или запятую)")
        self.input.setClearButtonEnabled(True)
        self.completer = QCompleter(self)
        self.completer.setModel(QStringListModel(self.history, self.completer))
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.input.setCompleter(self.completer)
        self.input.returnPressed.connect(lambda: self._start("search"))
        self.btn_search = QPushButton("Искать")
        self.btn_search.setObjectName("primary")
        self.btn_search.clicked.connect(lambda: self._start("search"))
        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_selftest = QPushButton("Самопроверка")
        self.btn_selftest.setToolTip("Проверить правила выбранных сайтов на известных никах")
        self.btn_selftest.clicked.connect(lambda: self._start("selftest"))
        row.addWidget(self.input, 1)
        row.addWidget(self.btn_search)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_selftest)
        layout.addLayout(row)

        # настройки запросов
        opts = QHBoxLayout()
        opts.setSpacing(8)
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 50)
        self.sp_workers.setValue(s.value("workers", 10, type=int))
        self.sp_timeout = QDoubleSpinBox()
        self.sp_timeout.setRange(1, 60)
        self.sp_timeout.setValue(s.value("timeout", 8.0, type=float))
        self.sp_timeout.setSuffix(" с")
        self.sp_delay = QDoubleSpinBox()
        self.sp_delay.setRange(0, 10)
        self.sp_delay.setSingleStep(0.1)
        self.sp_delay.setValue(s.value("delay", 0.3, type=float))
        self.sp_delay.setSuffix(" с")
        for text, widget in (("Потоки", self.sp_workers), ("Таймаут", self.sp_timeout),
                             ("Пауза на домен", self.sp_delay)):
            lbl = QLabel(text)
            lbl.setObjectName("hint")
            opts.addWidget(lbl)
            opts.addWidget(widget)
            opts.addSpacing(8)
        lbl = QLabel("Прокси")
        lbl.setObjectName("hint")
        self.proxy_edit = QLineEdit(s.value("proxy", "", type=str))
        self.proxy_edit.setPlaceholderText("http://host:port или socks5://host:port")
        self.proxy_edit.setToolTip("Необязательно. Для socks нужен пакет PySocks "
                                   "(он есть в requirements.txt).")
        opts.addWidget(lbl)
        opts.addWidget(self.proxy_edit, 1)
        layout.addLayout(opts)

        # источники и сайты
        src = QHBoxLayout()
        src.setSpacing(8)
        self.chk_variants = QCheckBox("Варианты ника")
        self.chk_variants.setChecked(s.value("variants", False, type=bool))
        self.chk_variants.setToolTip("Проверять также ivan_123, ivan.123, ivan-123 и подобные варианты")
        self.chk_wmn = QCheckBox("База WhatsMyName")
        self.chk_wmn.setChecked(s.value("use_wmn", True, type=bool))
        self.chk_wmn.toggled.connect(self._refresh_sites_info)
        self.btn_wmn = QPushButton("Обновить базу")
        self.btn_wmn.setObjectName("small")
        self.btn_wmn.clicked.connect(self._update_wmn)
        self.btn_sites = QPushButton("Сайты…")
        self.btn_sites.setObjectName("small")
        self.btn_sites.clicked.connect(self._choose_sites)
        self.btn_edit = QPushButton("Открыть sites.json")
        self.btn_edit.setObjectName("small")
        self.btn_edit.setToolTip("Открыть файл с вашими правилами в редакторе по умолчанию")
        self.btn_edit.clicked.connect(self._open_sites_file)
        src.addWidget(self.chk_variants)
        src.addSpacing(10)
        src.addWidget(self.chk_wmn)
        src.addWidget(self.btn_wmn)
        src.addSpacing(10)
        src.addWidget(self.btn_sites)
        src.addWidget(self.btn_edit)
        src.addStretch(1)
        layout.addLayout(src)

        # фильтры таблицы
        flt = QHBoxLayout()
        flt.setSpacing(8)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Поиск по таблице…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.chk_found = QCheckBox("Только найденные")
        self.chk_found.setChecked(s.value("found_only", True, type=bool))
        self.chk_found.toggled.connect(self._apply_filter)
        flt.addWidget(self.filter_edit, 1)
        flt.addWidget(self.chk_found)
        layout.addLayout(flt)

        # таблица
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Ник", "Сайт", "Категория", "Статус", "Ссылка", "Заметка"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(C_LINK, QHeaderView.ResizeMode.Stretch)
        for col, width in ((C_NICK, 110), (C_SITE, 150), (C_CAT, 100), (C_STATUS, 150), (C_NOTE, 170)):
            self.table.setColumnWidth(col, width)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_context_menu)
        self.table.setSortingEnabled(True)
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
        self.btn_retry = QPushButton("Перепроверить неудавшиеся")
        self.btn_retry.setToolTip("Повторить сайты со статусом «Не удалось проверить» — медленнее и осторожнее")
        self.btn_retry.clicked.connect(self._retry)
        self.btn_copy = QPushButton("Копировать ссылки")
        self.btn_copy.clicked.connect(self._copy_links)
        self.btn_export = QPushButton("Экспорт…")
        self.btn_export.setToolTip("Сохранить результат: JSON, CSV (Excel) или HTML-отчёт")
        self.btn_export.clicked.connect(self._export)
        bottom.addWidget(self.lbl_summary, 1)
        bottom.addWidget(self.btn_retry)
        bottom.addWidget(self.btn_copy)
        bottom.addWidget(self.btn_export)
        layout.addLayout(bottom)
        self._update_action_buttons()

    # --- тема ---
    def _toggle_theme(self) -> None:
        self._apply_theme("light" if self.theme == "dark" else "dark")

    def _apply_theme(self, name: str, save: bool = True) -> None:
        self.theme = name
        self.pal = PALETTES[name]
        QApplication.instance().setStyleSheet(
            QSS_TEMPLATE.substitute(self.pal, check_icon=make_check_icon(self.pal["accent"])))
        self.btn_theme.setText("☀  Светлая тема" if name == "dark" else "🌙  Тёмная тема")
        self._recolor_table()
        if save:
            self.settings.setValue("theme", name)

    def _color(self, key) -> str:
        p = self.pal
        return {
            core.FOUND: p["green"], core.NOT_FOUND: p["muted"], core.UNKNOWN: p["orange"],
            core.ERROR: p["orange"], core.SKIPPED: p["dim"], T_OK: p["green"], T_FAIL: p["red"],
        }.get(key, p["muted"])

    def _recolor_table(self) -> None:
        for r in range(self.table.rowCount()):
            status = self.table.item(r, C_STATUS)
            if status:
                status.setForeground(QColor(self._color(status.data(ROLE_KEY))))
            for col in (C_CAT, C_NOTE):
                it = self.table.item(r, col)
                if it:
                    it.setForeground(QColor(self.pal["muted"]))
            link = self.table.item(r, C_LINK)
            if link:
                link.setForeground(QColor(self.pal["link"]))

    # --- сайты и база ---
    def _load_sites(self, silent: bool = False):
        try:
            return core.load_all_sites(use_wmn=self.chk_wmn.isChecked())
        except core.ConfigError as e:
            if not silent:
                QMessageBox.critical(self, "Ошибка конфигурации", str(e))
            return None

    def _enabled(self, name: str, cfg: dict) -> bool:
        return self.site_prefs.get(name, not core.is_nsfw(cfg.get("category", "")))

    def _enabled_sites(self):
        sites = self._load_sites()
        if sites is None:
            return None
        return {n: c for n, c in sites.items() if self._enabled(n, c)}

    def _refresh_sites_info(self) -> None:
        sites = self._load_sites(silent=True)
        if sites is None:
            self.btn_sites.setText("Сайты…")
            return
        on = sum(self._enabled(n, c) for n, c in sites.items())
        self.btn_sites.setText(f"Сайты: {on} из {len(sites)}…")
        if core.WMN_CACHE_FILE.exists():
            date = datetime.fromtimestamp(core.WMN_CACHE_FILE.stat().st_mtime).strftime("%d.%m.%Y")
            self.btn_wmn.setToolTip(f"База загружена {date}. Нажмите, чтобы обновить.")
        else:
            self.btn_wmn.setToolTip("База WhatsMyName ещё не загружена. Нажмите, чтобы скачать.")

    def _choose_sites(self) -> None:
        sites = self._load_sites()
        if sites is None:
            return
        enabled = {n: self._enabled(n, c) for n, c in sites.items()}
        dlg = SitesDialog(sites, enabled, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.site_prefs.update(dlg.selection())
            self._save_settings()
            self._refresh_sites_info()

    def _open_sites_file(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(core.DEFAULT_SITES_FILE)))

    def _update_wmn(self) -> None:
        if self.updater:
            return
        ok, proxy = self._proxy_value()
        if not ok:
            return
        self.btn_wmn.setEnabled(False)
        self.btn_wmn.setText("Загрузка…")
        self.updater = WmnUpdater(proxy)
        self.updater.updated.connect(self._on_wmn_updated)
        self.updater.start()

    def _on_wmn_updated(self, count: int, error: str) -> None:
        self.updater = None
        if self._closing:
            return
        self.btn_wmn.setEnabled(True)
        self.btn_wmn.setText("Обновить базу")
        if error:
            QMessageBox.critical(self, "База WhatsMyName", f"Не удалось обновить базу:\n{error}")
            return
        self.chk_wmn.setChecked(True)
        self._refresh_sites_info()
        self.lbl_summary.setText(f"База WhatsMyName обновлена: {count} сайтов")

    def _proxy_value(self):
        p = self.proxy_edit.text().strip()
        if not p:
            return True, None
        if not re.match(r"^(https?|socks4a?|socks5h?)://\S+$", p):
            QMessageBox.warning(self, "Прокси", "Адрес прокси должен начинаться с http://, https://, "
                                "socks4://, socks5:// или socks5h://")
            return False, None
        return True, p

    # --- запуск / остановка ---
    def _confirm(self, title: str, text: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        go = box.addButton("Продолжить", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is go

    def _start(self, mode: str) -> None:
        if self.worker is not None:
            return
        ok, _proxy = self._proxy_value()
        if not ok:
            return
        if self.chk_wmn.isChecked() and not core.WMN_CACHE_FILE.exists():
            QMessageBox.information(
                self, "База WhatsMyName",
                "База WhatsMyName ещё не загружена. Нажмите «Обновить базу» "
                "или снимите галочку «База WhatsMyName».")
            return

        sites = self._enabled_sites()
        if sites is None:
            return
        if not sites:
            QMessageBox.information(self, "Нет сайтов", "Не выбрано ни одного сайта (кнопка «Сайты…»).")
            return

        jobs: dict[int, tuple] = {}
        if mode == "search":
            nicks = core.parse_nicks(self.input.text())
            if not nicks:
                self.lbl_summary.setText("Сначала введите никнейм")
                self.input.setFocus()
                return
            if self.chk_variants.isChecked():
                nicks = core.expand_variants(nicks)
            total = len(nicks) * len(sites)
            if total > MANY_REQUESTS and not self._confirm(
                    "Много запросов",
                    f"Будет отправлено около {total} запросов ({len(nicks)} ников × {len(sites)} сайтов). "
                    "Это может занять много времени и привести к блокировкам. Продолжить?"):
                return
            for nick in nicks:
                for name, cfg in sites.items():
                    jobs[len(jobs)] = (name, cfg, nick)
            self.label = f"@{nicks[0]}" + (f" и ещё {len(nicks) - 1}" if len(nicks) > 1 else "")
            self._remember(self.input.text())
        else:
            for name, cfg in sites.items():
                jobs[len(jobs)] = (name, cfg, None)
            self.label = ""

        self.mode = mode
        self.jobs = jobs
        self.results = {}
        self.counts = Counter()
        self.row_map = {}
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self._save_settings()
        self._run(list(jobs), self.sp_workers.value(), self.sp_timeout.value(), self.sp_delay.value())

    def _run(self, job_ids: list[int], workers: int, timeout: float, delay: float) -> None:
        self.table.setSortingEnabled(False)
        self.progress.setMaximum(max(len(job_ids), 1))
        self.progress.setValue(0)
        self._set_running(True)
        self.lbl_summary.setText("Проверяю…" if self.mode == "search" else "Самопроверка правил…")
        _ok, proxy = self._proxy_value()
        batch = [(jid, *self.jobs[jid]) for jid in job_ids]
        self.worker = Worker(self.mode, batch, workers, timeout, delay, proxy)
        self.worker.row_result.connect(self._on_result)
        self.worker.progress.connect(lambda done, total: self.progress.setValue(done))
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _stop(self) -> None:
        if self.worker:
            self.worker.cancel()  # сразу вызывает _on_done(True)

    def _retry_ids(self) -> list[int]:
        if self.mode != "search":
            return []
        return [j for j, r in self.results.items() if r.status in (core.UNKNOWN, core.ERROR)]

    def _retry(self) -> None:
        ids = self._retry_ids()
        if not ids or self.worker:
            return
        # сортировка могла переставить строки, поэтому карту строк строим заново
        self.table.setSortingEnabled(False)
        self.row_map = {}
        for r in range(self.table.rowCount()):
            self.row_map[self.table.item(r, C_NICK).data(ROLE_JOB)] = r
        # осторожный режим: меньше потоков, больше пауза и таймаут
        self._run(ids, min(3, self.sp_workers.value()),
                  max(15.0, self.sp_timeout.value()), max(1.5, self.sp_delay.value()))

    def _set_running(self, running: bool) -> None:
        self.btn_search.setEnabled(not running)
        self.btn_selftest.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        for w in (self.input, self.sp_workers, self.sp_timeout, self.sp_delay, self.proxy_edit,
                  self.chk_variants, self.chk_wmn, self.btn_sites, self.btn_wmn):
            w.setEnabled(not running)
        if running:
            for b in (self.btn_retry, self.btn_copy, self.btn_export):
                b.setEnabled(False)

    # --- история ---
    def _remember(self, text: str) -> None:
        text = " ".join(text.split())
        if not text:
            return
        self.history = ([text] + [h for h in self.history if h != text])[:20]
        self.completer.setModel(QStringListModel(self.history, self.completer))

    # --- таблица ---
    def _row_hidden(self, row: int) -> bool:
        key = self.table.item(row, C_STATUS).data(ROLE_KEY)
        if self.chk_found.isChecked() and self.mode == "search" and key != core.FOUND:
            return True
        q = self.filter_edit.text().strip().casefold()
        if q:
            hay = " ".join(self.table.item(row, c).text()
                           for c in (C_NICK, C_SITE, C_CAT, C_LINK, C_NOTE)).casefold()
            if q not in hay:
                return True
        return False

    def _apply_filter(self) -> None:
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(r, self._row_hidden(r))

    def _new_row(self, job_id: int) -> int:
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col in range(6):
            self.table.setItem(row, col, QTableWidgetItem(""))
        self.table.item(row, C_NICK).setData(ROLE_JOB, job_id)
        self.row_map[job_id] = row
        return row

    def _fill_row(self, row: int, res: core.Result) -> None:
        t = self.table
        t.item(row, C_NICK).setText(res.username or "—")
        t.item(row, C_SITE).setText(res.platform)
        cat = t.item(row, C_CAT)
        cat.setText(res.category)
        cat.setForeground(QColor(self.pal["muted"]))

        status = t.item(row, C_STATUS)
        status.setText(STATUS_TEXT.get(res.status, res.status))
        status.setData(ROLE_KEY, res.status)
        status.setForeground(QColor(self._color(res.status)))
        font = QFont(status.font())
        font.setBold(res.status == core.FOUND)
        status.setFont(font)

        is_found = res.status == core.FOUND
        link = t.item(row, C_LINK)
        link.setText(res.url if is_found else "")
        link.setForeground(QColor(self.pal["link"]))
        lf = QFont(link.font())
        lf.setUnderline(is_found)
        link.setFont(lf)
        link.setToolTip("Клик — открыть в браузере" if is_found else "")

        note = t.item(row, C_NOTE)
        note.setText(res.note)
        note.setToolTip(res.note)
        note.setForeground(QColor(self.pal["muted"]))

    def _on_result(self, job_id: int, res: core.Result) -> None:
        old = self.results.get(job_id)
        if old:
            self.counts[old.status] -= 1
        self.results[job_id] = res
        self.counts[res.status] += 1

        row = self.row_map.get(job_id)
        if row is None:
            row = self._new_row(job_id)
        self._fill_row(row, res)
        self.table.setRowHidden(row, self._row_hidden(row))
        self._update_summary()

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if col == C_LINK:
            url = self.table.item(row, C_LINK).text()
            if url:
                QDesktopServices.openUrl(QUrl(url))

    def _on_context_menu(self, pos) -> None:
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        url = self.table.item(row, C_LINK).text()
        menu = QMenu(self)
        act_open = menu.addAction("Открыть в браузере")
        act_link = menu.addAction("Копировать ссылку")
        act_row = menu.addAction("Копировать строку")
        act_open.setEnabled(bool(url))
        act_link.setEnabled(bool(url))
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is act_open:
            QDesktopServices.openUrl(QUrl(url))
        elif chosen is act_link:
            QGuiApplication.clipboard().setText(url)
        elif chosen is act_row:
            cells = [self.table.item(row, c).text() for c in range(6)]
            QGuiApplication.clipboard().setText("\t".join(cells))

    # --- итоги ---
    def _update_summary(self, cancelled: bool = False) -> None:
        c = self.counts
        if self.mode == "search":
            text = f"{self.label}: найдено {c[core.FOUND]}"
            bad = c[core.UNKNOWN] + c[core.ERROR]
            if bad:
                text += f" · не удалось проверить: {bad}"
            text += f" · проверено {len(self.results)} из {len(self.jobs)}"
        else:
            text = f"Самопроверка: OK {c[T_OK]} · FAIL {c[T_FAIL]} · без теста {c[T_SKIP]}"
        if cancelled:
            text += " · остановлено"
        self.lbl_summary.setText(text)

    def _update_action_buttons(self) -> None:
        idle = self.worker is None
        searching = self.mode == "search"
        self.btn_export.setEnabled(idle and searching and bool(self.results))
        self.btn_copy.setEnabled(idle and searching and self.counts[core.FOUND] > 0)
        self.btn_retry.setEnabled(idle and bool(self._retry_ids()))

    def _on_done(self, cancelled: bool) -> None:
        self.worker = None
        self._set_running(False)
        self.table.setSortingEnabled(True)
        if self.table.rowCount():
            # «Найден» по алфавиту идёт первым, поэтому найденные оказываются сверху
            self.table.sortItems(C_STATUS, Qt.SortOrder.AscendingOrder)
        self._update_summary(cancelled)
        self._update_action_buttons()

    # --- экспорт ---
    def _found_urls(self) -> list[str]:
        urls: list[str] = []
        for j in sorted(self.results):
            r = self.results[j]
            if r.status == core.FOUND and r.url not in urls:
                urls.append(r.url)
        return urls

    def _copy_links(self) -> None:
        urls = self._found_urls()
        if urls:
            QGuiApplication.clipboard().setText("\n".join(urls))
            self.lbl_summary.setText(f"Скопировано ссылок: {len(urls)}")

    def _export(self) -> None:
        if not self.results:
            return
        default = (core.parse_nicks(self.label.replace("@", " "))[:1] or ["result"])[0]
        path, flt = QFileDialog.getSaveFileName(
            self, "Сохранить результат", f"{default}.html",
            "HTML-отчёт (*.html);;CSV для Excel (*.csv);;JSON (*.json)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".csv" if "CSV" in flt else ".json" if "JSON" in flt else ".html"
        results = [self.results[j] for j in sorted(self.results)]
        try:
            report.export(path, results, self.label.replace("@", ""))
        except OSError as e:
            QMessageBox.critical(self, "Ошибка сохранения", str(e))
            return
        self.lbl_summary.setText(f"Сохранено: {path}")

    def closeEvent(self, event) -> None:
        # Не ждём сетевые запросы: потоки демонические, процесс завершится сразу.
        self._closing = True
        if self.worker:
            worker, self.worker = self.worker, None
            worker.shutdown()
        self._save_settings()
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
