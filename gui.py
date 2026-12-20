#!/usr/bin/env python3
"""GUI (PyQt6) для username_search.

Запуск:
    python gui.py

Файлы username_search.py и sites.json должны лежать в той же папке.
"""
from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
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

# ------------------------------------------------------------------ стиль ----

C_TEXT = "#e6edf3"
C_MUTED = "#8b949e"
C_GREEN = "#3fb950"
C_RED = "#f85149"
C_ORANGE = "#d29922"
C_LINK = "#58a6ff"

STATUS_VIEW = {
    core.FOUND: ("Найден", C_GREEN),
    core.NOT_FOUND: ("Не найден", C_MUTED),
    core.UNKNOWN: ("Не удалось проверить", C_ORANGE),
    core.ERROR: ("Ошибка сети", C_ORANGE),
    core.SKIPPED: ("Пропущен", "#6e7681"),
}

QSS = """
QMainWindow, QWidget { background: #0d1117; color: #e6edf3;
    font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 13px; }
QLabel#title { font-size: 20px; font-weight: 700; }
QLabel#subtitle, QLabel#hint { color: #8b949e; }
QLineEdit, QSpinBox, QDoubleSpinBox { background: #161b22; border: 1px solid #30363d;
    border-radius: 8px; padding: 7px 10px; selection-background-color: #1f6feb; }
QLineEdit#username { font-size: 15px; padding: 9px 12px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #2f81f7; }
QPushButton { background: #21262d; border: 1px solid #30363d; border-radius: 8px;
    padding: 8px 16px; }
QPushButton:hover { background: #30363d; }
QPushButton:pressed { background: #282e36; }
QPushButton:disabled { color: #6e7681; background: #161b22; }
QPushButton#primary { background: #238636; border-color: #2ea043; color: white;
    font-weight: 600; padding: 9px 22px; }
QPushButton#primary:hover { background: #2ea043; }
QPushButton#primary:disabled { background: #1a3a24; border-color: #1a3a24; color: #6e7681; }
QPushButton#danger { background: #3b1219; border-color: #6e2330; color: #ffa198; }
QPushButton#danger:hover { background: #5a1a24; }
QPushButton#danger:disabled { background: #161b22; border-color: #30363d; color: #6e7681; }
QTableWidget { background: #0d1117; alternate-background-color: #11161d;
    border: 1px solid #30363d; border-radius: 10px; outline: 0; }
QTableWidget::item { padding: 6px 8px; border: none; }
QTableWidget::item:selected { background: #1f2a3a; color: #e6edf3; }
QHeaderView::section { background: #161b22; color: #8b949e; border: none;
    border-bottom: 1px solid #30363d; padding: 9px 8px; font-weight: 600; }
QProgressBar { background: #161b22; border: 1px solid #30363d; border-radius: 8px;
    text-align: center; min-height: 18px; color: #e6edf3; }
QProgressBar::chunk { background: #2f81f7; border-radius: 7px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #30363d;
    border-radius: 4px; background: #161b22; }
QCheckBox::indicator:checked { background: #2f81f7; border-color: #2f81f7; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #30363d; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background: #161b22; color: #e6edf3; border: 1px solid #30363d; padding: 4px; }
"""


# ---------------------------------------------------------------- воркер ----

