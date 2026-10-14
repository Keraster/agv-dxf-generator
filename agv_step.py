"""STEP AP214 assembly of two named, coloured CAD components."""
from pathlib import Path
import tempfile

from shapely.geometry.polygon import orient

from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.gp import gp_Pnt, gp_Vec
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Compound
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorGen

from agv_core import UserError, polygons
from agv_3d import print_shapes, part_bottom


def wire(ring, z):
    builder=BRepBuilderAPI_MakePolygon()
    for x,y in list(ring.coords)[:-1]:
        builder.Add(gp_Pnt(float(x),float(y),float(z)))
    builder.Close()
    if not builder.IsDone():
        raise UserError('Не удалось построить контур STEP.')
    return builder.Wire()


def solid_part(geometry, bottom, height):
    solids=[]
    for polygon in polygons(geometry):
        polygon=orient(polygon,sign=1.0)
        face=BRepBuilderAPI_MakeFace(wire(polygon.exterior,bottom),True)
        for hole in polygon.interiors:
            face.Add(wire(hole,bottom))
        if not face.IsDone():
            raise UserError('Не удалось построить плоскую грань STEP.')
        prism=BRepPrimAPI_MakePrism(face.Face(),gp_Vec(0,0,float(height)))
        if not prism.IsDone():
            raise UserError('Не удалось построить объём STEP.')
        shape=prism.Shape()
        if not BRepCheck_Analyzer(shape).IsValid():
            raise UserError('Обнаружена некорректная CAD-геометрия STEP.')
        solids.append(shape)
    if len(solids)==1:return solids[0]
    compound=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(compound)
    for shape in solids:builder.Add(compound,shape)
    return compound


def label_solids(base, white, settings):
    black=solid_part(base,part_bottom(0,settings),settings.base_thickness)
    pattern=solid_part(white,part_bottom(1,settings),settings.white_thickness)
    if settings.without_base:
        return solid_part(base.difference(white),0,settings.white_thickness),pattern
    if settings.fill_voids:
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        filling=solid_part(base.difference(white),part_bottom(1,settings),settings.white_thickness)
        from OCP.BOPAlgo import BOPAlgo_GlueShift
        from OCP.collections import List_TopoDS_Shape
        args=List_TopoDS_Shape(); args.Append(black)
        tools=List_TopoDS_Shape(); tools.Append(filling)
        operation=BRepAlgoAPI_Fuse(); operation.SetArguments(args); operation.SetTools(tools)
        operation.SetGlue(BOPAlgo_GlueShift); operation.Build()
        if not operation.IsDone(): raise UserError('Не удалось объединить заполнение с подложкой.')
        operation.SimplifyResult(); black=operation.Shape()
        if not BRepCheck_Analyzer(black).IsValid(): raise UserError('Некорректная геометрия подложки с заполнением.')
    return black,pattern


def export_step_file(path: Path, tag: int, settings):
    base,white=print_shapes(tag,settings)
    shapes=label_solids(base,white,settings)
    from agv_mount import part_specs, mount_solid
    if settings.container_mode: shapes += (mount_solid(settings),)
    export_step_assembly(path, f'TAG_{tag:08d}', shapes, part_specs(settings))


def export_step_assembly(path, title, shapes, specs=None):
    document=TDocStd_Document(TCollection_ExtendedString('XmlXCAF'))
    shapes_tool=XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    colors_tool=XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    assembly=shapes_tool.NewShape()
    TDataStd_Name.Set_s(assembly,TCollection_ExtendedString(title))
    specs=specs or [('BLACK_BASE','BLACK',(0.,0.,0.)),('WHITE_PATTERN','WHITE',(1.,1.,1.))]
    for (name,_,rgb),shape in zip(specs,shapes):
        label=shapes_tool.AddShape(shape,False)
        TDataStd_Name.Set_s(label,TCollection_ExtendedString(name))
        colors_tool.SetColor(label,Quantity_Color(*rgb,Quantity_TOC_RGB),XCAFDoc_ColorGen)
        instance=shapes_tool.AddComponent(assembly,label,TopLoc_Location())
        TDataStd_Name.Set_s(instance,TCollection_ExtendedString(name))
    shapes_tool.UpdateAssemblies()
    writer=STEPCAFControl_Writer()
    writer.SetColorMode(True);writer.SetNameMode(True)
    Interface_Static.SetCVal_s('write.step.schema','AP214IS')
    Interface_Static.SetCVal_s('write.step.unit','MM')
    if not writer.Transfer(document,STEPControl_AsIs):
        raise UserError('Не удалось подготовить STEP к сохранению.')
    # Keep the CAD library away from legacy non-ASCII filename handling.
    with tempfile.TemporaryDirectory(prefix='AGV_STEP_') as temporary:
        staged=Path(temporary)/'assembly.step'
        if writer.Write(str(staged))!=IFSelect_RetDone:
            raise UserError('Не удалось записать STEP.')
        path.write_bytes(staged.read_bytes())
