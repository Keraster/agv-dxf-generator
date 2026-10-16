import json
import tempfile
import unittest
import zipfile
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import replace
from agv_core import LabelSettings, allocate, export_batch, issued_tags, release_issued_tags, REGISTRY, UserError
from agv_plates import H2D_PRESET
from test_print_profile import BAMBU

class BatchProjectTests(unittest.TestCase):
    def settings(self):
        return LabelSettings(**dict(H2D_PRESET,tags_per_plate=1),plate_layout=True,
            plates_only=True,batch_project=True,face_down=True,fill_voids=True,output_formats=('3MF',))

    def test_project_and_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); result=export_batch(root,allocate(None,3),self.settings())
            batch=Path(result.folder); project=batch/'3MF/BATCH.3mf'
            with zipfile.ZipFile(project) as z:
                model=ET.fromstring(z.read('3D/3dmodel.model'))
                config=ET.fromstring(z.read('Metadata/model_settings.config'))
                ranges=ET.fromstring(z.read('Metadata/layer_config_ranges.xml'))
                profile=json.loads(z.read('Metadata/project_settings.config'))
            self.assertEqual(len(model.findall('{*}build/{*}item')),3)
            self.assertEqual([p.find('metadata[@key="plater_name"]').get('value') for p in config.findall('plate')],['PLATE_0001','PLATE_0002','PLATE_0003'])
            self.assertEqual([p.get('id') for p in ranges],['1','2','3'])
            self.assertEqual(profile['wipe_tower_x'],['42']*3)
            self.assertEqual(profile['wipe_tower_y'],['15']*3)
            ids={o.get('id') for o in model.findall('{*}resources/{*}object')}
            self.assertEqual(len(ids),9)
            for item in model.findall('{*}build/{*}item'):self.assertIn(item.get('objectid'),ids)
            for obj in config.findall('object'):
                self.assertEqual([p.find('metadata[@key="extruder"]').get('value') for p in obj.findall('part')],['1','2'])
            # The common project alone must reserve all its TAGs.
            (root/REGISTRY).unlink()
            for p in (batch/'3MF').glob('PLATE_*.3mf'):p.unlink()
            self.assertEqual(issued_tags(root),{1,2,3})
            release_issued_tags(root,[2]);self.assertEqual(issued_tags(root),{1,3})

    def test_disabled_and_limit(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with self.assertRaises(UserError):export_batch(root,allocate(None,37),self.settings())
            self.assertEqual(list(root.iterdir()),[])
            r=export_batch(root,allocate(None,1),replace(self.settings(),batch_project=False))
            self.assertFalse((Path(r.folder)/'3MF/BATCH.3mf').exists())

    @unittest.skipUnless(BAMBU.is_file(),'Bambu CLI not installed')
    def test_native_three_plates(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);r=export_batch(root,allocate(None,3),self.settings())
            project=Path(r.folder)/'3MF/BATCH.3mf'
            result=subprocess.run([str(BAMBU),'--slice','0','--outputdir',td,'--export-3mf','sliced.3mf',str(project)],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=180)
            stats=json.loads((root/'result.json').read_text())
            self.assertEqual(result.returncode,0,stats)
            self.assertEqual([p['id'] for p in stats['sliced_plates']],[1,2,3])
            for index,p in enumerate(stats['sliced_plates'],1):
                self.assertEqual(len(p['objects']),1)
                self.assertEqual(p['objects'][0]['name'],f'PLATE_{index:04d}')
                self.assertFalse(p['warning_message'])
            with zipfile.ZipFile(root/'sliced.3mf') as z:
                profile=json.loads(z.read('Metadata/project_settings.config'))
                self.assertEqual(profile['wipe_tower_y'],['15']*3)
                self.assertEqual(len([n for n in z.namelist() if n.endswith('.gcode')]),3)

if __name__=='__main__':unittest.main()