class Worker(QThread):
    """Выполняет проверки в фоне, чтобы окно не зависало."""

    row_result = pyqtSignal(int, object)       # режим поиска: (строка, core.Result)
    row_test = pyqtSignal(int, object, str)    # самотест: (строка, True/False/None, детали)
    progress = pyqtSignal(int, int)            # (сделано, всего)
    done = pyqtSignal(bool)                    # True, если остановлено пользователем

    def __init__(self, mode, sites, username, workers, timeout, delay, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.sites = sites
        self.username = username
        self.workers = workers
        self.timeout = timeout
        self.delay = delay
        self._cancel = threading.Event()
        self.session = None
        self.limiter = None

    def cancel(self) -> None:
        self._cancel.set()

    # --- задачи для пула потоков ---
    def _search_job(self, idx, name, cfg):
        if self._cancel.is_set():
            return idx, None
        try:
            res = core.check_site(self.session, name, cfg, self.username,
                                  self.timeout, self.limiter)
        except Exception as e:  # страховка: поток не должен падать молча
            res = core.Result(name, core.ERROR, cfg.get("url", ""), type(e).__name__)
        return idx, res

    def _test_job(self, idx, name, cfg):
        if self._cancel.is_set():
            return idx, None
        if "exists" not in cfg or "missing" not in cfg:
            return idx, (None, "нет тестовых ников (exists / missing)")
        try:
            a = core.check_site(self.session, name, cfg, cfg["exists"], self.timeout, self.limiter)
            b = core.check_site(self.session, name, cfg, cfg["missing"], self.timeout, self.limiter)
        except Exception as e:
            return idx, (False, f"исключение: {type(e).__name__}")
        ok = a.status == core.FOUND and b.status == core.NOT_FOUND
        details = (f"существующий → {a.status} {a.note}".rstrip()
                   + f"; несуществующий → {b.status} {b.note}".rstrip())
        return idx, (ok, details)

    def run(self) -> None:
        self.session = core.make_session()
        self.limiter = core.DomainLimiter(self.delay)
        items = list(self.sites.items())
        total, finished = len(items), 0
        job = self._search_job if self.mode == "search" else self._test_job
        try:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                futures = [pool.submit(job, i, n, c) for i, (n, c) in enumerate(items)]
                for fut in as_completed(futures):
                    idx, payload = fut.result()
                    finished += 1
                    if payload is not None:
                        if self.mode == "search":
                            self.row_result.emit(idx, payload)
                        else:
                            self.row_test.emit(idx, payload[0], payload[1])
                    self.progress.emit(finished, total)
        finally:
            self.session.close()
            self.done.emit(self._cancel.is_set())


# ----------------------------------------------------------------- окно ----

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Username Search")
        self.resize(900, 680)
        self.setMinimumSize(740, 540)

        self.worker: Worker | None = None
        self.mode = "search"
        self.results: list[core.Result | None] = []
        self.last_username = ""

        self._build_ui()

    # --- интерфейс ---
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(12)

        title = QLabel("Username Search")
        title.setObjectName("title")
        subtitle = QLabel("Поиск аккаунтов по никнейму на разных сайтах")
        subtitle.setObjectName("subtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)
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
        self.progress.setMaximum(len(sites))
        self.progress.setValue(0)
        self._set_running(True)
        self.lbl_summary.setText(
            f"Проверяю @{username}…" if mode == "search" else "Самопроверка правил…"
        )

        self.worker = Worker(
            mode, sites, username,
            self.sp_workers.value(), self.sp_timeout.value(), self.sp_delay.value(),
            parent=self,
        )
        self.worker.row_result.connect(self._on_result)
        self.worker.row_test.connect(self._on_test)
        self.worker.progress.connect(lambda done, total: self.progress.setValue(done))
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _stop(self) -> None:
        if self.worker:
            self.btn_stop.setEnabled(False)
            self.lbl_summary.setText("Останавливаю…")
            self.worker.cancel()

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
    @staticmethod
    def _item(text: str = "", color: str | None = None) -> QTableWidgetItem:
        it = QTableWidgetItem(text)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        if color:
            it.setForeground(QColor(color))
        return it

    def _prepare_table(self, sites: dict) -> None:
        self.table.setRowCount(0)
        self.table.setRowCount(len(sites))
        for r, name in enumerate(sites):
            self.table.setItem(r, 0, self._item(name))
            self.table.setItem(r, 1, self._item("Ожидание…", C_MUTED))
            self.table.setItem(r, 2, self._item())
            self.table.setItem(r, 3, self._item("", C_MUTED))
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
        self.results[row] = res
        text, color = STATUS_VIEW[res.status]
        status = self.table.item(row, 1)
        status.setText(text)
        status.setForeground(QColor(color))
        status.setData(Qt.ItemDataRole.UserRole, res.status)

        link = self.table.item(row, 2)
        if res.status == core.FOUND:
            font = QFont(status.font())
            font.setBold(True)
            status.setFont(font)
            link.setText(res.url)
            link.setForeground(QColor(C_LINK))
            lf = QFont(link.font())
            lf.setUnderline(True)
            link.setFont(lf)
            link.setToolTip("Клик — открыть в браузере")
        self.table.item(row, 3).setText(res.note)
        self._apply_row_filter(row)

        found = sum(1 for r in self.results if r and r.status == core.FOUND)
        self.lbl_summary.setText(f"Проверяю @{self.last_username}… найдено: {found}")

    def _on_test(self, row: int, ok, details: str) -> None:
        if ok is None:
            text, color = "—", C_MUTED
        elif ok:
            text, color = "OK", C_GREEN
        else:
            text, color = "FAIL", C_RED
        status = self.table.item(row, 1)
        status.setText(text)
        status.setForeground(QColor(color))
        status.setData(Qt.ItemDataRole.UserRole, "ok" if ok else "fail")
        self.table.item(row, 3).setText(details)

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if col != 2:
            return
        url = self.table.item(row, 2).text()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    # --- завершение ---
    def _on_done(self, cancelled: bool) -> None:
        worker, self.worker = self.worker, None
        if worker:
            worker.wait()
            worker.deleteLater()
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
            has_data = bool(done)
            self.btn_export.setEnabled(has_data)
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
        if self.worker:
            self.worker.cancel()
            self.worker.wait()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())