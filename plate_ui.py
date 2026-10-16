from dataclasses import replace
from shapely.geometry import Point
from PySide6.QtCore import Qt, QRectF, Signal, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QShortcut, QKeySequence
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QSpinBox, QWidget,
    QHBoxLayout, QComboBox, QDoubleSpinBox, QPushButton, QDialogButtonBox, QCheckBox, QLineEdit)

from agv_plates import layout, capacity, Placement, validate_layout, tower_shape
from agv_core import UserError


class PlatePreview(QWidget):
    selected = Signal(int, bool)
    moved = Signal(float, float)
    drag_started = Signal()
    drag_finished = Signal()
    nudged = Signal(float, float)
    select_all = Signal()

    def __init__(self, plates, settings):
        super().__init__()
        self.plates, self.settings, self.index = plates, settings, 0
        self.selection = 0
        self.selections = {0}
        self.drag_offset = None
        self.setFocusPolicy(Qt.StrongFocus)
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
        self.setFocus()
        x,y=self.point_mm(event.position())
        s=self.settings
        if s.tower_position and tower_shape(s).covers(Point(x,y)):
            self.selected.emit(-1,False)
            self.drag_offset=(x-(s.tower_x-s.bed_origin_x),y-s.tower_y)
            self.drag_started.emit(); self.update(); return
        for i,p in reversed(list(enumerate(self.plates[self.index]))):
            if p.x <= x <= p.x+self.settings.footprint and p.y <= y <= p.y+self.settings.footprint:
                toggle=bool(event.modifiers() & Qt.ControlModifier)
                self.selected.emit(i,toggle)
                if not toggle:
                    self.drag_offset=(x-p.x,y-p.y); self.drag_started.emit()
                self.update(); break

    def mouseMoveEvent(self, event):
        if self.drag_offset is None: return
        x,y=self.point_mm(event.position()); dx,dy=self.drag_offset
        s=self.settings; m=s.bed_margin
        if self.selection == -1:
            self.moved.emit(round(x-dx,2),round(y-dy,2)); return
        self.moved.emit(round(max(m,min(x-dx,s.bed_width-m-s.footprint)),2),
                        round(max(m+s.bed_front_reserve,min(y-dy,s.bed_depth-m-s.footprint)),2))

    def mouseReleaseEvent(self, event):
        if self.drag_offset is not None:
            self.drag_offset=None; self.drag_finished.emit()

    def keyPressEvent(self, event):
        if event.key()==Qt.Key_A and event.modifiers() & Qt.ControlModifier:
            self.select_all.emit(); return
        directions={Qt.Key_Left:(-1,0),Qt.Key_Right:(1,0),Qt.Key_Up:(0,1),Qt.Key_Down:(0,-1)}
        if event.key() in directions:
            step=.1 if event.modifiers() & Qt.AltModifier else (10 if event.modifiers() & Qt.ShiftModifier else 1)
            dx,dy=directions[event.key()]; self.nudged.emit(dx*step,dy*step); return
        super().keyPressEvent(event)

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
        if s.bed_front_reserve:
            p.setBrush(QColor('#fff2cc')); p.setPen(Qt.NoPen)
            p.drawRect(QRectF(left,top+(s.bed_depth-s.bed_front_reserve)*scale,s.bed_width*scale,s.bed_front_reserve*scale))
        if s.tower_position:
            rect=QRectF(left+(s.tower_x-s.bed_origin_x)*scale,top+(s.bed_depth-s.tower_y-s.tower_depth)*scale,s.tower_width*scale,s.tower_depth*scale)
            p.setBrush(QColor('#cddfff' if self.selection == -1 else '#aaaaaa')); p.setPen(QPen(QColor('#2458c8'),3 if self.selection == -1 else 1)); p.drawRect(rect)
            envelope=tower_shape(s).bounds
            p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor('#999999'),1,Qt.DashLine))
            p.drawRect(QRectF(left+envelope[0]*scale,top+(s.bed_depth-envelope[3])*scale,(envelope[2]-envelope[0])*scale,(envelope[3]-envelope[1])*scale))
            p.drawText(rect,Qt.AlignCenter,'Башня*')
        for i,part in enumerate(self.plates[self.index]):
            rect=QRectF(left+part.x*scale,top+(s.bed_depth-part.y-s.footprint)*scale,s.footprint*scale,s.footprint*scale)
            p.setPen(QPen(QColor('#2458c8'),3 if i in self.selections else 1)); p.setBrush(QColor('#cddfff' if i in self.selections else '#e8efff'))
            radius=0 if s.container_mode else s.corner_radius*scale
            p.drawRoundedRect(rect,radius,radius)
            p.setPen(QColor('#17263c'))
            p.drawText(rect,Qt.AlignCenter, f'TAG\n{part.tag:08d}')


