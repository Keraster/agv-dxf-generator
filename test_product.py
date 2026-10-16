import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import json
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication
from app_state import SettingsStore, batch_history, backup_registry
from agv_core import LabelSettings, allocate, export_batch, save_manual_tags
from main import MainWindow


class ProductTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_h2d_preset_and_tower_coordinates_persist(self):
        with tempfile.TemporaryDirectory() as td:
            store=SettingsStore(Path(td)/'settings.json')
            w=MainWindow(store=store)
            self.assertEqual(w.settings().bed_width,300)
            self.assertEqual(w.settings().bed_origin_x,25)
            self.assertEqual(w.settings().bed_front_reserve,50)
            self.assertTrue(w.settings().tower_position)
            w.tower_x.setValue(50); w.close()
            w=MainWindow(store=SettingsStore(store.path))
            self.assertEqual(w.settings().tower_x,50)
            w.h2d_preset_button.click()
            self.assertEqual(w.settings().tower_x,42)
            self.assertEqual(w.settings().tower_y,15)
            self.assertTrue(w.settings().face_down)
            w.plate_layout.setChecked(True); w.tower_y.setValue(60); w.refresh()
            self.assertIsNone(w.plan)
            w.close()

    def test_plates_only_switch_persistence_and_individual_mode(self):
        with tempfile.TemporaryDirectory() as td:
            store=SettingsStore(Path(td)/'settings.json')
            w=MainWindow(store=store); w.output.setText(str(Path(td)/'results'))
            self.assertFalse(w.plates_only.isChecked())
            w.plate_layout.setChecked(True); w.plates_only.setChecked(True); w.batch_project.setChecked(True); w.refresh()
            self.assertTrue(w.settings().only_plates)
            self.assertNotIn('DXF',w.settings().formats)
            self.assertFalse(w.format_checks['DXF'].isEnabled()); w.close()
            w=MainWindow(store=SettingsStore(store.path))
            self.assertTrue(w.settings().only_plates)
            self.assertTrue(w.settings().batch_project)
            w.plate_layout.setChecked(False); w.refresh()
            self.assertFalse(w.settings().only_plates)
            self.assertIn('DXF',w.settings().formats)
            self.assertFalse(w.plates_only.isEnabled()); w.close()

    def test_restart_preserves_workspace_settings_drafts_and_issued_numbers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); output = root/'results'; config = root/'settings.json'
            export_batch(output, allocate(None, 1), LabelSettings(export_3d=False), None)
            w = MainWindow(store=SettingsStore(config))
            w.output.setText(str(output)); w.count.setValue(2); w.apply_preset(True)
            w.manual.setPlainText('2, 5–7'); w.refresh()
            self.assertEqual(w.plan.tags, (3,4)); w.close()
            reopened = MainWindow(store=SettingsStore(config))
            self.assertEqual(Path(reopened.output.text()), output)
            self.assertTrue(reopened.settings().fill_voids)
            self.assertEqual(reopened.plan.tags, (3,4))
            self.assertEqual(reopened.manual.toPlainText(), '2, 5–7')
            reopened.close()

    def test_missing_saved_map_blocks_export_after_restart(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); store=SettingsStore(p/'settings.json')
            store.save({'output': str(p/'results'), 'map': str(p/'missing.jtd')})
            w=MainWindow(store=store)
            self.assertIsNone(w.plan); self.assertFalse(w.generate_button.isEnabled())
            w.count.setValue(2); w.refresh(); self.assertIsNone(w.plan)
            w.clear_map(); self.assertIsNotNone(w.plan); w.close()

    def test_saved_manual_list_is_reloaded_from_registry_not_old_draft(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); config=root/'settings.json'; output=root/'results'
            w=MainWindow(store=SettingsStore(config)); w.output.setText(str(output)); w.refresh()
            w.manual.setPlainText('519'); self.assertTrue(w.persist_manual()); w.close()
            save_manual_tags(output, {519,520})
            reopened=MainWindow(store=SettingsStore(config))
            self.assertIn('520', reopened.manual.toPlainText()); reopened.close()

    def test_corrupt_settings_preserved_until_explicit_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'settings.json'; path.write_text('broken', encoding='utf-8')
            store=SettingsStore(path); w=MainWindow(store=store)
            self.assertTrue(store.blocked); self.assertIsNone(w.plan); w.close()
            self.assertEqual(path.read_text(), 'broken')
            store.recover(); self.assertFalse(store.blocked)
            self.assertEqual(len(list(path.parent.glob('settings-damaged-*.json'))), 1)

    def test_missing_previous_workspace_blocks_new_number_allocation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); store=SettingsStore(root/'settings.json')
            store.save({'output': str(root/'disconnected'), 'workspace_initialized': True})
            before=store.path.read_bytes(); w=MainWindow(store=store)
            self.assertIsNone(w.plan); w.close()
            self.assertEqual(store.path.read_bytes(), before)

    def test_history_and_backup_leave_numbering_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'results'; result=export_batch(root, allocate(None,2), LabelSettings(export_3d=False), None)
            save_manual_tags(root, {519})
            before=(root/'AGV_DXF_registry.json').read_bytes()
            history=batch_history(root)
            self.assertEqual(history[0]['tags'], [1,2]); self.assertEqual(history[0]['path'], Path(result.folder))
            backup=Path(td)/'backup.json'; backup_registry(root, backup)
            self.assertEqual(json.loads(backup.read_text())['manual_tags'], [519])
            self.assertEqual((root/'AGV_DXF_registry.json').read_bytes(), before)
            data=json.loads(before); data['batches'].append({'folder':'../outside','tags':[100]})
            (root/'AGV_DXF_registry.json').write_text(json.dumps(data))
            self.assertEqual(len(batch_history(root)),1)

    def test_presets_preserve_numbering_and_custom_dimensions_validate(self):
        w=MainWindow(); w.count.setValue(2); w.start.setValue(100)
        w.apply_preset(True); self.assertEqual(w.plan.tags,(100,101)); self.assertTrue(w.settings().fill_voids)
        w.apply_preset(False); self.assertFalse(w.settings().fill_voids)
        self.assertAlmostEqual(w.settings().base_thickness+w.settings().white_thickness,1.2)
        w.size.setValue(20); w.refresh(); self.assertIsNone(w.plan); w.close()

    def test_default_reset_preserves_workspace_and_printer_settings(self):
        w=MainWindow(); w.start.setValue(100); w.count.setValue(2)
        w.bed_width.setValue(300); w.plate_layout.setChecked(True)
        w.fill_voids.setChecked(True); w.face_down.setChecked(True); w.white_thickness.setValue(.7)
        w.reset_defaults_button.click()
        self.assertAlmostEqual(w.settings().white_thickness,.3)
        self.assertFalse(w.settings().fill_voids)
        self.assertFalse(w.settings().face_down)
        self.assertEqual(w.settings().bed_width,300)
        self.assertTrue(w.settings().plate_layout)
        self.assertEqual(w.plan.tags,(100,101)); w.close()

    def test_printer_mode_toggle_and_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            store=SettingsStore(Path(td)/'settings.json')
            w=MainWindow(store=store); w.output.setText(str(Path(td)/'results'))
            self.assertFalse(w.settings().plate_layout)
            w.plate_layout.setChecked(True); w.bed_width.setValue(250); w.bed_depth.setValue(180)
            w.face_down.setChecked(True); w.bed_gap.setValue(7); w.refresh(); self.assertIsNotNone(w.plan)
            self.assertTrue(w.preview_plates_button.isEnabled()); w.close()
            w=MainWindow(store=SettingsStore(store.path))
            self.assertTrue(w.settings().plate_layout); self.assertTrue(w.settings().face_down); self.assertEqual(w.settings().bed_gap,7)
            self.assertEqual(w.settings().bed_depth,180)
            w.bed_width.setValue(20); w.refresh(); self.assertIsNone(w.plan)
            w.plate_layout.setChecked(False); w.refresh(); self.assertIsNotNone(w.plan)
            self.assertFalse(w.preview_plates_button.isEnabled()); w.close()

    def test_per_plate_quantity_saved_and_reset_keeps_printer_limit(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'settings.json'
            w=MainWindow(store=SettingsStore(path)); w.output.setText(str(Path(td)/'results'))
            self.assertEqual(w.tags_per_plate.value(),0)
            w.plate_layout.setChecked(True); w.tags_per_plate.setValue(3); w.refresh()
            self.assertIsNotNone(w.plan); w.reset_defaults_button.click()
            self.assertEqual(w.settings().tags_per_plate,3); w.close()
            w=MainWindow(store=SettingsStore(path))
            self.assertEqual(w.settings().tags_per_plate,3)
            w.tags_per_plate.setValue(10); w.refresh(); self.assertIsNone(w.plan)
            w.tags_per_plate.setValue(0); w.refresh(); self.assertIsNotNone(w.plan); w.close()


if __name__=='__main__': unittest.main(verbosity=2)
