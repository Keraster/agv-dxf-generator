"""Independent read-back with trimesh, including barcode decoding from mesh faces."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import trimesh
import zxingcpp

from agv_core import LabelSettings, UserError, payloads
from agv_3d import CORE, export_print_files, print_shapes


def mesh_image(scene, settings, scale=10):
    image = Image.new('RGB', (round(settings.size*scale)+40,)*2, '#8894a4')
    draw = ImageDraw.Draw(image)
    for name, color, z in (("BLACK_BASE", "black", settings.white_thickness if settings.face_down else settings.base_thickness),
                           ("WHITE_PATTERN", "white", 0 if settings.face_down else settings.base_thickness+settings.white_thickness)):
        mesh = scene.geometry[name]
        for tri in mesh.triangles[np.all(np.isclose(mesh.triangles[:, :, 2], z), axis=1)]:
            draw.polygon([(20+x*scale, 20+(y if settings.face_down else settings.size-y)*scale) for x, y, _ in tri], fill=color)
    if settings.fill_voids:
        mesh=scene.geometry["BLACK_BASE"]
        z=0 if settings.face_down else settings.base_thickness+settings.white_thickness
        for tri in mesh.triangles[np.all(np.isclose(mesh.triangles[:, :, 2], z), axis=1)]:
            draw.polygon([(20+x*scale, 20+(y if settings.face_down else settings.size-y)*scale) for x,y,_ in tri], fill="black")
    return image


def check_saved_parts(folder, tag, settings):
    stem=f'TAG_{tag:08d}'
    folder=Path(folder)
    mesh_folder=folder/'3MF' if (folder/'3MF').is_dir() else folder
    stl_folder=folder/'STL' if (folder/'STL').is_dir() else folder
    scene=trimesh.load_scene(mesh_folder/(stem+'.3mf'))
    assert set(scene.geometry)=={'BLACK_BASE','WHITE_PATTERN'}
    offset=np.array([150-settings.size/2,160-settings.size/2,0])
    assert np.allclose(scene.bounds-offset, [[0,0,0],[settings.size,settings.size,settings.base_thickness+settings.white_thickness]])
    shapes=print_shapes(tag,settings)
    parts=[('BLACK_BASE','BLACK'),('WHITE_PATTERN','WHITE')]
    reports=[]
    for index,(name,suffix) in enumerate(parts):
        solid=scene.geometry[name]
        stl=trimesh.load_mesh(stl_folder/(stem+'_'+suffix+'.stl'))
        for mesh in (solid,stl):
            assert mesh.is_watertight and mesh.is_winding_consistent and mesh.is_volume
            assert np.all(mesh.area_faces>0)
        assert np.allclose(solid.bounds,stl.bounds,atol=1e-5)
        thickness=(settings.base_thickness,settings.white_thickness,settings.white_thickness)[index]
        expected_volume=shapes[index].area*thickness
        if index==0 and settings.fill_voids:
            expected_volume+=shapes[0].difference(shapes[1]).area*settings.white_thickness
            assert len(solid.split())==1
        assert np.isclose(solid.volume, expected_volume,rtol=1e-7)
        assert np.isclose(solid.volume, stl.volume,rtol=1e-5)
        reports.append({'part':name,'triangles':len(solid.faces),'volume_mm3':solid.volume,'closed':True})
    codes=zxingcpp.read_barcodes(mesh_image(scene,settings))
    ordered=sorted(codes,key=lambda b:(round(b.position.top_left.y/(settings.pitch*10)),b.position.top_left.x))
    assert [b.text for b in ordered]==list(payloads(tag)),[b.text for b in ordered]
    return {'tag':tag,'parts':reports,'decoded_codes':len(codes)}


class PrintTests(unittest.TestCase):
    def test_three_formats_round_trip_closed_meshes_and_all_codes(self):
        with tempfile.TemporaryDirectory() as td:
            for tag in (0,2,519,99999999):
                with self.subTest(tag=tag):
                    export_print_files(Path(td),tag,LabelSettings())
                    report=check_saved_parts(td,tag,LabelSettings())
                    self.assertEqual(report['decoded_codes'],16)

    def test_custom_dimensions_and_thickness(self):
        settings=LabelSettings(size=120,code_size=18,pitch=24,corner_radius=8,
                               base_thickness=.8,white_thickness=.6,frame=True,fill=False)
        with tempfile.TemporaryDirectory() as td:
            export_print_files(Path(td),519,settings)
            check_saved_parts(td,519,settings)

    def test_3mf_colors_and_one_assembled_build_item(self):
        with tempfile.TemporaryDirectory() as td:
            export_print_files(Path(td),519,LabelSettings())
            with zipfile.ZipFile(Path(td)/'TAG_00000519.3mf') as z:
                self.assertIsNone(z.testzip())
                root=ET.fromstring(z.read('3D/3dmodel.model'))
                rels=ET.fromstring(z.read('_rels/.rels'))
                self.assertEqual(rels[0].get('Target'),'/3D/3dmodel.model')
            ns={'m':CORE}
            self.assertEqual(root.get('unit'),'millimeter')
            materials=root.findall('m:resources/m:basematerials/m:base',ns)
            self.assertEqual([m.get('displaycolor') for m in materials],['#000000FF','#FFFFFFFF'])
            objects=root.findall('m:resources/m:object',ns)
            self.assertEqual([(o.get('pid'),o.get('pindex')) for o in objects[:2]],[('1','0'),('1','1')])
            parts=objects[2].findall('m:components/m:component',ns)
            self.assertEqual([p.get('objectid') for p in parts],['2','3'])
            build=root.findall('m:build/m:item',ns)
            self.assertEqual(len(build),1)
            self.assertEqual(build[0].get('objectid'),'4')

    def test_invalid_radius_or_thickness_cannot_export(self):
        for settings in (LabelSettings(corner_radius=-1),LabelSettings(corner_radius=44),
                         LabelSettings(corner_radius=35),LabelSettings(base_thickness=0),
                         LabelSettings(white_thickness=float('nan'))):
            with self.assertRaises(UserError):settings.validate()


if __name__=='__main__':unittest.main(verbosity=2)
