import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import sys, json, time, tempfile
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from main import MainWindow, configure_fonts
from agv_core import parse_manual_tags, read_registry

app=QApplication([]); app.setStyle('Fusion')
configure_fonts(app)
mapfile=sys.argv[1]
destination=Path(sys.argv[2]); destination.mkdir(parents=True,exist_ok=True)
window=MainWindow(mapfile); window.test_mode=True
window.output.setText(str(destination/'ui-export'))
window.count.setValue(3); window.refresh(); window.show(); window.resize(1150,820)
app.processEvents()
assert window.info and len(window.info.tags)==450
assert window.plan.tags==(2,5,8)
assert window.settings().size==87 and window.settings().corner_radius==6
assert window.settings().export_3d
window.grab().save(str(destination/'application-preview.png'))
QTest.mouseClick(window.generate_button,Qt.LeftButton)
deadline=time.time()+60
while window.worker.isRunning() and time.time()<deadline:
    app.processEvents(); time.sleep(.02)
for i in range(5): app.processEvents(); time.sleep(.02)
assert not window.worker.isRunning()
assert window.last_export_error is None,window.last_export_error
assert window.last_result and window.last_result.tags==(2,5,8)
assert window.plan.tags==(11,14,17),window.plan
files=list(Path(window.last_result.folder).rglob('*.dxf'))
assert len(files)==3
assert len(list(Path(window.last_result.folder).rglob('*.3mf')))==3
assert len(list(Path(window.last_result.folder).rglob('*.stl')))==6
assert len(list(Path(window.last_result.folder).rglob('*.step')))==3
assert {p.name for p in Path(window.last_result.folder).iterdir() if p.is_dir()}=={'DXF','STEP','3MF','STL'}
window.manual.setPlainText('11, 14–17');window.refresh()
assert window.plan.tags==(18,19,20),window.plan
window.export_3d.setChecked(False);window.count.setValue(1);window.refresh()
window.start_export()
deadline=time.time()+20
while window.worker.isRunning() and time.time()<deadline:
    app.processEvents();time.sleep(.02)
for i in range(5):app.processEvents();time.sleep(.02)
assert window.last_export_error is None,window.last_export_error
assert window.last_result.tags==(18,)
assert read_registry(Path(window.output.text()))['manual_tags']==[11,14,15,16,17]
reopened=MainWindow(mapfile);reopened.output.setText(window.output.text());reopened.count.setValue(1);reopened.refresh()
assert parse_manual_tags(reopened.manual.toPlainText())=={11,14,15,16,17}
assert reopened.plan.tags==(19,)
reopened.output.setText(str(destination/'other-folder'));reopened.refresh()
assert reopened.manual.toPlainText()==''
reopened.output.setText(window.output.text());reopened.refresh()
assert parse_manual_tags(reopened.manual.toPlainText())=={11,14,15,16,17}
reopened.manual.setPlainText('wrong');reopened.refresh()
assert reopened.plan is None and not reopened.generate_button.isEnabled()
reopened.manual.clear();assert reopened.persist_manual()
assert reopened.plan.tags==(11,)
reopened.close()
window.export_3d.setChecked(False); window.refresh()
assert not window.settings().export_3d and '3D' not in window.generate_button.text()
window.export_3d.setChecked(True); window.refresh()
# A failed map import stays blocked even when quantity changes.
bad=destination/'bad-map.jtd'; bad.write_text('[]')
window.load_map(str(bad)); window.count.setValue(4); window.refresh()
assert window.plan is None and not window.generate_button.isEnabled()
window.clear_map(); window.refresh()
assert window.plan is not None
(destination/'ui-test.json').write_text(json.dumps({'passed':True,'first_plan':[2,5,8],'second_plan':[11,14,17],'exported_dxf':3,'exported_3mf':3,'exported_stl':6,'exported_step':3,'dxf_only_toggle':True,'bad_import_blocked':True,'grouped_folders':True,'manual_tags_autosaved':True,'manual_tags_reloaded':True,'manual_tags_folder_isolation':True,'invalid_manual_blocked':True,'manual_tags_removed':True},indent=2),encoding='utf-8')
window.close()
print('UI test passed')
