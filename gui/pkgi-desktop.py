#!/usr/bin/env python3
"""pkgi-desktop — GUI для управления пакетами (apt/snap/flatpak) на PyQt5."""
import sys
import shutil
import subprocess

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
    QPushButton, QListWidget, QListWidgetItem, QLabel, QMessageBox,
    QPlainTextEdit, QSplitter, QFrame, QProgressBar, QSizePolicy
)
from PyQt5.QtCore import Qt, QSize, QTimer, QThread, pyqtSignal

from pkgi_backend import PkgEntry, collect_exact, collect_similar

# ==========================================
# ИНТЕРФЕЙС (PyQt5)
# ==========================================

DARK_QSS = """
QWidget {
    background-color: #1e1f22;
    color: #e6e6e6;
    font-family: "Inter", "Segoe UI", "Ubuntu", sans-serif;
    font-size: 13px;
}
QLineEdit {
    background-color: #2b2d31;
    border: 1px solid #3a3d42;
    border-radius: 8px;
    padding: 8px 12px;
    selection-background-color: #4a7dff;
}
QLineEdit:focus { border: 1px solid #4a7dff; }
QPushButton {
    background-color: #2b2d31;
    border: 1px solid #3a3d42;
    border-radius: 8px;
    padding: 8px 14px;
}
QPushButton:hover { background-color: #35373c; }
QPushButton:pressed { background-color: #26282c; }
QPushButton:disabled { color: #6b6f76; border-color: #2a2c30; }
QPushButton#primary {
    background-color: #4a7dff;
    border: none;
    color: white;
    font-weight: 600;
}
QPushButton#primary:hover { background-color: #5b8bff; }
QPushButton#primary:disabled { background-color: #2f3a55; color: #8a93a6; }
QPushButton#danger {
    background-color: #d9534f;
    border: none;
    color: white;
    font-weight: 600;
}
QPushButton#danger:hover { background-color: #e0605c; }
QPushButton#cancel {
    background-color: #d9534f;
    border: none;
    color: white;
    font-weight: 600;
}
QPushButton#cancel:hover { background-color: #e0605c; }
QPushButton#cancel:disabled { background-color: #5a2f2d; color: #c9a5a3; }
QListWidget {
    background-color: #232529;
    border: 1px solid #2f3136;
    border-radius: 10px;
    padding: 6px;
    outline: none;
}
QListWidget::item {
    background: transparent;
    border: none;
    padding: 0;
    margin: 4px 0px;
}
QListWidget::item:selected {
    background: transparent;
    border: none;
}
QPlainTextEdit {
    background-color: #17181b;
    border: 1px solid #2f3136;
    border-radius: 8px;
    padding: 8px;
    font-family: "JetBrains Mono", "Fira Code", monospace;
    font-size: 12px;
}
QLabel#title { font-size: 18px; font-weight: 700; }
QLabel#subtitle { color: #9aa0a6; font-size: 12px; }
QLabel#spin { color: #9aa0a6; font-size: 12px; }
QLabel#section { color: #9aa0a6; font-size: 11px; font-weight: 600; letter-spacing: 1px; }
QFrame#card {
    background-color: #232529;
    border: 1px solid #2f3136;
    border-radius: 10px;
}
QProgressBar {
    background-color: #2b2d31;
    border: none;
    border-radius: 1px;
    height: 2px;
}
QProgressBar::chunk { background-color: #4a7dff; border-radius: 1px; }
QSplitter::handle { background-color: #2a2c30; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background-color: #4a7dff; }
"""

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


# ==========================================
# ФОНОВЫЕ ПОТОКИ
# ==========================================

