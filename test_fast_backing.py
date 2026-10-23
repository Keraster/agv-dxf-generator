"""Verify that coarse backing begins after two unchanged physical layers."""
import json
import subprocess
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import zxingcpp
from agv_core import LabelSettings,payloads
from agv_3d import export_print_files,FAST_BACKING_OPTIONS,apply_fast_backing
from test_print_profile import BAMBU
from test_toolpath_helpers import layer_image,read


class FastBackingTests(unittest.TestCase):
    def test_two_layer_object_has_no_fast_range(self):
        obj=ET.fromstring('<object><range min_z="0" max_z="0.3"><option opt_key="layer_height">0.16</option></range></object>')
        before=ET.tostring(obj)
        apply_fast_backing(obj,.14)
        self.assertEqual(ET.tostring(obj),before)

    def test_face_up_keeps_detailed_surface(self):
        with tempfile.TemporaryDirectory() as td:
            export_print_files(Path(td),101,LabelSettings(output_formats=('3MF',)))
            with zipfile.ZipFile(Path(td)/'TAG_00000101.3mf') as z:
                ranges=ET.fromstring(z.read('Metadata/layer_config_ranges.xml'))
                self.assertTrue(all(o.get('opt_key')=='layer_height' for o in ranges.findall('object/range/option')))

    def test_mount_keeps_wall_widths_and_three_walls(self):
        with tempfile.TemporaryDirectory() as td:
            for without_base in (False,True):
                export_print_files(Path(td),101,LabelSettings(container_mode=True,
                    container_no_base=without_base,output_formats=('3MF',)))
                with zipfile.ZipFile(Path(td)/'TAG_00000101.3mf') as z:
                    ranges=ET.fromstring(z.read('Metadata/layer_config_ranges.xml'))
                    profile=json.loads(z.read('Metadata/project_settings.config'))
                bulk=[r for r in ranges.findall('object/range') if float(r.get('min_z'))>=.3-1e-8]
                self.assertTrue(bulk)
                for interval in bulk:
                    options={o.get('opt_key'):o.text for o in interval}
                    self.assertNotIn('outer_wall_line_width',options)
                    self.assertNotIn('inner_wall_line_width',options)
                    self.assertEqual(options['internal_solid_infill_line_width'],'0.60')
                    self.assertNotIn('wall_loops',options)
                    self.assertNotIn('sparse_infill_density',options)
                self.assertEqual(profile['wall_loops'],'3')
                self.assertEqual(profile['sparse_infill_density'],'15%')

    @unittest.skipUnless(BAMBU.is_file(),'Bambu Studio CLI is not installed')
    def test_native_first_two_layers_match_balanced_profile(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);fast=root/'fast';old=root/'balanced';fast.mkdir();old.mkdir()
            export_print_files(fast,519,LabelSettings(face_down=True,fill_voids=True,
                white_thickness=.7,base_thickness=.5,output_formats=('3MF',)))
            source=fast/'TAG_00000519.3mf'
            # Same geometry, layer planes and printer; remove only backing overrides.
            with zipfile.ZipFile(source) as src,zipfile.ZipFile(old/source.name,'w',zipfile.ZIP_DEFLATED) as dst:
                for name in src.namelist():
                    data=src.read(name)
                    if name=='Metadata/layer_config_ranges.xml':
                        ranges=ET.fromstring(data)
                        for interval in ranges.findall('object/range'):
                            for option in list(interval):
                                if option.get('opt_key') in FAST_BACKING_OPTIONS:interval.remove(option)
                        data=ET.tostring(ranges,encoding='utf-8',xml_declaration=True)
                    dst.writestr(name,data)
            for folder in (old,fast):
                with (folder/'slice.log').open('w') as log:
                    result=subprocess.run([str(BAMBU),'--slice','1','--outputdir',str(folder),
                        '--export-3mf','sliced.3mf',str(folder/source.name)],
                        stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=180)
                self.assertEqual(result.returncode,0,(folder/'result.json').read_text())
            for layer in (1,2):
                a,sa=layer_image(old/'plate_1.gcode',layer)
                b,sb=layer_image(fast/'plate_1.gcode',layer)
                self.assertEqual({code.text for code in zxingcpp.read_barcodes(b)},set(payloads(519)))
                self.assertLess(np.mean(np.any(np.asarray(a)!=np.asarray(b),axis=2)),.003)
                # Same first/second layer feed rates and deposited material, allowing
                # tiny nondeterministic path-order differences in Bambu's triangulation.
                self.assertEqual(max(s[3] for s in sa),max(s[3] for s in sb))
                for tool in (0,1):
                    ea=sum(s[4] for s in sa if s[0]==tool)
                    eb=sum(s[4] for s in sb if s[0]==tool)
                    self.assertAlmostEqual(ea,eb,delta=ea*.005)
            segments=read(fast/'plate_1.gcode',3)
            self.assertTrue(any(abs(s[2]-.5)<.002 for s in segments))
            self.assertTrue(any(abs(s[2]-.6)<.002 for s in segments))
            with zipfile.ZipFile(fast/'sliced.3mf') as z:
                profile=json.loads(z.read('Metadata/project_settings.config'))
                self.assertEqual(set(profile['filament_max_volumetric_speed']),{'12'})
                self.assertEqual(profile['wall_loops'],'3')


if __name__=='__main__':unittest.main()
