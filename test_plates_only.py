import tempfile
import unittest
import json
from pathlib import Path
from dataclasses import replace
from agv_core import LabelSettings, allocate, export_batch, issued_tags, release_issued_tags, REGISTRY, UserError


class PlatesOnlyTests(unittest.TestCase):
    def test_export_and_accounting_without_individual_files(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            s=LabelSettings(plate_layout=True,plates_only=True,tags_per_plate=1,
                            output_formats=('DXF','3MF','STL'))
            result=export_batch(root,allocate(None,2),s)
            batch=Path(result.folder)
            self.assertFalse(list(batch.rglob('TAG_*')))
            self.assertFalse((batch/'DXF').exists())
            self.assertEqual(len(list(batch.rglob('PLATE_*.3mf'))),2)
            self.assertEqual(len(list(batch.rglob('PLATE_*.stl'))),4)
            manifest=json.loads((batch/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual([p['placements'][0]['tag'] for p in manifest['plates']],[1,2])
            self.assertEqual(manifest['selected_formats'],['3MF','STL'])
            self.assertEqual(issued_tags(root),{1,2})
            (root/REGISTRY).unlink()  # Reconstruct reservations from completed plates.
            self.assertEqual(issued_tags(root),{1,2})
            release_issued_tags(root,[1]); self.assertEqual(issued_tags(root),{2})
            export_batch(root,allocate(None,1),s)
            self.assertEqual(issued_tags(root),{1,2})

    def test_switch_is_inactive_without_plate_export(self):
        s=LabelSettings(plates_only=True,plate_layout=False,output_formats=('DXF',))
        self.assertFalse(s.only_plates); self.assertEqual(s.formats,('DXF',))
        s.validate()
        with self.assertRaises(UserError): replace(s,plate_layout=True).validate()

if __name__=='__main__': unittest.main()
