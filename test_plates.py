import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace

import numpy as np
import trimesh
import zxingcpp
from PIL import Image, ImageDraw
from shapely.geometry import box

from agv_core import LabelSettings, UserError, allocate, export_batch, issued_tags, payloads
from agv_plates import layout, capacity, plate_shapes
from test_step import check_step


def check_plate(folder, number, placements, settings):
    stem=f'PLATE_{number:04d}'
    scene=trimesh.load_scene(folder/'3MF'/(stem+'.3mf'))
    shapes=plate_shapes(placements,settings)
    expected_names=['BLACK_BASE','WHITE_PATTERN']
    assert set(scene.geometry)==set(expected_names)
    scale=8; image=Image.new('RGB',(round(settings.bed_width*scale)+40,round(settings.bed_depth*scale)+40),'#8894a4')
    draw=ImageDraw.Draw(image)
    for i,(name,suffix) in enumerate(zip(expected_names,('BLACK','WHITE','FILL'))):
        mesh=scene.geometry[name]
        stl=trimesh.load_mesh(folder/'STL'/(stem+'_'+suffix+'.stl'))
        assert mesh.is_watertight and mesh.is_winding_consistent and stl.is_watertight
        assert np.allclose(mesh.bounds,stl.bounds,atol=1e-5)
        x0,y0,x1,y1=shapes[i].bounds
        z0=(settings.white_thickness if i==0 else 0) if settings.face_down else (0 if i==0 else settings.base_thickness)
        z1=z0+(settings.base_thickness if i==0 else settings.white_thickness)
        expected_volume=shapes[i].area*(z1-z0)
        if i==0 and settings.fill_voids:
            expected_volume+=shapes[0].difference(shapes[1]).area*settings.white_thickness
            z0=0; z1=settings.base_thickness+settings.white_thickness
        assert np.allclose(mesh.bounds,[[x0,y0,z0],[x1,y1,z1]])
        assert np.isclose(mesh.volume,expected_volume,rtol=1e-7)
        cap=z0 if settings.face_down else z1
        triangles=mesh.triangles[np.all(np.isclose(mesh.triangles[:,:,2],cap),axis=1)]
        for tri in triangles:
            draw.polygon([(20+x*scale,20+(y if settings.face_down else settings.bed_depth-y)*scale) for x,y,_ in tri], fill='white' if i==1 else 'black')
    decoded=zxingcpp.read_barcodes(image,formats=zxingcpp.BarcodeFormat.DataMatrix)
    assert {c.text for c in decoded}=={value for p in placements for value in payloads(p.tag)}
    step=check_step(folder/'STEP'/(stem+'.step'),0,settings,expected_shapes=shapes,title=stem)
    return {'tags':[p.tag for p in placements],'decoded_codes':len(decoded),'step':step}


class PlateTests(unittest.TestCase):
    def test_requested_quantity_splits_batch_and_respects_bed(self):
        s=LabelSettings(plate_layout=True,tags_per_plate=3)
        plates=layout(range(10),s)
        self.assertEqual([len(p) for p in plates],[3,3,3,1])
        self.assertEqual([p.tag for plate in plates for p in plate],list(range(10)))
        for plate in plates:
            for p in plate:
                self.assertGreaterEqual(p.x,s.bed_margin)
                self.assertGreaterEqual(p.y,s.bed_margin)
                self.assertLessEqual(p.x+s.size,s.bed_width-s.bed_margin)
                self.assertLessEqual(p.y+s.size,s.bed_depth-s.bed_margin)
        for value in (-1,1.5,True,5,5001):
            with self.assertRaises(UserError): replace(s,tags_per_plate=value).validate()
        self.assertEqual([len(p) for p in layout(range(10),replace(s,tags_per_plate=0))],[4,4,2])

    def test_grid_bounds_spacing_and_all_tags_once(self):
        s=LabelSettings(plate_layout=True)
        self.assertEqual(capacity(s),(2,2))
        plates=layout(range(1,11),s)
        self.assertEqual([len(p) for p in plates],[4,4,2])
        self.assertEqual([p.tag for plate in plates for p in plate],list(range(1,11)))
        for plate in plates:
            shapes=[box(p.x,p.y,p.x+s.size,p.y+s.size) for p in plate]
            for shape in shapes:
                self.assertTrue(box(s.bed_margin,s.bed_margin,s.bed_width-s.bed_margin,s.bed_depth-s.bed_margin).covers(shape))
            for i,shape in enumerate(shapes):
                for other in shapes[i+1:]: self.assertGreaterEqual(shape.distance(other),s.bed_gap-1e-8)

    def test_exact_fit_and_rectangular_bed(self):
        s=LabelSettings(plate_layout=True,bed_width=189,bed_depth=97)
        self.assertEqual(capacity(s),(2,1)); self.assertEqual([len(p) for p in layout(range(5),s)],[2,2,1])
        self.assertAlmostEqual(layout([1],s)[0][0].x,51)
        with self.assertRaises(UserError): replace(s,bed_width=96.99).validate()

    def test_invalid_bed_is_ignored_only_when_mode_off(self):
        for s in (LabelSettings(plate_layout=True,bed_width=float('nan')),
                  LabelSettings(plate_layout=True,bed_margin=120),
                  LabelSettings(plate_layout=True,bed_gap=0),
                  LabelSettings(plate_layout=True,export_3d=False)):
            with self.assertRaises(UserError): s.validate()
        LabelSettings(plate_layout=False,bed_width=20).validate()

    def test_export_individual_files_and_filled_plate_readback(self):
        s=LabelSettings(plate_layout=True,fill_voids=True,bed_width=200,bed_depth=100)
        with tempfile.TemporaryDirectory() as td:
            result=export_batch(td,allocate(None,2,start=519),s,None)
            folder=Path(result.folder)
            for kind in ('DXF','STEP','3MF'):
                self.assertEqual(len(list((folder/kind).glob('TAG_*'))),2)
            report=check_plate(folder,1,layout(result.tags,s)[0],s)
            self.assertEqual(report['decoded_codes'],32)
            manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(len(manifest['plates']),1)
            self.assertEqual([p['tag'] for p in manifest['plates'][0]['placements']],[519,520])
            self.assertTrue(all((folder/f).is_file() for f in manifest['plates'][0]['files']))
            self.assertEqual(issued_tags(td),{519,520})

    def test_cancel_during_plate_stage_rolls_back_all_files(self):
        with tempfile.TemporaryDirectory() as td:
            def cancel(done,total,tag):
                if total>1: raise UserError('cancel plate')
            with self.assertRaises(UserError):
                export_batch(td,allocate(None,1),LabelSettings(plate_layout=True),None,cancel)
            self.assertFalse(list(Path(td).glob('Метки_*')))
            self.assertFalse(list(Path(td).glob('.AGV_pending_*')))
            self.assertFalse(issued_tags(td))


if __name__=='__main__': unittest.main(verbosity=2)
