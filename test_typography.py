import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile,unittest
from pathlib import Path
from dataclasses import replace
from shapely.geometry import Polygon,box
import zxingcpp
from agv_core import LabelSettings,layer_geometry,create_dxf,payloads,UserError,caption_shape,outline
from agv_3d import create_meshes,export_print_files
from test_3d import check_saved_parts
from test_step import check_step
from test_core import rasterize_dxf
from main import MainWindow
from app_state import SettingsStore
from PySide6.QtWidgets import QApplication

class TypographyTests(unittest.TestCase):
 def test_caption_has_open_white_channels_and_keeps_quiet_zone(self):
  for tag in (0,101,519,11111111,88888888,99999999):
   for stroke in (0,.05,.3):
    with self.subTest(tag=tag,stroke=stroke):
     shape=caption_shape(tag,87,6,stroke)
     glyphs=sorted(shape.geoms,key=lambda g:g.bounds[0])
     self.assertEqual(len(glyphs),11)  # TAG and exactly eight digits
     self.assertTrue(outline(87,6).covers(shape))
     self.assertGreater(shape.bounds[1],82.25)  # matrix top + one-module quiet zone
     self.assertGreaterEqual(shape.bounds[0],46.5-stroke/2-1e-6)
     self.assertTrue(all(b.bounds[0]-a.bounds[2]>=.45-1e-6 for a,b in zip(glyphs,glyphs[1:])))
     if tag==0:
      self.assertTrue(all(len(g.interiors)==1 for g in glyphs[3:]))
     if tag==88888888:
      self.assertTrue(all(len(g.interiors)==2 for g in glyphs[3:]))
 def test_filled_positive_arrowheads_and_independent_strokes(self):
  s=LabelSettings();base,white=layer_geometry(519,s);black=base.difference(white)
  for tri in (Polygon([(83,41.75),(85.5,43.5),(83,45.25)]),Polygon([(41.75,83),(43.5,85.5),(45.25,83)])):
   self.assertLess(tri.difference(black).area,1e-8)
  for field,region in [('tag_stroke',box(50,82,82,86)),('xy_stroke',box(39,82,42,86))]:
   thick=base.difference(layer_geometry(519,replace(s,**{field:.3}))[1]);thin=base.difference(layer_geometry(519,replace(s,**{field:-.05}))[1])
   self.assertGreater(thick.intersection(region).area,black.intersection(region).area)
   self.assertLess(thin.intersection(region).area,black.intersection(region).area)
  for width in (.1,.8):
   black=base.difference(layer_geometry(519,replace(s,axis_width=width))[1])
   self.assertAlmostEqual(black.intersection(box(42,47,45,49)).area,2*width,places=6)
 def test_extremes_decode_and_meshes_are_closed(self):
  with tempfile.TemporaryDirectory() as td:
   for value,width in ((-.05,.1),(.3,.8)):
    for container in (False,True):
     s=LabelSettings(tag_stroke=value,xy_stroke=value,axis_width=width,container_mode=container,container_no_base=container,fill_voids=True)
     path=Path(td)/'label.dxf';create_dxf(519,s).saveas(path)
     self.assertEqual({c.text for c in zxingcpp.read_barcodes(rasterize_dxf(path,size=s.footprint))},set(payloads(519)))
     for mesh in create_meshes(519,s):mesh.validate()
 def test_custom_step_and_3mf_roundtrip(self):
  s=LabelSettings(tag_stroke=.2,xy_stroke=.15,axis_width=.4,fill_voids=True,face_down=True)
  with tempfile.TemporaryDirectory() as td:
   export_print_files(Path(td),519,s,grouped=True);check_saved_parts(td,519,s);check_step(Path(td)/'STEP/TAG_00000519.step',519,s)
 def test_ui_restart_reset_and_validation(self):
  app=QApplication.instance() or QApplication([])
  with tempfile.TemporaryDirectory() as td:
   store=SettingsStore(Path(td)/'settings.json');w=MainWindow(store=store);w.tag_stroke.setValue(.2);w.xy_stroke.setValue(-.03);w.axis_width.setValue(.4);w.refresh();w.close()
   w=MainWindow(store=store);self.assertEqual(w.settings().tag_stroke,.2);self.assertEqual(w.settings().xy_stroke,-.03);self.assertEqual(w.settings().axis_width,.4)
   w.reset_defaults();self.assertEqual(w.settings().tag_stroke,0);self.assertEqual(w.settings().xy_stroke,0);self.assertEqual(w.settings().axis_width,.2);w.close()
  for kwargs in ({'axis_width':0},{'tag_stroke':float('nan')},{'xy_stroke':.31}):
   with self.assertRaises(UserError):LabelSettings(**kwargs).validate()

if __name__=='__main__':unittest.main()
