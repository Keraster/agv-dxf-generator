"""Read exported STEP back through the CAD kernel and inspect the imported bodies."""
from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.Quantity import Quantity_Color
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label
from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorGen, XCAFDoc_ColorSurf

from agv_core import LabelSettings, polygons
from agv_3d import print_shapes
from agv_step import export_step_file


def items(shape, kind):
    explorer=TopExp_Explorer(shape,kind)
    while explorer.More():
        yield explorer.Current()
        explorer.Next()


def points(wire,face):
    result=[];explorer=BRepTools_WireExplorer(wire,face)
    while explorer.More():
        p=BRep_Tool.Pnt_s(explorer.CurrentVertex())
        result.append((p.X(),p.Y(),p.Z()))
        explorer.Next()
    return result


def top_projection(shape,z):
    caps=[]
    for item in items(shape,TopAbs_FACE):
        face=TopoDS.Face(item)
        outer=BRepTools.OuterWire_s(face)
        ring=points(outer,face)
        if not ring or not all(abs(p[2]-z)<1e-7 for p in ring):continue
        holes=[]
        for wire in items(face,TopAbs_WIRE):
            if wire.IsSame(outer):continue
            holes.append([(x,y) for x,y,_ in points(TopoDS.Wire(wire),face)])
        caps.append(Polygon([(x,y) for x,y,_ in ring],holes))
    return unary_union(caps)


def label_name(label):
    name=TDataStd_Name()
    return name.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(),name) else ''


def check_step(path, tag, settings, expected_shapes=None, title=None):
    with tempfile.TemporaryDirectory(prefix='AGV_STEP_read_') as td:
        file=Path(td)/'read.step';shutil.copy2(path,file)
        reader=STEPCAFControl_Reader();reader.SetColorMode(True);reader.SetNameMode(True)
        assert reader.ReadFile(str(file))==IFSelect_RetDone
        document=TDocStd_Document(TCollection_ExtendedString('XmlXCAF'))
        assert reader.Transfer(document)
    tool=XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    color_tool=XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    roots=TDF_LabelSequence();tool.GetFreeShapes(roots)
    assert roots.Length()==1,roots.Length()
    root=roots.Value(1)
    assert label_name(root)==(title or f'TAG_{tag:08d}'),label_name(root)
    components=TDF_LabelSequence();tool.GetComponents_s(root,components)
    assert components.Length()==2,components.Length()
    expected=dict(zip(('BLACK_BASE','WHITE_PATTERN'),print_shapes(tag,settings)))
    if expected_shapes is not None:
        expected=dict(zip(("BLACK_BASE","WHITE_PATTERN","BLACK_FILL"),expected_shapes))
    parts=[]
    for i in range(1,components.Length()+1):
        component=components.Value(i);label=TDF_Label()
        assert tool.GetReferredShape_s(component,label)
        name=label_name(label);assert name in expected,name
        shape=tool.GetShape_s(component)
        assert BRepCheck_Analyzer(shape).IsValid()
        solids=list(items(shape,TopAbs_SOLID))
        assert len(solids)==len(list(polygons(expected[name])))
        bottom=(settings.white_thickness if name=='BLACK_BASE' else 0) if settings.face_down else (0 if name=='BLACK_BASE' else settings.base_thickness)
        height=settings.base_thickness if name=='BLACK_BASE' else settings.white_thickness
        expected_volume=expected[name].area*height
        projection_shape=expected[name]
        if name=='BLACK_BASE' and settings.fill_voids:
            fill=expected[name].difference(expected['WHITE_PATTERN'])
            expected_volume+=fill.area*settings.white_thickness
            bottom=0; height=settings.base_thickness+settings.white_thickness
            if not settings.face_down: projection_shape=fill
        bounds=Bnd_Box();BRepBndLib.Add_s(shape,bounds)
        low,high=bounds.CornerMin(),bounds.CornerMax()
        x0,y0,x1,y1=expected[name].bounds
        assert np.allclose([low.X(),low.Y(),low.Z(),high.X(),high.Y(),high.Z()],
                           [x0,y0,bottom,x1,y1,bottom+height],atol=1e-5)
        volume=GProp_GProps();BRepGProp.VolumeProperties_s(shape,volume)
        assert np.isclose(volume.Mass(),expected_volume,rtol=1e-8)
        projection=top_projection(shape,bottom+height)
        delta=projection.symmetric_difference(projection_shape).area
        assert delta<1e-5,delta
        color=Quantity_Color()
        expected_rgb=[1,1,1] if name=='WHITE_PATTERN' else [0,0,0]
        direct=(color_tool.GetColor_s(label,XCAFDoc_ColorGen,color) or color_tool.GetColor_s(label,XCAFDoc_ColorSurf,color))
        if direct:
            rgb=[color.Red(),color.Green(),color.Blue()]
            assert np.allclose(rgb,expected_rgb)
        else:
            # A STEP compound's colour is attached to each solid representation item.
            sublabels=TDF_LabelSequence();tool.GetSubShapes_s(label,sublabels)
            assert sublabels.Length()==len(solids)
            for k in range(1,sublabels.Length()+1):
                sub=sublabels.Value(k)
                assert (color_tool.GetColor_s(sub,XCAFDoc_ColorGen,color) or color_tool.GetColor_s(sub,XCAFDoc_ColorSurf,color))
                rgb=[color.Red(),color.Green(),color.Blue()]
                assert np.allclose(rgb,expected_rgb)
        parts.append({'name':name,'solids':len(solids),'valid':True,'volume_mm3':volume.Mass(),
                      'rgb':rgb,'projection_difference_mm2':delta})
    return {'tag':tag,'assembly_components':components.Length(),'parts':parts}


class StepTests(unittest.TestCase):
    def test_default_step_assembly_geometry_colors(self):
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'TAG_00000519.step'
            export_step_file(file,519,LabelSettings())
            check_step(file,519,LabelSettings())

    def test_custom_dimensions_and_thickness(self):
        settings=LabelSettings(size=120,code_size=18,pitch=24,corner_radius=8,
                               base_thickness=.8,white_thickness=.6,axes=False,frame=True)
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'TAG_99999999.step'
            export_step_file(file,99999999,settings)
            check_step(file,99999999,settings)


if __name__=='__main__':unittest.main(verbosity=2)