class SearchWorker(QThread):
    """Выполняет collect_exact/collect_similar в отдельном потоке."""
    progress = pyqtSignal(str, object, str)   # (label, found|None, kind)
    finished_rows = pyqtSignal(list, str)     # (rows, kind)
    cancelled = pyqtSignal()                  # отмена
    error = pyqtSignal(str)

    def __init__(self, name: str, kind: str, parent=None):
        super().__init__(parent)
        self.name = name
        self.kind = kind  # "exact" | "similar"
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            def cb(label, found, kind):
                self.progress.emit(label, found, kind)
            should_stop = lambda: self._cancelled
            if self.kind == "exact":
                rows = collect_exact(self.name, progress=cb, should_stop=should_stop)
            else:
                rows = collect_similar(self.name, progress=cb, should_stop=should_stop)
            if self._cancelled:
                self.cancelled.emit()
            else:
                self.finished_rows.emit(rows, self.kind)
        except Exception as e:
            if self._cancelled:
                self.cancelled.emit()
            else:
                self.error.emit(str(e))


class ExecWorker(QThread):
    """Выполняет команду установки/удаления, читая вывод построчно."""
    line = pyqtSignal(str)
    finished_code = pyqtSignal(int)
    error = pyqtSignal(str)

    def __init__(self, cmd: list[str], parent=None):
        super().__init__(parent)
        self.cmd = cmd
        self._proc = None
        self._cancelled = False

    def run(self):
        try:
            self._proc = subprocess.Popen(
                self.cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True,
            )
            for line in self._proc.stdout:
                if self._cancelled:
                    break
                self.line.emit(line.rstrip())
            self._proc.wait()
            self.finished_code.emit(self._proc.returncode)
        except Exception as e:
            self.error.emit(str(e))

    def cancel(self):
        self._cancelled = True
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass


