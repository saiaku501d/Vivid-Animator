import sys
import json
import re
import fnmatch
from pathlib import Path
from io import BytesIO
from tkinter import dialog
from PIL import Image
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                             QHBoxLayout, QListWidget, QPushButton, QLabel, 
                             QLineEdit, QSpinBox, QTextEdit, QMessageBox, 
                             QGroupBox, QFormLayout, QFileDialog, QTreeWidget, 
                             QTreeWidgetItem, QAbstractItemView, QTreeWidgetItemIterator,
                             QDialog, QDialogButtonBox, QComboBox, QCheckBox, QInputDialog,
                             QTableWidget, QTableWidgetItem, QHeaderView,
                             QGraphicsView, QGraphicsScene, QGraphicsPixmapItem)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPixmap, QFont, QColor, QBrush, QWheelEvent, QPainter

DB_FILE = Path("animations_db.json")

COLORS = [
    "#FFB3B3", "#A8E6CF", "#AEC6CF", "#FFF0A5", "#FFD1BA", 
    "#D4A5A5", "#B2EBF2", "#E6B3CC", "#CFCFCF", "#FDFD96"
]

class ZoomableView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.pixmap_item = QGraphicsPixmapItem()
        self.scene.addItem(self.pixmap_item)
        
        # Налаштування для керування мишею та ідеального Pixel-Art відображення
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, False) 
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False) 
        
    def wheelEvent(self, event: QWheelEvent):
        # Логіка зуму коліщатком миші
        zoom_in_factor = 1.25
        zoom_out_factor = 1 / zoom_in_factor
        
        if event.angleDelta().y() > 0:
            zoom_factor = zoom_in_factor
        else:
            zoom_factor = zoom_out_factor
            
        self.scale(zoom_factor, zoom_factor)

class FullscreenPreview(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Повноекранний перегляд (Коліщатко - зум, ЛКМ - перетягування)")
        self.resize(1000, 800) 
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.view = ZoomableView()
        self.layout.addWidget(self.view)
        
    def update_frame(self, pixmap):
        if pixmap:
            self.view.pixmap_item.setPixmap(pixmap)

class DictionaryDialog(QDialog):
    def __init__(self, parent=None, rules=None):
        super().__init__(parent)
        self.setWindowTitle("Словник підписів шарів")
        self.resize(450, 400)
        self.layout = QVBoxLayout(self)
        
        self.layout.addWidget(QLabel("Вкажіть точний текст (з урахуванням регістру) та підпис, який додасться до шару."))
        
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Текст у назві (напр. _J)", "Підпис (напр. куртка)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.layout.addWidget(self.table)
        
        btn_layout = QHBoxLayout()
        btn_add = QPushButton("➕ Додати рядок")
        btn_add.clicked.connect(lambda: self.add_row("", ""))
        btn_del = QPushButton("❌ Видалити вибране")
        btn_del.clicked.connect(self.del_row)
        btn_layout.addWidget(btn_add)
        btn_layout.addWidget(btn_del)
        self.layout.addLayout(btn_layout)
        
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addWidget(self.buttons)
        
        for k, v in (rules or {}).items():
            self.add_row(k, v)
            
    def add_row(self, k, v):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(k))
        self.table.setItem(row, 1, QTableWidgetItem(v))
        
    def del_row(self):
        rows = set(item.row() for item in self.table.selectedItems())
        for row in sorted(rows, reverse=True):
            self.table.removeRow(row)
            
    def get_rules(self):
        rules = {}
        for row in range(self.table.rowCount()):
            k_item = self.table.item(row, 0)
            v_item = self.table.item(row, 1)
            if k_item and v_item:
                k = k_item.text().strip()
                v = v_item.text().strip()
                if k:
                    rules[k] = v
        return rules


class SortingDialog(QDialog):
    def __init__(self, parent=None, rules=None):
        super().__init__(parent)
        self.setWindowTitle("Правила автоматичного сортування")
        self.resize(380, 450)
        self.layout = QVBoxLayout(self)
        
        self.layout.addWidget(QLabel("Додайте суфікси та розташуйте їх від заднього плану до переднього.\n\nЗнята галочка означає, що знайдені шари з цим суфіксом\nбудуть вимкнені за замовчуванням.\n\nТег [БАЗА] визначає місце для файлів без суфіксів."))
        
        self.list_widget = QListWidget()
        self.list_widget.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.layout.addWidget(self.list_widget)
        
        btn_layout = QHBoxLayout()
        btn_add = QPushButton("➕ Додати")
        btn_add.clicked.connect(self.add_rule)
        btn_del = QPushButton("❌ Видалити")
        btn_del.clicked.connect(self.del_rule)
        btn_layout.addWidget(btn_add)
        btn_layout.addWidget(btn_del)
        self.layout.addLayout(btn_layout)
        
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addWidget(self.buttons)
        
        # Міграція та ініціалізація
        if not rules:
            rules = [{"text": "[БАЗА]", "visible": True}]
            
        has_base = False
        for r in rules:
            text = r.get("text", "")
            visible = r.get("visible", True)
            if text == "[БАЗА]": has_base = True
            self.add_rule_to_ui(text, visible)
            
        if not has_base:
            self.add_rule_to_ui("[БАЗА]", True)

    def add_rule_to_ui(self, text, visible=True):
        from PyQt6.QtWidgets import QListWidgetItem
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
        self.list_widget.addItem(item)

    def add_rule(self):
        text, ok = QInputDialog.getText(self, "Нове правило", "Частина назви (напр. _B2):")
        if ok and text.strip():
            self.add_rule_to_ui(text.strip(), True)

    def del_rule(self):
        selected = self.list_widget.selectedItems()
        if not selected: return
        
        if selected[0].text() == "[БАЗА]":
            QMessageBox.warning(self, "Увага", "Тег [БАЗА] не можна видаляти.")
            return
            
        self.list_widget.takeItem(self.list_widget.row(selected[0]))
        
    def get_rules(self):
        rules = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            rules.append({
                "text": item.text(),
                "visible": item.checkState() == Qt.CheckState.Checked
            })
        return rules


class FolderDialog(QDialog):
    def __init__(self, parent=None, name="", path=""):
        super().__init__(parent)
        self.setWindowTitle("Налаштування версії гри")
        self.setMinimumWidth(400)
        self.layout = QVBoxLayout(self)
        
        self.form = QFormLayout()
        self.name_edit = QLineEdit(name)
        self.path_edit = QLineEdit(path)
        
        path_layout = QHBoxLayout()
        path_layout.addWidget(self.path_edit)
        btn_browse = QPushButton("Огляд...")
        btn_browse.clicked.connect(self.browse)
        path_layout.addWidget(btn_browse)
        
        self.form.addRow("Власна назва:", self.name_edit)
        self.form.addRow("Шлях до папки:", path_layout)
        self.layout.addLayout(self.form)
        
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addWidget(self.buttons)
        
    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Оберіть спільну папку гри")
        if folder:
            self.path_edit.setText(folder)
            if not self.name_edit.text():
                self.name_edit.setText(Path(folder).name)

    def get_data(self):
        return self.name_edit.text().strip(), self.path_edit.text().strip()


class ObjectDialog(QDialog):
    def __init__(self, parent=None, name="", pattern="", exclusions="", mirrored=False, freeze_last=False, allow_duplicates=False, start_frame=0, frame_range="", offset_x=0, offset_y=0, end_frame=0, opacity=100):
        super().__init__(parent)
        self.setWindowTitle("Налаштування об'єкта")
        self.setMinimumWidth(380)
        self.layout = QVBoxLayout(self)
        
        self.form = QFormLayout()
        self.name_edit = QLineEdit(name)
        self.pattern_edit = QLineEdit(pattern)
        self.exclusions_edit = QLineEdit(exclusions)
        
        self.start_spin = QSpinBox()
        self.start_spin.setRange(0, 1000)
        self.start_spin.setValue(start_frame)

        self.end_spin = QSpinBox()
        self.end_spin.setRange(0, 1000)
        self.end_spin.setValue(end_frame)
        self.end_spin.setSpecialValueText("Не зникає (0)")

        self.range_edit = QLineEdit(frame_range)
        
        self.offset_x_spin = QSpinBox()
        self.offset_x_spin.setRange(-5000, 5000)
        self.offset_x_spin.setValue(offset_x)
        
        self.offset_y_spin = QSpinBox()
        self.offset_y_spin.setRange(-5000, 5000)
        self.offset_y_spin.setValue(offset_y)

        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(0, 100)
        self.opacity_spin.setValue(opacity)
        self.opacity_spin.setSuffix(" %")
        
        self.mirrored_cb = QCheckBox("Відзеркалити по горизонталі 🪞")
        self.mirrored_cb.setChecked(mirrored)
        self.freeze_cb = QCheckBox("Заморожувати останній кадр ❄️")
        self.freeze_cb.setChecked(freeze_last)
        self.duplicates_cb = QCheckBox("Дозволити дублювання файлів 🔄")
        self.duplicates_cb.setChecked(allow_duplicates)
        
        self.form.addRow("Назва:", self.name_edit)
        self.form.addRow("Шаблон (*):", self.pattern_edit)
        self.form.addRow("Виключення:", self.exclusions_edit)
        self.form.addRow(QLabel("<hr>"))
        self.form.addRow("Прозорість:", self.opacity_spin)
        self.form.addRow("Діапазон кадрів:", self.range_edit)
        self.form.addRow("З'являється на кадрі:", self.start_spin)
        self.form.addRow("Зникає на кадрі:", self.end_spin)
        self.form.addRow(QLabel("<hr>"))
        self.form.addRow("Зміщення X (вправо +, вліво -):", self.offset_x_spin)
        self.form.addRow("Зміщення Y (вниз +, вгору -):", self.offset_y_spin)
        self.form.addRow(QLabel("<hr>"))
        self.form.addRow("", self.mirrored_cb)
        self.form.addRow("", self.freeze_cb)
        self.form.addRow("", self.duplicates_cb)
        self.layout.addLayout(self.form)
        
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addWidget(self.buttons)
        
    def get_data(self):
        return (
            self.name_edit.text().strip(), self.pattern_edit.text().strip(), 
            self.exclusions_edit.text().strip(), self.mirrored_cb.isChecked(),
            self.freeze_cb.isChecked(), self.duplicates_cb.isChecked(),
            self.start_spin.value(), self.range_edit.text().strip(),
            self.offset_x_spin.value(), self.offset_y_spin.value(),
            self.end_spin.value(),
            self.opacity_spin.value() # <--- 12-й параметр
        )


class AnimatorApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Менеджер Анімацій (Сортування та Експорт)")
        self.resize(1300, 800)
        
        self.db = {
            "folders": [], "current_folder_idx": -1, "animations": {}, 
            "naming_rules": {}, "sorting_rules": [{"text":"[БАЗА]", "visible":True}],
            "profiles": ["Дефолтний"], "current_profile": "Дефолтний" # <--- Додано ці два ключі
        }
        self.current_anim = None
        self.all_files = [] 
        self.file_index = {} 
        
        self.preview_timer = QTimer()
        self.preview_timer.timeout.connect(self.next_preview_frame)
        self.preview_frames = []
        self.current_frame_idx = 0
        
        self.init_db()
        self.init_ui()
        self.load_db()

    def init_db(self):
        if not DB_FILE.exists():
            with open(DB_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.db, f)

    def init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QHBoxLayout(main_widget)

        # === ЛІВА ПАНЕЛЬ: Анімації та Глобальні Налаштування ===
        left_layout = QVBoxLayout()
        
        anim_group = QGroupBox("Анімації")
        anim_layout = QVBoxLayout()

        profile_layout = QHBoxLayout()
        self.profile_combo = QComboBox()
        self.profile_combo.currentIndexChanged.connect(self.on_profile_changed)
        
        btn_add_prof = QPushButton("➕")
        btn_add_prof.setToolTip("Новий профіль")
        btn_add_prof.clicked.connect(self.add_profile)
        btn_ren_prof = QPushButton("✏️")
        btn_ren_prof.setToolTip("Перейменувати профіль")
        btn_ren_prof.clicked.connect(self.rename_profile)
        btn_del_prof = QPushButton("❌")
        btn_del_prof.setToolTip("Видалити профіль")
        btn_del_prof.clicked.connect(self.delete_profile)
        
        profile_layout.addWidget(QLabel("Профіль:"))
        profile_layout.addWidget(self.profile_combo, 1)
        profile_layout.addWidget(btn_add_prof)
        profile_layout.addWidget(btn_ren_prof)
        profile_layout.addWidget(btn_del_prof)
        
        anim_layout.addLayout(profile_layout)

        self.anim_list = QListWidget()
        self.anim_list.itemClicked.connect(self.on_anim_select)
        self.anim_list.itemDoubleClicked.connect(lambda item: self.rename_animation())
        
        btn_add_anim = QPushButton("➕ Нова")
        btn_add_anim.clicked.connect(self.add_animation)
        
        btn_dup_anim = QPushButton("🔂 Дублювати")
        btn_dup_anim.clicked.connect(self.duplicate_animation)
        
        btn_ren_anim = QPushButton("✏️ Перейменувати")
        btn_ren_anim.clicked.connect(self.rename_animation)
        
        btn_del_anim = QPushButton("❌ Видалити")
        btn_del_anim.clicked.connect(self.delete_animation)

        btn_move_anim = QPushButton("🚚 Перенести")
        btn_move_anim.setToolTip("Перемістити анімацію в інший профіль")
        btn_move_anim.clicked.connect(self.move_animation)

        anim_btns_top = QHBoxLayout()
        anim_btns_top.addWidget(btn_add_anim)
        anim_btns_top.addWidget(btn_dup_anim)
        
        anim_btns_bot = QHBoxLayout()
        anim_btns_bot.addWidget(btn_ren_anim)
        anim_btns_bot.addWidget(btn_move_anim) # Додали кнопку сюди
        anim_btns_bot.addWidget(btn_del_anim)

        anim_layout.addWidget(self.anim_list)
        anim_layout.addLayout(anim_btns_top)
        anim_layout.addLayout(anim_btns_bot)
        anim_group.setLayout(anim_layout)
        
        global_group = QGroupBox("Глобальні дії")
        global_layout = QVBoxLayout()
        
        btn_dict = QPushButton("📖 Словник підписів")
        btn_dict.setStyleSheet("background-color: #2196F3; color: white; font-weight: bold; padding: 6px;")
        btn_dict.clicked.connect(self.open_dictionary)
        
        btn_sort = QPushButton("↕️ Правила сортування шарів")
        btn_sort.setStyleSheet("background-color: #9C27B0; color: white; font-weight: bold; padding: 6px;")
        btn_sort.clicked.connect(self.open_sorting_rules)
        
        btn_build_all = QPushButton("Зібрати всі (поточний профіль)")
        btn_build_all.setStyleSheet("background-color: #D81B60; color: white; padding: 10px; font-weight: bold;")
        btn_build_all.clicked.connect(self.build_all)
        
        global_layout.addWidget(btn_dict)
        global_layout.addWidget(btn_sort)
        global_layout.addWidget(QLabel("<hr>"))
        global_layout.addWidget(btn_build_all)
        global_group.setLayout(global_layout)
        
        left_layout.addWidget(anim_group, 1)
        left_layout.addWidget(global_group, 0)
        
        # === ЦЕНТРАЛЬНА ПАНЕЛЬ: Налаштування та Дерево ===
        center_layout = QVBoxLayout()
        
        folders_group = QGroupBox("Версія спрайтів (Папка гри)")
        folders_layout = QHBoxLayout()
        
        self.folder_combo = QComboBox()
        self.folder_combo.currentIndexChanged.connect(self.on_folder_selected)
        
        btn_add_folder = QPushButton("➕ Додати")
        btn_add_folder.clicked.connect(self.add_folder)
        btn_edit_folder = QPushButton("✏️ Редаг.")
        btn_edit_folder.clicked.connect(self.edit_folder)
        btn_del_folder = QPushButton("❌ Видалити")
        btn_del_folder.clicked.connect(self.delete_folder)
        
        folders_layout.addWidget(self.folder_combo, 1)
        folders_layout.addWidget(btn_add_folder)
        folders_layout.addWidget(btn_edit_folder)
        folders_layout.addWidget(btn_del_folder)
        folders_group.setLayout(folders_layout)
        
        center_layout.addWidget(folders_group)
        
        settings_group = QGroupBox("Параметри анімації")
        form_layout = QFormLayout()
        
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(10, 5000)
        self.duration_spin.setSuffix(" мс")
        self.duration_spin.valueChanged.connect(self.on_settings_changed)
        
        self.frames_spin = QSpinBox()
        self.frames_spin.setRange(1, 1000)
        self.frames_spin.valueChanged.connect(self.on_settings_changed)
        
        # --- НОВЕ: Інформаційна мітка про знайдені кадри ---
        self.lbl_auto_frames = QLabel("(Знайдено: ?)")
        self.lbl_auto_frames.setStyleSheet("color: gray; font-style: italic;")
        
        frames_layout = QHBoxLayout()
        frames_layout.addWidget(self.frames_spin)
        frames_layout.addWidget(self.lbl_auto_frames)
        frames_layout.addStretch()
        
        # --- 1. СТВОРЕННЯ ВІДЖЕТІВ ---
        self.single_frame_cb = QCheckBox("Режим одного кадру")
        self.single_frame_cb.toggled.connect(self.on_settings_changed)
        
        self.target_frame_spin = QSpinBox()
        self.target_frame_spin.setPrefix("Кадр: ")
        self.target_frame_spin.setEnabled(False) 
        self.target_frame_spin.valueChanged.connect(self.on_settings_changed)

        self.export_gif_cb = QCheckBox("Експортувати у .GIF (замість .webp)")
        self.export_gif_cb.toggled.connect(self.on_settings_changed)

        # --- 2. ДОДАВАННЯ ВІДЖЕТІВ У МАКЕТ ---
        form_layout.addRow("Тривалість кадру:", self.duration_spin)
        form_layout.addRow("Кількість кадрів:", frames_layout)
        form_layout.addRow(self.single_frame_cb, self.target_frame_spin) 
        form_layout.addRow("", self.export_gif_cb)            
        settings_group.setLayout(form_layout)
        
        tree_group = QGroupBox("Об'єкти та Шари (Z-Order: від заднього плану до переднього)")
        tree_layout = QVBoxLayout()
        
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        
        self.tree.setExpandsOnDoubleClick(False) 
        self.tree.itemDoubleClicked.connect(lambda item, column: self.edit_object())
        self.tree.itemChanged.connect(self.on_tree_item_changed)
        self.tree.model().rowsMoved.connect(self.on_tree_rows_moved)
        self.tree.itemSelectionChanged.connect(self.generate_preview)
        
        tree_btns = QHBoxLayout()
        btn_add_obj = QPushButton("📦 Додати")
        btn_add_obj.clicked.connect(self.add_object)
        btn_edit_obj = QPushButton("✏️ Редагувати")
        btn_edit_obj.clicked.connect(self.edit_object)
        btn_del_node = QPushButton("❌ Видалити")
        btn_del_node.clicked.connect(self.delete_tree_node)
        
        btn_auto_detect = QPushButton("✨ Знайти файли за шаблонами")
        btn_auto_detect.setStyleSheet("background-color: #FF9800; color: black; font-weight: bold;")
        btn_auto_detect.clicked.connect(self.auto_detect_layers)
        
        tree_btns.addWidget(btn_add_obj)
        tree_btns.addWidget(btn_edit_obj)
        tree_btns.addWidget(btn_del_node)
        
        tree_layout.addLayout(tree_btns)
        tree_layout.addWidget(btn_auto_detect)
        tree_layout.addWidget(self.tree)
        tree_group.setLayout(tree_layout)
        
        center_layout.addWidget(settings_group)
        center_layout.addWidget(tree_group)
        
        # === ПРАВА ПАНЕЛЬ: Прев'ю та Логи ===
        right_layout = QVBoxLayout()
        
        self.preview_label = QLabel("Оновіть прев'ю")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(350, 350)
        self.preview_label.setStyleSheet("background-color: #333; color: white; border: 1px solid #555;")
        
        preview_header_layout = QHBoxLayout()
        preview_header_layout.addWidget(QLabel("<b>Попередній перегляд (Live):</b>"))
        
        # --- НОВИЙ ВІДЖЕТ: Лічильник поточного кадру ---
        self.frame_counter_label = QLabel("Кадр: 0 / 0")
        self.frame_counter_label.setStyleSheet("color: #4CAF50; font-weight: bold; padding-left: 15px;")
        preview_header_layout.addWidget(self.frame_counter_label)
        preview_header_layout.addStretch()

        btn_fullscreen = QPushButton("🔲 На весь екран")
        btn_fullscreen.clicked.connect(self.open_fullscreen)
        preview_header_layout.addWidget(btn_fullscreen)
        
        self.highlight_cb = QCheckBox("🔍 Підсвічувати вибраний шар червоним")
        self.highlight_cb.setChecked(True)
        self.highlight_cb.toggled.connect(self.generate_preview)
        self.highlight_cb.setStyleSheet("font-weight: bold; color: #D32F2F;")
        
        btn_build_current = QPushButton("🚀 Зібрати ПОТОЧНУ")
        btn_build_current.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-weight: bold;")
        btn_build_current.clicked.connect(self.build_current)
        
        self.log_console = QTextEdit()
        self.log_console.setReadOnly(True)
        
        right_layout.addLayout(preview_header_layout)
        right_layout.addWidget(self.highlight_cb)
        right_layout.addWidget(self.preview_label)
        right_layout.addWidget(btn_build_current)
        right_layout.addWidget(self.log_console)
        
        main_layout.addLayout(left_layout, 1)
        main_layout.addLayout(center_layout, 2)
        main_layout.addLayout(right_layout, 2)
        
        self.enable_editors(False)

    def closeEvent(self, event):
        self.save_db()
        super().closeEvent(event)

    def log(self, text):
        self.log_console.append(text)
        self.log_console.verticalScrollBar().setValue(self.log_console.verticalScrollBar().maximum())
        QApplication.processEvents()

    # --- Глобальні Налаштування ---
    
    def open_dictionary(self):
        rules = self.db.get("naming_rules", {})
        dialog = DictionaryDialog(self, rules)
        if dialog.exec():
            self.db["naming_rules"] = dialog.get_rules()
            self.save_db()
            if self.current_anim:
                self.load_tree(self.db["animations"][self.current_anim].get("objects", []))
                
    def open_sorting_rules(self):
        rules = self.db.get("sorting_rules", [{"text":"[БАЗА]", "visible":True}])
        dialog = SortingDialog(self, rules)
        if dialog.exec():
            self.db["sorting_rules"] = dialog.get_rules()
            self.save_db()

    # --- Робота з версіями (папками) ---
    def refresh_folders_ui(self):
        self.folder_combo.blockSignals(True)
        self.folder_combo.clear()
        folders = self.db.get("folders", [])
        
        for f in folders:
            self.folder_combo.addItem(f["name"])
        
        current_idx = self.db.get("current_folder_idx", -1)
        
        if folders:
            if not (0 <= current_idx < len(folders)):
                current_idx = 0
                
            self.folder_combo.setCurrentIndex(current_idx)
            self.db["current_folder_idx"] = current_idx
        else:
            self.db["current_folder_idx"] = -1
        # -----------------------------------------------------------
            
        self.folder_combo.blockSignals(False)
        self.scan_game_folder()

    def on_folder_selected(self, index):
        if index >= 0:
            self.db["current_folder_idx"] = index
            if self.current_anim:
                self.db["animations"][self.current_anim]["folder_idx"] = index
            self.save_db()
            self.scan_game_folder()
            self.generate_preview()

    def add_folder(self):
        dialog = FolderDialog(self)
        if dialog.exec():
            name, path = dialog.get_data()
            if name and path:
                self.db.setdefault("folders", []).append({"name": name, "path": path})
                self.db["current_folder_idx"] = len(self.db["folders"]) - 1
                self.save_db()
                self.refresh_folders_ui()

    def edit_folder(self):
        idx = self.folder_combo.currentIndex()
        if idx < 0: return
        f_data = self.db["folders"][idx]
        dialog = FolderDialog(self, f_data["name"], f_data["path"])
        if dialog.exec():
            name, path = dialog.get_data()
            if name and path:
                self.db["folders"][idx] = {"name": name, "path": path}
                self.save_db()
                self.refresh_folders_ui()

    def delete_folder(self):
        idx = self.folder_combo.currentIndex()
        if idx < 0: return
        reply = QMessageBox.question(self, "Підтвердження", "Видалити цю версію зі списку?", 
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.db["folders"].pop(idx)
            
            for anim in self.db["animations"].values():
                a_idx = anim.get("folder_idx", -1)
                if a_idx == idx:
                    anim["folder_idx"] = 0 if self.db["folders"] else -1
                elif a_idx > idx:
                    anim["folder_idx"] = a_idx - 1
            
            self.db["current_folder_idx"] = min(idx, len(self.db["folders"]) - 1)
            self.save_db()
            self.refresh_folders_ui()

    def scan_game_folder(self):
        idx = self.db.get("current_folder_idx", -1)
        folders = self.db.get("folders", [])
        
        self.all_files.clear()
        self.file_index.clear()
        
        if not folders or idx < 0 or idx >= len(folders): return

        folder_path = folders[idx]["path"]
        if not Path(folder_path).exists():
            self.log(f"⚠️ Папку не знайдено: {folder_path}")
            return
        
        self.log(f"Індексація файлів з версії '{folders[idx]['name']}'...")
        for file_path in Path(folder_path).rglob("*.png"):
            self.all_files.append(file_path)
            match = re.search(r'(.*?)(?:_)?(\d+)\.png$', file_path.name, re.IGNORECASE)
            if match:
                layer_key = match.group(1).lower()
                frame_num = int(match.group(2))
                self.file_index[(layer_key, frame_num)] = file_path
                
        self.log(f"✅ Проіндексовано {len(self.all_files)} .png файлів.")

    def load_db(self):
        try:
            with open(DB_FILE, 'r', encoding='utf-8') as f:
                self.db = json.load(f)
                
            # --- САМОЛІКУВАННЯ БАЗИ ДАНИХ (Видалення порожніх профілів) ---
            if "profiles" in self.db:
                # Фільтруємо список, залишаючи тільки реальні імена (не порожні)
                valid_profiles = [p for p in self.db["profiles"] if p and p.strip()]
                self.db["profiles"] = valid_profiles if valid_profiles else ["Дефолтний"]
            else:
                self.db["profiles"] = ["Дефолтний"]

            # Якщо поточний профіль порожній або його вже немає, ставимо перший доступний
            curr_prof = self.db.get("current_profile", "")
            if not curr_prof or curr_prof not in self.db["profiles"]:
                self.db["current_profile"] = self.db["profiles"][0]

            # Переносимо "загублені" анімації у валідний профіль
            for anim_data in self.db.get("animations", {}).values():
                if "profile" not in anim_data or not anim_data["profile"].strip():
                    anim_data["profile"] = self.db["profiles"][0]
            # ---------------------------------------------------------------
                
            if "folders" not in self.db:
                old_folder = self.db.pop("game_folder", "")
                self.db["folders"] = [{"name": "Базова версія", "path": old_folder}] if old_folder else []
                self.db["current_folder_idx"] = 0 if old_folder else -1
            if "animations" not in self.db:
                self.db["animations"] = {}
            if "naming_rules" not in self.db:
                self.db["naming_rules"] = {}

            if "profiles" not in self.db:
                self.db["profiles"] = ["Дефолтний"]
            if "current_profile" not in self.db:
                self.db["current_profile"] = "Дефолтний"
                
            for anim_data in self.db.get("animations", {}).values():
                if "profile" not in anim_data:
                    anim_data["profile"] = "Дефолтний"

            # Міграція правил сортування (якщо це були просто рядки -> конвертуємо в словники)
            old_sorting = self.db.get("sorting_rules", [])
            if not old_sorting:
                self.db["sorting_rules"] = [{"text": "[БАЗА]", "visible": True}]
            elif isinstance(old_sorting[0], str):
                self.db["sorting_rules"] = [{"text": r, "visible": True} for r in old_sorting]
                
            self.refresh_folders_ui()
            self.refresh_profiles_ui() # <--- ДОДАЙТЕ ЦЕЙ РЯДОК (заповнює список профілів при старті)
            self.refresh_anim_list()
        except Exception as e:
            self.log(f"Помилка БД: {e}")

    def save_db(self):
        self.save_tree_state()
        with open(DB_FILE, 'w', encoding='utf-8') as f:
            json.dump(self.db, f, indent=4, ensure_ascii=False)

    def refresh_anim_list(self):
        self.anim_list.clear()
        
        current_profile = self.db.get("current_profile", "Дефолтний")
        
        # Отримуємо назви, які належать лише поточному профілю, та сортуємо їх
        anim_names = [name for name, data in self.db.get("animations", {}).items() 
                      if data.get("profile", "Дефолтний") == current_profile]
                      
        sorted_names = sorted(anim_names, key=lambda x: x.lower())
        
        for name in sorted_names:
            self.anim_list.addItem(name)

    def enable_editors(self, state):
        self.duration_spin.setEnabled(state)
        self.frames_spin.setEnabled(state)
        self.tree.setEnabled(state)
        self.single_frame_cb.setEnabled(state)
        self.export_gif_cb.setEnabled(state) # НОВИЙ РЯДОК
        if state:
            self.target_frame_spin.setEnabled(self.single_frame_cb.isChecked())
        else:
            self.target_frame_spin.setEnabled(False)

    def on_anim_select(self, item):
        self.save_db() 
        self.current_anim = item.text()
        data = self.db["animations"][self.current_anim]
        
        f_idx = data.get("folder_idx", self.db.get("current_folder_idx", -1))
        
        self.folder_combo.blockSignals(True)
        self.folder_combo.setCurrentIndex(f_idx)
        self.folder_combo.blockSignals(False)
        
        self.db["current_folder_idx"] = f_idx
        self.scan_game_folder()
        
        self.enable_editors(True)
        self.duration_spin.blockSignals(True)
        self.frames_spin.blockSignals(True)
        self.single_frame_cb.blockSignals(True)
        self.target_frame_spin.blockSignals(True)
        self.export_gif_cb.blockSignals(True) # НОВИЙ РЯДОК
        
        self.duration_spin.setValue(data.get("duration_ms", 100))
        self.frames_spin.setValue(data.get("frames_count", 1))
        
        self.single_frame_cb.setChecked(data.get("single_frame", False))
        self.target_frame_spin.setMaximum(max(0, data.get("frames_count", 1) - 1))
        self.target_frame_spin.setValue(data.get("target_frame", 0))
        self.target_frame_spin.setEnabled(self.single_frame_cb.isChecked())
        
        self.export_gif_cb.setChecked(data.get("export_gif", False)) # НОВИЙ РЯДОК
        
        self.duration_spin.blockSignals(False)
        self.frames_spin.blockSignals(False)
        self.single_frame_cb.blockSignals(False)
        self.target_frame_spin.blockSignals(False)
        self.export_gif_cb.blockSignals(False)
        
        self.load_tree(data.get("objects", []))
        self.generate_preview()

    def on_settings_changed(self):
        if not self.current_anim: return
        
        max_frame = max(0, self.frames_spin.value() - 1)
        self.target_frame_spin.setMaximum(max_frame)
        self.target_frame_spin.setEnabled(self.single_frame_cb.isChecked())
        
        self.db["animations"][self.current_anim]["duration_ms"] = self.duration_spin.value()
        self.db["animations"][self.current_anim]["frames_count"] = self.frames_spin.value()
        self.db["animations"][self.current_anim]["single_frame"] = self.single_frame_cb.isChecked()
        self.db["animations"][self.current_anim]["target_frame"] = self.target_frame_spin.value()
        self.db["animations"][self.current_anim]["export_gif"] = self.export_gif_cb.isChecked()
        
        if self.preview_timer.isActive():
            self.preview_timer.setInterval(self.duration_spin.value())
            
        self.save_db()
        self.generate_preview()

    def add_animation(self):
        self.save_db() 
        name, ok = QInputDialog.getText(self, "Нова анімація", "Введіть назву:")
        if not ok or not name: return
        name = name.strip()
        
        if name in self.db["animations"]: 
            QMessageBox.warning(self, "Помилка", "Така анімація вже існує!")
            return
            
        current_f_idx = self.folder_combo.currentIndex()
            
        self.db["animations"][name] = {
            "duration_ms": 100, 
            "frames_count": 1, 
            "single_frame": False,
            "target_frame": 0,
            "export_gif": False, 
            "folder_idx": current_f_idx, 
            "profile": self.db.get("current_profile", "Дефолтний"), # <--- НОВИЙ РЯДОК
            "objects": []
        }
        
        self.preview_timer.stop()
        self.preview_frames.clear()
        
        self.refresh_anim_list()
        items = self.anim_list.findItems(name, Qt.MatchFlag.MatchExactly)
        if items:
            self.anim_list.setCurrentItem(items[0])
            self.current_anim = name
            
            # Встановлюємо дефолтні значення у віджети
            self.enable_editors(True)
            for widget in (self.duration_spin, self.frames_spin, self.single_frame_cb, self.target_frame_spin):
                widget.blockSignals(True)
                
            self.duration_spin.setValue(100)
            self.frames_spin.setValue(1)
            self.single_frame_cb.setChecked(False)
            self.export_gif_cb.setChecked(False)
            self.target_frame_spin.setMaximum(0)
            self.target_frame_spin.setValue(0)
            
            for widget in (self.duration_spin, self.frames_spin, self.single_frame_cb, self.target_frame_spin):
                widget.blockSignals(False)
            
            self.load_tree([])
            self.save_db()
            self.generate_preview()

    def delete_animation(self):
        if not self.current_anim: return
        reply = QMessageBox.question(self, "Підтвердження", f"Точно видалити '{self.current_anim}'?", 
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes: return
        
        del self.db["animations"][self.current_anim]
        self.current_anim = None
        self.enable_editors(False)
        self.preview_timer.stop()
        self.preview_frames.clear()
        self.preview_label.setText("Оновіть прев'ю")
        self.load_tree([])
        self.refresh_anim_list()
        self.save_db()

    def rename_animation(self):
        if not self.current_anim: 
            return
            
        self.save_db() # Зберігаємо поточний стан перед змінами
        old_name = self.current_anim
        
        # --- НОВИЙ КОД: Створюємо вікно вручну, щоб змінити його розмір ---
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Перейменування")
        dialog.setLabelText("Нова назва:")
        dialog.setTextValue(old_name)
        
        dialog.setMinimumWidth(500) 
        dialog.resize(500, dialog.sizeHint().height())
        
        if dialog.exec():
            new_name = dialog.textValue().strip()
        else:
            return
        
        if not new_name or new_name == old_name: return
        
        if new_name in self.db["animations"]:
            QMessageBox.warning(self, "Помилка", "Така анімація вже існує!")
            return
            
        # Переносимо дані під новим ключем
        data = self.db["animations"].pop(old_name)
        self.db["animations"][new_name] = data
        self.current_anim = new_name
        
        # Оновлюємо список
        self.refresh_anim_list()
        items = self.anim_list.findItems(new_name, Qt.MatchFlag.MatchExactly)
        if items:
            self.anim_list.setCurrentItem(items[0])
            
        self.save_db()

    def move_animation(self):
        if not self.current_anim:
            return
            
        profiles = self.db.get("profiles", [])
        current_profile = self.db.get("current_profile", "Дефолтний")
        
        # Залишаємо в списку тільки ІНШІ профілі (щоб не пропонувати перенести в той самий)
        target_profiles = [p for p in profiles if p != current_profile]
        
        if not target_profiles:
            QMessageBox.information(self, "Інформація", "Немає інших профілів для переміщення.\nСтворіть новий профіль спочатку.")
            return
            
        # Викликаємо вбудоване вікно з випадаючим списком
        target_profile, ok = QInputDialog.getItem(
            self, 
            "Переміщення анімації", 
            f"Оберіть профіль, куди перенести '{self.current_anim}':", 
            target_profiles, 
            0, 
            False
        )
        
        if ok and target_profile:
            # Зберігаємо поточний стан на випадок незбережених змін у дереві
            self.save_db()
            
            # Змінюємо профіль анімації
            self.db["animations"][self.current_anim]["profile"] = target_profile
            self.save_db()
            
            self.log(f"✅ Анімацію '{self.current_anim}' переміщено до профілю '{target_profile}'.")
            
            # Оскільки анімація тепер належить іншому профілю, вона має зникнути з поточного списку
            self.current_anim = None
            self.enable_editors(False)
            self.preview_timer.stop()
            self.preview_frames.clear()
            self.preview_label.setText("Оновіть прев'ю")
            self.load_tree([])
            
            # Оновлюємо список
            self.refresh_anim_list()

    def duplicate_animation(self):
        if not self.current_anim: 
            return
            
        self.save_db() # Жорстко зберігаємо всі об'єкти з дерева перед дублюванням
        
        old_name = self.current_anim
        default_new_name = f"{old_name} (копія)"
        new_name, ok = QInputDialog.getText(self, "Дублювання", "Назва нової анімації:", text=default_new_name)
        if not ok or not new_name: return
        new_name = new_name.strip()
        
        if new_name in self.db["animations"]:
            QMessageBox.warning(self, "Помилка", "Така анімація вже існує!")
            return
            
        # Робимо глибоку копію даних через JSON, щоб об'єкти не посилалися на ту саму пам'ять
        import json
        new_data = json.loads(json.dumps(self.db["animations"][old_name]))
        
        # Записуємо нову анімацію
        self.db["animations"][new_name] = new_data
        self.current_anim = new_name
        
        # Оновлюємо інтерфейс та перемикаємося на копію
        self.refresh_anim_list()
        items = self.anim_list.findItems(new_name, Qt.MatchFlag.MatchExactly)
        if items:
            self.anim_list.setCurrentItem(items[0])
            
        # Завантажуємо дерево для нової копії
        self.load_tree(new_data.get("objects", []))
        self.save_db()
        self.generate_preview()

    def refresh_profiles_ui(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for p in self.db.get("profiles", ["Дефолтний"]):
            self.profile_combo.addItem(p)
            
        current = self.db.get("current_profile", "Дефолтний")
        idx = self.profile_combo.findText(current)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)
        else:
            self.profile_combo.setCurrentIndex(0)
            self.db["current_profile"] = self.profile_combo.currentText()
            
        self.profile_combo.blockSignals(False)

    def on_profile_changed(self, index):
        # Якщо список порожній (-1), нічого не робимо
        if index < 0: 
            return
            
        # Беремо текст безпечно за індексом елемента
        profile_name = self.profile_combo.itemText(index)
        
        self.db["current_profile"] = profile_name
        self.save_db()
        self.current_anim = None
        self.enable_editors(False)
        self.preview_timer.stop()
        self.preview_frames.clear()
        self.preview_label.setText("Оновіть прев'ю")
        self.load_tree([])
        self.refresh_anim_list()

    def add_profile(self):
        name, ok = QInputDialog.getText(self, "Новий профіль", "Введіть назву профілю:")
        if not ok or not name: return
        name = name.strip()
        
        # ЗАХИСТ: блокуємо створення профілю, якщо ввели лише пробіли
        if not name: return 
        
        if name in self.db.get("profiles", []):
            QMessageBox.warning(self, "Помилка", "Такий профіль вже існує!")
            return
            
        self.db.setdefault("profiles", []).append(name)
        self.db["current_profile"] = name
        self.save_db()
        self.refresh_profiles_ui()
        self.on_profile_changed(name)

    def rename_profile(self):
        old_name = self.profile_combo.currentText()
        
        # ЗАХИСТ: якщо поточний профіль порожній, ігноруємо натискання
        if not old_name: return 
        
        new_name, ok = QInputDialog.getText(self, "Перейменувати профіль", "Нова назва:", text=old_name)
        if not ok or not new_name: return
        new_name = new_name.strip()
        
        if not new_name or new_name == old_name: return
        
        profiles = self.db.get("profiles", [])
        if new_name in profiles:
            QMessageBox.warning(self, "Помилка", "Такий профіль вже існує!")
            return
            
        # ЗАХИСТ ВІД КРАШУ: перевіряємо, чи старе ім'я дійсно є у списку перед тим як його шукати
        if old_name in profiles:
            idx = profiles.index(old_name)
            profiles[idx] = new_name
            
            # Оновлюємо всі анімації, що належали до цього профілю
            for anim in self.db.get("animations", {}).values():
                if anim.get("profile") == old_name:
                    anim["profile"] = new_name
                    
            self.db["current_profile"] = new_name
            self.save_db()
            self.refresh_profiles_ui()

    def delete_profile(self):
        name = self.profile_combo.currentText()
        if not name: return # Захист від порожнього значення
        
        profiles = self.db.get("profiles", [])
        
        if len(profiles) <= 1:
            QMessageBox.warning(self, "Помилка", "Не можна видалити єдиний існуючий профіль!")
            return
            
        reply = QMessageBox.question(self, "Підтвердження", f"Видалити профіль '{name}' та ВСІ його анімації?", 
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes: return
        
        if name in profiles:
            # Видаляємо всі анімації, прив'язані до цього профілю
            keys_to_delete = [k for k, v in self.db.get("animations", {}).items() if v.get("profile") == name]
            for k in keys_to_delete:
                del self.db["animations"][k]
                
            # Видаляємо профіль
            profiles.remove(name)
            
            self.db["current_profile"] = profiles[0]
            self.save_db()
            self.refresh_profiles_ui()
            self.on_profile_changed(self.db["current_profile"])

    # --- Робота з Деревом та Кольорами ---

    def _create_tree_item(self, data):
        is_obj = data["type"] == "object"
        if is_obj: 
            mirror_icon = " 🪞" if data.get("mirrored", False) else ""
            freeze_icon = " ❄️" if data.get("freeze_last", False) else ""
            dup_icon = " 🔄" if data.get("allow_duplicates", False) else ""
            frames_info = f" ({data.get('detected_frames', 0)} кадр.)"
            
            # Вивід розширеної інформації
            start_info = f" [▶️ з {data['start_frame']}]" if data.get("start_frame", 0) > 0 else ""
            end_info = f" [🛑 до {data['end_frame']}]" if data.get("end_frame", 0) > 0 else ""
            range_info = f" [🎞️ {data['frame_range']}]" if data.get("frame_range") else ""
            
            text = f"📦 {data['name']}{mirror_icon}{freeze_icon}{dup_icon}{frames_info}{start_info}{end_info}{range_info}  [{data['pattern']}]"
        else:
            text = data['name']
            rules = self.db.get("naming_rules", {})
            labels = []
            for k, v in rules.items():
                if k in data['name']:
                    labels.append(v)
            if labels:
                text += f"   ——  {', '.join(labels)}"
            
        item = QTreeWidgetItem([text])
        
        # Збираємо базові прапорці з нуля: увімкнений, можна виділяти, має чекбокс, можна тягнути
        base_flags = (Qt.ItemFlag.ItemIsEnabled | 
                      Qt.ItemFlag.ItemIsSelectable | 
                      Qt.ItemFlag.ItemIsUserCheckable | 
                      Qt.ItemFlag.ItemIsDragEnabled)
        
        if is_obj:
            # Для об'єктів (кореневих) ДОДАЄМО прапорець ItemIsDropEnabled, щоб вони працювали як папки
            item.setFlags(base_flags | Qt.ItemFlag.ItemIsDropEnabled)
        else:
            # Для шарів НЕ ДОДАЄМО цей прапорець, тому кинути щось всередину шару стане неможливо
            item.setFlags(base_flags)
            
        state = Qt.CheckState.Checked if data.get("enabled", True) else Qt.CheckState.Unchecked
        item.setCheckState(0, state)
        
        color_hex = data.get("color", "#FFFFFF")
        item.setBackground(0, QBrush(QColor(color_hex)))
        item.setForeground(0, QBrush(QColor("#000000")))
        
        if is_obj:
            font = QFont()
            font.setBold(True)
            item.setFont(0, font)
            
        item.setData(0, Qt.ItemDataRole.UserRole, data)
        return item

    def load_tree(self, objects_data):
        self.tree.blockSignals(True)
        self.tree.clear()
        
        total_max_frame = -1
        
        for obj_data in objects_data:
            # Рахуємо максимальний кадр для цього об'єкта
            obj_max_frame = -1
            for lyr_data in obj_data.get("layers", []):
                lk = lyr_data["key"].lower()
                frames_for_key = [k[1] for k in self.file_index.keys() if k[0] == lk]
                if frames_for_key:
                    obj_max_frame = max(obj_max_frame, max(frames_for_key))
                    if obj_data.get("enabled", True) and lyr_data.get("enabled", True):
                        total_max_frame = max(total_max_frame, max(frames_for_key))
            
            obj_frames_count = obj_max_frame + 1 if obj_max_frame >= 0 else 0
            
            obj_ui_data = {
                "type": "object", "name": obj_data["name"], "pattern": obj_data["pattern"],
                "exclusions": obj_data.get("exclusions", ""),
                "color": obj_data.get("color", "#FFFFFF"), 
                "enabled": obj_data.get("enabled", True),
                "mirrored": obj_data.get("mirrored", False),
                "freeze_last": obj_data.get("freeze_last", False),
                "allow_duplicates": obj_data.get("allow_duplicates", False),
                "start_frame": obj_data.get("start_frame", 0),
                "end_frame": obj_data.get("end_frame", 0),       
                "frame_range": obj_data.get("frame_range", ""),      
                "offset_x": obj_data.get("offset_x", 0),
                "offset_y": obj_data.get("offset_y", 0),
                "opacity": obj_data.get("opacity", 100),
                "detected_frames": obj_frames_count
            }
            obj_item = self._create_tree_item(obj_ui_data)
            
            for lyr_data in obj_data.get("layers", []):
                lyr_ui_data = {
                    "type": "layer", "name": lyr_data["name"], "key": lyr_data["key"],
                    "color": lyr_data.get("color", obj_ui_data["color"]), 
                    "enabled": lyr_data.get("enabled", True),
                    "parent_mirrored": lyr_data.get("mirrored", obj_ui_data["mirrored"]),
                    "parent_freeze_last": lyr_data.get("freeze_last", obj_ui_data["freeze_last"]),
                    "parent_start_frame": lyr_data.get("start_frame", obj_ui_data["start_frame"]),
                    "parent_end_frame": lyr_data.get("end_frame", obj_ui_data["end_frame"]),
                    "parent_frame_range": lyr_data.get("frame_range", obj_ui_data["frame_range"]),
                    "parent_offset_x": lyr_data.get("offset_x", obj_ui_data["offset_x"]), 
                    "parent_offset_y": lyr_data.get("offset_y", obj_ui_data["offset_y"]),
                    "parent_opacity": lyr_data.get("opacity", obj_ui_data["opacity"])
                }
                lyr_item = self._create_tree_item(lyr_ui_data)
                obj_item.addChild(lyr_item)
                
            self.tree.addTopLevelItem(obj_item)
            obj_item.setExpanded(True)
            
        self.tree.blockSignals(False)
        
        # Оновлюємо загальний лічильник кадрів в інтерфейсі
        if total_max_frame >= 0:
            self.lbl_auto_frames.setText(f"(Знайдено кадрів: {total_max_frame + 1})")
        else:
            self.lbl_auto_frames.setText("(Знайдено кадрів: 0)")

    def save_tree_state(self):
        if not self.current_anim: return
        objects = []
        for i in range(self.tree.topLevelItemCount()):
            obj_item = self.tree.topLevelItem(i)
            data = obj_item.data(0, Qt.ItemDataRole.UserRole)
            if not data: continue
            
            if data.get("type") == "object":
                obj_dict = {
                    "name": data["name"], 
                    "pattern": data["pattern"],
                    "exclusions": data.get("exclusions", ""),
                    "color": data.get("color", "#FFFFFF"),
                    "enabled": obj_item.checkState(0) == Qt.CheckState.Checked,
                    "mirrored": data.get("mirrored", False),
                    "freeze_last": data.get("freeze_last", False),
                    "allow_duplicates": data.get("allow_duplicates", False),
                    "start_frame": data.get("start_frame", 0),
                    "end_frame": data.get("end_frame", 0),      
                    "frame_range": data.get("frame_range", ""), 
                    "offset_x": data.get("offset_x", 0),
                    "offset_y": data.get("offset_y", 0),
                    "opacity": data.get("opacity", 100),
                    "layers": []
                }
                for j in range(obj_item.childCount()):
                    lyr_item = obj_item.child(j)
                    l_data = lyr_item.data(0, Qt.ItemDataRole.UserRole)
                    if not l_data: continue
                    obj_dict["layers"].append({
                        "name": l_data["name"], "key": l_data["key"],
                        "color": l_data.get("color", "#FFFFFF"),
                        "enabled": lyr_item.checkState(0) == Qt.CheckState.Checked,
                        "mirrored": l_data.get("parent_mirrored", False),
                        "freeze_last": l_data.get("parent_freeze_last", False),
                        "start_frame": l_data.get("parent_start_frame", 0),
                        "end_frame": l_data.get("parent_end_frame", 0),
                        "frame_range": l_data.get("parent_frame_range", ""),
                        "offset_x": l_data.get("parent_offset_x", 0),
                        "offset_y": l_data.get("parent_offset_y", 0),
                        "opacity": l_data.get("parent_opacity", 100)
                    })
                objects.append(obj_dict)
                
            elif data.get("type") == "layer":
                obj_dict = {
                    "name": f"[Окремий шар] {data['name']}", 
                    "pattern": data["key"],
                    "exclusions": "",
                    "color": data.get("color", "#FFFFFF"),
                    "enabled": obj_item.checkState(0) == Qt.CheckState.Checked,
                    "mirrored": data.get("parent_mirrored", False),
                    "freeze_last": data.get("parent_freeze_last", False),
                    "allow_duplicates": True, 
                    "start_frame": data.get("parent_start_frame", 0),
                    "end_frame": data.get("parent_end_frame", 0),
                    "frame_range": data.get("parent_frame_range", ""),
                    "offset_x": data.get("parent_offset_x", 0),       # <--- ДОДАНО
                    "offset_y": data.get("parent_offset_y", 0),       # <--- ДОДАНО
                    "layers": [{
                        "name": data["name"], "key": data["key"],
                        "color": data.get("color", "#FFFFFF"),
                        "enabled": obj_item.checkState(0) == Qt.CheckState.Checked
                    }]
                }
                objects.append(obj_dict)
                
        self.db["animations"][self.current_anim]["objects"] = objects

    def on_tree_item_changed(self, item, column):
        self.save_db() 
        self.generate_preview()
        
    def on_tree_rows_moved(self, parent, start, end, destination, row):
        self.save_db() 
        self.generate_preview()

    def add_object(self):
        if not self.current_anim: return
        dialog = ObjectDialog(self)
        if dialog.exec():
            # РОЗПАКОВКА 6 ЗМІННИХ
            name, pattern, exclusions, mirrored, freeze_last, allow_duplicates, start_frame, frame_range, offset_x, offset_y, end_frame, opacity = dialog.get_data()
            if name and pattern:
                existing_objects = self.db["animations"][self.current_anim].setdefault("objects", [])
                color = COLORS[len(existing_objects) % len(COLORS)]
                
                new_obj = {
                    "name": name, "pattern": pattern, "exclusions": exclusions,
                    "color": color, "enabled": True, "layers": [], 
                    "mirrored": mirrored, "freeze_last": freeze_last,     
                    "allow_duplicates": allow_duplicates,
                    "start_frame": start_frame, "end_frame": end_frame,"frame_range": frame_range,
                    "offset_x": offset_x, "offset_y": offset_y,
                    "opacity": opacity
                }
                
                existing_objects.append(new_obj)
                
                # Перезавантажуємо дерево та оновлюємо прев'ю
                self.load_tree(self.db["animations"][self.current_anim]["objects"])
                self.save_db()
                self.generate_preview()

    def edit_object(self):
        selected = self.tree.selectedItems()
        if not selected: return
        item = selected[0]
        data = item.data(0, Qt.ItemDataRole.UserRole)
        
        if data and data.get("type") == "layer":
            item = item.parent()
            if item: data = item.data(0, Qt.ItemDataRole.UserRole)
            else: return
        
        if not data or data.get("type") != "object": return
            
        dialog = ObjectDialog(
            self, data["name"], data["pattern"], 
            data.get("exclusions", ""), data.get("mirrored", False), 
            data.get("freeze_last", False), data.get("allow_duplicates", False),
            data.get("start_frame", 0), data.get("frame_range", ""),
            data.get("offset_x", 0), data.get("offset_y", 0),
            data.get("end_frame", 0),
            data.get("opacity", 100)
        )
        if dialog.exec():
            new_name, new_pattern, new_exclusions, new_mirrored, new_freeze, new_duplicates, new_start, new_range, new_off_x, new_off_y, new_end, new_opacity = dialog.get_data()

            if new_name or new_pattern or new_exclusions:
                data["name"] = new_name
                data["pattern"] = new_pattern           
                data["exclusions"] = new_exclusions
                data["mirrored"] = new_mirrored
                data["freeze_last"] = new_freeze
                data["allow_duplicates"] = new_duplicates
                data["start_frame"] = new_start
                data["end_frame"] = new_end
                data["frame_range"] = new_range
                data["offset_x"] = new_off_x
                data["offset_y"] = new_off_y
                data["opacity"] = new_opacity
                item.setData(0, Qt.ItemDataRole.UserRole, data)
                
                for i in range(item.childCount()):
                    child = item.child(i)
                    c_data = child.data(0, Qt.ItemDataRole.UserRole)
                    if c_data:
                        c_data["parent_mirrored"] = new_mirrored
                        c_data["parent_freeze_last"] = new_freeze
                        c_data["parent_start_frame"] = new_start
                        c_data["parent_end_frame"] = new_end
                        c_data["parent_frame_range"] = new_range
                        c_data["parent_offset_x"] = new_off_x
                        c_data["parent_offset_y"] = new_off_y
                        c_data["parent_opacity"] = new_opacity
                        child.setData(0, Qt.ItemDataRole.UserRole, c_data)
                # ---------------------------------------------------------------------------------
                
                self.save_db()
                self.load_tree(self.db["animations"][self.current_anim]["objects"])
                self.generate_preview()

    def delete_tree_node(self):
        selected = self.tree.selectedItems()
        if not selected: return
        item = selected[0]
        parent = item.parent()
        if parent: parent.removeChild(item)
        else:
            index = self.tree.indexOfTopLevelItem(item)
            self.tree.takeTopLevelItem(index)
            
        self.tree.clearSelection() 
        self.save_db()
        self.generate_preview()

    def auto_detect_layers(self):
        self.save_db()
        if not self.current_anim or not self.all_files: return

        anim_data = self.db["animations"][self.current_anim]
        max_frame = -1
        assigned_files = set() 
        tree_changed = False
        
        sorting_rules = self.db.get("sorting_rules", [{"text":"[БАЗА]", "visible":True}])
        
        # Функція для визначення дефолтної видимості на базі правил
        def get_default_visibility(layer_key):
            lk_lower = layer_key.lower()
            best_match_len = -1
            is_visible = True
            for rule in sorting_rules:
                r_text = rule.get("text", "")
                r_vis = rule.get("visible", True)
                if r_text != "[БАЗА]":
                    if r_text.lower() in lk_lower:
                        if len(r_text) > best_match_len:
                            best_match_len = len(r_text)
                            is_visible = r_vis
            return is_visible

        has_base = any(r.get("text") == "[БАЗА]" for r in sorting_rules)
        base_idx = next((i for i, r in enumerate(sorting_rules) if r.get("text") == "[БАЗА]"), -1)

        for obj in anim_data.get("objects", []):
            pattern = obj["pattern"]
            exc_str = obj.get("exclusions", "")
            exceptions = [x.strip().lower() for x in exc_str.split(",") if x.strip()]
            allow_duplicates = obj.get("allow_duplicates", False)
            
            original_layer_count = len(obj.get("layers", []))
            filtered_layers = []
            for lyr in obj.get("layers", []):
                if not any(exc in lyr["key"].lower() for exc in exceptions):
                    filtered_layers.append(lyr)
            
            if len(filtered_layers) != original_layer_count:
                obj["layers"] = filtered_layers
                tree_changed = True

            layer_keys = set()
            for f in self.all_files:
                if f in assigned_files and not allow_duplicates: 
                    continue
                    
                if fnmatch.fnmatch(f.name.lower(), pattern.lower()):
                    if exceptions and any(exc in f.name.lower() for exc in exceptions):
                        continue
                        
                    match = re.search(r'(.*?)(?:_)?(\d+)\.png$', f.name, re.IGNORECASE)
                    if match:
                        lk = match.group(1) 
                        frame = int(match.group(2))
                        layer_keys.add(lk)
                        max_frame = max(max_frame, frame)
                        assigned_files.add(f)
            
            existing_keys = [lyr["key"].lower() for lyr in obj.get("layers", [])]
            sorted_keys = sorted(list(layer_keys), key=lambda x: (len(x), x))
            
            for lk in sorted_keys:
                if lk.lower() not in existing_keys:
                    obj.setdefault("layers", []).append({
                        "name": lk, "key": lk, 
                        "color": obj.get("color", "#FFFFFF"),
                        "enabled": get_default_visibility(lk) # Застосовуємо видимість з правил
                    })
                    tree_changed = True
                    
            if obj.get("layers"):
                def get_sort_key(lyr_dict):
                    lk_lower = lyr_dict["key"].lower()
                    best_match_idx = -1
                    best_match_len = -1
                    best_match_pos = -1
                    
                    for i, rule in enumerate(sorting_rules):
                        r_text = rule.get("text", "")
                        if r_text != "[БАЗА]":
                            r_lower = r_text.lower()
                            # Шукаємо з кінця (rfind), щоб ігнорувати збіги в корені слова
                            pos = lk_lower.rfind(r_lower)
                            
                            if pos != -1:
                                # Перевіряємо, чи це дійсно суфікс
                                end_pos = pos + len(r_lower)
                                is_valid = False
                                
                                # Правило валідне, якщо воно в кінці рядка, 
                                # або після нього йде символ "_" (наприклад _B_over),
                                # або після нього йдуть цифри (наприклад _B2)
                                if end_pos == len(lk_lower):
                                    is_valid = True
                                elif lk_lower[end_pos] == '_' or lk_lower[end_pos].isdigit():
                                    is_valid = True
                                    
                                if is_valid:
                                    # Пріоритет: 1) Довший збіг. 2) Ближче до кінця рядка
                                    if len(r_lower) > best_match_len or (len(r_lower) == best_match_len and pos > best_match_pos):
                                        best_match_len = len(r_lower)
                                        best_match_idx = i
                                        best_match_pos = pos
                                        
                    if best_match_idx != -1:
                        return (best_match_idx, len(lk_lower), lk_lower)
                    
                    # Якщо жодного суфікса не знайдено, відправляємо до [БАЗА]
                    return (base_idx + 0.5, len(lk_lower), lk_lower)

                old_order = [lyr["key"] for lyr in obj["layers"]]
                obj["layers"].sort(key=get_sort_key)
                new_order = [lyr["key"] for lyr in obj["layers"]]
                
                if old_order != new_order:
                    tree_changed = True

        if tree_changed:
            if max_frame >= 0:
                self.frames_spin.blockSignals(True)
                self.frames_spin.setValue(max_frame + 1)
                self.frames_spin.blockSignals(False)
                anim_data["frames_count"] = max_frame + 1
                
            self.load_tree(anim_data["objects"])
            self.log(f"✅ Шари знайдено та відсортовано! Кадрів у системі: {max_frame + 1}.")
            self.save_db()
            self.generate_preview()
        else:
            self.log("⚠️ Змін не виявлено (нові файли не знайдено або відфільтровано).")

    # --- Генерація та Прев'ю ---

    def _get_active_layer_keys_ordered(self):
        active_layers = []
        iterator = QTreeWidgetItemIterator(self.tree)
        while iterator.value():
            item = iterator.value()
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data and data.get("type") == "layer":
                if item.checkState(0) == Qt.CheckState.Checked:
                    parent = item.parent()
                    if parent and parent.checkState(0) != Qt.CheckState.Checked: pass
                    else: 
                        is_mirrored = data.get("parent_mirrored", False)
                        freeze_last = data.get("parent_freeze_last", False)
                        start_f = data.get("parent_start_frame", 0)
                        f_range = data.get("parent_frame_range", "")
                        off_x = data.get("parent_offset_x", 0)
                        off_y = data.get("parent_offset_y", 0)
                        end_f = data.get("parent_end_frame", 0)
                        opacity = data.get("parent_opacity", 100)
                        active_layers.append((data["key"].lower(), is_mirrored, freeze_last, start_f, f_range, off_x, off_y, end_f, opacity))
            iterator += 1
        return active_layers

    def generate_preview(self):
        self.save_tree_state()
        if not self.current_anim or not self.all_files: return
        
        highlight = self.highlight_cb.isChecked()
        selected_key = None
        if highlight:
            selected_items = self.tree.selectedItems()
            if selected_items:
                data = selected_items[0].data(0, Qt.ItemDataRole.UserRole)
                if data and data.get("type") == "layer":
                    selected_key = data["key"].lower()
                    
        was_running = self.preview_timer.isActive()
        old_frame = self.current_frame_idx
        
        self.preview_timer.stop()
        self.preview_frames.clear()
        
        frames_count = self.frames_spin.value()
        active_layers = self._get_active_layer_keys_ordered()
        
        try:
            for frame_idx in range(frames_count):
                base_image = None
                # Розпаковка з урахуванням нових змінних (тепер 9)
                for key, is_mirrored, freeze_last, start_f, f_range, off_x, off_y, end_f, opacity in active_layers:
                        
                        # 1. Пропускаємо, якщо об'єкт ще не з'явився
                        if frame_idx < start_f:
                            continue 
                            
                        # НОВЕ: 1.5. Пропускаємо, якщо об'єкт вже зник
                        if end_f > 0 and frame_idx >= end_f:
                            continue 
                            
                        # Скільки кадрів об'єкт вже "живе" на екрані
                        anim_tick = frame_idx - start_f
                        local_f = anim_tick
                        is_visible = True
                        
                        # 2. Обробка діапазону (напр. "3-5" або "3")
                        if f_range:
                            try:
                                parts = [p.strip() for p in f_range.split('-')]
                                if parts[0]:
                                    r_start = int(parts[0])
                                    r_end = int(parts[1]) if len(parts) > 1 and parts[1] else r_start
                                    
                                    local_f = r_start + anim_tick
                                    # Якщо ми вийшли за межі діапазону
                                    if local_f > r_end:
                                        if freeze_last:
                                            local_f = r_end # Заморожуємо на останньому кадрі діапазону
                                        else:
                                            is_visible = False # Зникаємо
                            except ValueError:
                                pass # Якщо ввели якийсь текст замість цифр, ігноруємо
                                
                        if not is_visible:
                            continue

                        file_path = self.file_index.get((key, local_f))
                        
                        # 3. Базова логіка заморозки (якщо файл не знайдено, беремо попередній)
                        if not file_path and freeze_last:
                            for prev_f in range(local_f - 1, -1, -1):
                                fallback_path = self.file_index.get((key, prev_f))
                                if fallback_path:
                                    file_path = fallback_path
                                    break
                        
                        # 4. Відмальовування
                        if file_path:
                            try:
                                layer_img = Image.open(file_path).convert("RGBA")

                                if opacity < 100:
                                    alpha = layer_img.getchannel('A')
                                    alpha = alpha.point(lambda p: int(p * (opacity / 100.0)))
                                    layer_img.putalpha(alpha)

                                if is_mirrored:
                                    layer_img = layer_img.transpose(Image.FLIP_LEFT_RIGHT)
                                
                                if selected_key and key == selected_key:
                                    r, g, b, a = layer_img.split()
                                    red_layer = Image.new('RGB', layer_img.size, (255, 50, 50))
                                    red_layer.putalpha(a)
                                    layer_img = Image.blend(layer_img, red_layer, 0.6)
                                
                                if base_image is None: 
                                    # Навіть якщо це перший (базовий) шар, застосовуємо його зміщення
                                    if off_x != 0 or off_y != 0:
                                        new_base = Image.new("RGBA", layer_img.size, (0,0,0,0))
                                        new_base.paste(layer_img, (off_x, off_y))
                                        base_image = new_base
                                    else:
                                        base_image = layer_img
                                else: 
                                    max_w = max(base_image.width, layer_img.width)
                                    max_h = max(base_image.height, layer_img.height)
                                    
                                    # 1. Підганяємо розмір бази до максимального, якщо треба
                                    if base_image.size != (max_w, max_h):
                                        new_base = Image.new("RGBA", (max_w, max_h), (0,0,0,0))
                                        base_x = (max_w - base_image.width) // 2
                                        base_y = max_h - base_image.height
                                        new_base.paste(base_image, (base_x, base_y))
                                        base_image = new_base
                                        
                                    # 2. ЗАВЖДИ створюємо нове полотно для шару, щоб застосувати зміщення
                                    new_layer = Image.new("RGBA", (max_w, max_h), (0,0,0,0))
                                    layer_x = ((max_w - layer_img.width) // 2) + off_x
                                    layer_y = (max_h - layer_img.height) + off_y
                                    
                                    new_layer.paste(layer_img, (layer_x, layer_y))
                                    layer_img = new_layer
                                        
                                    base_image.alpha_composite(layer_img)
                            except Exception as e:
                                self.log(f"⚠️ Помилка склейки файлу {file_path.name}: {e}")
                
                if base_image:
                    buffer = BytesIO()
                    base_image.save(buffer, format="PNG")
                    pixmap = QPixmap()
                    pixmap.loadFromData(buffer.getvalue())
                    # ВИДАЛІТЬ АБО ЗАКРИЙТЕ ЦЕЙ РЯДОК КОМЕНТАРЕМ:
                    # pixmap = pixmap.scaled(350, 350, Qt.AspectRatioMode.KeepAspectRatio)
                    self.preview_frames.append(pixmap) # Тепер у список йде оригінал
                else:
                    self.preview_frames.append(None)
        except Exception as e:
            self.log(f"🛑 Критична помилка прев'ю: {e}")

        if any(self.preview_frames):
            if self.single_frame_cb.isChecked():
                self.preview_timer.stop()
                target = self.target_frame_spin.value()
                
                # --- ОНОВЛЕННЯ ТЕКСТУ ДЛЯ РЕЖИМУ ОДНОГО КАДРУ ---
                max_f = max(0, len(self.preview_frames) - 1)
                self.frame_counter_label.setText(f"Кадр: {target} / {max_f} (Пауза)")
                # ------------------------------------------------
                
                if 0 <= target < len(self.preview_frames) and self.preview_frames[target]:
                    pixmap = self.preview_frames[target]
                    self.preview_label.setPixmap(pixmap.scaled(350, 350, Qt.AspectRatioMode.KeepAspectRatio))
                    if hasattr(self, 'fullscreen_window') and self.fullscreen_window and self.fullscreen_window.isVisible():
                        self.fullscreen_window.update_frame(pixmap)
                else:
                    self.preview_label.setText("Обраний кадр порожній або недоступний")
            else:
                self.current_frame_idx = old_frame % len(self.preview_frames) if was_running else 0
                self.next_preview_frame() 
                self.preview_timer.start(self.duration_spin.value())
        else:
            self.preview_label.setText("Порожньо або кадри приховані.")

    def next_preview_frame(self):
        if not self.preview_frames: return
        pixmap = self.preview_frames[self.current_frame_idx]
        
        # --- ОНОВЛЕННЯ ТЕКСТУ ЛІЧИЛЬНИКА ---
        max_f = max(0, len(self.preview_frames) - 1)
        self.frame_counter_label.setText(f"Кадр: {self.current_frame_idx} / {max_f}")
        # -----------------------------------
        
        if pixmap: 
            self.preview_label.setPixmap(pixmap.scaled(350, 350, Qt.AspectRatioMode.KeepAspectRatio))
            if hasattr(self, 'fullscreen_window') and self.fullscreen_window and self.fullscreen_window.isVisible():
                self.fullscreen_window.update_frame(pixmap)
        else: 
            self.preview_label.setText(f"Кадр {self.current_frame_idx} порожній")
            
        self.current_frame_idx = (self.current_frame_idx + 1) % len(self.preview_frames)

    def _export_animations(self, anims_to_export, force_full_anim=False):
        """Внутрішня функція для експорту переданого словника анімацій"""
        out_folder = Path("animations_export")
        try:
            out_folder.mkdir(exist_ok=True)
        except Exception as e:
            self.log(f"❌ Не вдалося створити папку для експорту: {e}")
            return
            
        original_folder_idx = self.db.get("current_folder_idx", -1)
            
        for anim_name, config in anims_to_export.items():
            
            anim_folder_idx = config.get("folder_idx", original_folder_idx)
            if anim_folder_idx != self.db.get("current_folder_idx", -1):
                self.db["current_folder_idx"] = anim_folder_idx
                self.scan_game_folder()

            duration = config.get("duration_ms", 100)
            frames_count = config.get("frames_count", 1)
            is_single = config.get("single_frame", False)
            target_frame = config.get("target_frame", 0)
            
            active_layers = []
            for obj in config.get("objects", []):
                if not obj.get("enabled", True): continue
                o_mir = obj.get("mirrored", False)
                o_fre = obj.get("freeze_last", False) 
                o_sta = obj.get("start_frame", 0)       
                o_ran = obj.get("frame_range", "")
                o_off_x = obj.get("offset_x", 0)
                o_off_y = obj.get("offset_y", 0)
                o_end = obj.get("end_frame", 0)
                
                for lyr in obj.get("layers", []):
                    if lyr.get("enabled", True):
                        l_mir = lyr.get("mirrored", o_mir)
                        l_fre = lyr.get("freeze_last", o_fre)
                        l_sta = lyr.get("start_frame", o_sta)
                        l_ran = lyr.get("frame_range", o_ran)
                        l_off_x = lyr.get("offset_x", o_off_x)
                        l_off_y = lyr.get("offset_y", o_off_y)
                        l_end = lyr.get("end_frame", o_end)
                        l_opacity = lyr.get("opacity", obj.get("opacity", 100))
                        active_layers.append((lyr["key"].lower(), l_mir, l_fre, l_sta, l_ran, l_off_x, l_off_y, l_end, l_opacity))
            
            animated_frames = []
            
            try:
                for frame_idx in range(frames_count):
                    base_image = None
                    
                    for key, is_mirrored, freeze_last, start_f, f_range, off_x, off_y, end_f, opacity in active_layers:
                        
                        # 1. Пропускаємо, якщо об'єкт ще не з'явився
                        if frame_idx < start_f:
                            continue 
                            
                        # НОВЕ: 1.5. Пропускаємо, якщо об'єкт вже зник
                        if end_f > 0 and frame_idx >= end_f:
                            continue
                            
                        # Скільки кадрів об'єкт вже "живе"
                        anim_tick = frame_idx - start_f
                        local_f = anim_tick
                        is_visible = True
                        
                        # 2. Обробка діапазону
                        if f_range:
                            try:
                                parts = [p.strip() for p in f_range.split('-')]
                                if parts[0]:
                                    r_start = int(parts[0])
                                    r_end = int(parts[1]) if len(parts) > 1 and parts[1] else r_start
                                    
                                    local_f = r_start + anim_tick
                                    
                                    if local_f > r_end:
                                        if freeze_last:
                                            local_f = r_end 
                                        else:
                                            is_visible = False
                            except ValueError:
                                pass
                                
                        if not is_visible:
                            continue

                        file_path = self.file_index.get((key, local_f))
                        
                        # 3. Заморозка кадру (якщо файл не знайдено)
                        if not file_path and freeze_last:
                            for prev_f in range(local_f - 1, -1, -1):
                                fallback_path = self.file_index.get((key, prev_f))
                                if fallback_path:
                                    file_path = fallback_path
                                    break
                        
                        # 4. Склейка
                        if file_path:
                            try:
                                layer_img = Image.open(file_path).convert("RGBA")

                                if opacity < 100:
                                    alpha = layer_img.getchannel('A')
                                    alpha = alpha.point(lambda p: int(p * (opacity / 100.0)))
                                    layer_img.putalpha(alpha)

                                if is_mirrored:
                                    layer_img = layer_img.transpose(Image.FLIP_LEFT_RIGHT)
                                    
                                if base_image is None: 
                                    # Навіть якщо це перший (базовий) шар, застосовуємо його зміщення
                                    if off_x != 0 or off_y != 0:
                                        new_base = Image.new("RGBA", layer_img.size, (0,0,0,0))
                                        new_base.paste(layer_img, (off_x, off_y))
                                        base_image = new_base
                                    else:
                                        base_image = layer_img
                                else: 
                                    max_w = max(base_image.width, layer_img.width)
                                    max_h = max(base_image.height, layer_img.height)
                                    
                                    # 1. Підганяємо розмір бази до максимального, якщо треба
                                    if base_image.size != (max_w, max_h):
                                        new_base = Image.new("RGBA", (max_w, max_h), (0,0,0,0))
                                        base_x = (max_w - base_image.width) // 2
                                        base_y = max_h - base_image.height
                                        new_base.paste(base_image, (base_x, base_y))
                                        base_image = new_base
                                        
                                    # 2. ЗАВЖДИ створюємо нове полотно для шару, щоб застосувати зміщення
                                    new_layer = Image.new("RGBA", (max_w, max_h), (0,0,0,0))
                                    layer_x = ((max_w - layer_img.width) // 2) + off_x
                                    layer_y = (max_h - layer_img.height) + off_y
                                    
                                    new_layer.paste(layer_img, (layer_x, layer_y))
                                    layer_img = new_layer
                                        
                                    base_image.alpha_composite(layer_img)
                            except Exception as e:
                                self.log(f"⚠️ Помилка склейки файлу {file_path.name}: {e}")
                    
                    if base_image:
                        animated_frames.append(base_image)

                if animated_frames:
                    # Читаємо налаштування формату з БД
                    is_gif = config.get("export_gif", False)
                    ext = "gif" if is_gif else "webp"
                    fmt = "GIF" if is_gif else "WEBP"
                    
                    if is_single and not force_full_anim:
                        if 0 <= target_frame < len(animated_frames):
                            out_path = out_folder / f"{anim_name}_frame{target_frame}.{ext}"
                            if is_gif:
                                animated_frames[target_frame].save(out_path, format=fmt)
                            else:
                                animated_frames[target_frame].save(out_path, format=fmt, lossless=True)
                            self.log(f"✅ Збережено кадр ({fmt}): {out_path}")
                        else:
                            self.log(f"❌ Пропущено {anim_name} (Кадр {target_frame} недоступний)")
                    else:
                        out_path = out_folder / f"{anim_name}.{ext}"
                        
                        if is_gif:
                            # Додано optimize=False для уникнення візуальних артефактів стиснення кадрів
                            animated_frames[0].save(
                                out_path, format=fmt, save_all=True,
                                append_images=animated_frames[1:], duration=duration, loop=0, 
                                disposal=2, optimize=False
                            )
                        else:
                            animated_frames[0].save(
                                out_path, format=fmt, save_all=True,
                                append_images=animated_frames[1:], duration=duration, loop=0, lossless=True
                            )
                            
                        self.log(f"✅ Збережено (Анімація): {out_path}")
                else:
                    self.log(f"❌ Пропущено {anim_name} (немає кадрів)")
                    
            except Exception as e:
                self.log(f"🛑 Критична помилка збереження анімації {anim_name}: {e}")
                
        if self.db.get("current_folder_idx", -1) != original_folder_idx:
            self.db["current_folder_idx"] = original_folder_idx
            self.scan_game_folder()

    def build_current(self):
        self.save_db()
        if not self.current_anim:
            self.log("⚠️ Оберіть анімацію для експорту.")
            return
        self.log(f"\n--- Експорт поточної анімації: {self.current_anim} ---")
        # Для поточної дозволяємо режим одного кадру (force_full_anim=False)
        self._export_animations({self.current_anim: self.db["animations"][self.current_anim]}, force_full_anim=False)
        self.log("--- Експорт завершено ---")

    def build_all(self):
        self.save_db()
        current_profile = self.db.get("current_profile", "Дефолтний")
        self.log(f"\n--- Початок масового експорту профілю '{current_profile}' ---")
        
        # Фільтруємо словник: беремо тільки анімації з поточного профілю
        profile_anims = {name: data for name, data in self.db["animations"].items() 
                         if data.get("profile", "Дефолтний") == current_profile}
                         
        self._export_animations(profile_anims, force_full_anim=True)
        self.log("--- Масовий експорт завершено ---")

    def open_fullscreen(self):
        if not self.current_anim or not self.preview_frames:
            QMessageBox.warning(self, "Увага", "Спочатку згенеруйте прев'ю!")
            return
            
        if not hasattr(self, 'fullscreen_window') or not self.fullscreen_window:
            self.fullscreen_window = FullscreenPreview(self)
            
        self.fullscreen_window.showMaximized()
        
        # Відразу відображаємо поточний кадр
        if self.current_frame_idx < len(self.preview_frames):
            self.fullscreen_window.update_frame(self.preview_frames[self.current_frame_idx])

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = AnimatorApp()
    window.show()
    sys.exit(app.exec())