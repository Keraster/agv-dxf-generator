import json
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import trimesh
import zxingcpp

from agv_core import LabelSettings, allocate, export_batch, issued_tags, payloads
from agv_3d import CORE, print_shapes
from test_3d import check_saved_parts
from test_step import check_step
from test_core import rasterize_dxf


class FillTests(unittest.TestCase):
    def test_filled_batch_round_trip(self):
        settings = LabelSettings(fill_voids=True)
        with tempfile.TemporaryDirectory() as td:
            result = export_batch(td, allocate(None, 1, start=519), settings, None)
            folder = Path(result.folder)
            check_saved_parts(folder, 519, settings)
            check_step(folder/'STEP/TAG_00000519.step', 519, settings)
            scene = trimesh.load_scene(folder/'3MF/TAG_00000519.3mf')
            base, white = print_shapes(519, settings)
            fill = base.difference(white)
            self.assertLess(white.intersection(fill).area, 1e-8)
            self.assertLess(white.union(fill).symmetric_difference(base).area, 1e-8)
            self.assertAlmostEqual(sum(m.volume for m in scene.geometry.values()), base.area*1.2, places=5)
            self.assertTrue(np.allclose(scene.geometry['BLACK_BASE'].bounds[:,2], [0,1.2]))
            codes = zxingcpp.read_barcodes(rasterize_dxf(folder/'DXF/TAG_00000519.dxf'))
            self.assertEqual({c.text for c in codes}, set(payloads(519)))
            with zipfile.ZipFile(folder/'3MF/TAG_00000519.3mf') as z:
                model = ET.fromstring(z.read('3D/3dmodel.model'))
            ns = {'m': CORE}
            objects = model.findall('m:resources/m:object', ns)
            self.assertEqual([o.get('name') for o in objects[:2]], ['BLACK_BASE','WHITE_PATTERN'])
            self.assertEqual([o.get('pindex') for o in objects[:2]], ['0','1'])
            self.assertEqual([c.get('objectid') for c in objects[2].findall('m:components/m:component',ns)], ['2','3'])
            manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual([l['name'] for l in manifest['layers']], ['0','WHITE_PATTERN'])
            self.assertNotIn('STL_FILL', manifest['formats'])
            self.assertFalse(list(folder.rglob('*_FILL.stl')))
            self.assertTrue(all((folder/f).is_file() for f in manifest['tags'][0]['print_files']))

    def test_fill_stl_reserves_tag(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td)/'TAG_00000519_FILL.stl').touch()
            self.assertIn(519, issued_tags(td))


if __name__ == '__main__':
    unittest.main(verbosity=2)
