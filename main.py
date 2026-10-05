from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal, QUrl, QPointF, QRectF
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from agv_core import (
    VERSION, MAX_TAG, LabelSettings, MapInfo, Plan, UserError, allocate,
    create_dxf, export_batch, issued_tags, payloads, read_map, vector_rectangles, layer_geometry, polygons,
    read_registry, parse_manual_tags, format_manual_tags, save_manual_tags,
)


def app_folder() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def configure_fonts(app):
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
        self.setMinimumSize(270, 270)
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
        s = self.settings.size
        side = min(self.width()-30, self.height()-30)
        scale = side / s
        left, top = (self.width()-side)/2, (self.height()-side)/2
        pt = lambda x, y: QPointF(left+x*scale, top+(s-y)*scale)
        p.fillRect(QRectF(left, top, side, side), QColor("#8894a4"))
        base, white = layer_geometry(self.tag, self.settings)
        p.setRenderHint(QPainter.Antialiasing)
        layers = []
        if self.layer_mode in (0, 1):
            layers.append((base, Qt.black))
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

    def __init__(self, folder, plan, settings, info):
        super().__init__()
        self.folder, self.plan, self.settings, self.info = folder, plan, settings, info

    def run(self):
        def report(done, total, tag):
            if self.isInterruptionRequested():
                raise UserError("Экспорт отменён. Завершённая партия не создана.")
            self.progress.emit(done,total,tag)
        try:
            self.succeeded.emit(export_batch(self.folder,self.plan,self.settings,self.info,report))
        except Exception as e:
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
    label = QLabel(text); label.setWordWrap(True); label.setObjectName(name)
    return label


