#!/usr/bin/env python3
"""pkgi-desktop — GUI для управления пакетами (apt/snap/flatpak) на PyQt5."""
import sys
import shutil
import subprocess
from dataclasses import dataclass

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
    QPushButton, QListWidget, QListWidgetItem, QLabel, QMessageBox,
    QPlainTextEdit, QSplitter, QFrame, QProgressBar
)
from PyQt5.QtCore import Qt, QTimer, QSize

# ==========================================
# БЭКЕНД (Сбор данных)
# ==========================================

@dataclass
class PkgEntry:
    source: str          # APT | SNAP | FLATPAK
    status: str          # installed | available | similar
    pkg_id: str          # имя пакета / ID
    version: str
    install_cmd: list[str]
    remove_cmd: list[str] | None

def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""

def check_apt(name: str, limit: int = 5) -> list[PkgEntry]:
    out: list[PkgEntry] = []
    status = _run(["dpkg-query", "-W", "-f=${Status}", name]).strip()
    if "install ok installed" in status:
        ver = _run(["dpkg-query", "-W", "-f=${Version}", name]).strip()
        out.append(PkgEntry("APT", "installed", name, ver,
                            ["sudo", "apt", "install", name],
                            ["sudo", "apt", "remove", name]))
        return out
    if _run(["apt-cache", "show", name]).strip():
        ver = ""
        for line in _run(["apt-cache", "policy", name]).splitlines():
            if line.strip().startswith("Candidate:"):
                ver = line.split(":", 1)[1].strip()
                break
        out.append(PkgEntry("APT", "available", name, ver,
                            ["sudo", "apt", "install", name], None))
        return out
    if len(name) < 3:
        return out
    pkgs = [p for p in _run(["apt-cache", "pkgnames"]).splitlines()
            if name.lower() in p.lower() and p != name][:limit]
    for pkg in pkgs:
        ver = ""
        for line in _run(["apt-cache", "policy", pkg]).splitlines():
            if line.strip().startswith("Candidate:"):
                ver = line.split(":", 1)[1].strip()
                break
        out.append(PkgEntry("APT", "similar", pkg, ver,
                            ["sudo", "apt", "install", pkg], None))
    return out

