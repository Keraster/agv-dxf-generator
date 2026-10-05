import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf
from PIL import Image, ImageDraw
import zxingcpp

from agv_core import (MAX_TAG, PREFIXES, LabelSettings, MapInfo, Plan, UserError,
                      allocate, create_dxf, export_batch, issued_tags, matrices,
                      payloads, read_map, vector_rectangles, BLACK_LAYER, WHITE_LAYER)
from agv_core import parse_manual_tags, format_manual_tags, save_manual_tags, read_registry
from shapely.geometry import Polygon, Point
from shapely.ops import unary_union
from ezdxf.lldxf.tagger import ascii_tags_loader


def map_info(tags):
    return MapInfo('', '', 'test', len(tags), frozenset(tags), ())


def rasterize_dxf(file, size=87, scale=8):
    """Composite saved HATCH boundaries, holes and explicit colors in draw order."""
    doc=ezdxf.readfile(file)
    image=Image.new('RGB',(round(size*scale)+40,round(size*scale)+40),'#8894a4')
    order = dict(doc.modelspace().get_redraw_order())
    entities = sorted(doc.modelspace().query('HATCH'), key=lambda e: int(order[e.dxf.handle],16))
    for entity in entities:
        mask=Image.new('L',image.size,0)
        draw=ImageDraw.Draw(mask)
        for boundary in entity.paths:
            points=[(20+x*scale,20+(size-y)*scale) for x,y,_ in boundary.vertices]
            draw.polygon(points,fill=255 if boundary.path_type_flags & 1 else 0)
        image.paste(tuple(entity.rgb), (0,0), mask)
    return image


class ImportTests(unittest.TestCase):
    def test_jtd_uses_idn_of_nodes_only(self):
        data=[{'Type':'4096','Id':'99','IdN':'N1'},
              {'Type':4096,'Id':'1','IdN':'C00000004'},
              {'Type':'256','Id':'2','IdN':'2'},
              {'Type':'1','Id':'3'}]
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'карта.jtd'; file.write_text(json.dumps(data),encoding='utf-8-sig')
            info=read_map(file)
            self.assertEqual(info.tags,{1,4}); self.assertEqual(info.node_count,2)
            self.assertEqual(info.digest,hashlib.sha256(file.read_bytes()).hexdigest())

    def test_xml_and_duplicates(self):
        text='<JT_Map><NodeSaveList><NodeSave><Id>999</Id><IdN>N12</IdN></NodeSave><NodeSave><IdN>C12</IdN></NodeSave></NodeSaveList></JT_Map>'
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'map.xml'; file.write_text(text,encoding='utf-8')
            info=read_map(file)
            self.assertEqual(info.tags,{12}); self.assertEqual(info.duplicates,(12,))

    def test_bad_map_never_becomes_empty_valid_map(self):
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'map.jtd'
            for text in ('[]','{}','not json',json.dumps([{'Type':4096,'IdN':'Nabc'}])):
                file.write_text(text,encoding='utf-8')
                with self.assertRaises(UserError): read_map(file)


class AllocationTests(unittest.TestCase):
    def test_fills_holes_in_order(self):
        plan=allocate(map_info({1,3,6,9}),4)
        self.assertEqual(plan.tags,(2,4,5,7)); self.assertEqual(plan.available_gaps,5)

    def test_reservations_and_start(self):
        plan=allocate(map_info({1,3,6,9}),2,start=4,reserved={4,7})
        self.assertEqual(plan.tags,(5,8)); self.assertEqual(plan.available_gaps,2)

    def test_extension_is_opt_in(self):
        with self.assertRaises(UserError): allocate(map_info({1,3}),3)
        plan=allocate(map_info({1,3}),3,allow_continuation=True)
        self.assertEqual(plan.tags,(2,4,5)); self.assertEqual(plan.continuation_count,2)

    def test_without_map_and_eight_digit_limit(self):
        self.assertEqual(allocate(None,2,MAX_TAG-1).tags,(MAX_TAG-1,MAX_TAG))
        with self.assertRaises(UserError): allocate(None,3,MAX_TAG-1)

    def test_large_sparse_id_range(self):
        self.assertEqual(allocate(map_info({MAX_TAG}),3).tags,(1,2,3))

    def test_invalid_count_or_start(self):
        for args in ((None,0),(None,-2),(None,5001),(None,1,-1)):
            with self.assertRaises(UserError): allocate(*args)


