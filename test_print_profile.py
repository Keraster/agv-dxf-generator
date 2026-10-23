"""Read-back and real Bambu CLI slicing of the exported project."""
import json
import os
import re
import subprocess
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import replace
from shapely.geometry import LineString, box
from shapely.ops import unary_union
from agv_core import LabelSettings, payloads
import zxingcpp
from test_toolpath_helpers import first_layer_image
from agv_3d import export_print_files, FAST_BACKING_OPTIONS
from agv_plates import export_plate, layout

BAMBU = Path(os.environ.get('ProgramFiles', 'C:/Program Files'))/'Bambu Studio/bambu-studio.exe'

class ProfileTests(unittest.TestCase):
    def test_plate_keeps_reachable_nozzles_without_moving_tags(self):
        s=LabelSettings(container_mode=True,container_no_base=True,plate_layout=True,output_formats=('3MF',))
        placements=layout([519,520,521],s)[0]
        with tempfile.TemporaryDirectory() as td:
            for shift,expected in ((0,'Auto For Flush'),(25,'Manual')):
                export_plate(Path(td),1,[replace(p,x=p.x+shift) for p in placements],s)
                with zipfile.ZipFile(Path(td)/'3MF/PLATE_0001.3mf') as z:
                    config=ET.fromstring(z.read('Metadata/model_settings.config'))
                    plate={m.get('key'):m.get('value') for m in config.findall('plate/metadata')}
                    self.assertEqual(plate['filament_map_mode'],expected)
                    model=ET.fromstring(z.read('3D/3dmodel.model'))
                    self.assertNotIn('transform',model.find('{*}build/{*}item').attrib)

    def test_project_materials_and_quality(self):
        with tempfile.TemporaryDirectory() as td:
            for container in (False, True):
                export_print_files(Path(td),519,LabelSettings(container_mode=container,container_no_base=container,output_formats=('3MF',)))
                with zipfile.ZipFile(Path(td)/'TAG_00000519.3mf') as z:
                    profile=json.loads(z.read('Metadata/project_settings.config'))
                    config=ET.fromstring(z.read('Metadata/model_settings.config'))
                    self.assertEqual(profile['wall_generator'],'arachne')
                    self.assertEqual(profile['reduce_crossing_wall'],'1')
                    self.assertEqual(profile['max_travel_detour_distance'],'50%')
                    self.assertEqual(profile['reduce_infill_retraction_mode'],'Disabled')
                    self.assertEqual(profile['filament_map_mode'],'Manual')
                    plate={m.get('key'):m.get('value') for m in config.findall('plate/metadata')}
                    self.assertEqual(plate['filament_map_mode'],'Manual')
                    self.assertEqual(plate['filament_maps'],'1 2 1')
                    self.assertEqual(set(profile['filament_max_volumetric_speed']),{'12'})
                    self.assertEqual(profile['wall_loops'],'3')
                    self.assertEqual(profile['sparse_infill_density'],'15%')
                    self.assertEqual(profile['layer_height'],'0.28')
                    ranges=ET.fromstring(z.read('Metadata/layer_config_ranges.xml'))
                    interval=ranges.find('object/range')
                    self.assertAlmostEqual(float(interval.find('option').text),.16 if container else .1)
                    self.assertAlmostEqual(float(profile['initial_layer_print_height']),.14 if container else .1)
                    self.assertEqual(profile['initial_layer_speed'],'30' if container else '20')
                    self.assertEqual(profile['initial_layer_infill_speed'],'50' if container else '30')
                    self.assertAlmostEqual(float(interval.get('min_z')),0 if container else .9)
                    self.assertAlmostEqual(float(interval.get('max_z')),.3 if container else 1.2)
                    self.assertEqual(profile['printer_settings_id'],'Bambu Lab H2D Pro 0.4 nozzle')
                    self.assertFalse(any('password' in k or 'api_key' in k for k in profile))
                    parts=[{m.get('key'):m.get('value') for m in p} for p in config.findall('object/part')]
                    self.assertEqual([p['extruder'] for p in parts],['1','2','3'] if container else ['1','2'])
                    self.assertTrue(all(p['sparse_infill_density']=='100%' for p in parts[:2]))
                    for part in parts[:2]:
                        self.assertEqual(set(part['outer_wall_speed'].split(',')),{'80' if container else '40'})
                        self.assertEqual(set(part['inner_wall_speed'].split(',')),{'160' if container else '80'})
                    if container:self.assertNotIn('sparse_infill_density',parts[2])

    def test_face_down_layers_match_colour_thickness(self):
        with tempfile.TemporaryDirectory() as td:
            for thickness,first,layer in ((.1,.1,.1),(.15,.15,.15),(.16,.08,.08),(.2,.12,.08),(.3,.14,.16),(.7,.14,.28)):
                with self.subTest(thickness=thickness):
                    export_print_files(Path(td),101,LabelSettings(face_down=True,fill_voids=True,white_thickness=thickness,output_formats=('3MF',)))
                    with zipfile.ZipFile(Path(td)/'TAG_00000101.3mf') as z:
                        profile=json.loads(z.read('Metadata/project_settings.config'))
                        intervals=ET.fromstring(z.read('Metadata/layer_config_ranges.xml')).findall('object/range')
                        interval=intervals[0]
                    self.assertAlmostEqual(float(profile['initial_layer_print_height']),first)
                    self.assertAlmostEqual(float(interval.find('option').text),layer)
                    colour=[r for r in intervals if float(r.get('min_z'))<thickness-1e-8]
                    self.assertAlmostEqual(float(colour[-1].get('max_z')),thickness)
                    self.assertGreaterEqual(first,.08)
                    self.assertGreaterEqual(layer,.08)
                    self.assertAlmostEqual(first+round((thickness-first)/layer)*layer,thickness)
                    boundary=first+layer if thickness>first+1e-8 else first+.225
                    for r in intervals:
                        fast=r.find('option[@opt_key="outer_wall_line_width"]') is not None
                        self.assertEqual(fast,float(r.get('min_z'))>=boundary-1e-6)
                        if fast:
                            values={o.get('opt_key'):o.text for o in r}
                            for key,value in FAST_BACKING_OPTIONS.items():self.assertEqual(values[key],value)
                            self.assertNotIn('wall_loops',values)
                            self.assertNotIn('sparse_infill_density',values)

    @unittest.skipUnless(BAMBU.is_file(),'Bambu Studio CLI is not installed')
    def test_real_slicing_preserves_thin_axes_and_materials(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            s=LabelSettings(container_mode=True,container_no_base=True,mount_height=5,mount_thickness=3,white_thickness=.3,axis_width=.2,output_formats=('3MF',))
            export_print_files(folder,519,s)
            result=subprocess.run([str(BAMBU),'--slice','1','--outputdir',td,'--export-3mf','sliced.3mf',str(folder/'TAG_00000519.3mf')],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=120)
            self.assertEqual(result.returncode,0,(folder/'result.json').read_text())
            with zipfile.ZipFile(folder/'sliced.3mf') as z:
                profile=json.loads(z.read('Metadata/project_settings.config'))
                self.assertEqual(profile['reduce_crossing_wall'],'1')
                self.assertEqual(profile['max_travel_detour_distance'],'50%')
                self.assertEqual(profile['reduce_infill_retraction_mode'],'Disabled')
                config=ET.fromstring(z.read('Metadata/model_settings.config'))
                parts=[{m.get('key'):m.get('value') for m in p} for p in config.findall('object/part')]
                self.assertEqual([p['name'] for p in parts],['BLACK_PATTERN','WHITE_PATTERN','MOUNT'])
                plate={m.get('key'):m.get('value') for m in config.findall('plate/metadata')}
                self.assertEqual(plate['filament_maps'],'1 2 1')
                self.assertEqual(plate['filament_map_mode'],'Manual')
                self.assertEqual([p['extruder'] for p in parts],['1','2','3'])
                lines=z.read('Metadata/plate_1.gcode').decode().splitlines()
            image,segments=first_layer_image(folder/'plate_1.gcode')
            self.assertEqual({b.text for b in zxingcpp.read_barcodes(image)},set(payloads(519)))
            self.assertEqual({round(feed/60,4) for _,_,_,feed,_ in segments},{30,50})
            x=y=z=0.; tool=-1; width=.42; feature='';paths=[];layer_samples=[]
            for line in lines:
                if line.startswith('; Z_HEIGHT:'):z=float(line.split(':')[1])
                if line.startswith('; LINE_WIDTH:'):width=float(line.split(':')[1])
                if line.startswith('; LAYER_HEIGHT:'):layer_samples.append((z,float(line.split(':')[1])))
                if line.startswith('; FEATURE:'):feature=line.split(':')[1].strip()
                if re.fullmatch(r'T\d+',line):tool=int(line[1:])
                if not re.match(r'G[0123] ',line):continue
                a={k:float(v) for k,v in re.findall(r'([XYE])(-?[\d.]+)',line)}
                nx,ny=a.get('X',x),a.get('Y',y)
                if z==.14 and tool==0 and a.get('E',0)>0 and (nx,ny)!=(x,y) and feature!='Custom':
                    paths.append(LineString([(x,y),(nx,ny)]).buffer(width/2))
                x,y=nx,ny
            self.assertTrue(any(z>.5 and .25<=h<=.280001 for z,h in layer_samples))
            self.assertTrue(all(.08-1e-6<=h<=.280001 for z,h in layer_samples if 0<z<=.3))
            black=unary_union(paths)
            for region in (box(115,159.9,185,160.1),box(149.9,125,150.1,195)):
                self.assertGreater(black.intersection(region).area/region.area,.99)

if __name__=='__main__':unittest.main()
