from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QSpinBox, QWidget

from agv_plates import layout, capacity


class PlatePreview(QWidget):
    def __init__(self, plates, settings):
        super().__init__()
        self.plates, self.settings, self.index = plates, settings, 0
        self.setMinimumSize(300,300)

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
        for part in self.plates[self.index]:
            rect=QRectF(left+part.x*scale,top+(s.bed_depth-part.y-s.size)*scale,s.size*scale,s.size*scale)
            p.setPen(QPen(QColor('#2458c8'),1)); p.setBrush(QColor('#e8efff'))
            p.drawRoundedRect(rect,s.corner_radius*scale,s.corner_radius*scale)
            p.setPen(QColor('#17263c'))
            p.drawText(rect,Qt.AlignCenter, f'TAG\n{part.tag:08d}')


def plate_dialog(parent, tags, settings):
    plates=layout(tags,settings); columns,rows=capacity(settings)
    dialog=QDialog(parent); dialog.setWindowTitle('Размещение на печатных столах'); dialog.resize(680,690)
    ui=QVBoxLayout(dialog)
    label=QLabel(f'{settings.bed_width:g} × {settings.bed_depth:g} мм · по {settings.tags_per_plate or columns*rows} меток на plate · столов: {len(plates)}')
    label.setWordWrap(True); ui.addWidget(label)
    selector=QSpinBox(); selector.setRange(1,len(plates)); selector.setPrefix('Стол '); ui.addWidget(selector)
    preview=PlatePreview(plates,settings); ui.addWidget(preview,1)
    summary=QLabel(); summary.setWordWrap(True); ui.addWidget(summary)
    def select(value):
        preview.index=value-1; preview.update()
        summary.setText(f'На этом столе: {len(plates[value-1])} меток. Зазор {settings.bed_gap:g} мм, отступ от края не менее {settings.bed_margin:g} мм.\nВид сверху; начало координат — левый нижний угол.')
    selector.valueChanged.connect(select); select(1)
    return dialog
