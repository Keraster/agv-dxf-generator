import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from agv_core import (LabelSettings, UserError, allocate, explicit_plan, export_batch,
    issued_tags, release_issued_tags, read_registry, save_manual_tags, read_map, REGISTRY)
from app_state import SettingsStore
from main import MainWindow, ExportWorker
from product_ui import IssuedTagsDialog


class ReprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])

    def test_release_keeps_files_history_and_manual_reservations(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td); s=LabelSettings(export_3d=False)
            first=export_batch(folder,allocate(None,2),s)
            file=Path(first.folder)/'DXF/TAG_00000001.dxf'; before=file.read_bytes()
            save_manual_tags(folder,{2})
            release_issued_tags(folder,{1,2})
            self.assertEqual(issued_tags(folder,False),set()); self.assertEqual(issued_tags(folder),{2})
            self.assertEqual(file.read_bytes(),before); self.assertEqual(len(read_registry(folder)['batches']),1)
            self.assertEqual(allocate(None,1,reserved=issued_tags(folder)).tags,(1,))
            export_batch(folder,allocate(None,1),s)
            self.assertEqual(issued_tags(folder,False),{1})
            release_issued_tags(folder,{1}); self.assertEqual(issued_tags(folder,False),set())

    def test_new_files_still_reserve_after_registry_write_failure(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td); s=LabelSettings(export_3d=False)
            export_batch(folder,allocate(None,1),s); release_issued_tags(folder,{1})
            original=os.replace
            def fail_registry(src,dst):
                if Path(dst).name==REGISTRY: raise OSError('write failed')
                return original(src,dst)
            with patch('agv_core.os.replace',side_effect=fail_registry):
                result=export_batch(folder,allocate(None,1),s)
            self.assertTrue(result.warning); self.assertEqual(issued_tags(folder,False),{1})
            with self.assertRaises(UserError): export_batch(folder,allocate(None,1),s)

    def test_failed_release_is_atomic(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td); export_batch(folder,allocate(None,1),LabelSettings(export_3d=False))
            before=(folder/REGISTRY).read_bytes()
            with patch('agv_core.os.replace',side_effect=OSError('blocked')):
                with self.assertRaises(OSError): release_issued_tags(folder,{1})
            self.assertEqual((folder/REGISTRY).read_bytes(),before)
            self.assertEqual(issued_tags(folder,False),{1})

    def test_explicit_repeats_bypass_map_and_manual_without_overwriting(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); folder=root/'out'; s=LabelSettings(export_3d=False)
            first=export_batch(folder,explicit_plan('519'),s)
            old=Path(first.folder)/'DXF/TAG_00000519.dxf'; before=old.read_bytes()
            save_manual_tags(folder,{519})
            mapfile=root/'map.jtd'; mapfile.write_text('[{"Type":4096,"IdN":"519"}]')
            info=read_map(mapfile)
            with self.assertRaises(UserError): export_batch(folder,explicit_plan('519'),s,info)
            mapfile.unlink()
            second=export_batch(folder,explicit_plan('519'),s,info,allow_repeats=True)
            self.assertNotEqual(first.folder,second.folder); self.assertEqual(old.read_bytes(),before)
            data=json.loads((Path(second.folder)/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(data['numbering_mode'],'explicit_allow_repeats')
            self.assertEqual(issued_tags(folder,False),{519}); self.assertEqual(read_registry(folder)['manual_tags'],[519])
            self.assertEqual(len(read_registry(folder)['batches']),2)

    def test_explicit_validation_and_cancel_keeps_accounting(self):
        self.assertEqual(explicit_plan('TAG 00000000, 519, 519, 99999999').tags,(0,519,99999999))
        for text in ('','1-5001','-1','100000000','abc','8-2'):
            with self.assertRaises(UserError): explicit_plan(text)
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td); s=LabelSettings(export_3d=False)
            export_batch(folder,explicit_plan('519'),s)
            before=(folder/REGISTRY).read_bytes()
            def cancel(*args): raise UserError('cancel')
            with self.assertRaises(UserError): export_batch(folder,explicit_plan('519'),s,progress=cancel,allow_repeats=True)
            self.assertEqual((folder/REGISTRY).read_bytes(),before)
            self.assertFalse(list(folder.glob('.AGV_pending_*')))

    def test_dialog_removal_and_reprint_selection(self):
        with tempfile.TemporaryDirectory() as td:
            export_batch(td,explicit_plan('519,520'),LabelSettings(export_3d=False))
            d=IssuedTagsDialog(None,td)
            self.assertEqual(d.tags,[519,520])
            with patch.object(d,'selected_tags',return_value=[519]):
                d.remove_selected()
            self.assertEqual(d.tags,[520]); self.assertEqual(issued_tags(td,False),{520})
            with patch.object(d,'selected_tags',return_value=[520]):
                d.repeat_selected()
            self.assertEqual(d.reprint_tags,[520]); d.close()

    def test_window_explicit_worker_and_restart_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); folder=root/'out'; store=SettingsStore(root/'settings.json')
            export_batch(folder,explicit_plan('519'),LabelSettings(export_3d=False))
            w=MainWindow(store=store); w.output.setText(str(folder)); w.export_3d.setChecked(False)
            w.explicit_mode.setChecked(True); w.explicit_tags.setPlainText('519,521'); w.refresh()
            self.assertEqual(w.plan.tags,(519,521)); self.assertFalse(w.count.isEnabled())
            self.assertEqual(w.table.item(0,1).text(),'Повтор')
            w.start_export()
            finished=w.worker.wait(60000)
            if not finished:
                w.worker.requestInterruption(); w.worker.wait()
            self.app.processEvents()
            self.assertTrue(finished)
            self.assertIsNone(w.last_export_error); self.assertIsNotNone(w.last_result)
            w.worker.wait(); self.app.processEvents(); w.close()
            w=MainWindow(store=store); self.assertFalse(w.explicit_mode.isChecked())
            self.assertEqual(w.explicit_tags.toPlainText(),'519,521'); self.assertNotIn(519,w.plan.tags); w.close()

    def test_missing_map_does_not_block_explicit_printing(self):
        with tempfile.TemporaryDirectory() as td:
            w=MainWindow(map_path=str(Path(td)/'missing.jtd'))
            w.output.setText(str(Path(td)/'out')); w.explicit_tags.setPlainText('519')
            w.explicit_mode.setChecked(True); w.refresh()
            self.assertEqual(w.plan.tags,(519,))
            w.explicit_mode.setChecked(False); w.refresh(); self.assertIsNone(w.plan); w.close()


if __name__=='__main__': unittest.main(verbosity=2)