class MainWindow(QMainWindow):
    def __init__(self, map_path=None):
        super().__init__()
        self.info: MapInfo | None = None
        self.import_error = False
        self.plan: Plan | None = None
        self.worker = None
        self.last_result = None
        self.last_export_error = None
        self.test_mode = False
        self.manual_folder = None
        self.manual_drafts = {}
        self.setWindowTitle(f"AGV DXF Generator {VERSION}")
        self.setMinimumSize(910, 650)
        self.resize(1150,820)
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.debounce = QTimer(self); self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.refresh)
        root = QWidget(); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(22,18,22,18); outer.setSpacing(14)
        header = QVBoxLayout(); header.setSpacing(3)
        brand = QLabel("AGV  /  DXF"); brand.setObjectName("brand"); header.addWidget(brand)
        title = QLabel("Генератор меток для AGV"); title.setObjectName("title"); header.addWidget(title)
        subtitle = QLabel("Свободные номера TAG → DXF и 3D-файлы · форма по образцу KOMPAS")
        subtitle.setObjectName("subtitle"); subtitle.setWordWrap(True); header.addWidget(subtitle)
        outer.addLayout(header)
        main = QHBoxLayout(); main.setSpacing(16); outer.addLayout(main,1)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setMinimumWidth(320); scroll.setMaximumWidth(365)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sidebar = QWidget(); sidebar.setObjectName("sidebar")
        side = QVBoxLayout(sidebar); side.setContentsMargins(0,0,4,0); side.setSpacing(12)
        scroll.setWidget(sidebar); main.addWidget(scroll)
        self.control_widgets = []

        group = QGroupBox("1. Карта"); form = QVBoxLayout(group); form.setSpacing(9)
        self.open_map_button = QPushButton("Открыть карту .jtd / .xml")
        self.open_map_button.clicked.connect(self.browse_map); form.addWidget(self.open_map_button)
        self.map_label = wrapped("Карта не загружена. Номера будут выданы последовательно.")
        self.map_label.setTextInteractionFlags(Qt.TextSelectableByMouse); form.addWidget(self.map_label)
        self.clear_map_button = QPushButton("Без карты"); self.clear_map_button.clicked.connect(self.clear_map)
        self.clear_map_button.setVisible(False); form.addWidget(self.clear_map_button)
        side.addWidget(group); self.control_widgets.append(group)

        group = QGroupBox("2. Новые номера"); form = QFormLayout(group); form.setVerticalSpacing(10)
        self.count = QSpinBox(); self.count.setRange(1,5000); self.count.setValue(10)
        self.count.setAccessibleName("Количество новых меток"); form.addRow("Количество", self.count)
        self.start = QSpinBox(); self.start.setRange(0,MAX_TAG); self.start.setValue(1)
        self.start.setAccessibleName("Искать свободные номера начиная с"); form.addRow("Начиная с TAG",self.start)
        self.continue_numbers = QCheckBox("Продолжать нумерацию\nпосле максимума карты")
        self.continue_numbers.setToolTip("Сначала заполняются пропуски. Если их не хватает, используются номера выше максимального TAG карты.")
        form.addRow(self.continue_numbers)
        form.addRow(wrapped("Номера, занятые на карте и уже созданные в выбранной папке, пропускаются."))
        side.addWidget(group); self.control_widgets.append(group)

        group = QGroupBox("Дополнительно: геометрия, мм"); form = QFormLayout(group); form.setVerticalSpacing(8)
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
        checks = QWidget(); checks_layout = QGridLayout(checks); checks_layout.setContentsMargins(0,3,0,0)
        self.axes=QCheckBox("Оси X/Y"); self.frame=QCheckBox("Рамка")
        self.caption=QCheckBox("Подпись TAG"); self.fill=QCheckBox("Заливки DXF")
        for i,c in enumerate((self.axes,self.frame,self.caption,self.fill)):
            c.setChecked(True); checks_layout.addWidget(c,i//2,i%2)
        self.frame.setChecked(False)
        form.addRow(checks)
        self.fill_voids = QCheckBox("Заполнить пустоты третьим слоем")
        self.fill_voids.setToolTip("Чёрное заполнение вырезов до высоты белого рисунка. Общая толщина не меняется.")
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
        self.export_3d = QCheckBox("DXF + STEP, 3MF и STL по частям")
        self.export_3d.setChecked(True)
        self.export_3d.setToolTip("На каждую метку: DXF, CAD-сборка STEP, сборка 3MF и отдельные STL чёрного / белого слоя. Если выключено — только DXF.")
        form.addWidget(self.export_3d)
        self.output = QLineEdit(str(app_folder()/"DXF")); self.output.setAccessibleName("Папка сохранения DXF")
        form.addWidget(self.output)
        button=QPushButton("Выбрать папку…"); button.clicked.connect(self.browse_output); form.addWidget(button)
        form.addWidget(wrapped("Партия → папки DXF, STEP, 3MF и STL. Используйте ту же папку результатов для сохранения учёта номеров."))
        side.addWidget(group); self.control_widgets.append(group)
        side.addWidget(geometry_group)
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
        table_wrap=QWidget(); table_layout=QVBoxLayout(table_wrap); table_layout.setContentsMargins(0,8,8,0)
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
        self.layer_view.addItems(["Все слои вместе", "Нижний: чёрная подложка", "Верхний: белый рисунок", "Заполнение: чёрный рисунок"])
        self.layer_view.setAccessibleName("Слой для предпросмотра")
        self.layer_view.currentIndexChanged.connect(self.preview.set_layer_mode)
        view_layout.addWidget(self.layer_view)
        view_layout.addWidget(self.preview,1)
        self.dimensions=wrapped("87 × 87 мм · R6 · толщина 1,2 мм"); self.dimensions.setAlignment(Qt.AlignCenter); view_layout.addWidget(self.dimensions)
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
        self.statusBar().showMessage("DXF · STEP · 3MF · STL · чёрная подложка / белый рисунок · миллиметры")
        for control in (self.count,self.start,self.size,self.code_size,self.pitch,self.radius,self.base_thickness,self.white_thickness):
            control.valueChanged.connect(self.schedule_refresh)
        for control in (self.axes,self.frame,self.caption,self.fill,self.fill_voids,self.continue_numbers,self.export_3d):
            control.toggled.connect(self.schedule_refresh)
        self.output.textChanged.connect(self.schedule_refresh)
        self.manual.textChanged.connect(self.manual_changed)
        if map_path:
            self.load_map(map_path)
        else:
            self.refresh()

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
        folder = str(Path(self.output.text().strip()).resolve())
        if folder != self.manual_folder:
            saved = read_registry(Path(folder))["manual_tags"]
            text = self.manual_drafts.get(folder, format_manual_tags(saved))
            self.manual_folder = folder
            self.manual.blockSignals(True); self.manual.setPlainText(text); self.manual.blockSignals(False)
        return folder

    def persist_manual(self, show_status=True):
        try:
            folder = self.sync_manual_folder()
            tags = parse_manual_tags(self.manual.toPlainText())
            save_manual_tags(folder, tags)
            self.manual_drafts[folder] = self.manual.toPlainText()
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
                             self.radius.value(),self.base_thickness.value(),self.white_thickness.value(),self.export_3d.isChecked(),self.fill_voids.isChecked())

    def refresh(self):
        self.debounce.stop()
        if self.worker and self.worker.isRunning(): return
        self.plan=None
        self.table.blockSignals(True); self.table.setRowCount(0)
        self.generate_button.setEnabled(False)
        try:
            folder = self.sync_manual_folder()
            manual = parse_manual_tags(self.manual.toPlainText())
            saved_manual = set(read_registry(Path(folder))["manual_tags"])
            state = "сохранено" if manual == saved_manual else "сохранится при экспорте"
            self.manual_status.setText(f"Исключено вручную: {len(manual)} · {state}")
            if self.import_error:
                raise UserError("Карта не загружена из-за ошибки. Выберите корректную карту или нажмите «Без карты».")
            if not self.output.text().strip(): raise UserError("Выберите папку сохранения.")
            reserved = issued_tags(folder, include_manual=False) | manual
            self.stat_values[0].setText(str(len(self.info.tags)) if self.info else "—")
            self.stat_values[2].setText(str(len(reserved)))
            self.continue_numbers.setEnabled(self.info is not None)
            if self.info:
                total=max(0,self.info.maximum-self.start.value()+1)-sum(self.start.value()<=n<=self.info.maximum for n in self.info.tags | reserved)
                self.stat_values[1].setText(str(total))
            else:
                self.stat_values[1].setText("—")
            settings=self.settings(); settings.validate()
            self.plan=allocate(self.info,self.count.value(),self.start.value(),self.continue_numbers.isChecked(),reserved)
            self.table.setRowCount(len(self.plan.tags))
            for row,tag in enumerate(self.plan.tags):
                category="Нет на карте" if self.info and tag<=self.info.maximum else "Новый"
                self.table.setItem(row,0,QTableWidgetItem(f"{tag:08d}"))
                self.table.setItem(row,1,QTableWidgetItem(category))
            self.table.blockSignals(False); self.table.selectRow(0)
            self.generate_button.setEnabled(True)
            formats = "DXF + STEP + 3D" if settings.export_3d else "DXF"
            self.generate_button.setText(f"Создать {len(self.plan.tags)} меток · {formats}")
            summary=f"К созданию: {len(self.plan.tags)} меток. "
            if self.info:
                summary += f"Из пропусков: {self.plan.gap_count}. После максимума: {self.plan.continuation_count}."
            else:
                summary += "Последовательная нумерация без карты."
            if self.info and self.info.duplicates:
                summary += " Повторы TAG в карте учтены как занятые: " + ", ".join(map(str,self.info.duplicates[:5])) + "."
            self.show_message(summary)
        except Exception as e:
            self.plan=None; self.preview.set_label(None,self.settings()); self.preview_title.setText("Предпросмотр")
            self.show_message(str(e),error=True)
        finally:
            self.table.blockSignals(False)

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

    def browse_map(self):
        filename,_=QFileDialog.getOpenFileName(self,"Открыть карту AGV","","Карты AGV (*.jtd *.xml);;Все файлы (*)")
        if filename: self.load_map(filename)

    def load_map(self,filename):
        try:
            info=read_map(filename)
        except Exception as e:
            # A failed import must never leave a ready plan from a previous map.
            self.info=None; self.plan=None; self.generate_button.setEnabled(False)
            self.table.setRowCount(0); self.preview.set_label(None,self.settings())
            self.map_label.setText("Карта не загружена: " + str(e)); self.show_message(str(e),True)
            self.clear_map_button.show()
            self.import_error=True
            return
        self.import_error=False; self.info=info
        self.map_label.setText(f"{Path(filename).name}\n{info.node_count} узлов · TAG {min(info.tags)}–{info.maximum}")
        self.map_label.setToolTip(str(Path(filename).resolve()))
        self.clear_map_button.show(); self.refresh()

    def clear_map(self):
        self.info=None; self.import_error=False
        self.map_label.setText("Карта не загружена. Номера будут выданы последовательно.")
        self.clear_map_button.hide(); self.refresh()

    def browse_output(self):
        folder=QFileDialog.getExistingDirectory(self,"Папка для партий DXF",self.output.text())
        if folder: self.output.setText(folder)

    def start_export(self):
        if getattr(self,"import_error",False):
            self.show_message("Исправьте загрузку карты или выберите «Без карты».",True); return
        self.refresh()
        if not self.plan: return
        if not self.persist_manual(show_status=False) or not self.plan: return
        self.last_export_error=None
        self.worker=ExportWorker(self.output.text().strip(),self.plan,self.settings(),self.info)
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
        self.progress_bar.setValue(done)
        self.progress_bar.setFormat(f"{done} / {total} — TAG {tag:08d}")

    def export_success(self,result):
        self.last_result=result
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
            event.accept()


