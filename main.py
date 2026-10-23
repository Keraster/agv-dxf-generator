from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
import logging
from logging.handlers import RotatingFileHandler
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal, QUrl, QPointF, QRectF, QStandardPaths, QLockFile
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QFont, QFontDatabase, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QTabWidget, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from app_state import SettingsStore, backup_registry
from product_ui import help_dialog, history_dialog, IssuedTagsDialog
from agv_plates import layout as plate_layouts, capacity as plate_capacity, Placement, validate_layout
from plate_ui import plate_dialog

from agv_core import (
    VERSION, MAX_TAG, CONTAINER_DIR, LabelSettings, MapInfo, Plan, UserError, allocate,
    create_dxf, export_batch, issued_tags, payloads, read_map, vector_rectangles, layer_geometry, polygons,
    read_registry, parse_manual_tags, format_manual_tags, save_manual_tags, explicit_plan, release_issued_tags,
)


def app_folder() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def configure_fonts(app):
    asset_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    app.setWindowIcon(QIcon(str(asset_root/"assets/app.ico")))
    # Keep native controls legible when Windows itself uses a dark theme.
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette()
    for role, color in (
        (QPalette.Window, "#f4f6fa"), (QPalette.WindowText, "#17263c"),
        (QPalette.Base, "#ffffff"), (QPalette.AlternateBase, "#f2f5fa"),
        (QPalette.Text, "#17263c"), (QPalette.Button, "#ffffff"),
        (QPalette.ButtonText, "#17263c"), (QPalette.Highlight, "#2458c8"),
        (QPalette.HighlightedText, "#ffffff"), (QPalette.Light, "#ffffff"),
        (QPalette.Mid, "#c8d3e2"), (QPalette.Dark, "#718198"),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    # Load installed Windows fonts explicitly, including for offscreen previews.
    # No Microsoft font files are redistributed with the application.
    fonts=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
    for name in ("segoeui.ttf","segoeuib.ttf","arial.ttf"):
        file=fonts/name
        if file.is_file(): QFontDatabase.addApplicationFont(str(file))
    app.setFont(QFont("Segoe UI",10))


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.tag = None
        self.layer_mode = 0
        self.settings = LabelSettings()
        self.setMinimumSize(100, 40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAccessibleName("Предпросмотр метки Data Matrix 4 на 4")

    def set_label(self, tag, settings):
        self.tag, self.settings = tag, settings
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#ffffff"))
        if self.tag is None:
            p.setPen(QColor("#64748b"))
            p.drawText(self.rect().adjusted(20,20,-20,-20), Qt.AlignCenter | Qt.TextWordWrap,
                       "Загрузите карту или задайте номера\nдля предпросмотра метки")
            return
        s = self.settings.footprint
        side = min(self.width()-30, self.height()-30)
        scale = side / s
        left, top = (self.width()-side)/2, (self.height()-side)/2
        pt = lambda x, y: QPointF(left+x*scale, top+(s-y)*scale)
        p.fillRect(QRectF(left, top, side, side), QColor("#8894a4"))
        base, white = layer_geometry(self.tag, self.settings)
        p.setRenderHint(QPainter.Antialiasing)
        layers = []
        if self.layer_mode in (0, 1):
            layers.append((base.difference(white) if self.settings.without_base else base, Qt.black))
        if self.layer_mode in (0, 2):
            layers.append((white, Qt.white))
        if self.settings.fill_voids and self.layer_mode in (0, 3):
            layers.append((base.difference(white), Qt.black))
        for shape, color in layers:
            p.setPen(Qt.NoPen if self.settings.fill else QPen(color, 0.7))
            p.setBrush(color if self.settings.fill else Qt.NoBrush)
            for polygon in polygons(shape):
                path = QPainterPath()
                path.setFillRule(Qt.OddEvenFill)
                for ring in [polygon.exterior, *polygon.interiors]:
                    points = list(ring.coords)
                    path.moveTo(pt(*points[0]))
                    for x, y in points[1:]:
                        path.lineTo(pt(x, y))
                    path.closeSubpath()
                p.drawPath(path)

    def set_layer_mode(self, index):
        self.layer_mode = index
        self.update()


class ExportWorker(QThread):
    progress = Signal(int,int,int)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, folder, plan, settings, info, custom_plates=None, allow_repeats=False):
        super().__init__()
        self.folder, self.plan, self.settings, self.info = folder, plan, settings, info
        self.custom_plates = custom_plates
        self.allow_repeats = allow_repeats

    def run(self):
        def report(done, total, tag):
            if self.isInterruptionRequested():
                raise UserError("Экспорт отменён. Завершённая партия не создана.")
            self.progress.emit(done,total,tag)
        try:
            self.succeeded.emit(export_batch(self.folder,self.plan,self.settings,self.info,report,self.custom_plates,self.allow_repeats))
        except Exception as e:
            if not isinstance(e, UserError):
                logging.exception('Export failed')
            self.failed.emit(str(e))


STYLE = """
QMainWindow { background: #f4f6fa; }
QWidget { font-family: 'Segoe UI'; font-size: 13px; color: #17263c; }
QLabel#brand { color: #446080; font-size: 11px; font-weight: 600; }
QLabel#title { font-size: 23px; font-weight: 600; }
QLabel#subtitle, QLabel#muted { color: #5b6d84; }
QLabel#previewTitle { font-size: 17px; font-weight: 600; }
QLabel#message { padding: 9px; border-radius: 7px; background: #e8eef8; color: #294363; }
QGroupBox { background: white; border: 1px solid #dce3ed; border-radius: 10px; margin-top: 20px; padding: 12px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 14px; padding: 0 5px; font-weight: 600; }
QWidget#sidebar { background: #f4f6fa; }
QFrame#panel, QFrame#stat { background: white; border: 1px solid #dce3ed; border-radius: 10px; }
QLabel#statValue { font-size: 23px; font-weight: 600; }
QLabel#statLabel { font-size: 11px; color: #5b6d84; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox { background: white; border: 1px solid #c8d3e2; border-radius: 5px; padding: 7px 8px; min-height: 18px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #3268dd; }
QPushButton { border: 1px solid #c8d3e2; background: white; border-radius: 6px; padding: 8px 12px; font-weight: 500; }
QPushButton:hover { background: #edf3ff; border-color: #7498db; }
QPushButton:disabled { color: #98a4b6; background: #f0f3f7; border-color: #dce3ed; }
QPushButton#primary { background: #2458c8; color: white; border-color: #2458c8; padding: 12px; font-size: 14px; font-weight: 600; }
QPushButton#primary:hover { background: #194bb8; }
QPushButton#primary:disabled { background: #a4b9df; border-color: #a4b9df; }
QCheckBox { spacing: 7px; }
QCheckBox::indicator { width: 16px; height: 16px; }
QTableWidget { border: none; background: white; gridline-color: #edf1f7; selection-background-color: #e6efff; selection-color: #183967; }
QHeaderView::section { background: #f2f5fa; color: #52657f; border: none; border-bottom: 1px solid #dce3ed; padding: 8px; font-size: 11px; }
QTableWidget::item { padding: 7px; }
QScrollArea { border: none; background: transparent; }
QProgressBar { border: none; background: #dfe7f4; border-radius: 4px; text-align: center; min-height: 18px; }
QProgressBar::chunk { background: #4e7bdd; border-radius: 4px; }
QToolTip { color: #17263c; background: white; border: 1px solid #c8d3e2; padding: 5px; }
"""


def wrapped(text, name="muted"):
    label = QLabel(text); label.setTextFormat(Qt.PlainText); label.setWordWrap(True); label.setObjectName(name)
    return label


class MainWindow(QMainWindow):
    def __init__(self, map_path=None, store=None):
        super().__init__()
        self.store = store
        self.saved_state = store.load() if store else {}
        self.number_profiles=self.saved_state.get('number_profiles',{})
        if not isinstance(self.number_profiles,dict): self.number_profiles={}
        self.current_scope='standard'
        self.restoring = True
        self.map_path = map_path or self.saved_state.get("map", "")
        self.info: MapInfo | None = None
        self.import_error = False
        self.plan: Plan | None = None
        self.worker = None
        self.last_result = None
        self.last_export_error = None
        self.test_mode = False
        self.manual_folder = None
        self.manual_drafts = {}
        self.custom_layout = self.saved_state.get('custom_layout')
        self.layout_notice = ''
        self.setWindowTitle(f"AGV Метки · {VERSION}")
        self.setMinimumSize(910, 650)
        self.resize(1150,820)
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.debounce = QTimer(self); self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.refresh)
        root = QWidget(); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(22,18,22,18); outer.setSpacing(14)
        header = QVBoxLayout(); header.setSpacing(3)
        brand = QLabel(f"AGV МЕТКИ  /  {VERSION}"); brand.setObjectName("brand"); header.addWidget(brand)
        title = QLabel("Метки для вашего AGV"); title.setObjectName("title"); header.addWidget(title)
        subtitle = QLabel("Учёт номеров, чертежи и файлы для печати — в одном месте")
        subtitle.setObjectName("subtitle"); subtitle.setWordWrap(True); header.addWidget(subtitle)
        header_row = QHBoxLayout(); header_row.addLayout(header, 1)
        history_button = QPushButton("История партий"); history_button.clicked.connect(self.show_history); header_row.addWidget(history_button)
        help_button = QPushButton("Справка"); help_button.clicked.connect(self.show_help); header_row.addWidget(help_button)
        outer.addLayout(header_row)
        main = QHBoxLayout(); main.setSpacing(16); outer.addLayout(main,1)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        self.tabs = QTabWidget(); self.tabs.setMinimumWidth(340); self.tabs.setMaximumWidth(390)
        self.tabs.addTab(scroll, "Задание")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sidebar = QWidget(); sidebar.setObjectName("sidebar")
        side = QVBoxLayout(sidebar); side.setContentsMargins(0,0,4,0); side.setSpacing(12)
        scroll.setWidget(sidebar); main.addWidget(self.tabs)
        self.control_widgets = []
        mode_group=QGroupBox('Тип метки'); mode_form=QVBoxLayout(mode_group)
        self.container_mode=QCheckBox('Для тары — с креплением')
        mode_form.addWidget(self.container_mode)
        self.scope_hint=wrapped('Обычные метки: карта и текущий учёт.')
        mode_form.addWidget(self.scope_hint); side.addWidget(mode_group); self.control_widgets.append(mode_group)

        group = QGroupBox("1. Карта"); form = QVBoxLayout(group); form.setSpacing(9)
        self.open_map_button = QPushButton("Открыть карту .jtd / .xml")
        self.open_map_button.clicked.connect(self.browse_map); form.addWidget(self.open_map_button)
        self.map_label = wrapped("Карта не загружена. Номера будут выданы последовательно.")
        self.map_label.setTextInteractionFlags(Qt.TextSelectableByMouse); form.addWidget(self.map_label)
        self.clear_map_button = QPushButton("Без карты"); self.clear_map_button.clicked.connect(self.clear_map)
        self.clear_map_button.setVisible(False); form.addWidget(self.clear_map_button)
        side.addWidget(group); self.control_widgets.append(group)
        self.map_group=group

        group = QGroupBox("2. Новые номера"); form = QFormLayout(group); form.setVerticalSpacing(10)
        self.number_form=form
        self.count = QSpinBox(); self.count.setRange(1,5000); self.count.setValue(10)
        self.count.setAccessibleName("Количество новых меток"); form.addRow("Количество", self.count)
        self.start = QSpinBox(); self.start.setRange(0,MAX_TAG); self.start.setValue(1)
        self.start.setAccessibleName("Искать свободные номера начиная с"); form.addRow("Начиная с TAG",self.start)
        self.continue_numbers = QCheckBox("Продолжать нумерацию\nпосле максимума карты")
        self.continue_numbers.setToolTip("Сначала заполняются пропуски. Если их не хватает, используются номера выше максимального TAG карты.")
        form.addRow(self.continue_numbers)
        self.free_numbers_hint=wrapped("Номера, занятые на карте и уже созданные в выбранной папке, пропускаются.")
        form.addRow(self.free_numbers_hint)
        self.explicit_mode=QCheckBox('Указать TAG / повторная печать')
        form.addRow(self.explicit_mode)
        self.explicit_tags=QPlainTextEdit(); self.explicit_tags.setMaximumHeight(64)
        self.explicit_tags.setPlaceholderText('Например: 519, 600–605')
        self.explicit_tags.setAccessibleName('TAG для печати без проверки повторов')
        form.addRow(self.explicit_tags)
        self.explicit_hint=wrapped('В этом режиме создаются указанные TAG, включая занятые на карте и в учёте. Число меток определяется списком.')
        form.addRow(self.explicit_hint)
        self.issued_button=QPushButton('Созданные метки: удалить / повторить')
        self.issued_button.clicked.connect(self.manage_issued); form.addRow(self.issued_button)
        side.addWidget(group); self.control_widgets.append(group)

        group = QGroupBox("Размеры и слои, мм"); form = QFormLayout(group); form.setVerticalSpacing(8)
        self.size = QDoubleSpinBox(); self.size.setRange(20,1000); self.size.setValue(87); self.size.setDecimals(2)
        self.code_size = QDoubleSpinBox(); self.code_size.setRange(3,200); self.code_size.setValue(15); self.code_size.setDecimals(2)
        self.pitch = QDoubleSpinBox(); self.pitch.setRange(4,250); self.pitch.setValue(20); self.pitch.setDecimals(2)
        form.addRow("Сторона метки",self.size); form.addRow("Один Data Matrix",self.code_size); form.addRow("Шаг центров кодов",self.pitch)
        self.radius = QDoubleSpinBox(); self.radius.setRange(0,500); self.radius.setValue(6); self.radius.setDecimals(2)
        self.base_thickness = QDoubleSpinBox(); self.base_thickness.setRange(.1,20); self.base_thickness.setValue(LabelSettings().base_thickness); self.base_thickness.setDecimals(2); self.base_thickness.setSingleStep(.1)
        self.white_thickness = QDoubleSpinBox(); self.white_thickness.setRange(.1,20); self.white_thickness.setValue(LabelSettings().white_thickness); self.white_thickness.setDecimals(2); self.white_thickness.setSingleStep(.1)
        form.addRow("Скругление R",self.radius)
        form.addRow("Чёрная основа, Z",self.base_thickness)
        form.addRow("Белый рисунок, Z",self.white_thickness)
        for name,label,minimum,maximum,default in (
                ('tag_stroke','Штрих TAG: ± мм',-.05,.3,0),
                ('xy_stroke','Штрих X/Y: ± мм',-.05,.3,0),
                ('axis_width','Оси и стрелки, мм',.1,.8,.2)):
            control=QDoubleSpinBox(); control.setRange(minimum,maximum); control.setDecimals(2); control.setSingleStep(.01); control.setValue(default)
            control.setToolTip('Изменение ширины штриха относительно исходного шрифта. 0 — исходный, плюс — толще, минус — тоньше.' if name!='axis_width' else 'Полная ширина линий осей и контуров стрелок. Наконечники возле X и Y всегда закрашены.')
            setattr(self,name,control); form.addRow(label,control)
            control.valueChanged.connect(self.schedule_refresh)

        checks = QWidget(); checks_layout = QGridLayout(checks); checks_layout.setContentsMargins(0,3,0,0)
        self.axes=QCheckBox("Оси X/Y"); self.frame=QCheckBox("Рамка")
        self.caption=QCheckBox("Подпись TAG"); self.fill=QCheckBox("Заливки DXF")
        for i,c in enumerate((self.axes,self.frame,self.caption,self.fill)):
            c.setChecked(True); checks_layout.addWidget(c,i//2,i%2)
        self.frame.setChecked(False)
        form.addRow(checks)
        self.fill_voids = QCheckBox("Заполнить пустоты чёрной подложкой")
        self.fill_voids.setToolTip("Заполнение кодов, осей, X, Y и всей подписи TAG до высоты белого рисунка объединено с чёрной подложкой в одно тело. Общая толщина не меняется.")
        form.addRow(self.fill_voids)
        geometry_group=group; self.control_widgets.append(group)

        group = QGroupBox("3. Уже существующие метки"); form=QVBoxLayout(group); form.setSpacing(7)
        self.manual = QPlainTextEdit(); self.manual.setMaximumHeight(70)
        self.manual.setPlaceholderText("519, 600–620\nМожно по одному номеру в строке")
        self.manual.setAccessibleName("Существующие метки вне карты")
        form.addWidget(self.manual)
        self.manual_status = wrapped("Эти TAG исключаются из новых партий.")
        form.addWidget(self.manual_status)
        self.save_manual_button = QPushButton("Сохранить список")
        self.save_manual_button.clicked.connect(lambda: self.persist_manual())
        form.addWidget(self.save_manual_button)
        side.addWidget(group); self.control_widgets.append(group)

        group = QGroupBox("4. Сохранение"); form=QVBoxLayout(group); form.setSpacing(9)
        self.export_3d = QCheckBox("Создавать 3D-файлы")
        self.export_3d.setChecked(True)
        self.export_3d.setToolTip("Включает выбранные ниже объёмные форматы. DXF выбирается независимо.")
        form.addWidget(self.export_3d)
        self.format_checks={}; formats_row=QHBoxLayout()
        for kind in ('DXF','STEP','3MF','STL'):
            checkbox=QCheckBox(kind); checkbox.setChecked(True)
            self.format_checks[kind]=checkbox; formats_row.addWidget(checkbox)
            checkbox.toggled.connect(self.schedule_refresh)
        form.addLayout(formats_row)
        default_output = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))/"AGV Метки"/"Результаты"
        self.output = QLineEdit(self.saved_state.get("output", str(default_output))); self.output.setAccessibleName("Папка сохранения DXF")
        form.addWidget(self.output)
        button=QPushButton("Выбрать папку…"); button.clicked.connect(self.browse_output); form.addWidget(button)
        form.addWidget(wrapped("3MF — готовый проект H2D Pro / 0,4 мм, Generic PLA. Рисунком к столу: первые два слоя сохраняют качество, с третьего — более быстрые и широкие дорожки. Три стенки крепления сохранены. Рисунком вверх — прежний точный профиль. Открывайте как проект и выберите катушки. Партия → папки DXF, STEP, 3MF и STL. Используйте ту же папку результатов для сохранения учёта номеров."))
        side.addWidget(group); self.control_widgets.append(group)
        geometry_scroll = QScrollArea(); geometry_scroll.setWidgetResizable(True)
        geometry_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        geometry_page = QWidget(); geometry_layout = QVBoxLayout(geometry_page)
        geometry_layout.setContentsMargins(0, 0, 4, 0)
        presets = QGroupBox("Готовые настройки"); presets_layout = QVBoxLayout(presets)
        preset_two = QPushButton("Два слоя · 1,2 мм"); preset_two.clicked.connect(lambda: self.apply_preset(False))
        preset_three = QPushButton("Ровная поверхность · 2 части"); preset_three.clicked.connect(lambda: self.apply_preset(True))
        presets_layout.addWidget(preset_two); presets_layout.addWidget(preset_three)
        self.reset_defaults_button = QPushButton("Вернуть параметры по умолчанию")
        self.reset_defaults_button.clicked.connect(self.reset_defaults)
        self.reset_defaults_button.setToolTip("Размер 87 × 87 мм, R6, база 0,9 мм, белый рисунок 0,3 мм. Учёт номеров и параметры принтера сохраняются.")
        presets_layout.addWidget(self.reset_defaults_button)
        geometry_layout.addWidget(presets); self.control_widgets.append(presets)
        self.mount_group=QGroupBox('Крепление для тары'); mount_form=QFormLayout(self.mount_group)
        self.mount_gap=QDoubleSpinBox(); self.mount_gap.setRange(.1,92); self.mount_gap.setDecimals(2); self.mount_gap.setValue(40)
        self.mount_height=QDoubleSpinBox(); self.mount_height.setRange(.1,500); self.mount_height.setDecimals(2); self.mount_height.setValue(50)
        self.mount_thickness=QDoubleSpinBox(); self.mount_thickness.setRange(.1,100); self.mount_thickness.setDecimals(2); self.mount_thickness.setValue(10)
        self.container_no_base=QCheckBox('Без чёрной подложки под рисунком')
        self.container_no_base.setToolTip('Чёрные коды, оси, X, Y и TAG остаются рядом с белым рисунком и крепятся непосредственно к пластине MOUNT.')
        mount_form.addRow('Толщина пластины, мм',self.mount_thickness); mount_form.addRow(self.container_no_base)
        mount_form.addRow('Просвет, мм',self.mount_gap); mount_form.addRow('Высота распорок, мм',self.mount_height)
        mount_form.addRow(wrapped('Просвет — между внутренними поверхностями. Высота — от пластины крепления. Пластина 100 × 100 мм с редактируемой толщиной; распорки толщиной 4 мм. MOUNT — отдельный материал в слайсере. Рисунок всегда к столу.'))
        from mount_ui import MountPreview
        self.mount_preview=MountPreview(); mount_form.addRow(self.mount_preview)
        geometry_layout.addWidget(self.mount_group); self.control_widgets.append(self.mount_group)
        geometry_layout.addWidget(geometry_group)
        geometry_layout.addWidget(wrapped("Основа 0,9 мм + рисунок 0,3 мм. Заполнение занимает пустоты рядом с рисунком и не увеличивает общую высоту."))
        geometry_layout.addStretch(1); geometry_scroll.setWidget(geometry_page)
        self.tabs.addTab(geometry_scroll, "Метка")
        printer_scroll=QScrollArea(); printer_scroll.setWidgetResizable(True)
        printer_page=QWidget(); printer_layout=QVBoxLayout(printer_page)
        printer_group=QGroupBox("Рабочая область принтера, мм"); printer_form=QFormLayout(printer_group)
        self.plate_layout=QCheckBox("Сохранять сборки на столах")
        self.plate_layout.setToolTip("Дополнительно к отдельным меткам создать STEP, 3MF и STL каждого заполненного стола.")
        printer_form.addRow(self.plate_layout)
        self.plates_only=QCheckBox("Только сборки столов — без отдельных TAG")
        self.plates_only.setToolTip("Сохранять только PLATE в выбранных форматах STEP, 3MF, STL. Отдельные TAG и DXF не создаются; номера всех меток учитываются.")
        printer_form.addRow(self.plates_only)
        self.batch_project=QCheckBox("Вся партия одним проектом 3MF")
        self.batch_project.setToolTip("Дополнительно создать BATCH.3mf: до 36 отдельных столов с метками и башнями. Печать запускается из Bambu Studio.")
        printer_form.addRow(self.batch_project)
        self.tags_per_plate=QSpinBox(); self.tags_per_plate.setRange(0,5000)
        self.tags_per_plate.setSpecialValueText("Авто (максимум)")
        self.tags_per_plate.setAccessibleName("Меток на одном plate")
        self.tags_per_plate.setToolTip("Количество целых меток TAG на одном столе. Авто — заполнить по вместимости. Последний стол может быть неполным.")
        printer_form.addRow("Меток на plate", self.tags_per_plate)
        self.face_down=QCheckBox("Рисунком к столу")
        self.face_down.setToolTip("Перевернуть объёмные модели на 180°: рисунок снизу, база сверху. Применяется и к отдельным меткам, и к столам.")
        printer_form.addRow(self.face_down)
        for name,label,maximum,minimum in (("bed_width","Ширина",2000,20),("bed_depth","Глубина",2000,20),("bed_margin","Отступ от края",500,0),("bed_gap","Зазор между метками",100,.1),("bed_origin_x","Начало рабочей области X",2000,0),("bed_front_reserve","Резерв спереди под башню",500,0),("tower_x","Башня: X на принтере",322,28),("tower_y","Башня: Y на принтере",314,5),("tower_width","Ширина башни",100,10),("tower_depth","Глубина зоны башни",300,10)):
            control=QDoubleSpinBox(); control.setRange(minimum,maximum); control.setDecimals(2)
            control.setValue(getattr(LabelSettings(),name)); control.setSuffix(" мм")
            setattr(self,name,control); printer_form.addRow(label,control)
        self.tower_position=QCheckBox("Задать положение башни очистки в 3MF")
        printer_form.addRow(self.tower_position)
        self.h2d_preset_button=QPushButton("Пресет H2D Pro: два сопла, 3×3")
        self.h2d_preset_button.clicked.connect(self.apply_h2d_preset)
        printer_form.addRow(self.h2d_preset_button)
        printer_form.addRow(wrapped("Общая область H2D Pro: 300×320 мм, X=25…325. Координаты меток в редакторе — от начала рабочей области; координаты башни — от начала стола принтера. 3×3 для меток 87 мм; вместимость пересчитывается при изменении размеров. Положение башни учитывает отступ Bambu Studio 15 мм: X ≥ 40, Y ≥ 15. Пресет: X=42, Y=15, зона 60×33 мм. Старый стандартный пресет башни обновляется автоматически; ручные раскладки сохраняются. Глубину башни определяет слайсер: проверьте её после изменения материалов и нарезки."))
        printer_layout.addWidget(printer_group); self.control_widgets.append(printer_group)
        self.plate_summary=wrapped("Режим выключен: сохраняются отдельные метки.")
        printer_layout.addWidget(self.plate_summary)
        self.preview_plates_button=QPushButton("Редактировать размещение")
        self.preview_plates_button.clicked.connect(self.show_plates); printer_layout.addWidget(self.preview_plates_button)
        printer_layout.addWidget(wrapped("Укажите полезную прямоугольную область стола. Размеры меток не меняются: партия разбивается на несколько столов. Сборки сохраняются вместе с отдельными метками."))
        printer_layout.addStretch(1); printer_scroll.setWidget(printer_page); self.tabs.addTab(printer_scroll,"Принтер")
        side.addStretch(1)

        right = QVBoxLayout(); right.setSpacing(12); main.addLayout(right,1)
        stats=QHBoxLayout(); stats.setSpacing(8); right.addLayout(stats)
        self.stat_values = []
        for label in ("ЗАНЯТО НА КАРТЕ", "СВОБОДНО ДО МАКС.", "УЧТЕНО В ПАПКЕ"):
            card=QFrame(); card.setObjectName("stat"); layout=QVBoxLayout(card); layout.setContentsMargins(13,9,13,9); layout.setSpacing(2)
            value=QLabel("—"); value.setObjectName("statValue"); layout.addWidget(value)
            text=QLabel(label); text.setObjectName("statLabel"); text.setWordWrap(True); layout.addWidget(text)
            self.stat_values.append(value); stats.addWidget(card,1)
        content=QFrame(); content.setObjectName("panel"); content_layout=QVBoxLayout(content); content_layout.setContentsMargins(16,14,16,14)
        self.preview_title=QLabel("Предпросмотр"); self.preview_title.setObjectName("previewTitle"); content_layout.addWidget(self.preview_title)
        split=QSplitter(Qt.Horizontal); content_layout.addWidget(split,1)
        table_wrap=QWidget(); table_wrap.setMinimumWidth(160); table_layout=QVBoxLayout(table_wrap); table_layout.setContentsMargins(0,8,8,0)
        self.table=QTableWidget(0,2); self.table.setHorizontalHeaderLabels(["TAG","ВЫБОР"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows); self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers); self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34); self.table.setShowGrid(False)
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self.selection_changed); table_layout.addWidget(self.table)
        split.addWidget(table_wrap)
        view=QWidget(); view_layout=QVBoxLayout(view); view_layout.setContentsMargins(8,0,0,0)
        self.preview=Preview()
        self.layer_view=QComboBox()
        self.layer_view.addItems(["Все слои вместе", "Нижний: чёрная подложка", "Верхний: белый рисунок", "Выступы чёрной подложки"])
        self.layer_view.setAccessibleName("Слой для предпросмотра")
        self.layer_view.currentIndexChanged.connect(self.preview.set_layer_mode)
        view_layout.addWidget(self.layer_view)
        view_layout.addWidget(self.preview,1)
        self.dimensions=wrapped("87 × 87 мм · R6 · толщина 1,2 мм"); self.dimensions.setAlignment(Qt.AlignCenter); self.dimensions.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed); view_layout.addWidget(self.dimensions)
        split.addWidget(view); split.setSizes([170,420]); split.setCollapsible(0,False); split.setCollapsible(1,False)
        right.addWidget(content,1)
        self.message = wrapped("", "message"); right.addWidget(self.message)
        right.addWidget(wrapped("Карта используется для определения занятых TAG. DXF не добавляют новые узлы в карту."))
        self.progress_bar=QProgressBar(); self.progress_bar.setVisible(False); right.addWidget(self.progress_bar)
        actions=QHBoxLayout(); actions.setSpacing(8)
        self.generate_button=QPushButton("Создать 10 DXF"); self.generate_button.setObjectName("primary"); self.generate_button.clicked.connect(self.start_export)
        actions.addWidget(self.generate_button,1)
        self.cancel_button=QPushButton("Отмена"); self.cancel_button.hide(); self.cancel_button.clicked.connect(self.cancel_export); actions.addWidget(self.cancel_button)
        self.open_folder_button=QPushButton("Открыть результат"); self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(self.open_result); actions.addWidget(self.open_folder_button)
        right.addLayout(actions)
        self.statusBar().showMessage(f"AGV Метки {VERSION} · Локальная работа · Миллиметры")
        file_menu = self.menuBar().addMenu("Файл")
        file_menu.addAction("Открыть карту…", self.browse_map).setShortcut('Ctrl+O')
        file_menu.addAction("Подключить прежнюю папку результатов…", self.browse_output)
        file_menu.addAction("Открыть папку результатов", self.open_output)
        file_menu.addAction("Резервная копия учёта…", self.backup_accounting)
        file_menu.addSeparator(); file_menu.addAction("Выход", self.close)
        help_menu = self.menuBar().addMenu("Помощь")
        help_menu.addAction("Инструкция", self.show_help).setShortcut('F1')
        help_menu.addAction("О программе", self.show_about)
        for control in (self.count,self.start,self.size,self.code_size,self.pitch,self.radius,self.base_thickness,self.white_thickness,self.bed_width,self.bed_depth,self.bed_margin,self.bed_gap,self.tags_per_plate,self.bed_origin_x,self.bed_front_reserve,self.tower_x,self.tower_y,self.tower_width,self.tower_depth):
            control.valueChanged.connect(self.schedule_refresh)
        for control in (self.axes,self.frame,self.caption,self.fill,self.fill_voids,self.continue_numbers,self.export_3d,self.plate_layout,self.face_down,self.tower_position,self.plates_only,self.batch_project):
            control.toggled.connect(self.schedule_refresh)
        self.output.textChanged.connect(self.schedule_refresh)
        self.manual.textChanged.connect(self.manual_changed)
        self.explicit_mode.toggled.connect(self.schedule_refresh)
        self.explicit_tags.textChanged.connect(self.schedule_refresh)
        self.container_mode.toggled.connect(self.change_scope)
        self.mount_gap.valueChanged.connect(self.schedule_refresh)
        self.mount_height.valueChanged.connect(self.schedule_refresh)
        self.mount_thickness.valueChanged.connect(self.schedule_refresh)
        self.container_no_base.toggled.connect(self.schedule_refresh)
        if not self.saved_state.get('geometry'):
            self.apply_h2d_preset()
        self.restore_state()
        self.current_scope='container' if self.container_mode.isChecked() else 'standard'
        self.restoring = False
        if self.map_path:
            self.load_map(self.map_path)
        else:
            self.refresh()

    def apply_h2d_preset(self):
        from agv_plates import H2D_PRESET
        for name,value in H2D_PRESET.items():
            control=getattr(self,name)
            if isinstance(value,bool): control.setChecked(value)
            else: control.setValue(value)
        self.face_down.setChecked(True)
        self.custom_layout=None
        if not self.restoring: self.schedule_refresh()

    def restore_state(self):
        data = self.saved_state
        geometry = dict(data.get('geometry', {}))
        # Upgrade only the known stock tower, never a manually edited plate.
        legacy_tower = dict(tower_x=42, tower_y=8, tower_width=45, tower_depth=40)
        if (not self.custom_layout and geometry.get('tower_position') is True
                and all(geometry.get(k, 40 if k == 'tower_depth' else None) == v for k,v in legacy_tower.items())):
            geometry.update(tower_y=15, tower_width=60, tower_depth=33)
        numbers = {'size': self.size, 'code_size': self.code_size, 'pitch': self.pitch,
                   'corner_radius': self.radius, 'base_thickness': self.base_thickness,
                   'white_thickness': self.white_thickness, 'tag_stroke':self.tag_stroke, 'xy_stroke':self.xy_stroke, 'axis_width':self.axis_width,
                   'bed_width': self.bed_width, 'bed_depth': self.bed_depth,
                   'bed_margin': self.bed_margin, 'bed_gap': self.bed_gap,
                   **{name:getattr(self,name) for name in ('bed_origin_x','bed_front_reserve','tower_x','tower_y','tower_width','tower_depth')}}
        for name, control in numbers.items():
            value = geometry.get(name)
            if type(value) in (int, float) and control.minimum() <= value <= control.maximum():
                control.setValue(value)
        per_plate = geometry.get('tags_per_plate', 0)
        if type(per_plate) is int and 0 <= per_plate <= 5000:
            self.tags_per_plate.setValue(per_plate)
        for name in ('axes', 'frame', 'caption', 'fill', 'fill_voids', 'export_3d', 'plate_layout', 'face_down', 'tower_position', 'plates_only', 'batch_project'):
            if type(geometry.get(name)) is bool:
                getattr(self, name).setChecked(geometry[name])
        self.container_mode.setChecked(geometry.get('container_mode') is True)
        self.container_no_base.setChecked(geometry.get('container_no_base') is True)
        for name in ('mount_gap','mount_height','mount_thickness'):
            value=geometry.get(name); control=getattr(self,name)
            if type(value) in (int,float) and control.minimum()<=value<=control.maximum(): control.setValue(value)
        if isinstance(geometry.get('output_formats'),list):
            for kind,checkbox in self.format_checks.items(): checkbox.setChecked(kind in geometry['output_formats'])
        for name in ('count', 'start'):
            value = data.get(name)
            control = getattr(self, name)
            if type(value) is int and control.minimum() <= value <= control.maximum():
                control.setValue(value)
        if type(data.get('continue_numbers')) is bool:
            self.continue_numbers.setChecked(data['continue_numbers'])
        self.manual_drafts = {k: v for k, v in data.get('manual_drafts', {}).items()
                              if isinstance(k, str) and isinstance(v, str)}
        if isinstance(data.get('explicit_tags'),str): self.explicit_tags.setPlainText(data['explicit_tags'])
        if not isinstance(self.map_path, str):
            self.map_path = ''

    def save_state(self):
        if not self.store or self.restoring or not self.output.text().strip():
            return
        if self.workspace_missing():
            return
        try:
            self.number_profiles[self.current_scope]=self.number_profile()
            self.store.save({'output': str(Path(self.output.text().strip()).resolve()), 'map': self.map_path,
                             'accounting_path': str(self.accounting_folder()), 'number_profiles': self.number_profiles,
                             'workspace_initialized': (self.accounting_folder()/'AGV_DXF_registry.json').is_file(),
                             'geometry': asdict(self.settings()), 'count': self.count.value(),
                             'start': self.start.value(), 'continue_numbers': self.continue_numbers.isChecked(),
                             'manual_drafts': self.manual_drafts,
                             'explicit_tags': self.explicit_tags.toPlainText(),
                             'custom_layout': self.custom_layout,
                             'last_result': self.saved_state.get('last_result', '')})
        except OSError:
            self.statusBar().showMessage('Не удалось сохранить настройки. Проверьте доступ к папке профиля Windows.')

    def workspace_missing(self):
        folder = str(self.accounting_folder())
        return (self.saved_state.get('workspace_initialized') is True
                and folder == self.saved_state.get('accounting_path',self.saved_state.get('output')) and not Path(folder).is_dir())

    def number_profile(self):
        return {'count':self.count.value(),'start':self.start.value(),'text':self.explicit_tags.toPlainText(),'face_down':self.face_down.isChecked()}

    def change_scope(self):
        if self.restoring: return
        self.number_profiles[self.current_scope]=self.number_profile()
        self.current_scope='container' if self.container_mode.isChecked() else 'standard'
        profile=self.number_profiles.get(self.current_scope,{})
        if not isinstance(profile,dict): profile={}
        self.count.setValue(profile.get('count',10) if type(profile.get('count',10)) is int else 10)
        self.start.setValue(profile.get('start',1) if type(profile.get('start',1)) is int else 1)
        self.explicit_tags.setPlainText(profile.get('text','') if isinstance(profile.get('text',''),str) else '')
        self.explicit_mode.setChecked(False)
        self.face_down.setChecked(self.container_mode.isChecked() or profile.get('face_down') is True)
        self.refresh()

    def accounting_folder(self):
        root=Path(self.output.text().strip()).resolve()
        return root/CONTAINER_DIR if self.container_mode.isChecked() else root

    def apply_preset(self, filled):
        defaults = LabelSettings(fill_voids=filled)
        for name, control in (('size', self.size), ('code_size', self.code_size), ('pitch', self.pitch),
                              ('corner_radius', self.radius), ('base_thickness', self.base_thickness),
                              ('white_thickness', self.white_thickness), ('tag_stroke',self.tag_stroke), ('xy_stroke',self.xy_stroke), ('axis_width',self.axis_width)):
            control.setValue(getattr(defaults, name))
        for name in ('axes', 'frame', 'caption', 'fill', 'fill_voids'):
            getattr(self, name).setChecked(getattr(defaults, name))
        self.refresh()

    def show_help(self):
        help_dialog(self).exec()

    def reset_defaults(self):
        self.face_down.setChecked(False)
        self.apply_preset(False)
        if self.plan: self.show_message('Параметры метки восстановлены: 87 × 87 мм, R6, чёрный 0,9 мм + белый 0,3 мм. Учёт и параметры принтера сохранены.')

    def show_plates(self):
        self.refresh()
        if self.plan and self.settings().plate_layout:
            dialog=plate_dialog(self, self.plan.tags, self.settings(),self.current_plates())
            if dialog.exec():
                for name in ('tower_x','tower_y','tower_depth'):
                    control=getattr(self,name); control.blockSignals(True)
                    control.setValue(getattr(dialog.settings,name)); control.blockSignals(False)
                self.custom_layout={'context': self.layout_context(),
                                    'plates': [[asdict(p) for p in plate] for plate in dialog.plates]}
                self.layout_notice=''
                self.refresh()

    def layout_context(self):
        s=self.settings()
        return {'tags': list(self.plan.tags), 'output': str(self.accounting_folder()),
                'geometry': [s.footprint,s.bed_width,s.bed_depth,s.bed_margin,s.bed_gap,s.tags_per_plate,s.bed_origin_x,s.bed_front_reserve,s.tower_position,s.tower_x,s.tower_y,s.tower_width,s.tower_depth]}

    def current_plates(self):
        s=self.settings()
        if self.custom_layout is not None:
            try:
                if self.custom_layout['context'] != self.layout_context():
                    raise ValueError('changed')
                plates=[[Placement(**p) for p in plate] for plate in self.custom_layout['plates']]
                return validate_layout(plates,self.plan.tags,s)
            except (KeyError,TypeError,ValueError,UserError):
                self.custom_layout=None
                self.layout_notice='Ручное размещение сброшено: изменились параметры/номера или сохранённые позиции недопустимы.'
        return plate_layouts(self.plan.tags,s)

    def show_history(self):
        try:
            history_dialog(self, self.accounting_folder()).exec()
        except (UserError, OSError) as exc:
            self.show_message(str(exc), True)

    def manage_issued(self):
        if self.worker and self.worker.isRunning(): return
        try:
            if self.store and self.store.blocked: raise UserError(self.store.warning)
            if self.workspace_missing(): raise UserError('Папка учёта недоступна.')
            if not self.output.text().strip(): raise UserError('Выберите папку сохранения.')
            dialog=IssuedTagsDialog(self,self.accounting_folder()); dialog.exec()
            if dialog.reprint_tags:
                self.explicit_tags.setPlainText(format_manual_tags(dialog.reprint_tags))
                self.explicit_mode.setChecked(True)
            self.refresh()
        except (UserError,OSError) as exc:
            self.show_message(str(exc),True)

    def show_about(self):
        QMessageBox.information(self, 'О программе',
            f'AGV Метки {VERSION}\n\n'
            'Учёт TAG и подготовка DXF / STEP / 3MF / STL.\n'
            'Работает локально, без регистрации и интернета.\n\n'
            'Настройки: %APPDATA%/AGV-Metki\n'
            'Исходники: github.com/Keraster/agv-dxf-generator\n'
            'Лицензии зависимостей: папка licenses рядом с программой.')

    def first_run(self):
        box = QMessageBox(self)
        box.setWindowTitle('Добро пожаловать в AGV Метки')
        box.setText('Продолжаете работу из прежней версии? Подключите папку с учётом, чтобы не выпускать повторные номера.')
        existing = box.addButton('Подключить прежнюю папку', QMessageBox.ActionRole)
        box.addButton('Начать новый учёт', QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() == existing:
            self.browse_output()

    def open_output(self):
        folder = Path(self.output.text().strip())
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))
        else:
            self.show_message('Папка результатов будет создана при первом экспорте.')

    def backup_accounting(self):
        filename, _ = QFileDialog.getSaveFileName(self, 'Резервная копия учёта',
                                                 'AGV-учёт-backup.json', 'JSON (*.json)')
        if filename:
            try:
                backup_registry(self.accounting_folder(), filename)
                self.show_message('Резервная копия учёта сохранена.')
            except (UserError, OSError) as exc:
                self.show_message(str(exc), True)

    def schedule_refresh(self,*args):
        self.generate_button.setEnabled(False)
        self.debounce.start(180)

    def manual_changed(self):
        if self.manual_folder is not None:
            self.manual_drafts[self.manual_folder] = self.manual.toPlainText()
        self.schedule_refresh()

    def sync_manual_folder(self):
        if not self.output.text().strip():
            raise UserError("Выберите папку сохранения.")
        folder = str(self.accounting_folder())
        if folder != self.manual_folder:
            saved = read_registry(Path(folder))["manual_tags"]
            text = self.manual_drafts.get(folder, format_manual_tags(saved))
            self.manual_folder = folder
            self.manual.blockSignals(True); self.manual.setPlainText(text); self.manual.blockSignals(False)
        return folder

    def persist_manual(self, show_status=True):
        try:
            if self.store and self.store.blocked:
                raise UserError(self.store.warning)
            if self.workspace_missing():
                raise UserError('Прежняя папка результатов недоступна. Подключите диск или выберите её новое расположение. Учёт не сброшен.')
            folder = self.sync_manual_folder()
            tags = parse_manual_tags(self.manual.toPlainText())
            save_manual_tags(folder, tags)
            self.manual_drafts.pop(folder, None)
            self.refresh()
            if show_status:
                self.show_message(f"Список существующих меток сохранён: {len(tags)}. Папка: {folder}")
            return True
        except Exception as e:
            self.show_message(str(e), True)
            return False

    def settings(self):
        return LabelSettings(self.size.value(),self.code_size.value(),self.pitch.value(),
                             self.axes.isChecked(),self.frame.isChecked(),self.caption.isChecked(),self.fill.isChecked(),
                             self.radius.value(),self.base_thickness.value(),self.white_thickness.value(),self.export_3d.isChecked(),self.fill_voids.isChecked(),
                             self.plate_layout.isChecked(),self.bed_width.value(),self.bed_depth.value(),self.bed_margin.value(),self.bed_gap.value(),self.face_down.isChecked(),self.tags_per_plate.value(),
                             self.container_mode.isChecked(),self.mount_gap.value(),self.mount_height.value(),
                             tuple(kind for kind,c in self.format_checks.items() if c.isChecked() and (kind=='DXF' or self.export_3d.isChecked())),self.mount_thickness.value(),self.container_no_base.isChecked(),self.tag_stroke.value(),self.xy_stroke.value(),self.axis_width.value(),
                             bed_origin_x=self.bed_origin_x.value(),bed_front_reserve=self.bed_front_reserve.value(),
                             tower_position=self.tower_position.isChecked(),tower_x=self.tower_x.value(),tower_y=self.tower_y.value(),tower_width=self.tower_width.value(),tower_depth=self.tower_depth.value(),plates_only=self.plates_only.isChecked(),batch_project=self.batch_project.isChecked())

    def refresh(self):
        self.debounce.stop()
        if self.worker and self.worker.isRunning(): return
        self.plan=None
        container=self.container_mode.isChecked()
        info=None if container else self.info
        self.map_group.setVisible(not container); self.mount_group.setVisible(container)
        self.base_thickness.setEnabled(not (container and self.container_no_base.isChecked()))
        self.fill_voids.setEnabled(not (container and self.container_no_base.isChecked()))
        self.face_down.setEnabled(not container)
        if container: self.face_down.setChecked(True)
        self.face_down.setToolTip('Для тары рисунок всегда ориентирован к столу.' if container else 'Перевернуть объёмные модели рисунком вниз.')
        self.scope_hint.setText('Тара: отдельный учёт в «Метки_тары». Карта и номера обычных меток не учитываются.' if container else 'Обычные метки: карта и текущий учёт.')
        self.plates_only.setEnabled(self.plate_layout.isChecked())
        self.batch_project.setEnabled(self.plate_layout.isChecked() and self.export_3d.isChecked() and self.format_checks["3MF"].isChecked())
        for kind,c in self.format_checks.items(): c.setEnabled((kind=='DXF' and not (self.plate_layout.isChecked() and self.plates_only.isChecked())) or (kind!='DXF' and self.export_3d.isChecked()))
        self.mount_preview.set_settings(self.settings())
        explicit=self.explicit_mode.isChecked()
        for control in (self.count,self.start,self.continue_numbers,self.free_numbers_hint):
            self.number_form.setRowVisible(control,not explicit)
        self.explicit_tags.setVisible(explicit); self.explicit_hint.setVisible(explicit)
        self.count.setEnabled(not explicit); self.start.setEnabled(not explicit)
        self.preview_plates_button.setEnabled(False)
        self.plate_summary.setText("Режим выключен: сохраняются отдельные метки." if not self.plate_layout.isChecked() else "Проверьте параметры стола и список меток.")
        self.table.blockSignals(True); self.table.setRowCount(0)
        self.generate_button.setEnabled(False)
        try:
            if self.store and self.store.blocked:
                raise UserError(self.store.warning)
            if self.workspace_missing():
                raise UserError('Прежняя папка результатов недоступна. Подключите диск или выберите её новое расположение. Учёт не сброшен.')
            folder = self.sync_manual_folder()
            manual = parse_manual_tags(self.manual.toPlainText())
            saved_manual = set(read_registry(Path(folder))["manual_tags"])
            state = "сохранено" if manual == saved_manual else "сохранится при экспорте"
            self.manual_status.setText(f"Исключено вручную: {len(manual)} · {state}")
            if self.import_error and not explicit and not container:
                raise UserError("Карта не загружена из-за ошибки. Выберите корректную карту или нажмите «Без карты».")
            if not self.output.text().strip(): raise UserError("Выберите папку сохранения.")
            reserved = issued_tags(folder, include_manual=False) | manual
            self.stat_values[0].setText(str(len(info.tags)) if info else "—")
            self.stat_values[2].setText(str(len(reserved)))
            self.continue_numbers.setEnabled(info is not None and not explicit)
            if info:
                total=max(0,info.maximum-self.start.value()+1)-sum(self.start.value()<=n<=info.maximum for n in info.tags | reserved)
                self.stat_values[1].setText(str(total))
            else:
                self.stat_values[1].setText("—")
            settings=self.settings(); settings.validate()
            self.plan=explicit_plan(self.explicit_tags.toPlainText()) if explicit else allocate(info,self.count.value(),self.start.value(),self.continue_numbers.isChecked(),reserved)
            if settings.plate_layout:
                columns, rows=plate_capacity(settings)
                plates=self.current_plates()
                self.plate_summary.setText(f"На plate: {settings.tags_per_plate or columns*rows} меток. Вместимость стола: {columns*rows}. Столов на партию: {len(plates)}.\nПоследний стол: {len(plates[-1])} меток.")
                self.plate_summary.setText(self.plate_summary.text()+('\nТолько PLATE: отдельные TAG и DXF не создаются.' if settings.only_plates else '')+'\n'+('Ручное размещение.' if self.custom_layout else 'Автоматическое размещение.')+('\n'+self.layout_notice if self.layout_notice else ''))
                self.preview_plates_button.setEnabled(True)
            self.table.setRowCount(len(self.plan.tags))
            for row,tag in enumerate(self.plan.tags):
                category="Нет на карте" if info and tag<=info.maximum else "Новый"
                if explicit: category='Повтор' if tag in reserved or (info and tag in info.tags) else 'Указан вручную'
                self.table.setItem(row,0,QTableWidgetItem(f"{tag:08d}"))
                self.table.setItem(row,1,QTableWidgetItem(category))
            self.table.blockSignals(False); self.table.selectRow(0)
            self.generate_button.setEnabled(True)
            formats = " + ".join(settings.formats)
            self.generate_button.setText(f"Создать {len(self.plan.tags)} меток · {formats}")
            summary=f"К созданию: {len(self.plan.tags)} меток. "
            if explicit:
                summary += 'Указанные TAG: проверка занятости отключена, повторы разрешены.'
            elif info:
                summary += f"Из пропусков: {self.plan.gap_count}. После максимума: {self.plan.continuation_count}."
            else:
                summary += "Отдельная нумерация тары." if container else "Последовательная нумерация без карты."
            if info and info.duplicates:
                summary += " Повторы TAG в карте учтены как занятые: " + ", ".join(map(str,info.duplicates[:5])) + "."
            if settings.plate_layout: summary += f" Сборок столов: {len(plates)}."
            if settings.print_face_down: summary += " Печать рисунком к столу."
            self.show_message(summary)
        except Exception as e:
            self.plan=None; self.preview.set_label(None,self.settings()); self.preview_title.setText("Предпросмотр")
            self.show_message(str(e),error=True)
        finally:
            self.table.blockSignals(False)
            self.save_state()

    def show_message(self,text,error=False):
        self.message.setText(text)
        self.message.setStyleSheet("background: #fff0ec; color: #9e3022; padding: 9px; border-radius: 7px;" if error else "")

    def selection_changed(self):
        row=self.table.currentRow()
        if self.plan and 0<=row<len(self.plan.tags):
            tag=self.plan.tags[row]; settings=self.settings()
            self.preview.set_label(tag,settings)
            self.preview_title.setText(f"TAG {tag:08d}")
            self.dimensions.setText(f"{settings.size:g} × {settings.size:g} мм · R{settings.corner_radius:g} · код {settings.code_size:g} мм\nЧёрный {settings.base_thickness:g} + белый {settings.white_thickness:g} = {settings.base_thickness+settings.white_thickness:g} мм")
            if settings.container_mode:
                self.dimensions.setText(f'100 × 100 мм · просвет {settings.mount_gap:g} мм · распорки {settings.mount_height:g} мм\nОбщая высота {settings.total_height:g} мм · рисунком к столу')

    def browse_map(self):
        if self.worker and self.worker.isRunning(): return
        filename,_=QFileDialog.getOpenFileName(self,"Открыть карту AGV","","Карты AGV (*.jtd *.xml);;Все файлы (*)")
        if filename: self.load_map(filename)

    def load_map(self,filename):
        self.map_path = str(Path(filename).resolve())
        try:
            info=read_map(filename)
        except Exception as e:
            # A failed import must never leave a ready plan from a previous map.
            self.info=None; self.plan=None; self.generate_button.setEnabled(False)
            self.table.setRowCount(0); self.preview.set_label(None,self.settings())
            self.map_label.setText("Карта не загружена: " + str(e)); self.show_message(str(e),True)
            self.clear_map_button.show()
            self.import_error=True
            if self.container_mode.isChecked(): self.refresh()
            else: self.save_state()
            return
        self.import_error=False; self.info=info
        self.map_label.setText(f"{Path(filename).name}\n{info.node_count} узлов · TAG {min(info.tags)}–{info.maximum}")
        self.map_label.setToolTip(str(Path(filename).resolve()))
        self.clear_map_button.show(); self.refresh()

    def clear_map(self):
        self.map_path = ""
        self.info=None; self.import_error=False
        self.map_label.setText("Карта не загружена. Номера будут выданы последовательно.")
        self.clear_map_button.hide(); self.refresh()

    def browse_output(self):
        if self.worker and self.worker.isRunning(): return
        folder=QFileDialog.getExistingDirectory(self,"Папка для партий DXF",self.output.text())
        if folder:
            try:
                if self.store: self.store.recover()
                self.output.setText(folder); self.refresh()
            except OSError as exc:
                self.show_message(f"Не удалось восстановить настройки: {exc}", True)

    def start_export(self):
        if self.worker and self.worker.isRunning(): return
        if getattr(self,"import_error",False) and not self.explicit_mode.isChecked() and not self.container_mode.isChecked():
            self.show_message("Исправьте загрузку карты или выберите «Без карты».",True); return
        self.refresh()
        if not self.plan: return
        if not self.persist_manual(show_status=False) or not self.plan: return
        self.last_export_error=None
        self.last_result=None; self.open_folder_button.setEnabled(False)
        self.worker=ExportWorker(self.output.text().strip(),self.plan,self.settings(),self.info,
                                 self.current_plates() if self.settings().plate_layout else None,self.explicit_mode.isChecked())
        self.worker.progress.connect(self.export_progress)
        self.worker.succeeded.connect(self.export_success)
        self.worker.failed.connect(self.export_failure)
        self.worker.finished.connect(self.export_finished)
        for widget in self.control_widgets: widget.setEnabled(False)
        self.generate_button.setEnabled(False); self.table.setEnabled(False)
        self.progress_bar.setRange(0,len(self.plan.tags)); self.progress_bar.setValue(0); self.progress_bar.show()
        self.cancel_button.show(); self.cancel_button.setEnabled(True)
        self.show_message("Создание файлов меток…")
        self.worker.start()

    def export_progress(self,done,total,tag):
        self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(done)
        self.progress_bar.setFormat(f"{done} / {total} — TAG {tag:08d}")

    def export_success(self,result):
        self.last_result=result
        self.saved_state["last_result"] = result.folder
        self.save_state()
        self.open_folder_button.setEnabled(True)

    def export_failure(self,message):
        self.last_export_error=message

    def export_finished(self):
        for widget in self.control_widgets: widget.setEnabled(True)
        self.table.setEnabled(True); self.cancel_button.hide(); self.progress_bar.hide()
        self.refresh()
        if self.last_export_error:
            self.show_message(self.last_export_error,True)
        elif self.last_result:
            r=self.last_result
            self.show_message(r.warning or f"Создано {len(r.tags)} комплектов меток. Номера сохранены в учёте. Папка: {Path(r.folder).name}")

    def cancel_export(self):
        if self.worker: self.worker.requestInterruption(); self.cancel_button.setEnabled(False)

    def open_result(self):
        if self.last_result: QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_result.folder))

    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls() and not (self.worker and self.worker.isRunning()): event.acceptProposedAction()

    def dropEvent(self,event):
        if self.worker and self.worker.isRunning(): return
        urls=event.mimeData().urls()
        if urls: self.load_map(urls[0].toLocalFile())

    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            event.ignore(); self.show_message("Дождитесь экспорта или нажмите «Отмена».")
        else:
            self.save_state()
            event.accept()