class PlateEditor(QDialog):
    def __init__(self, parent, tags, settings, plates=None):
        super().__init__(parent)
        self.tags, self.settings = list(tags), settings
        self.plates=[list(p) for p in plates] if plates is not None else layout(tags,settings)
        self.undo_stack=[]; self.redo_stack=[]; self.drag_before=None
        self.setWindowTitle('Редактор размещения на столах'); self.resize(880,min(870,self.screen().availableGeometry().height()-60))
        ui=QVBoxLayout(self)
        hint=QLabel('Ctrl + клик — несколько меток; Ctrl+A на столе — все. Стрелки — 1 мм, Shift — 10 мм, Alt — 0,1 мм.\nБашня выбирается кликом или в списке. X/Y — от рабочей области; для башни — от стола принтера. Начало координат — левый нижний угол рабочей области. * Проверяется заданная зона башни с каймой 3 мм. Точную форму вычисляет слайсер. Позиция башни общая для всех столов.')
        hint.setWordWrap(True); ui.addWidget(hint)
        history=QHBoxLayout(); ui.addLayout(history)
        self.undo_button=QPushButton('Отменить · Ctrl+Z'); self.redo_button=QPushButton('Повторить · Ctrl+Y')
        history.addWidget(self.undo_button); history.addWidget(self.redo_button)
        self.all_button=QPushButton('Выделить все на столе'); history.addWidget(self.all_button)
        self.undo_button.clicked.connect(self.undo); self.redo_button.clicked.connect(self.redo)
        self.all_button.clicked.connect(self.select_all)
        for keys,callback in (('Ctrl+Z',self.undo),('Ctrl+Y',self.redo),('Ctrl+Shift+Z',self.redo)):
            shortcut=QShortcut(QKeySequence(keys),self); shortcut.activated.connect(callback)
        row=QHBoxLayout(); ui.addLayout(row)
        self.selector=QSpinBox(); self.selector.setRange(1,len(self.plates)); self.selector.setPrefix('Стол ')
        row.addWidget(self.selector)
        self.tag_selector=QComboBox(); row.addWidget(self.tag_selector,1)
        coords=QHBoxLayout(); ui.addLayout(coords)
        self.x=QDoubleSpinBox(); self.y=QDoubleSpinBox()
        for name,control,maximum in (('X',self.x,settings.bed_width),('Y',self.y,settings.bed_depth)):
            control.setRange(0,maximum); control.setDecimals(2); control.setSuffix(' мм')
            control.setKeyboardTracking(False)
            control.setAccessibleName(f'Координата {name} метки')
            coords.addWidget(QLabel(name)); coords.addWidget(control)
            control.valueChanged.connect(self.coordinates_changed)
        self.snap=QCheckBox('Привязка при перетаскивании')
        self.grid=QDoubleSpinBox(); self.grid.setRange(.1,50); self.grid.setValue(1); self.grid.setSuffix(' мм'); self.grid.setDecimals(1)
        self.grid.setToolTip('Шаг привязки активной метки к координатной сетке. Расстояния внутри группы сохраняются.')
        coords.addWidget(self.snap); coords.addWidget(self.grid)
        alignment=QHBoxLayout(); ui.addLayout(alignment)
        self.align_mode=QComboBox()
        for title,key in (('По левому краю','left'),('По правому краю','right'),('По нижнему краю','bottom'),
                          ('По верхнему краю','top'),('Центры по X','center_x'),('Центры по Y','center_y'),
                          ('Группу в центр стола','bed_center'),('Равные интервалы по X','distribute_x'),('Равные интервалы по Y','distribute_y')):
            self.align_mode.addItem(title,key)
        self.align_mode.setToolTip('Несколько меток: относительно границ выделенной группы. Одна метка: относительно рабочей области стола. Равные интервалы: от трёх меток.')
        alignment.addWidget(self.align_mode,1)
        self.align_button=QPushButton('Выровнять'); alignment.addWidget(self.align_button)
        self.align_button.clicked.connect(lambda:self.align_selected(self.align_mode.currentData()))
        self.selection_label=QLabel(); alignment.addWidget(self.selection_label)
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
        self.preview.selected.connect(self.pick_tag)
        self.preview.moved.connect(self.drag_move)
        self.preview.drag_started.connect(self.begin_drag)
        self.preview.drag_finished.connect(self.end_drag)
        self.preview.nudged.connect(self.nudge)
        self.preview.select_all.connect(self.select_all)
        self.reset_button.clicked.connect(self.reset_layout)
        self.select_plate(1)
        for field in self.findChildren(QLineEdit): field.installEventFilter(self)
        for button in self.findChildren(QPushButton): button.setAutoDefault(False)
        self.update_history()

    def select_plate(self, value):
        self.preview.index=value-1
        self.tag_selector.blockSignals(True); self.tag_selector.clear()
        self.tag_selector.addItems([f'TAG {p.tag:08d}' for p in self.plates[value-1]])
        if self.settings.tower_position: self.tag_selector.addItem('Башня очистки (все столы)')
        self.tag_selector.blockSignals(False); self.select_tag(0)

    def select_tag(self, index):
        if index < 0: return
        if index == len(self.plates[self.preview.index]): index=-1
        self.preview.selection=index
        self.preview.selections={index}
        self.sync_selection()

    def sync_selection(self):
        index=self.preview.selection
        self.tag_selector.blockSignals(True); self.tag_selector.setCurrentIndex(len(self.plates[self.preview.index]) if index == -1 else index); self.tag_selector.blockSignals(False)
        tower=index == -1
        self.align_button.setEnabled(not tower)
        p=self.plates[self.preview.index][index]
        self.x.blockSignals(True)
        self.x.setMaximum(self.settings.bed_width+self.settings.bed_origin_x if tower else self.settings.bed_width)
        self.x.blockSignals(False)
        for control,value in ((self.x,self.settings.tower_x if tower else p.x),(self.y,self.settings.tower_y if tower else p.y)):
            control.blockSignals(True); control.setValue(value); control.blockSignals(False)
        self.selection_label.setText('Башня · все столы' if tower else f'Выбрано: {len(self.preview.selections)}')
        self.preview.update(); self.validate()

    def pick_tag(self,index,toggle=False):
        if index == -1:
            self.preview.selection=-1; self.preview.selections={-1}; self.sync_selection(); return
        selected=self.preview.selections
        if -1 in selected: selected.clear(); selected.add(index)
        if toggle:
            if index in selected and len(selected)>1: selected.remove(index)
            else: selected.add(index)
            self.preview.selection=index if index in selected else min(selected)
        else:
            if index not in selected: self.preview.selections={index}
            self.preview.selection=index
        self.sync_selection()

    def select_all(self):
        self.preview.selection=0
        self.preview.selections=set(range(len(self.plates[self.preview.index])))
        self.sync_selection(); self.preview.setFocus()

    def snapshot(self):
        return ([list(p) for p in self.plates], self.preview.index, self.preview.selection, set(self.preview.selections), self.settings)

    def record(self,before):
        if before[0] != self.plates or before[4] != self.settings:
            self.undo_stack.append(before); self.undo_stack=self.undo_stack[-100:]; self.redo_stack.clear()
        self.update_history()

    def update_history(self):
        self.undo_button.setEnabled(bool(self.undo_stack)); self.redo_button.setEnabled(bool(self.redo_stack))

    def restore(self,state):
        plates,index,primary,selected,settings=state
        self.settings=settings; self.preview.settings=settings
        self.plates=[list(p) for p in plates]; self.preview.plates=self.plates
        self.selector.blockSignals(True); self.selector.setValue(index+1); self.selector.blockSignals(False)
        self.select_plate(index+1); self.preview.selection=primary; self.preview.selections=set(selected)
        self.sync_selection(); self.update_history()

    def undo(self):
        self.end_drag()
        if self.undo_stack:
            self.redo_stack.append(self.snapshot()); self.restore(self.undo_stack.pop())

    def redo(self):
        self.end_drag()
        if self.redo_stack:
            self.undo_stack.append(self.snapshot()); self.restore(self.redo_stack.pop())

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.ShortcutOverride,QEvent.KeyPress) and event.modifiers() & Qt.ControlModifier and event.key() in (Qt.Key_Z,Qt.Key_Y):
            if event.type()==QEvent.KeyPress:
                if event.key()==Qt.Key_Y or event.modifiers() & Qt.ShiftModifier: self.redo()
                else: self.undo()
            event.accept(); return True
        return super().eventFilter(watched,event)

    def begin_drag(self):
        self.drag_before=self.snapshot()

    def end_drag(self):
        if self.drag_before is not None:
            before=self.drag_before; self.drag_before=None; self.record(before)
        self.preview.drag_offset=None

    def drag_move(self,x,y):
        if self.snap.isChecked():
            step=self.grid.value(); x=round(x/step)*step; y=round(y/step)*step
        if self.preview.selection == -1:
            self.move_tower(x+self.settings.bed_origin_x,y,record=False); return
        p=self.plates[self.preview.index][self.preview.selection]
        self.translate_selected(x-p.x,y-p.y,clamp=True,record=False)

    def move_tower(self,x,y,record=True):
        before=self.snapshot()
        self.settings=replace(self.settings,tower_x=round(x,6),tower_y=round(y,6))
        self.preview.settings=self.settings
        self.sync_selection()
        if record: self.record(before)

    def nudge(self,dx,dy):
        if self.preview.selection == -1:
            self.move_tower(self.settings.tower_x+dx,self.settings.tower_y+dy); return
        self.translate_selected(dx,dy,clamp=True)

    def translate_selected(self,dx,dy,clamp=False,record=True):
        before=self.snapshot(); plate=self.plates[self.preview.index]; selected=self.preview.selections
        if clamp:
            s=self.settings; parts=[plate[i] for i in selected]
            dx=max(s.bed_margin-min(p.x for p in parts),min(dx,s.bed_width-s.bed_margin-s.footprint-max(p.x for p in parts)))
            dy=max(s.bed_margin+s.bed_front_reserve-min(p.y for p in parts),min(dy,s.bed_depth-s.bed_margin-s.footprint-max(p.y for p in parts)))
        for i in selected:
            p=plate[i]; plate[i]=Placement(p.tag,round(p.x+dx,6),round(p.y+dy,6))
        self.sync_selection()
        if record: self.record(before)

    def coordinates_changed(self):
        self.move_selected(self.x.value(),self.y.value())

    def move_selected(self, x, y):
        if self.preview.selection == -1:
            self.move_tower(x,y); return
        p=self.plates[self.preview.index][self.preview.selection]
        self.translate_selected(x-p.x,y-p.y)

    def align_selected(self,mode):
        before=self.snapshot(); plate=self.plates[self.preview.index]
        indices=sorted(self.preview.selections); parts=[plate[i] for i in indices]; s=self.settings
        xmin=min(p.x for p in parts); xmax=max(p.x for p in parts)
        ymin=min(p.y for p in parts); ymax=max(p.y for p in parts)
        if mode=='bed_center':
            self.translate_selected((s.bed_width-s.footprint-xmin-xmax)/2,(s.bed_depth+s.bed_front_reserve-s.footprint-ymin-ymax)/2); return
        if mode.startswith('distribute'):
            if len(indices)<3:
                self.summary.setText('Для равных интервалов выделите не менее трёх меток.'); return
            axis='x' if mode.endswith('_x') else 'y'
            indices.sort(key=lambda i:getattr(plate[i],axis))
            low=getattr(plate[indices[0]],axis); high=getattr(plate[indices[-1]],axis)
            for n,i in enumerate(indices):
                p=plate[i]; value=low+(high-low)*n/(len(indices)-1)
                plate[i]=Placement(p.tag,value if axis=='x' else p.x,value if axis=='y' else p.y)
        else:
            if len(indices)==1:
                xmin=s.bed_margin; ymin=s.bed_margin+s.bed_front_reserve; xmax=s.bed_width-s.bed_margin-s.footprint; ymax=s.bed_depth-s.bed_margin-s.footprint
            for i in indices:
                p=plate[i]
                x={'left':xmin,'right':xmax,'center_x':(xmin+xmax)/2}.get(mode,p.x)
                y={'bottom':ymin,'top':ymax,'center_y':(ymin+ymax)/2}.get(mode,p.y)
                plate[i]=Placement(p.tag,x,y)
        self.sync_selection(); self.record(before)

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
        before=self.snapshot()
        try: plates=layout(self.tags,self.settings)
        except UserError as exc:
            self.summary.setText(str(exc)); return
        self.plates=plates; self.preview.plates=self.plates
        self.select_plate(self.selector.value())
        self.record(before)

    def accept(self):
        if self.validate(): super().accept()


def plate_dialog(parent, tags, settings, plates=None):
    return PlateEditor(parent,tags,settings,plates)
