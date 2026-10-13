import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import json
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
import numpy as np
import trimesh
import zxingcpp
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from agv_core import (LabelSettings, UserError, CONTAINER_DIR, allocate, export_batch,
    issued_tags, save_manual_tags, read_map, payloads, release_issued_tags, REGISTRY)
from agv_mount import mount_mesh, mount_profile
from agv_plates import capacity, layout, validate_layout
from agv_3d import CORE
from app_state import SettingsStore
from main import MainWindow
from test_step import (STEPCAFControl_Reader, IFSelect_RetDone, TDocStd_Document,
    TCollection_ExtendedString, XCAFDoc_DocumentTool, TDF_LabelSequence, TDF_Label,
    label_name, BRepCheck_Analyzer, BRepGProp, GProp_GProps, top_projection,
    Quantity_Color, XCAFDoc_ColorGen, XCAFDoc_ColorSurf)


def read_parts(path):
    reader=STEPCAFControl_Reader(); reader.SetColorMode(True); reader.SetNameMode(True)
    assert reader.ReadFile(str(path))==IFSelect_RetDone
    document=TDocStd_Document(TCollection_ExtendedString('XmlXCAF')); assert reader.Transfer(document)
    tool=XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    colors=XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    roots=TDF_LabelSequence(); tool.GetFreeShapes(roots)
    parts=TDF_LabelSequence(); tool.GetComponents_s(roots.Value(1),parts)
    result={}
    for i in range(1,parts.Length()+1):
        component=parts.Value(i); label=TDF_Label(); assert tool.GetReferredShape_s(component,label)
        shape=tool.GetShape_s(component); assert BRepCheck_Analyzer(shape).IsValid()
        volume=GProp_GProps(); BRepGProp.VolumeProperties_s(shape,volume)
        color=Quantity_Color(); direct=(colors.GetColor_s(label,XCAFDoc_ColorGen,color) or colors.GetColor_s(label,XCAFDoc_ColorSurf,color))
        result[label_name(label)]={'shape':shape,'volume':volume.Mass(),'color':(color.Red(),color.Green(),color.Blue()) if direct else None}
    return result


def check_container_files(folder,tag,s):
    scene=trimesh.load_scene(folder/'3MF'/f'TAG_{tag:08d}.3mf')
    names={'BLACK_BASE','WHITE_PATTERN','MOUNT'} | ({'BLACK_FILL'} if s.fill_voids else set())
    assert set(scene.geometry)==names
    total=s.base_thickness+s.white_thickness+10+s.mount_height
    assert np.allclose(scene.bounds,[[0,0,0],[100,100,total]])
    for name,mesh in scene.geometry.items():
        assert mesh.is_watertight and mesh.is_winding_consistent
        suffix={'BLACK_BASE':'BLACK','WHITE_PATTERN':'WHITE','BLACK_FILL':'FILL','MOUNT':'MOUNT'}[name]
        stl=trimesh.load_mesh(folder/'STL'/f'TAG_{tag:08d}_{suffix}.stl')
        assert stl.is_watertight and np.allclose(stl.bounds,mesh.bounds)
        assert np.isclose(stl.volume,mesh.volume,rtol=1e-5)
    assert np.isclose(scene.geometry['MOUNT'].volume,100000+800*s.mount_height)
    image=Image.new('RGB',(1040,1040),'#8894a4'); draw=ImageDraw.Draw(image)
    for name,color,z in [('BLACK_BASE','black',s.white_thickness),('WHITE_PATTERN','white',0)]+([('BLACK_FILL','black',0)] if s.fill_voids else []):
        mesh=scene.geometry[name]
        for tri in mesh.triangles[np.all(np.isclose(mesh.triangles[:,:,2],z),axis=1)]:
            draw.polygon([(20+x*10,20+y*10) for x,y,_ in tri],fill=color)
    assert {c.text for c in zxingcpp.read_barcodes(image)}==set(payloads(tag))
    with zipfile.ZipFile(folder/'3MF'/f'TAG_{tag:08d}.3mf') as z:
        root=ET.fromstring(z.read('3D/3dmodel.model'))
        objects=root.findall(f'{{{CORE}}}resources/{{{CORE}}}object')
        assert next(o for o in objects if o.get('name')=='MOUNT').get('pindex')=='2'
    parts=read_parts(folder/'STEP'/f'TAG_{tag:08d}.step')
    assert set(parts)==names and np.isclose(parts['MOUNT']['volume'],100000+800*s.mount_height)
    assert np.allclose(parts['MOUNT']['color'],(.95,.45,.12))
    top=top_projection(parts['MOUNT']['shape'],total)
    assert np.isclose(top.area,800)
    ribs=sorted(top.geoms,key=lambda p:p.bounds[1])
    assert len(ribs)==2 and np.isclose(ribs[1].bounds[1]-ribs[0].bounds[3],s.mount_gap)
    return {'tag':tag,'height':total,'gap':s.mount_gap,'decoded_codes':16,'mount_volume':parts['MOUNT']['volume']}


class ContainerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])

    def test_mount_profile_dimensions_and_watertight_at_limits(self):
        for gap,height in ((40,50),(.1,.1),(92,500),(25,35)):
            s=LabelSettings(container_mode=True,mount_gap=gap,mount_height=height); s.validate()
            mesh=mount_mesh(s); t=trimesh.Trimesh(mesh.vertices,mesh.faces,process=False)
            self.assertTrue(t.is_watertight); self.assertTrue(t.is_winding_consistent)
            self.assertTrue(np.allclose(t.bounds,[[0,0,1.2],[100,100,11.2+height]]))
            self.assertAlmostEqual(t.volume,100000+800*height,places=4)
        for s in (LabelSettings(container_mode=True,mount_gap=93),LabelSettings(container_mode=True,mount_height=0),
                  LabelSettings(container_mode=True,mount_height=float('nan')),LabelSettings(output_formats=())):
            with self.assertRaises(UserError): s.validate()

    def test_independent_accounting_and_manual_ids_without_map(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); normal=LabelSettings(export_3d=False)
            export_batch(root,allocate(None,1),normal)
            save_manual_tags(root,{2}); save_manual_tags(root/CONTAINER_DIR,{3})
            path=root/'map.jtd'; path.write_text('[{"Type":4096,"IdN":"1"}]'); info=read_map(path); path.unlink()
            s=replace(normal,container_mode=True)
            result=export_batch(root,allocate(None,1),s,info)
            self.assertEqual(Path(result.folder).parent,root/CONTAINER_DIR)
            self.assertEqual(issued_tags(root),{1,2}); self.assertEqual(issued_tags(root/CONTAINER_DIR),{1,3})
            release_issued_tags(root/CONTAINER_DIR,{1})
            self.assertEqual(issued_tags(root),{1,2}); self.assertEqual(issued_tags(root/CONTAINER_DIR),{3})
            self.assertEqual(allocate(None,1,reserved=issued_tags(root/CONTAINER_DIR)).tags,(1,))

    def test_ui_scope_numbers_formats_and_restart(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); store=SettingsStore(root/'settings.json')
            w=MainWindow(store=store); w.output.setText(str(root/'out')); w.count.setValue(2); w.start.setValue(100); w.refresh()
            w.manual.setPlainText('101'); w.refresh(); self.assertEqual(w.plan.tags,(100,102))
            w.container_mode.setChecked(True); w.count.setValue(2); w.manual.setPlainText('2'); w.mount_gap.setValue(25); w.mount_height.setValue(35)
            for name,c in w.format_checks.items(): c.setChecked(name=='STL')
            w.refresh(); self.assertEqual(w.plan.tags,(1,3)); self.assertTrue(w.settings().print_face_down)
            self.assertEqual(w.settings().formats,('STL',)); w.close()
            w=MainWindow(store=store); self.assertEqual(w.plan.tags,(1,3)); self.assertEqual(w.mount_height.value(),35)
            self.assertEqual(w.settings().formats,('STL',)); w.container_mode.setChecked(False); w.refresh()
            self.assertEqual(w.plan.tags,(100,102)); self.assertFalse(w.face_down.isChecked()); w.close()

    def test_plate_uses_mount_footprint(self):
        s=LabelSettings(container_mode=True,plate_layout=True,bed_width=200,bed_depth=110)
        self.assertEqual(capacity(s),(1,1))
        plates=layout([1,2],s); self.assertEqual(len(plates),2); validate_layout(plates,[1,2],s)

    def test_roundtrip_custom_height_gap_fill_and_plate(self):
        s=LabelSettings(container_mode=True,mount_gap=25,mount_height=35,fill_voids=True,plate_layout=True)
        with tempfile.TemporaryDirectory() as td:
            result=export_batch(td,allocate(None,1,start=519),s)
            folder=Path(result.folder); report=check_container_files(folder,519,s)
            self.assertEqual(report['decoded_codes'],16)
            plate=trimesh.load_scene(folder/'3MF/PLATE_0001.3mf')
            self.assertEqual(set(plate.geometry),{'BLACK_BASE','WHITE_PATTERN','BLACK_FILL','MOUNT'})
            self.assertTrue(np.allclose(plate.bounds,[[60,60,0],[160,160,46.2]]))
            parts=read_parts(folder/'STEP/PLATE_0001.step')
            self.assertAlmostEqual(parts['MOUNT']['volume'],128000,places=3)

    def test_each_selected_format_only_and_manifest_matches(self):
        for kind in ('DXF','STEP','3MF','STL'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                s=LabelSettings(container_mode=True,output_formats=(kind,))
                result=export_batch(td,allocate(None,1),s)
                folder=Path(result.folder)
                self.assertEqual({p.name for p in folder.iterdir() if p.is_dir()},{kind})
                m=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
                self.assertEqual(m['selected_formats'],[kind])
                for filename in m['tags'][0]['print_files']: self.assertTrue((folder/filename).is_file())
                self.assertEqual(issued_tags(Path(td)/CONTAINER_DIR,False),{1})


if __name__=='__main__': unittest.main(verbosity=2)
