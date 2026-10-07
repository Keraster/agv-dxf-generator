from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QSpinBox, QWidget,
    QHBoxLayout, QComboBox, QDoubleSpinBox, QPushButton, QDialogButtonBox)

from agv_plates import layout, capacity, Placement, validate_layout
from agv_core import UserError


class PlatePreview(QWidget):
    selected = Signal(int)
    moved = Signal(float, float)

    def __init__(self, plates, settings):
        super().__init__()
        self.plates, self.settings, self.index = plates, settings, 0
        self.selection = 0
        self.drag_offset = None
        self.setMinimumSize(300,300)

    def transform(self):
        s=self.settings
        scale=min((self.width()-40)/s.bed_width, (self.height()-40)/s.bed_depth)
        return scale, (self.width()-s.bed_width*scale)/2, (self.height()-s.bed_depth*scale)/2

    def point_mm(self, point):
        scale,left,top=self.transform()
        return (point.x()-left)/scale, self.settings.bed_depth-(point.y()-top)/scale

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton: return
        x,y=self.point_mm(event.position())
        for i,p in reversed(list(enumerate(self.plates[self.index]))):
            if p.x <= x <= p.x+self.settings.size and p.y <= y <= p.y+self.settings.size:
                self.selection=i; self.drag_offset=(x-p.x,y-p.y)
                self.selected.emit(i); self.update(); break

    def mouseMoveEvent(self, event):
        if self.drag_offset is None: return
        x,y=self.point_mm(event.position()); dx,dy=self.drag_offset
        s=self.settings; m=s.bed_margin
        self.moved.emit(round(max(m,min(x-dx,s.bed_width-m-s.size)),2),
                        round(max(m,min(y-dy,s.bed_depth-m-s.size)),2))

    def mouseReleaseEvent(self, event):
        self.drag_offset=None

    def paintEvent(self, event):
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor('#f4f6fa'))
        s=self.settings; scale=min((self.width()-40)/s.bed_width, (self.height()-40)/s.bed_depth)
        left=(self.width()-s.bed_width*scale)/2; top=(self.height()-s.bed_depth*scale)/2
        p.setPen(QPen(QColor('#8493a7'),1)); p.setBrush(Qt.white)
        p.drawRect(QRectF(left,top,s.bed_width*scale,s.bed_depth*scale))
        p.setPen(QPen(QColor('#c7d0df'),1,Qt.DashLine)); p.setBrush(Qt.NoBrush)
        m=s.bed_margin
        p.drawRect(QRectF(left+m*scale,top+m*scale,(s.bed_width-2*m)*scale,(s.bed_depth-2*m)*scale))
        for i,part in enumerate(self.plates[self.index]):
            rect=QRectF(left+part.x*scale,top+(s.bed_depth-part.y-s.size)*scale,s.size*scale,s.size*scale)
            p.setPen(QPen(QColor('#2458c8'),3 if i==self.selection else 1)); p.setBrush(QColor('#cddfff' if i==self.selection else '#e8efff'))
            p.drawRoundedRect(rect,s.corner_radius*scale,s.corner_radius*scale)
            p.setPen(QColor('#17263c'))
            p.drawText(rect,Qt.AlignCenter, f'TAG\n{part.tag:08d}')


class PlateEditor(QDialog):
    def __init__(self, parent, tags, settings, plates=None):
        super().__init__(parent)
        self.tags, self.settings = list(tags), settings
        self.plates=[list(p) for p in plates] if plates is not None else layout(tags,settings)
        self.setWindowTitle('Редактор размещения на столах'); self.resize(720,790)
        ui=QVBoxLayout(self)
        hint=QLabel('Перетащите метку мышью или задайте X/Y её левого нижнего угла в мм.\nВид сверху; начало координат — левый нижний угол стола.')
        hint.setWordWrap(True); ui.addWidget(hint)
        row=QHBoxLayout(); ui.addLayout(row)
        self.selector=QSpinBox(); self.selector.setRange(1,len(self.plates)); self.selector.setPrefix('Стол ')
        row.addWidget(self.selector)
        self.tag_selector=QComboBox(); row.addWidget(self.tag_selector,1)
        coords=QHBoxLayout(); ui.addLayout(coords)
        self.x=QDoubleSpinBox(); self.y=QDoubleSpinBox()
        for name,control,maximum in (('X',self.x,settings.bed_width),('Y',self.y,settings.bed_depth)):
            control.setRange(0,maximum); control.setDecimals(2); control.setSuffix(' мм')
            control.setAccessibleName(f'Координата {name} метки')
            coords.addWidget(QLabel(name)); coords.addWidget(control)
            control.valueChanged.connect(self.coordinates_changed)
        self.preview=PlatePreview(self.plates,settings); ui.addWidget(self.preview,1)
        self.summary=QLabel(); self.summary.setWordWrap(True); self.summary.setMinimumHeight(45); ui.addWidget(self.summary)
        self.reset_button=QPushButton('Автоматически разместить все столы'); ui.addWidget(self.reset_button)
        self.buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText('Применить')
        self.buttons.button(QDialogButtonBox.Cancel).setText('Отмена')
        ui.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept); self.buttons.rejected.connect(self.reject)
        self.selector.valueChanged.connect(self.select_plate)
        self.tag_selector.currentIndexChanged.connect(self.select_tag)
        self.preview.selected.connect(self.tag_selector.setCurrentIndex)
        self.preview.moved.connect(self.move_selected)
        self.reset_button.clicked.connect(self.reset_layout)
        self.select_plate(1)

    def select_plate(self, value):
        self.preview.index=value-1
        self.tag_selector.blockSignals(True); self.tag_selector.clear()
        self.tag_selector.addItems([f'TAG {p.tag:08d}' for p in self.plates[value-1]])
        self.tag_selector.blockSignals(False); self.select_tag(0)

    def select_tag(self, index):
        if index < 0: return
        self.preview.selection=index
        p=self.plates[self.preview.index][index]
        for control,value in ((self.x,p.x),(self.y,p.y)):
            control.blockSignals(True); control.setValue(value); control.blockSignals(False)
        self.preview.update(); self.validate()

    def coordinates_changed(self):
        self.move_selected(self.x.value(),self.y.value())

    def move_selected(self, x, y):
        i=self.preview.index; j=self.preview.selection
        p=self.plates[i][j]; self.plates[i][j]=Placement(p.tag,x,y)
        self.select_tag(j)

    def validate(self):
        try:
            validate_layout(self.plates,self.tags,self.settings)
        except UserError as exc:
            self.summary.setText(str(exc)); self.summary.setStyleSheet('color: #b42318')
            self.buttons.button(QDialogButtonBox.Save).setEnabled(False)
            return False
        self.summary.setStyleSheet('color: #226344')
        self.summary.setText(f'Размещение допустимо. Зазор ≥ {self.settings.bed_gap:g} мм; отступ ≥ {self.settings.bed_margin:g} мм.\nЭти позиции будут сохранены в STEP, 3MF и STL сборок.')
        self.buttons.button(QDialogButtonBox.Save).setEnabled(True)
        return True

    def reset_layout(self):
        self.plates=layout(self.tags,self.settings); self.preview.plates=self.plates
        self.select_plate(self.selector.value())

    def accept(self):
        if self.validate(): super().accept()


def plate_dialog(parent, tags, settings, plates=None):
    return PlateEditor(parent,tags,settings,plates)