def main():
    parser=argparse.ArgumentParser(description="AGV Data Matrix DXF Generator")
    parser.add_argument("--map")
    parser.add_argument("--fill-voids", action="store_true", help="Enable black void filling")
    parser.add_argument("--plate-layout", action="store_true")
    parser.add_argument("--plates-only", action="store_true")
    parser.add_argument("--tags-per-plate", type=int, default=0)
    parser.add_argument("--face-down", action="store_true")
    parser.add_argument("--mount-thickness", type=float, default=10)
    parser.add_argument("--no-black-base", action="store_true")
    parser.add_argument("--container", action="store_true")
    parser.add_argument("--mount-gap", type=float, default=40)
    parser.add_argument("--mount-height", type=float, default=50)
    parser.add_argument("--self-check",metavar="OUTPUT_FOLDER")
    args=parser.parse_args()
    if args.plates_only: args.plate_layout=True
    if args.self_check:
        folder=Path(args.self_check); folder.mkdir(parents=True,exist_ok=True)
        info=read_map(args.map) if args.map else None
        plan=allocate(info,3)
        check_settings=LabelSettings(mount_thickness=args.mount_thickness,container_no_base=args.no_black_base,container_mode=args.container,mount_gap=args.mount_gap,mount_height=args.mount_height,fill_voids=args.fill_voids,plate_layout=args.plate_layout,face_down=args.face_down,tags_per_plate=args.tags_per_plate,plates_only=args.plates_only)
        check_plates=plate_layouts(plan.tags,check_settings) if args.plate_layout else None
        if check_plates:
            for plate in check_plates:
                p=plate[0]; plate[0]=Placement(p.tag,check_settings.bed_margin,p.y)
        result=export_batch(folder,plan,check_settings,info,custom_plates=check_plates)
        audit=[]
        for file in Path(result.folder).rglob("*.dxf"):
            import ezdxf
            doc=ezdxf.readfile(file)
            audit.append({"file":file.name,"errors":len(doc.audit().errors),"units":doc.units,
                          "layers":sorted({e.dxf.layer for e in doc.modelspace()})})
        app=QApplication(sys.argv[:1]); app.setStyle("Fusion"); configure_fonts(app)
        window=MainWindow(args.map); window.container_mode.setChecked(args.container); window.mount_thickness.setValue(args.mount_thickness); window.container_no_base.setChecked(args.no_black_base); window.mount_gap.setValue(args.mount_gap); window.mount_height.setValue(args.mount_height); window.fill_voids.setChecked(args.fill_voids); window.plate_layout.setChecked(args.plate_layout); window.plates_only.setChecked(args.plates_only); window.face_down.setChecked(args.face_down); window.tags_per_plate.setValue(args.tags_per_plate); window.output.setText(str(folder)); window.refresh(); window.resize(1150,820)
        window.ensurePolished(); app.processEvents()
        screenshot_ok=window.grab().save(str(folder/"packaged-interface.png"))
        layer_previews=[]
        for index, name in ((1,"black-base"),(2,"white-pattern")):
            window.layer_view.setCurrentIndex(index); app.processEvents()
            layer_previews.append(window.grab().save(str(folder/(name+".png"))))
        if check_plates:
            editor=plate_dialog(window,plan.tags,check_settings,check_plates)
            editor.ensurePolished(); app.processEvents()
            editor.nudge(0,1); editor.undo()
            assert editor.plates == check_plates
            editor.redo(); editor.undo()
            assert editor.validate()
            assert editor.grab().save(str(folder/'packaged-plate-editor.png'))
            editor.close()
        accounting_folder=folder/'accounting-check'
        accounting_settings=LabelSettings(export_3d=False)
        export_batch(accounting_folder,explicit_plan('519'),accounting_settings)
        release_issued_tags(accounting_folder,{519})
        assert issued_tags(accounting_folder,False)==set()
        export_batch(accounting_folder,explicit_plan('519'),accounting_settings)
        export_batch(accounting_folder,explicit_plan('519'),accounting_settings,allow_repeats=True)
        assert issued_tags(accounting_folder,False)=={519}
        accounting_dialog=IssuedTagsDialog(window,accounting_folder)
        accounting_dialog.ensurePolished(); app.processEvents()
        assert accounting_dialog.grab().save(str(folder/'packaged-accounting.png'))
        accounting_dialog.close()
        window.close()
        (folder/"self-check.json").write_text(json.dumps({"version":VERSION,"map_tags":len(info.tags) if info else None,"allocated":plan.tags,"audit":audit,"qt_widgets_rendered":screenshot_ok,"layer_previews_rendered":all(layer_previews),"print_files":{"step":len(list(Path(result.folder).rglob('*.step'))),"3mf":len(list(Path(result.folder).rglob('*.3mf'))),"stl":len(list(Path(result.folder).rglob('*.stl')))}},ensure_ascii=False,indent=2),encoding="utf-8")
        return 0
    app=QApplication(sys.argv[:1]); app.setApplicationName("AGV DXF Generator")
    configure_fonts(app)
    app.setStyle("Fusion")
    store = SettingsStore()
    store.path.parent.mkdir(parents=True, exist_ok=True)
    log_handler = RotatingFileHandler(store.path.parent/'application.log', maxBytes=1_000_000,
                                     backupCount=2, encoding='utf-8')
    logging.basicConfig(handlers=[log_handler], level=logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s')
    def unhandled(exc_type, exc_value, exc_traceback):
        logging.error('Unhandled UI error', exc_info=(exc_type, exc_value, exc_traceback))
        QMessageBox.critical(None, 'AGV Метки',
            'Произошла ошибка. Подробности сохранены в %APPDATA%/AGV-Metki/application.log.\n'
            'Перезапустите программу перед следующим экспортом.')
    sys.excepthook = unhandled
    instance_lock = QLockFile(str(store.path.parent/"application.lock"))
    instance_lock.setStaleLockTime(0)
    if not instance_lock.tryLock(0):
        if instance_lock.error() == QLockFile.LockFailedError:
            QMessageBox.information(None, "AGV Метки", "Программа уже запущена. Переключитесь на открытое окно.")
        else:
            QMessageBox.critical(None, "AGV Метки", "Не удалось открыть папку настроек. Проверьте доступ к %APPDATA%/AGV-Metki.")
        return 0
    window=MainWindow(args.map, store=store)
    if args.container:
        window.container_mode.setChecked(True)
        window.mount_thickness.setValue(args.mount_thickness); window.container_no_base.setChecked(args.no_black_base)
        window.mount_gap.setValue(args.mount_gap); window.mount_height.setValue(args.mount_height)
    if args.fill_voids: window.fill_voids.setChecked(True)
    if args.plate_layout: window.plate_layout.setChecked(True)
    if args.plates_only: window.plates_only.setChecked(True)
    if args.face_down: window.face_down.setChecked(True)
    if args.tags_per_plate: window.tags_per_plate.setValue(args.tags_per_plate)
    screen=app.primaryScreen().availableGeometry()
    window.resize(min(1150,screen.width()-40),min(820,screen.height()-60))
    window.show()
    if not window.saved_state and not store.blocked:
        QTimer.singleShot(0, window.first_run)
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        details=traceback.format_exc()
        if "--self-check" in sys.argv:
            try:
                folder=Path(sys.argv[sys.argv.index("--self-check")+1]); folder.mkdir(parents=True,exist_ok=True)
                (folder/"self-check-error.txt").write_text(details,encoding="utf-8")
            finally:
                sys.exit(1)
        if not QApplication.instance(): app=QApplication(sys.argv[:1])
        box=QMessageBox(); box.setIcon(QMessageBox.Critical); box.setWindowTitle("AGV DXF Generator")
        box.setText("Не удалось запустить программу."); box.setDetailedText(details); box.exec()
        sys.exit(1)