class PkgCard(QFrame):
    """Карточка пакета в списке."""
    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.setFixedHeight(64)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        icon_map = {"installed": "✅", "available": "📦", "similar": "🔎"}
        self.icon = QLabel(icon_map.get(entry.status, "•"))
        self.icon.setStyleSheet("font-size: 18px; background: transparent;")
        self.icon.setFixedWidth(28)
        layout.addWidget(self.icon)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.name = QLabel(entry.pkg_id)
        self.name.setStyleSheet("font-weight: 600; font-size: 14px; background: transparent;")
        ver = entry.version or "—"
        self.src = QLabel(f"{entry.source}  •  {ver}")
        self.src.setStyleSheet("color: #9aa0a6; font-size: 12px; background: transparent;")
        text_layout.addWidget(self.name)
        text_layout.addWidget(self.src)
        layout.addLayout(text_layout, 1)

        self.badge = QLabel(entry.status)
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setFixedHeight(22)
        self.badge.setStyleSheet(self._badge_style(entry.status))
        layout.addWidget(self.badge)

        self.set_selected(False)

    def set_selected(self, selected):
        bg = "#2f3a55" if selected else "#2b2d31"
        border = "#4a7dff" if selected else "#35373c"
        self.setStyleSheet(f"""
            PkgCard {{
                background-color: {bg};
                border: 1px solid {border};
                border-radius: 8px;
            }}
        """)

    @staticmethod
    def _badge_style(status):
        colors = {
            "installed": ("#2e4d3a", "#7bd88f"),
            "available": ("#2e3f5c", "#7cb8ff"),
            "similar":   ("#4a3f2e", "#ffb86c"),
        }
        bg, fg = colors.get(status, ("#333", "#ccc"))
        return f"""
            background-color: {bg};
            color: {fg};
            border-radius: 11px;
            padding: 0 10px;
            font-size: 11px;
            font-weight: 600;
            border: none;
        """


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("pkgi — менеджер пакетов")
        self.resize(1000, 720)
        self.exact_rows = []
        self.similar_rows = []
        self.show_similar = False
        self._current = None
        self._selected_card = None
        self._spinning = False
        self._spin_idx = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.timeout.connect(self._spin_tick)
        self._worker = None
        self._busy = False
        self._exec_worker = None
        self._exec_busy = False
        self._exec_verb = ""
        self._exec_spin_active = False
        self._exec_spin_idx = 0
        self._exec_spin_label = ""
        self._exec_spin_timer = QTimer(self)
        self._exec_spin_timer.timeout.connect(self._exec_spin_tick)
        self._build_ui()
        self.setStyleSheet(DARK_QSS)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        subtitle = QLabel("Установка и удаление пакетов: apt · snap · flatpak")
        subtitle.setObjectName("subtitle")
        header.addWidget(subtitle, 0, Qt.AlignBottom)
        header.addStretch()
        self.spin_label = QLabel("")
        self.spin_label.setObjectName("spin")
        self.spin_label.setVisible(False)
        header.addWidget(self.spin_label, 0, Qt.AlignBottom)
        root.addLayout(header)

        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Введите имя пакета (например, gimp, telegram)…")
        self.search_edit.returnPressed.connect(self.do_search)
        self.btn_search = QPushButton("Найти")
        self.btn_search.setObjectName("primary")
        self.btn_search.clicked.connect(self.do_search)
        self.btn_cancel = QPushButton("Отменить")
        self.btn_cancel.setObjectName("cancel")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self.cancel_current)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.btn_search)
        search_row.addWidget(self.btn_cancel)
        root.addLayout(search_row)

        progress_slot = QWidget()
        progress_slot.setFixedHeight(2)
        progress_slot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        slot_layout = QVBoxLayout(progress_slot)
        slot_layout.setContentsMargins(0, 0, 0, 0)
        slot_layout.setSpacing(0)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(2)
        self.progress.setVisible(False)
        slot_layout.addWidget(self.progress)

        root.addWidget(progress_slot)

        similar_row = QHBoxLayout()
        self.similar_cb = QPushButton("Показать похожие")
        self.similar_cb.setCheckable(True)
        self.similar_cb.setEnabled(False)
        self.similar_cb.toggled.connect(self.on_toggle_similar)
        similar_row.addWidget(self.similar_cb)
        similar_row.addStretch()
        root.addLayout(similar_row)

        v_splitter = QSplitter(Qt.Vertical)
        v_splitter.setChildrenCollapsible(False)
        v_splitter.setHandleWidth(6)
        h_splitter = QSplitter(Qt.Horizontal)
        h_splitter.setChildrenCollapsible(False)
        h_splitter.setHandleWidth(6)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        section = QLabel("РЕЗУЛЬТАТЫ")
        section.setObjectName("section")
        left_layout.addWidget(section)
        self.list_widget = QListWidget()
        self.list_widget.setSpacing(2)
        self.list_widget.currentItemChanged.connect(self.on_select)
        left_layout.addWidget(self.list_widget, 1)
        h_splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("card")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(16, 16, 16, 16)
        right_layout.setSpacing(10)
        self.detail_icon = QLabel("•")
        self.detail_icon.setStyleSheet("font-size: 28px;")
        self.detail_name = QLabel("Выберите пакет")
        self.detail_name.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.detail_meta = QLabel("")
        self.detail_meta.setObjectName("subtitle")
        self.detail_note = QLabel("")
        self.detail_note.setWordWrap(True)
        self.detail_note.setStyleSheet("color: #ffb86c; font-size: 12px;")
        right_layout.addWidget(self.detail_icon)
        right_layout.addWidget(self.detail_name)
        right_layout.addWidget(self.detail_meta)
        right_layout.addWidget(self.detail_note)

        cmd_label = QLabel("КОМАНДА")
        cmd_label.setObjectName("section")
        right_layout.addWidget(cmd_label)
        self.cmd_view = QPlainTextEdit()
        self.cmd_view.setReadOnly(True)
        self.cmd_view.setFixedHeight(80)
        right_layout.addWidget(self.cmd_view)

        btn_row = QHBoxLayout()
        self.btn_copy = QPushButton("Копировать")
        self.btn_copy.clicked.connect(self.copy_cmd)
        self.btn_exec = QPushButton("Выполнить")
        self.btn_exec.setObjectName("primary")
        self.btn_exec.setEnabled(False)
        self.btn_exec.clicked.connect(self.execute_selected)
        btn_row.addWidget(self.btn_copy)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_exec)
        right_layout.addLayout(btn_row)
        right_layout.addStretch()
        h_splitter.addWidget(right)
        h_splitter.setSizes([520, 420])

        top_widget = QWidget()
        top_layout = QVBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addWidget(h_splitter, 1)
        top_widget.setMinimumHeight(180)

        bottom_widget = QWidget()
        bottom_layout = QVBoxLayout(bottom_widget)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(6)
        log_section = QLabel("ЛОГ")
        log_section.setObjectName("section")
        bottom_layout.addWidget(log_section)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        bottom_layout.addWidget(self.log, 1)
        bottom_widget.setMinimumHeight(80)

        v_splitter.addWidget(top_widget)
        v_splitter.addWidget(bottom_widget)
        v_splitter.setSizes([460, 180])
        root.addWidget(v_splitter, 1)

    # ─── Спиннер в логе (поиск) ────────────────────────────
    def _start_spin(self, label: str):
        self._spinning = True
        self._spin_label = label
        self._spin_idx = 0
        self.log.appendPlainText(f"  {label}")
        self._spin_timer.start(80)
        self._spin_tick()

    def _spin_tick(self):
        if not self._spinning:
            return
        ch = SPIN[self._spin_idx % len(SPIN)]
        self._spin_idx += 1
        cursor = self.log.textCursor()
        cursor.movePosition(cursor.End)
        cursor.select(cursor.LineUnderCursor)
        cursor.removeSelectedText()
        cursor.insertText(f"  {ch} {self._spin_label}")
        self.log.setTextCursor(cursor)

    def _stop_spin(self, final: str = ""):
        self._spinning = False
        self._spin_timer.stop()
        cursor = self.log.textCursor()
        cursor.movePosition(cursor.End)
        cursor.select(cursor.LineUnderCursor)
        cursor.removeSelectedText()
        if final:
            cursor.insertText(final)
        else:
            cursor.insertText("")
        self.log.setTextCursor(cursor)

    # ─── Спиннер выполнения (в лейбле) ─────────────────────
    def _exec_spin_start(self, verb: str, pkg_id: str):
        self._exec_spin_active = True
        self._exec_spin_idx = 0
        self._exec_spin_label = f"{verb}: {pkg_id}…"
        self.spin_label.setText(f"{SPIN[0]} {self._exec_spin_label}")
        self.spin_label.setVisible(True)
        self._exec_spin_timer.start(80)

    def _exec_spin_tick(self):
        if not self._exec_spin_active:
            return
        ch = SPIN[self._exec_spin_idx % len(SPIN)]
        self._exec_spin_idx += 1
        self.spin_label.setText(f"{ch} {self._exec_spin_label}")

    def _exec_spin_stop(self):
        self._exec_spin_active = False
        self._exec_spin_timer.stop()
        self.spin_label.setText("")
        self.spin_label.setVisible(False)

    # ─── Поиск (в фоне) ────────────────────────────────────
    def _start_worker(self, name: str, kind: str):
        if self._busy:
            return
        self._busy = True
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.progress.setVisible(True)
        self._set_busy(True)
        self._worker = SearchWorker(name, kind, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_rows.connect(self._on_finished)
        self._worker.cancelled.connect(self._on_search_cancelled)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _set_busy(self, busy: bool):
        self.btn_search.setEnabled(not busy)
        self.search_edit.setEnabled(True)
        if busy:
            self.similar_cb.setEnabled(False)
        else:
            self.similar_cb.setEnabled(
                bool(self.similar_rows)
                or bool(self.exact_rows and len(self.search_edit.text().strip()) >= 3)
            )

    def do_search(self):
        name = self.search_edit.text().strip()
        if not name:
            return
        if self.log.toPlainText().strip():
            self.log.appendPlainText("")
        self.log.appendPlainText(f"Поиск: {name}")
        self._start_worker(name, "exact")

    def refresh_search(self):
        name = self.search_edit.text().strip()
        if not name:
            return
        self.log.appendPlainText("")
        self.log.appendPlainText(f"Обновление списка: {name}")
        self._start_worker(name, "exact")

    def on_toggle_similar(self, checked: bool):
        if checked and not self.similar_rows:
            name = self.search_edit.text().strip()
            if not name:
                self.similar_cb.setChecked(False)
                return
            self.log.appendPlainText("")
            self.log.appendPlainText("Похожие:")
            self._start_worker(name, "similar")
            return
        self.show_similar = checked
        self.refresh_list()

    # ─── Колбэки поиска ────────────────────────────────────
    def _on_progress(self, label: str, found, kind: str):
        prefix = "Поиск в" if kind == "exact" else "Похожие в"
        if found is None:
            self._start_spin(f"🔍 {prefix} {label}…")
        else:
            chk = "✔" if found > 0 else "✖"
            self._stop_spin(f"  {chk} {label} — найдено: {found}")

    def _on_finished(self, rows, kind: str):
        self._busy = False
        self.progress.setVisible(False)
        if not self._exec_busy:
            self.btn_cancel.setVisible(False)
        self._set_busy(False)
        if kind == "exact":
            self.exact_rows = rows
            self.similar_rows = []
            self.show_similar = False
            self.similar_cb.setChecked(False)
            if self.exact_rows:
                name = self.search_edit.text().strip()
                self.similar_cb.setEnabled(len(name) >= 3)
                self.refresh_list()
            else:
                self.log.appendPlainText("")
                self.log.appendPlainText("Точных совпадений нет — ищем похожие…")
                self._start_worker(self.search_edit.text().strip(), "similar")
        else:
            self.similar_rows = rows
            if self.similar_rows:
                self.show_similar = True
                self.similar_cb.setChecked(True)
                self.similar_cb.setEnabled(True)
                self.refresh_list()
            else:
                self.log.appendPlainText("Похожих не найдено.")
                self.similar_cb.setChecked(False)
                self.similar_cb.setEnabled(False)
                if not self.exact_rows:
                    self.log.appendPlainText(f"❌ Ничего не найдено: {self.search_edit.text().strip()}")
                    self.list_widget.clear()
                    self._clear_details()

    def _on_search_cancelled(self):
        self._busy = False
        self.progress.setVisible(False)
        if not self._exec_busy:
            self.btn_cancel.setVisible(False)
        self._set_busy(False)
        self.log.appendPlainText("⏹ Поиск отменён.")

    def _on_error(self, msg: str):
        self._busy = False
        self.progress.setVisible(False)
        if not self._exec_busy:
            self.btn_cancel.setVisible(False)
        self._set_busy(False)
        self.log.appendPlainText(f"❌ Ошибка: {msg}")

    # ─── Список ────────────────────────────────────────────
    def refresh_list(self):
        rows = list(self.exact_rows)
        if self.show_similar:
            rows += self.similar_rows
        self.list_widget.clear()
        for r in rows:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, r)
            card = PkgCard(r)
            item.setSizeHint(QSize(card.sizeHint().width(), card.sizeHint().height() + 8))
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, card)
        self._clear_details()
        self._selected_card = None

    def _clear_details(self):
        self.detail_icon.setText("•")
        self.detail_name.setText("Выберите пакет")
        self.detail_meta.setText("")
        self.detail_note.setText("")
        self.cmd_view.clear()
        self.btn_exec.setEnabled(False)
        self._current = None

    def on_select(self, current, previous):
        if hasattr(self, "_selected_card") and self._selected_card:
            self._selected_card.set_selected(False)
        if current is None:
            self._clear_details()
            self._selected_card = None
            return
        card = self.list_widget.itemWidget(current)
        if card:
            card.set_selected(True)
            self._selected_card = card
        r = current.data(Qt.UserRole)
        if r.status == "installed":
            cmd = r.remove_cmd
            action = "Удалить"
            self.detail_icon.setText("✅")
            self.btn_exec.setObjectName("danger")
        else:
            cmd = r.install_cmd
            action = "Установить"
            self.detail_icon.setText("📦")
            self.btn_exec.setObjectName("primary")
        self.btn_exec.setStyleSheet("")
        self.detail_name.setText(r.pkg_id)
        self.detail_meta.setText(f"{r.source}  •  версия {r.version or '—'}  •  {r.status}")
        all_rows = self.exact_rows + self.similar_rows
        if r.note == "transitional":
            other_installed = any(
                (e.status == "installed" and e.pkg_id != r.pkg_id)
                for e in all_rows
            )
            if other_installed:
                self.detail_note.setText(
                    "ℹ Это transitional-заглушка; реальный пакет уже установлен отдельно."
                )
            else:
                base = r.pkg_id.split(".")[-1]
                self.detail_note.setText(
                    f"⚠ Это transitional-пакет-заглушка. Реальный пакет может быть "
                    f"установлен отдельно, например в Snap: snap list {base} && sudo snap remove {base}"
                )
        else:
            self.detail_note.setText("")
        self.cmd_view.setPlainText(" ".join(cmd) if cmd else "—")
        self.btn_exec.setText(action)
        self.btn_exec.setEnabled(bool(cmd) and not self._exec_busy)
        self._current = (r, cmd, action)

    def copy_cmd(self):
        cmd = self.cmd_view.toPlainText()
        if cmd and cmd != "—":
            QApplication.clipboard().setText(cmd)
            self.log.appendPlainText("📋 Команда скопирована.")

    # ─── Спец. обработка flatpak: выбор system/user ────────
    def _flatpak_remotes(self, scope: str) -> list[str]:
        try:
            out = subprocess.run(
                ["flatpak", "remotes", scope, "--columns=name"],
                capture_output=True, text=True, timeout=10
            ).stdout
            return [l.strip() for l in out.splitlines() if l.strip()]
        except Exception:
            return []

    def _maybe_choose_flatpak_scope(self, cmd: list[str]) -> list[str] | None:
        if not cmd or "flatpak" not in cmd[0]:
            return cmd
        if "install" not in cmd and "uninstall" not in cmd:
            return cmd
        sys_remotes = set(self._flatpak_remotes("--system"))
        usr_remotes = set(self._flatpak_remotes("--user"))
        common = sys_remotes & usr_remotes
        if not common:
            return cmd
        box = QMessageBox(self)
        box.setWindowTitle("Область установки flatpak")
        box.setText(
            "Обнаружены одинаковые remote в system и user:\n"
            f"{', '.join(sorted(common))}\n\n"
            "Куда установить/удалить пакет?"
        )
        btn_sys = box.addButton("System", QMessageBox.YesRole)
        btn_usr = box.addButton("User", QMessageBox.NoRole)
        btn_cancel = box.addButton("Отмена", QMessageBox.RejectRole)
        box.exec_()
        clicked = box.clickedButton()
        if clicked == btn_cancel:
            return None
        flag = "--system" if clicked == btn_sys else "--user"
        idx = cmd.index("install") + 1 if "install" in cmd else cmd.index("uninstall") + 1
        new_cmd = list(cmd)
        new_cmd.insert(idx, flag)
        return new_cmd

    # ─── Выполнение команды ────────────────────────────────
    def execute_selected(self):
        if not self._current or self._exec_busy:
            return
        r, cmd, action = self._current
        if QMessageBox.question(
            self, "Подтверждение",
            f"{action} {r.pkg_id}?\n\nКоманда:\n{' '.join(cmd)}"
        ) != QMessageBox.Yes:
            return

        run_cmd = cmd
        if cmd and cmd[0] == "sudo":
            if not shutil.which("pkexec"):
                QMessageBox.critical(self, "Ошибка", "pkexec не найден. Установите policykit-1.")
                return
            run_cmd = ["pkexec"] + cmd[1:]

        if cmd and "flatpak" in cmd[0]:
            chosen = self._maybe_choose_flatpak_scope(run_cmd)
            if chosen is None:
                self.log.appendPlainText("Отменено пользователем.")
                return
            run_cmd = chosen

        self._exec_busy = True
        self._exec_verb = "Удаление" if action == "Удалить" else "Установка"
        self.btn_exec.setEnabled(False)
        self.btn_search.setEnabled(False)
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.progress.setVisible(True)

        self.log.appendPlainText("")
        self.log.appendPlainText(f"$ {' '.join(run_cmd)}")
        self.log.appendPlainText(f"⏳ {self._exec_verb}: {r.pkg_id}…")

        self._exec_spin_start(self._exec_verb, r.pkg_id)

        self._exec_worker = ExecWorker(run_cmd, self)
        self._exec_worker.line.connect(self._on_exec_output)
        self._exec_worker.finished_code.connect(self._on_exec_finished)
        self._exec_worker.error.connect(self._on_exec_error)
        self._exec_worker.start()

    def cancel_current(self):
        """Кнопка «Отменить»: работает и для поиска, и для выполнения."""
        if self._exec_busy and self._exec_worker is not None:
            self.log.appendPlainText("⏹ Отмена выполнения…")
            self.btn_cancel.setEnabled(False)
            self._exec_worker.cancel()
            return
        if self._busy and self._worker is not None:
            self.log.appendPlainText("⏹ Отмена поиска… (ожидание завершения текущего запроса)")
            self._worker.cancel()

    def _on_exec_output(self, text: str):
        if text.strip():
            self.log.appendPlainText(f"  {text}")

    def _on_exec_finished(self, code: int):
        self._exec_busy = False
        self._exec_spin_stop()
        self.btn_cancel.setVisible(False)
        self.progress.setVisible(False)
        self.btn_exec.setEnabled(True)
        self.btn_search.setEnabled(True)
        if code == 0:
            self.log.appendPlainText("✅ Готово")
            self.refresh_search()
        elif code == 126:
            self.log.appendPlainText("❌ Отменено пользователем или нет прав (pkexec: 126)")
            QMessageBox.warning(
                self, "Отменено",
                "Ввод пароля отменён или недостаточно прав.\n"
                "Команда не выполнена."
            )
        elif code == 127:
            self.log.appendPlainText("❌ pkexec не найден или команда не найдена (pkexec: 127)")
            QMessageBox.warning(
                self, "Ошибка",
                "pkexec не найден или команда недоступна.\n"
                "Установите policykit-1 или проверьте команду."
            )
        else:
            self.log.appendPlainText(f"❌ Код возврата: {code}")
            QMessageBox.warning(
                self, "Ошибка",
                f"Команда завершилась с кодом {code}.\nСм. лог."
            )

    def _on_exec_error(self, msg: str):
        self._exec_busy = False
        self._exec_spin_stop()
        self.btn_cancel.setVisible(False)
        self.progress.setVisible(False)
        self.btn_exec.setEnabled(True)
        self.btn_search.setEnabled(True)
        self.log.appendPlainText(f"❌ Ошибка: {msg}")
        QMessageBox.critical(self, "Ошибка", msg)

    # ─── Закрытие окна ─────────────────────────────────────
    def closeEvent(self, event):
        if self._exec_busy:
            ans = QMessageBox.question(
                self, "Подтверждение",
                "Идёт установка/удаление пакета.\n"
                "Прервать выполнение и закрыть окно?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                event.ignore()
                return
            if self._exec_worker is not None:
                self._exec_worker.cancel()
                self._exec_worker.wait(2000)
        if self._busy and self._worker is not None:
            self._worker.cancel()
            self._worker.wait(5000)
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("pkgi")
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())