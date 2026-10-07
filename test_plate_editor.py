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
