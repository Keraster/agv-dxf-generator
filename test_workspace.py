import json
import tempfile
import unittest
import zipfile
import subprocess
from pathlib import Path
from dataclasses import replace
from agv_core import LabelSettings, UserError
from agv_plates import H2D_PRESET, layout, capacity, validate_layout, export_plate
from test_print_profile import BAMBU


class WorkspaceTests(unittest.TestCase):
    def settings(self, **kwargs):
        return LabelSettings(**H2D_PRESET, plate_layout=True, face_down=True,
                             fill_voids=True, output_formats=('3MF',), **kwargs)

    def test_grid_and_mount_capacity(self):
        s=self.settings()
        self.assertEqual(capacity(s),(3,3))
        plates=layout(range(10),s)
        self.assertEqual([len(p) for p in plates],[9,1])
        self.assertEqual(sorted({p.x+25 for p in plates[0]}),[42.5,131.5,220.5])
        self.assertEqual(sorted({p.y for p in plates[0]}),[53,142,231])
        validate_layout(plates,range(10),s)
        self.assertEqual(capacity(self.settings(container_mode=True)),(2,2))
        bad=[list(p) for p in plates]; bad[0][0]=replace(bad[0][0],y=10)
        with self.assertRaises(UserError): validate_layout(bad,range(10),s)
        # Reject positions that Bambu GUI clamps even though CLI can slice them.
        with self.assertRaises(UserError): layout(range(9),replace(s,tower_y=8))

    def test_bambu_import_clamp_is_identity_for_valid_towers(self):
        # Bambu Studio v02.08.02.61 PartPlate.cpp:
        # set_default_wipe_tower_pos_for_plate(..., keep_existing=True).
        # Shared nozzle rectangle X=25..325, Y=0..320, margin=15.
        s=self.settings()
        for x,y in ((42,15),(80,15),(40,15),(250,272)):
            candidate=replace(s,tower_x=x,tower_y=y)
            candidate.validate_tower(True)
            self.assertEqual(max(40,min(x,310-candidate.tower_width)),x)
            self.assertEqual(max(15,min(y,305-candidate.tower_depth)),y)
        for x,y in ((39,15),(42,8),(251,15),(42,273)):
            with self.subTest(x=x,y=y), self.assertRaises(UserError):
                replace(s,tower_x=x,tower_y=y).validate_tower(True)

    @unittest.skipUnless(BAMBU.is_file(),'Bambu CLI not installed')
    def test_nine_tag_plate_and_tower_slice_without_conflicts(self):
        s=replace(self.settings(),tower_x=80)
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            export_plate(folder,1,layout(range(101,110),s)[0],s)
            source=folder/'3MF/PLATE_0001.3mf'
            result=subprocess.run([str(BAMBU),'--slice','1','--outputdir',td,
                '--export-3mf','sliced.3mf',str(source)],
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=180)
            self.assertEqual(result.returncode,0,(folder/'result.json').read_text())
            with zipfile.ZipFile(folder/'sliced.3mf') as z:
                p=json.loads(z.read('Metadata/project_settings.config'))
                self.assertEqual(p['filament_map_mode'],'Manual')
                self.assertEqual(p['wipe_tower_x'],['80'])
                self.assertEqual(p['wipe_tower_y'],['15'])
                self.assertEqual(p['prime_tower_rib_wall'],'0')
                self.assertEqual(p['prime_tower_width'],'60')
            # Native slicing includes collision checks for the computed tower geometry.
            stats=json.loads((folder/'result.json').read_text())
            self.assertEqual(stats['return_code'],0)

if __name__=='__main__': unittest.main()
