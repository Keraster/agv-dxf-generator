from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QPainter, QColor, QPolygonF, QPen
from PySide6.QtWidgets import QWidget
from agv_mount import mount_profile


class MountPreview(QWidget):
    def __init__(self):
        super().__init__(); self.settings=None; self.setMinimumHeight(160)

    def set_settings(self,settings):
        self.settings=settings; self.update()

    def paintEvent(self,event):
        if self.settings is None: return
        s=self.settings; total=s.base_thickness+s.white_thickness+10+s.mount_height
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        scale=min((self.width()-24)/100,(self.height()-48)/total)
        left=(self.width()-100*scale)/2; bottom=self.height()-28
        point=lambda y,z: QPointF(left+y*scale,bottom-z*scale)
        p.setPen(QPen(QColor('#b65b14'),1)); p.setBrush(QColor('#f29b50'))
        p.drawPolygon(QPolygonF([point(y,z) for y,z in mount_profile(s).exterior.coords]))
        p.setPen(QPen(Qt.black,2)); p.drawLine(point(0,0),point(100,0))
        p.setPen(QColor('#425169'))
        p.drawText(self.rect().adjusted(0,0,0,-5),Qt.AlignBottom|Qt.AlignHCenter,f'Вид сбоку · общая высота {total:g} мм')
        p.drawText(self.rect().adjusted(0,4,0,0),Qt.AlignTop|Qt.AlignHCenter,f'Просвет {s.mount_gap:g} мм · распорки {s.mount_height:g} мм')