class GeometryTests(unittest.TestCase):
    def test_payloads_match_reference(self):
        self.assertEqual(payloads(519),tuple(p+'00000519' for p in PREFIXES))
        self.assertEqual(matrices(519)[0].shape,(12,12))

    def test_invalid_geometry(self):
        for settings in (LabelSettings(pitch=15),LabelSettings(size=60),LabelSettings(code_size=0)):
            with self.assertRaises(UserError): settings.validate()

    def test_dxf_geometry_round_trip_all_16_codes(self):
        with tempfile.TemporaryDirectory() as td:
            for tag in (2,519,MAX_TAG):
                file=Path(td)/f'TAG_{tag:08d}.dxf'
                create_dxf(tag,LabelSettings()).saveas(file)
                doc=ezdxf.readfile(file)
                self.assertEqual(doc.units,4)
                self.assertEqual(len(doc.audit().errors),0)
                self.assertEqual(len(doc.audit().fixes),0)
                self.assertTrue(all(e.closed for e in doc.modelspace().query('LWPOLYLINE')))
                image=rasterize_dxf(file)
                result=zxingcpp.read_barcodes(image)
                self.assertEqual(len(result),16)
                self.assertEqual({b.text for b in result},set(payloads(tag)))
                ordered=sorted(result,key=lambda b:(round(b.position.top_left.y/100),b.position.top_left.x))
                self.assertEqual([b.text for b in ordered],list(payloads(tag)))

    def test_exactly_two_layers_colors_base_and_draw_order(self):
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'layers.dxf'
            create_dxf(519,LabelSettings()).saveas(file)
            doc=ezdxf.readfile(file)
            # ezdxf adds an empty Defpoints layer on read; count the saved table.
            names=[]; in_layer=False
            with file.open(encoding='utf-8') as stream:
                for tag in ascii_tags_loader(stream):
                    if tag.code==0: in_layer=tag.value=='LAYER'
                    if in_layer and tag.code==2: names.append(tag.value)
            self.assertEqual(set(names),{BLACK_LAYER,WHITE_LAYER})
            self.assertEqual(len(names),2)
            self.assertEqual({e.dxf.layer for e in doc.modelspace()},{BLACK_LAYER,WHITE_LAYER})
            self.assertEqual(tuple(doc.layers.get(BLACK_LAYER).rgb),(0,0,0))
            self.assertEqual(tuple(doc.layers.get(WHITE_LAYER).rgb),(255,255,255))
            base=list(doc.modelspace().query(f'HATCH[layer=="{BLACK_LAYER}"]'))
            self.assertEqual(len(base),1)
            self.assertEqual(len(base[0].paths),1)
            plate = Polygon([(x,y) for x,y,_ in base[0].paths[0].vertices])
            self.assertEqual(plate.bounds,(0,0,87,87))
            self.assertFalse(plate.covers(Point(0,0)))
            self.assertTrue(plate.covers(Point(0,6)))
            self.assertAlmostEqual(plate.area,87**2-(4-3.141592653589793)*6**2,delta=.05)
            order=dict(doc.modelspace().get_redraw_order())
            black=[];white=[]
            for e in doc.modelspace():
                expected=(0,0,0) if e.dxf.layer==BLACK_LAYER else (255,255,255)
                self.assertEqual(tuple(e.rgb),expected)
                (black if e.dxf.layer==BLACK_LAYER else white).append(int(order[e.dxf.handle],16))
            self.assertLess(max(black),min(white))

    def test_saved_white_geometry_preserves_every_module_and_quiet_zones(self):
        with tempfile.TemporaryDirectory() as td:
            settings=LabelSettings(size=120,code_size=18,pitch=24,axes=False,frame=False,caption=False)
            file=Path(td)/'white.dxf'
            create_dxf(519,settings).saveas(file)
            doc=ezdxf.readfile(file)
            shapes=[]
            for hatch in doc.modelspace().query(f'HATCH[layer=="{WHITE_LAYER}"]'):
                rings=[[(x,y) for x,y,_ in p.vertices] for p in hatch.paths]
                shapes.append(Polygon(rings[0],rings[1:]))
            white=unary_union(shapes)
            self.assertTrue(white.is_valid)
            module=settings.code_size/12
            for index,matrix in enumerate(matrices(519)):
                cx=settings.size/2+((index%4)-1.5)*settings.pitch
                cy=settings.size/2+(1.5-(index//4))*settings.pitch
                left,top=cx-settings.code_size/2,cy+settings.code_size/2
                for row in range(12):
                    for col in range(12):
                        point=Point(left+(col+.5)*module,top-(row+.5)*module)
                        self.assertEqual(white.contains(point),not bool(matrix[row,col]))
                for x,y in ((left-module/2,cy),(cx+settings.code_size/2+module/2,cy),
                            (cx,top+module/2),(cx,cy-settings.code_size/2-module/2)):
                    self.assertTrue(white.contains(Point(x,y)))

    def test_no_fill_option_and_dimensions(self):
        settings=LabelSettings(size=120,code_size=18,pitch=24,axes=False,fill=False)
        doc=create_dxf(519,settings)
        self.assertEqual(len(doc.modelspace().query('HATCH')),0)
        rectangles=list(vector_rectangles(519,settings))
        self.assertTrue(all(0<=x0<x1<=120 and 0<=y0<y1<=120 for _,(x0,y0,x1,y1) in rectangles))


class ExportTests(unittest.TestCase):
    def test_persistent_reservations_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'результат'
            plan=allocate(None,2,start=2)
            result=export_batch(root,plan,LabelSettings())
            self.assertEqual(len(list(Path(result.folder).rglob('*.dxf'))),2)
            batch=Path(result.folder)
            self.assertEqual({p.name for p in batch.iterdir() if p.is_dir()},{'DXF','STEP','3MF','STL'})
            manifest=json.loads((batch/'manifest.json').read_text(encoding='utf-8'))
            for tag in manifest['tags']:
                for name in [tag['filename'],*tag['print_files']]:
                    self.assertTrue((batch/name).is_file(),name)
                    self.assertEqual(Path(name).parent.name,{'dxf':'DXF','step':'STEP','3mf':'3MF','stl':'STL'}[Path(name).suffix[1:]])
            self.assertEqual(issued_tags(root),{2,3})
            self.assertEqual(allocate(None,3,reserved=issued_tags(root)).tags,(1,4,5))
            with self.assertRaises(UserError): export_batch(root,plan,LabelSettings())
            (root/'AGV_DXF_registry.json').unlink()
            self.assertEqual(issued_tags(root),{2,3})

    def test_corrupt_registry_stops_export(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td)/'AGV_DXF_registry.json').write_text('{broken')
            with self.assertRaises(UserError): issued_tags(td)

    def test_failure_rolls_back_partial_batch(self):
        with tempfile.TemporaryDirectory() as td:
            def interrupt(*args): raise UserError('cancel')
            with self.assertRaises(UserError): export_batch(td,allocate(None,2),LabelSettings(),progress=interrupt)
            for extension in ('dxf','stl','3mf','step'):
                self.assertFalse(list(Path(td).rglob('*.'+extension)))
            self.assertFalse(issued_tags(td))

    def test_print_failure_rolls_back_dxf_and_does_not_reserve(self):
        with tempfile.TemporaryDirectory() as td:
            with patch('agv_3d.export_print_files', side_effect=OSError('disk failure')):
                with self.assertRaises(OSError): export_batch(td,allocate(None,1),LabelSettings())
            self.assertFalse(issued_tags(td))
            self.assertFalse(list(Path(td).rglob('*.dxf')))

    def test_dxf_only_and_print_files_reserve_tags(self):
        with tempfile.TemporaryDirectory() as td:
            result=export_batch(td,allocate(None,1),LabelSettings(export_3d=False))
            self.assertFalse(list(Path(result.folder).rglob('*.3mf')))
            self.assertFalse(list(Path(result.folder).rglob('*.stl')))
            self.assertFalse(list(Path(result.folder).rglob('*.step')))
            (Path(td)/'TAG_00000002.3mf').touch()
            (Path(td)/'TAG_00000003_WHITE.stl').touch()
            (Path(td)/'TAG_00000004.step').touch()
            self.assertEqual(issued_tags(td),{1,2,3,4})

    def test_step_failure_rolls_back_all_formats(self):
        with tempfile.TemporaryDirectory() as td:
            with patch('agv_step.export_step_file', side_effect=UserError('STEP failure')):
                with self.assertRaises(UserError): export_batch(td,allocate(None,1),LabelSettings())
            for extension in ('dxf','stl','3mf','step'):
                self.assertFalse(list(Path(td).rglob('*.'+extension)))
            self.assertFalse(issued_tags(td))

    def test_changed_map_and_occupied_tags(self):
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'map.jtd'; file.write_text('[{"Type":4096,"IdN":"N1"}]')
            info=read_map(file)
            with self.assertRaises(UserError): export_batch(Path(td)/'out',Plan((1,),1,0,0),LabelSettings(),info)
            file.write_text('[{"Type":4096,"IdN":"N2"}]')
            with self.assertRaises(UserError): export_batch(Path(td)/'out',allocate(info,1,allow_continuation=True),LabelSettings(),info)


class ManualTagsTests(unittest.TestCase):
    def test_numbers_ranges_duplicates_and_format(self):
        values=parse_manual_tags('TAG 00000519; 600 – 602\n601, 0, 99999999')
        self.assertEqual(values,{0,519,600,601,602,99999999})
        self.assertEqual(parse_manual_tags(format_manual_tags(values)),values)
        self.assertEqual(parse_manual_tags(''),set())

    def test_bad_input_never_silently_skipped(self):
        for text in ('1, bad','-1','3-1','100000000','1.5','1-99999999'):
            with self.subTest(text=text),self.assertRaises(UserError):parse_manual_tags(text)

    def test_saved_manual_exclusions_can_be_removed_without_releasing_issued_tags(self):
        with tempfile.TemporaryDirectory() as td:
            save_manual_tags(td,{2,3})
            plan=allocate(None,2,reserved=issued_tags(td))
            self.assertEqual(plan.tags,(1,4))
            result=export_batch(td,plan,LabelSettings(export_3d=False))
            registry=read_registry(Path(td))
            self.assertEqual(registry['manual_tags'],[2,3])
            self.assertEqual(registry['issued_tags'],[1,4])
            self.assertEqual(json.loads((Path(result.folder)/'manifest.json').read_text(encoding='utf-8'))['manual_tags'],[2,3])
            save_manual_tags(td,set())
            self.assertEqual(issued_tags(td),{1,4})
            self.assertEqual(allocate(None,2,reserved=issued_tags(td)).tags,(2,3))

    def test_old_registry_and_changed_exclusions(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'AGV_DXF_registry.json'
            path.write_text(json.dumps({'schema':1,'issued_tags':[9],'batches':[]}),encoding='utf-8')
            self.assertEqual(read_registry(Path(td))['manual_tags'],[])
            plan=allocate(None,1)
            save_manual_tags(td,{1})
            with self.assertRaises(UserError):export_batch(td,plan,LabelSettings(export_3d=False))
            self.assertEqual(issued_tags(td),{1,9})


if __name__=='__main__': unittest.main(verbosity=2)
