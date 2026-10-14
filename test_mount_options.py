import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile,unittest
from pathlib import Path
from dataclasses import replace
import numpy as np
import trimesh
import zxingcpp
from PIL import Image,ImageDraw
from agv_core import LabelSettings,export_batch,allocate,payloads,UserError
from agv_3d import create_meshes,print_shapes
from test_container import read_parts
from test_step import top_projection
from main import MainWindow
from app_state import SettingsStore
from PySide6.QtWidgets import QApplication

class MountOptionsTests(unittest.TestCase):
 def test_without_base_roundtrip_and_plate(self):
  s=LabelSettings(container_mode=True,container_no_base=True,mount_thickness=2.4,white_thickness=.6,mount_height=12,plate_layout=True)
  with tempfile.TemporaryDirectory() as td:
   folder=Path(export_batch(td,allocate(None,1,start=519),s).folder)
   for stem in ('TAG_00000519','PLATE_0001'):
    scene=trimesh.load_scene(folder/'3MF'/f'{stem}.3mf'); self.assertEqual(set(scene.geometry),{'BLACK_PATTERN','WHITE_PATTERN','MOUNT'})
    self.assertTrue(np.allclose(scene.bounds[:,2],[0,15]))
    for name in ('BLACK_PATTERN','WHITE_PATTERN'):
     self.assertTrue(np.allclose(scene.geometry[name].bounds[:,2],[0,.6]))
     self.assertTrue(scene.geometry[name].is_watertight)
    self.assertTrue(np.allclose(scene.geometry['MOUNT'].bounds[:,2],[.6,15]))
    parts=read_parts(folder/'STEP'/f'{stem}.step'); self.assertEqual(set(parts),set(scene.geometry))
    for name,part in parts.items(): self.assertAlmostEqual(part['volume'],scene.geometry[name].volume,places=4)
   scene=trimesh.load_scene(folder/'3MF/TAG_00000519.3mf')
   image=Image.new('RGB',(1040,1040),'gray');draw=ImageDraw.Draw(image)
   for name,color in [('BLACK_PATTERN','black'),('WHITE_PATTERN','white')]:
    mesh=scene.geometry[name]
    for tri in mesh.triangles[np.all(np.isclose(mesh.triangles[:,:,2],0),axis=1)]:draw.polygon([(20+x*10,20+y*10) for x,y,_ in tri],fill=color)
   self.assertEqual({x.text for x in zxingcpp.read_barcodes(image)},set(payloads(519)))
   self.assertTrue((folder/'STL/TAG_00000519_BLACK.stl').exists())
 def test_all_artwork_filled_and_thickness_follows_white(self):
  from shapely.geometry import Polygon
  from shapely.ops import unary_union
  for container in (False,True):
   for down in (False,True):
    for without in (False,True) if container else (False,):
     s=LabelSettings(container_mode=container,face_down=down,container_no_base=without,fill_voids=True,white_thickness=.45)
     mesh=create_meshes(519,s)[0]; z=0 if s.print_face_down else s.qr_thickness
     triangles=mesh.vertices[mesh.faces]; caps=triangles[np.all(np.isclose(triangles[:,:,2],z),axis=1)]
     projection=unary_union([Polygon(t[:,:2]) for t in caps]); base,white=print_shapes(519,s)
     self.assertLess(projection.symmetric_difference(base.difference(white)).area,1e-6)
     no_labels=print_shapes(519,replace(s,axes=False,caption=False))[1]
     self.assertGreater(no_labels.difference(white).area,20)
     if without:self.assertTrue(np.allclose([mesh.vertices[:,2].min(),mesh.vertices[:,2].max()],[0,.45]))
 def test_ui_persistence_and_normal_mode(self):
  app=QApplication.instance() or QApplication([])
  with tempfile.TemporaryDirectory() as td:
   store=SettingsStore(Path(td)/'settings.json');w=MainWindow(store=store)
   w.container_mode.setChecked(True);w.container_no_base.setChecked(True);w.mount_thickness.setValue(2.4);w.white_thickness.setValue(.6);w.refresh()
   self.assertEqual(w.settings().qr_thickness,.6);self.assertFalse(w.base_thickness.isEnabled());w.close()
   w=MainWindow(store=store);self.assertEqual(w.settings().mount_thickness,2.4);self.assertTrue(w.settings().without_base)
   w.container_mode.setChecked(False);w.refresh();self.assertFalse(w.settings().without_base);self.assertTrue(w.base_thickness.isEnabled());w.close()
 def test_mount_thickness_validation(self):
  for value in (0,float('nan'),101):
   with self.assertRaises(UserError):LabelSettings(container_mode=True,mount_thickness=value).validate()

if __name__=='__main__':unittest.main()
