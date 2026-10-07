import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from agv_core import LabelSettings, UserError, allocate, export_batch
from agv_plates import Placement, layout, validate_layout
from plate_ui import PlateEditor
from app_state import SettingsStore
from main import MainWindow
from test_plates import check_plate


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_alignment_distribution_single_and_group_center(self):
        s=LabelSettings(plate_layout=True,bed_width=400,bed_depth=400)
        parts=[[Placement(1,10,10),Placement(2,130,120),Placement(3,300,300)]]
        d=PlateEditor(None,[1,2,3],s,parts); d.select_all()
        for mode,axis,value in (('left','x',10),('right','x',300),('bottom','y',10),('top','y',300),('center_x','x',155),('center_y','y',155)):
            d.align_selected(mode)
            self.assertEqual([getattr(p,axis) for p in d.plates[0]],[value]*3)
            self.assertTrue(d.validate()); d.undo(); self.assertEqual(d.plates,parts)
        d.align_selected('distribute_x'); self.assertEqual(d.plates[0][1].x,155); d.undo()
        d.align_selected('distribute_y'); self.assertEqual(d.plates[0][1].y,155); d.undo()
        d.align_selected('bed_center')
        self.assertAlmostEqual(min(p.x for p in d.plates[0])+max(p.x for p in d.plates[0])+s.size,s.bed_width)
        self.assertEqual(d.plates[0][1].x-d.plates[0][0].x,120)
        d.undo(); d.select_tag(0); d.align_selected('right'); self.assertEqual(d.plates[0][0].x,308)
        d.undo(); d.select_tag(1); d.align_selected('center_x'); self.assertEqual(d.plates[0][1].x,156.5)
        d.close()

    def test_group_drag_is_one_undo_and_keyboard_shortcuts(self):
        s=LabelSettings(plate_layout=True)
        d=PlateEditor(None,[1,2],s); d.show(); self.app.processEvents()
        initial=d.snapshot()[0]
        def point(i):
            p=d.plates[0][i]; scale,left,top=d.preview.transform()
            return QPoint(round(left+(p.x+20)*scale),round(top+(s.bed_depth-p.y-20)*scale))
        QTest.mouseClick(d.preview,Qt.LeftButton,Qt.ControlModifier,point(1))
        self.assertEqual(d.preview.selections,{0,1})
        start=point(0); scale=d.preview.transform()[0]
        QTest.mousePress(d.preview,Qt.LeftButton,pos=start)
        QTest.mouseMove(d.preview,start+QPoint(0,-round(5*scale)))
        QTest.mouseMove(d.preview,start+QPoint(0,-round(10*scale)))
        QTest.mouseRelease(d.preview,Qt.LeftButton,pos=start+QPoint(0,-round(10*scale)))
        self.assertEqual(len(d.undo_stack),1)
        self.assertAlmostEqual(d.plates[0][1].y-initial[0][1].y,10,delta=.5)
        self.assertAlmostEqual(d.plates[0][1].y,d.plates[0][0].y)
        moved=d.snapshot()[0]
        QTest.keyClick(d.preview,Qt.Key_Z,Qt.ControlModifier); self.assertEqual(d.plates,initial)
        QTest.keyClick(d.preview,Qt.Key_Y,Qt.ControlModifier); self.assertEqual(d.plates,moved)
        field=d.x.lineEdit(); field.setFocus()
        QTest.keyClick(field,Qt.Key_Z,Qt.ControlModifier); self.assertEqual(d.plates,initial)
        QTest.keyClick(field,Qt.Key_Z,Qt.ControlModifier|Qt.ShiftModifier); self.assertEqual(d.plates,moved)
        d.undo(); d.preview.setFocus()
        QTest.keyClick(d.preview,Qt.Key_Up,Qt.AltModifier)
        self.assertAlmostEqual(d.plates[0][0].y,initial[0][0].y+.1)
        self.assertFalse(d.redo_stack)
        QTest.keyClick(d.preview,Qt.Key_Up,Qt.ShiftModifier)
        self.assertAlmostEqual(d.plates[0][0].y,initial[0][0].y+10.1)
        d.close()

    def test_snap_bounds_invalid_alignment_and_history_across_plates(self):
        s=LabelSettings(plate_layout=True,tags_per_plate=2)
        d=PlateEditor(None,[1,2,3],s)
        d.select_all(); d.snap.setChecked(True); d.grid.setValue(5)
        d.begin_drag(); d.drag_move(17,73); d.end_drag()
        self.assertEqual(d.plates[0][0].x,15); self.assertEqual(d.plates[0][0].y,75)
        d.nudge(-1000,-1000)
        self.assertEqual(d.plates[0][0].x,5); self.assertEqual(d.plates[0][0].y,5)
        self.assertEqual(d.plates[0][1].x-d.plates[0][0].x,92)
        d.align_selected('left'); self.assertFalse(d.validate()); d.undo(); self.assertTrue(d.validate())
        first=d.snapshot()[0]; d.selector.setValue(2); d.move_selected(10,20)
        changed=d.snapshot()[0]; d.reset_layout(); d.undo(); self.assertEqual(d.plates,changed)
        d.undo(); self.assertEqual(d.plates,first); self.assertEqual(d.selector.value(),2)
        d.undo(); self.assertEqual(d.selector.value(),1)
        d.close()

    def test_invalid_positions_and_membership_rejected_before_export(self):
        s=LabelSettings(plate_layout=True)
        for plates in ([[Placement(1,-1,5)]], [[Placement(1,200,5)]],
                       [[Placement(1,float('nan'),5)]], [[Placement(2,5,5)]],
                       [[Placement(1,5,5),Placement(1,100,5)]], []):
            with self.assertRaises(UserError): validate_layout(plates,[1],s)
        for x in (50,95):
            with self.assertRaises(UserError):
                validate_layout([[Placement(1,5,5),Placement(2,x,5)]],[1,2],s)
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(UserError):
                export_batch(td,allocate(None,1),s,custom_plates=[[Placement(1,200,5)]])
            self.assertEqual(list(Path(td).iterdir()),[])

    def test_drag_coordinates_cancel_reset_and_apply_validation(self):
        s=LabelSettings(plate_layout=True)
        original=layout([1,2],s)
        d=PlateEditor(None,[1,2],s,original); d.show(); self.app.processEvents()
        p=original[0][0]; scale,left,top=d.preview.transform()
        start=QPoint(round(left+(p.x+20)*scale),round(top+(s.bed_depth-p.y-20)*scale))
        end=start+QPoint(0,-round(10*scale))
        QTest.mousePress(d.preview,Qt.LeftButton,pos=start)
        QTest.mouseMove(d.preview,end)
        QTest.mouseRelease(d.preview,Qt.LeftButton,pos=end)
        self.assertAlmostEqual(d.plates[0][0].y,p.y+10,delta=.5)
        self.assertEqual(original,layout([1,2],s))
        d.x.setValue(200)
        self.assertFalse(d.buttons.button(QDialogButtonBox.Save).isEnabled())
        d.accept(); self.assertEqual(d.result(),0)
        d.reset_layout(); self.assertEqual(d.plates,original)
        d.x.setValue(5); self.assertTrue(d.validate())
        d.reject(); self.assertEqual(d.result(),0); self.assertEqual(original,layout([1,2],s))
        d=PlateEditor(None,[1,2],s,original); d.x.setValue(5); d.accept()
        self.assertEqual(d.result(),1)

    def test_restart_and_invalidation_preserve_safe_placements(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); store=SettingsStore(root/'settings.json')
            w=MainWindow(store=store); w.output.setText(str(root/'out'))
            w.count.setValue(2); w.plate_layout.setChecked(True); w.refresh()
            plates=w.current_plates(); plates[0][0]=replace(plates[0][0],x=5)
            w.custom_layout={'context':w.layout_context(),'plates':[[asdict(p) for p in plate] for plate in plates]}
            w.refresh(); w.close()
            w=MainWindow(store=store)
            self.assertEqual(w.current_plates(),plates)
            w.face_down.setChecked(True); w.refresh(); self.assertEqual(w.current_plates(),plates)
            w.bed_width.setValue(230); w.refresh()
            self.assertIsNone(w.custom_layout); self.assertIn('сброшено',w.plate_summary.text())
            self.assertEqual(w.current_plates(),layout(w.plan.tags,w.settings())); w.close()

    def test_edited_filled_face_down_export_readback(self):
        s=LabelSettings(plate_layout=True,fill_voids=True,face_down=True)
        plates=[[Placement(519,5,10),Placement(520,110,105)]]
        with tempfile.TemporaryDirectory() as td:
            result=export_batch(td,allocate(None,2,start=519),s,custom_plates=plates)
            folder=Path(result.folder)
            report=check_plate(folder,1,plates[0],s)
            self.assertEqual(report['decoded_codes'],32)
            manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['plates'][0]['placements'],[asdict(p) for p in plates[0]])


if __name__=='__main__': unittest.main(verbosity=2)
