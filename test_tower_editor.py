import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import unittest
import tempfile
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from agv_core import LabelSettings
from agv_plates import H2D_PRESET, Placement
from plate_ui import PlateEditor
from main import MainWindow
from app_state import SettingsStore


class TowerEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_drag_undo_redo_and_coordinate_edit(self):
        s=LabelSettings(**H2D_PRESET,plate_layout=True)
        d=PlateEditor(None,range(1,10),s); d.show(); self.app.processEvents()
        original=[list(p) for p in d.plates]
        scale,left,top=d.preview.transform()
        start=QPoint(round(left+(s.tower_x-s.bed_origin_x+10)*scale),
                     round(top+(s.bed_depth-s.tower_y-10)*scale))
        end=start+QPoint(round(20*scale),0)
        QTest.mousePress(d.preview,Qt.LeftButton,pos=start)
        QTest.mouseMove(d.preview,end)
        QTest.mouseRelease(d.preview,Qt.LeftButton,pos=end)
        self.assertEqual(d.preview.selection,-1)
        self.assertAlmostEqual(d.settings.tower_x,62,delta=1)
        self.assertEqual(len(d.undo_stack),1)
        self.assertEqual(d.plates,original)
        QTest.keyClick(d.preview,Qt.Key_Z,Qt.ControlModifier)
        self.assertEqual(d.settings.tower_x,42)
        QTest.keyClick(d.preview,Qt.Key_Y,Qt.ControlModifier)
        d.x.setValue(80); self.assertEqual(d.settings.tower_x,80)
        self.assertTrue(d.validate())
        d.reject(); self.assertEqual(s.tower_x,42)

    def test_collision_and_bounds_disable_save(self):
        d=PlateEditor(None,range(1,11),LabelSettings(**H2D_PRESET,plate_layout=True))
        d.pick_tag(-1)
        d.move_tower(42,60)
        self.assertFalse(d.validate())
        self.assertFalse(d.buttons.button(QDialogButtonBox.Save).isEnabled())
        d.undo(); self.assertTrue(d.validate())
        d.move_tower(300,8); self.assertFalse(d.validate())
        d.undo(); d.select_all(); self.assertNotIn(-1,d.preview.selections)
        d.select_tag(len(d.plates[0])); self.assertEqual(d.preview.selection,-1)
        d.select_plate(2); d.pick_tag(-1); d.move_tower(80,15)
        d.select_plate(1); self.assertEqual(d.settings.tower_x,80)
        self.assertTrue(d.validate()); d.close()

    def test_apply_and_cancel_preserve_main_window_layout_and_restart(self):
        with tempfile.TemporaryDirectory() as td:
            store=SettingsStore(Path(td)/'settings.json')
            w=MainWindow(store=store); w.output.setText(str(Path(td)/'results'))
            w.plate_layout.setChecked(True); w.count.setValue(9); w.refresh()
            positions=w.current_plates()
            fake=SimpleNamespace(settings=replace(w.settings(),tower_x=80),plates=positions,exec=lambda:0)
            with patch('main.plate_dialog',return_value=fake): w.show_plates()
            self.assertEqual(w.settings().tower_x,42)
            fake.exec=lambda:1
            with patch('main.plate_dialog',return_value=fake): w.show_plates()
            self.assertEqual(w.settings().tower_x,80)
            self.assertEqual(w.current_plates(),positions)
            w.close()
            w=MainWindow(store=SettingsStore(store.path))
            self.assertEqual(w.settings().tower_x,80)
            self.assertEqual(w.current_plates(),positions); w.close()

    def test_stock_tower_upgrade_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as td:
            store=SettingsStore(Path(td)/'settings.json')
            store.save({'output': str(Path(td).resolve()), 'geometry': dict(H2D_PRESET,tower_y=8,tower_width=45,
                        tower_depth=40,base_thickness=.5,white_thickness=.7),
                        'count': 17, 'explicit_tags': '101, 519'})
            w=MainWindow(store=store)
            self.assertEqual((w.tower_x.value(),w.tower_y.value(),w.tower_width.value(),w.tower_depth.value()),(42,15,60,33))
            self.assertEqual(w.base_thickness.value(),.5)
            self.assertEqual(w.white_thickness.value(),.7)
            self.assertEqual(w.count.value(),17)
            self.assertEqual(w.explicit_tags.toPlainText(),'101, 519')
            w.close()
            legacy=dict(H2D_PRESET,tower_y=8,tower_width=45)
            legacy.pop('tower_depth')
            store.save({'output': str(Path(td).resolve()), 'geometry': legacy})
            w=MainWindow(store=store)
            self.assertEqual((w.tower_y.value(),w.tower_width.value(),w.tower_depth.value()),(15,60,33))
            w.close()
            store.save({'output': str(Path(td).resolve()), 'geometry': dict(H2D_PRESET,tower_x=80,tower_y=8,tower_width=45,tower_depth=40)})
            w=MainWindow(store=store)
            self.assertEqual((w.tower_x.value(),w.tower_y.value()),(80,8))
            w.close()

    def test_tower_checks_hidden_plates_too(self):
        s=LabelSettings(**H2D_PRESET,plate_layout=True)
        d=PlateEditor(None,[1,2],s,[[Placement(1,200,200)],[Placement(2,20,60)]])
        d.pick_tag(-1); d.move_tower(42,60)
        self.assertFalse(d.validate())
        self.assertIn('Стол 2',d.summary.text())
        d.close()

if __name__=='__main__': unittest.main()