def main():
    parser=argparse.ArgumentParser(description="AGV Data Matrix DXF Generator")
    parser.add_argument("--map")
    parser.add_argument("--fill-voids", action="store_true", help="Enable black void filling")
    parser.add_argument("--self-check",metavar="OUTPUT_FOLDER")
    args=parser.parse_args()
    if args.self_check:
        folder=Path(args.self_check); folder.mkdir(parents=True,exist_ok=True)
        info=read_map(args.map) if args.map else None
        plan=allocate(info,3)
        result=export_batch(folder,plan,LabelSettings(fill_voids=args.fill_voids),info)
        audit=[]
        for file in Path(result.folder).rglob("*.dxf"):
            import ezdxf
            doc=ezdxf.readfile(file)
            audit.append({"file":file.name,"errors":len(doc.audit().errors),"units":doc.units,
                          "layers":sorted({e.dxf.layer for e in doc.modelspace()})})
        app=QApplication(sys.argv[:1]); app.setStyle("Fusion"); configure_fonts(app)
        window=MainWindow(args.map); window.fill_voids.setChecked(args.fill_voids); window.output.setText(str(folder)); window.refresh(); window.resize(1150,820)
        window.ensurePolished(); app.processEvents()
        screenshot_ok=window.grab().save(str(folder/"packaged-interface.png"))
        layer_previews=[]
        for index, name in ((1,"black-base"),(2,"white-pattern")):
            window.layer_view.setCurrentIndex(index); app.processEvents()
            layer_previews.append(window.grab().save(str(folder/(name+".png"))))
        window.close()
        (folder/"self-check.json").write_text(json.dumps({"version":VERSION,"map_tags":len(info.tags) if info else None,"allocated":plan.tags,"audit":audit,"qt_widgets_rendered":screenshot_ok,"layer_previews_rendered":all(layer_previews),"print_files":{"step":len(list(Path(result.folder).rglob('*.step'))),"3mf":len(list(Path(result.folder).rglob('*.3mf'))),"stl":len(list(Path(result.folder).rglob('*.stl')))}},ensure_ascii=False,indent=2),encoding="utf-8")
        return 0
    app=QApplication(sys.argv[:1]); app.setApplicationName("AGV DXF Generator")
    configure_fonts(app)
    app.setStyle("Fusion")
    window=MainWindow(args.map)
    window.fill_voids.setChecked(args.fill_voids)
    screen=app.primaryScreen().availableGeometry()
    window.resize(min(1150,screen.width()-40),min(820,screen.height()-60))
    window.show()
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