def check_snap(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("snap"):
        return []
    out: list[PkgEntry] = []
    installed = _run(["snap", "list"]).splitlines()[1:]
    for line in installed:
        parts = line.split()
        if parts and parts[0] == name:
            ver = parts[1] if len(parts) > 1 else ""
            out.append(PkgEntry("SNAP", "installed", name, ver,
                                ["sudo", "snap", "install", name],
                                ["sudo", "snap", "remove", name]))
            return out
    if len(name) < 3:
        return out
    found = _run(["snap", "find", name]).splitlines()[1:]
    for line in found[:limit]:
        parts = line.split()
        if not parts:
            continue
        pkg, ver = parts[0], parts[1] if len(parts) > 1 else ""
        status = "available" if pkg == name else "similar"
        out.append(PkgEntry("SNAP", status, pkg, ver,
                            ["sudo", "snap", "install", pkg], None))
    return out

def check_flatpak(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("flatpak"):
        return []
    out: list[PkgEntry] = []
    low = name.lower()
    installed = _run(["flatpak", "list", "--app", "--columns=application,version"]).splitlines()
    for line in installed:
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        last = app.split(".")[-1].lower()
        if app.lower() == low or last == low:
            out.append(PkgEntry("FLATPAK", "installed", app, ver,
                                ["flatpak", "install", app],
                                ["flatpak", "uninstall", app]))
    if out:
        return out
    if len(name) < 3:
        return out
    found = _run(["flatpak", "search", name, "--columns=application,version"]).splitlines()[:limit]
    for line in found:
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        if low not in app.lower():
            continue
        last = app.split(".")[-1].lower()
        status = "available" if last == low else "similar"
        out.append(PkgEntry("FLATPAK", status, app, ver,
                            ["flatpak", "install", app], None))
    return out

def collect(name: str, limit: int = 5) -> list[PkgEntry]:
    rows: list[PkgEntry] = []
    for fn in (check_apt, check_snap, check_flatpak):
        rows.extend(fn(name, limit))
    return rows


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
QLabel#section { color: #9aa0a6; font-size: 11px; font-weight: 600; letter-spacing: 1px; }
QFrame#card {
    background-color: #232529;
    border: 1px solid #2f3136;
    border-radius: 10px;
}
QProgressBar {
    background-color: #2b2d31;
    border: none;
    border-radius: 4px;
    height: 6px;
    text-align: center;
}
QProgressBar::chunk { background-color: #4a7dff; border-radius: 4px; }
QSplitter::handle { background-color: #2a2c30; }
"""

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
        self.src = QLabel(f"{entry.source}  •  {entry.version or '—'}")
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
        self.resize(1000, 680)
        self.all_rows = []
        self.exact_rows = []
        self.similar_rows = []
        self.show_similar = False
        self._current = None
        self._selected_card = None
        self._build_ui()
        self.setStyleSheet(DARK_QSS)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        # Заголовок
        header = QHBoxLayout()
        title = QLabel("pkgi")
        title.setObjectName("title")
        subtitle = QLabel("Установка и удаление пакетов: apt · snap · flatpak")
        subtitle.setObjectName("subtitle")
        header.addWidget(title)
        header.addSpacing(12)
        header.addWidget(subtitle, 0, Qt.AlignBottom)
        header.addStretch()
        root.addLayout(header)

        # Поиск
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Введите имя пакета (например, gimp, telegram)…")
        self.search_edit.returnPressed.connect(self.do_search)
        self.search_edit.textChanged.connect(self._debounce_search)
        self.btn_search = QPushButton("Найти")
        self.btn_search.setObjectName("primary")
        self.btn_search.clicked.connect(self.do_search)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.btn_search)
        root.addLayout(search_row)

        # Прогресс
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        # Чекбокс «похожие»
        similar_row = QHBoxLayout()
        self.similar_cb = QPushButton("Показать похожие")
        self.similar_cb.setCheckable(True)
        self.similar_cb.setEnabled(False)
        self.similar_cb.toggled.connect(self.refresh_list)
        similar_row.addWidget(self.similar_cb)
        similar_row.addStretch()
        root.addLayout(similar_row)

        # Основная область
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Левая часть: список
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
        splitter.addWidget(left)

        # Правая часть: детали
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

        right_layout.addWidget(self.detail_icon)
        right_layout.addWidget(self.detail_name)
        right_layout.addWidget(self.detail_meta)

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
        
        splitter.addWidget(right)
        splitter.setSizes([520, 420])
        root.addWidget(splitter, 1)

        # Лог
        log_section = QLabel("ЛОГ")
        log_section.setObjectName("section")
        root.addWidget(log_section)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(120)
        root.addWidget(self.log)

    def _debounce_search(self):
        if not hasattr(self, "_debounce_timer"):
            self._debounce_timer = QTimer(self)
            self._debounce_timer.setSingleShot(True)
            self._debounce_timer.timeout.connect(self.do_search)
        self._debounce_timer.start(500)

    def do_search(self):
        name = self.search_edit.text().strip()
        if not name:
            return
        if hasattr(self, "_debounce_timer"):
            self._debounce_timer.stop()
            
        self.log.appendPlainText(f"Поиск: {name}")
        self.progress.setVisible(True)
        QApplication.processEvents()
        
        try:
            self.all_rows = collect(name)
        finally:
            self.progress.setVisible(False)

        self.exact_rows = [r for r in self.all_rows if r.status != "similar"]
        self.similar_rows = [r for r in self.all_rows if r.status == "similar"]
        self.show_similar = False
        self.similar_cb.setChecked(False)
        self.similar_cb.setEnabled(bool(self.similar_rows))

        if not self.all_rows:
            self.log.appendPlainText(f"❌ Ничего не найдено: {name}")
            self.list_widget.clear()
            self._clear_details()
            return
        self.refresh_list()

    def refresh_list(self):
        self.show_similar = self.similar_cb.isChecked()
        rows = self.exact_rows + (self.similar_rows if self.show_similar else [])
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
        self.cmd_view.setPlainText(" ".join(cmd) if cmd else "—")
        self.btn_exec.setText(action)
        self.btn_exec.setEnabled(bool(cmd))
        self._current = (r, cmd, action)

    def copy_cmd(self):
        cmd = self.cmd_view.toPlainText()
        if cmd and cmd != "—":
            QApplication.clipboard().setText(cmd)
            self.log.appendPlainText("📋 Команда скопирована.")

    def execute_selected(self):
        if not self._current:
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

        self.log.appendPlainText(f"$ {' '.join(run_cmd)}")
        self.progress.setVisible(True)
        QApplication.processEvents()
        
        try:
            proc = subprocess.run(run_cmd, capture_output=True, text=True)
            if proc.stdout:
                self.log.appendPlainText(proc.stdout)
            if proc.stderr:
                self.log.appendPlainText(proc.stderr)
            if proc.returncode == 0:
                self.log.appendPlainText("✅ Готово")
                QMessageBox.information(self, "Готово", f"{action} выполнено.")
                self.do_search()
            else:
                self.log.appendPlainText(f"❌ Код возврата: {proc.returncode}")
                QMessageBox.warning(self, "Ошибка", f"Команда завершилась с кодом {proc.returncode}.\nСм. лог.")
        finally:
            self.progress.setVisible(False)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("pkgi")
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())
