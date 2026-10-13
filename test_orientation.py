from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.affinity import scale

from agv_core import LabelSettings
from agv_3d import create_meshes, print_shapes, export_print_files
from agv_plates import layout, export_plate
from test_3d import check_saved_parts
from test_step import check_step
from test_plates import check_plate


class OrientationTests(unittest.TestCase):
    def test_rotation_preserves_volume_and_rotates_pattern_not_only_height(self):
        for filled in (False,True):
            up=LabelSettings(fill_voids=filled); down=replace(up,face_down=True)
            a=create_meshes(519,up); b=create_meshes(519,down)
            for i,(original,rotated) in enumerate(zip(a,b)):
                rotated.validate()
                self.assertAlmostEqual(original.volume,rotated.volume,places=6)
                low,high=((0,1.2) if filled else (.3,1.2)) if i==0 else (0,.3)
                self.assertTrue(np.allclose([rotated.vertices[:,2].min(),rotated.vertices[:,2].max()],[low,high]))
            expected=scale(print_shapes(519,up)[1],xfact=1,yfact=-1,origin=(0,43.5))
            self.assertLess(expected.symmetric_difference(print_shapes(519,down)[1]).area,1e-8)

    def test_face_down_individual_and_plate_files_decode_from_below(self):
        s=LabelSettings(face_down=True,fill_voids=True,plate_layout=True,bed_width=200,bed_depth=100)
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            export_print_files(folder,519,s,grouped=True)
            self.assertEqual(check_saved_parts(folder,519,s)['decoded_codes'],16)
            check_step(folder/'STEP/TAG_00000519.step',519,s)
            placements=layout([519,520],s)[0]
            export_plate(folder,1,placements,s)
            self.assertEqual(check_plate(folder,1,placements,s)['decoded_codes'],32)


if __name__=='__main__': unittest.main(verbosity=2)
