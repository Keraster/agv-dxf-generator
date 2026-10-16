"""Rectangular, centred print-bed layouts. Coordinates are millimetres from lower left."""
from dataclasses import dataclass, asdict, replace
from math import floor, ceil, isfinite
from pathlib import Path

import numpy as np
from shapely.affinity import translate
from shapely.geometry import MultiPolygon, box

from agv_core import UserError, polygons


# Coordinates in the editor are local to this useful rectangle. Exports add X=25.
H2D_PRESET = dict(bed_width=300.0, bed_depth=320.0, bed_margin=2.0,
                 bed_gap=2.0, bed_origin_x=25.0, bed_front_reserve=50.0,
                 tower_position=True, tower_x=42.0, tower_y=15.0, tower_width=60.0, tower_depth=33.0,
                 tags_per_plate=0)


@dataclass(frozen=True)
class Placement:
    tag: int
    x: float
    y: float


def capacity(settings):
    values = (settings.bed_width, settings.bed_depth, settings.bed_margin, settings.bed_gap, settings.bed_origin_x, settings.bed_front_reserve)
    if not all(isfinite(v) for v in values):
        raise UserError('Параметры стола должны быть конечными числами.')
    if not 20 <= settings.bed_width <= 2000 or not 20 <= settings.bed_depth <= 2000:
        raise UserError('Ширина и глубина стола должны быть от 20 до 2000 мм.')
    if not 0 <= settings.bed_margin <= 500 or not .1 <= settings.bed_gap <= 100:
        raise UserError('Отступ от края: 0–500 мм; зазор между метками: 0,1–100 мм.')
    if not 0 <= settings.bed_origin_x <= 2000 or not 0 <= settings.bed_front_reserve < settings.bed_depth:
        raise UserError('Смещение X и резерв спереди должны быть неотрицательными; резерв меньше глубины стола.')
    columns = floor((settings.bed_width-2*settings.bed_margin+settings.bed_gap+1e-9)/(settings.footprint+settings.bed_gap))
    rows = floor((settings.bed_depth-settings.bed_front_reserve-2*settings.bed_margin+settings.bed_gap+1e-9)/(settings.footprint+settings.bed_gap))
    if columns < 1 or rows < 1:
        raise UserError('Метка не помещается на стол с заданным отступом. Измените размеры стола, отступ или размер метки.')
    if type(settings.tags_per_plate) is not int or not 0 <= settings.tags_per_plate <= 5000:
        raise UserError("Количество меток на plate должно быть целым числом от 1 до 5000, либо 0 для автоматического заполнения.")
    if settings.tags_per_plate > columns*rows:
        raise UserError(f"На стол помещается максимум {columns*rows} меток, а выбрано {settings.tags_per_plate}. Уменьшите количество на plate или измените рабочую область.")
    return columns, rows


def layout(tags, settings):
    columns, rows = capacity(settings)
    tags = list(tags); count = settings.tags_per_plate or columns*rows; result = []
    for start in range(0, len(tags), count):
        group = tags[start:start+count]
        used_rows = ceil(len(group)/columns)
        y0 = (settings.bed_depth-(used_rows*settings.footprint+(used_rows-1)*settings.bed_gap))/2
        if settings.bed_front_reserve:
            y0 = settings.bed_depth-settings.bed_margin-(used_rows*settings.footprint+(used_rows-1)*settings.bed_gap)
        plate = []
        for r in range(used_rows):
            row_tags = group[r*columns:(r+1)*columns]
            x0 = (settings.bed_width-(len(row_tags)*settings.footprint+(len(row_tags)-1)*settings.bed_gap))/2
            for c, tag in enumerate(row_tags):
                plate.append(Placement(tag, x0+c*(settings.footprint+settings.bed_gap), y0+r*(settings.footprint+settings.bed_gap)))
        result.append(plate)
    return validate_layout(result,tags,settings) if result else result


def plate_shapes(placements, settings):
    from agv_3d import print_shapes
    parts = [[] for _ in range(2)]
    for placement in placements:
        base, white = print_shapes(placement.tag, settings)
        shapes = (base, white)
        for bucket, shape in zip(parts, shapes):
            bucket.extend(polygons(translate(shape, xoff=placement.x, yoff=placement.y)))
    return tuple(MultiPolygon(bucket) for bucket in parts)


def tower_shape(settings):
    """Conservative user-defined envelope, including the exported 3 mm brim."""
    x=settings.tower_x-settings.bed_origin_x
    return box(x-3,settings.tower_y-3,x+settings.tower_width+3,
               settings.tower_y+settings.tower_depth+3)


def validate_layout(plates, tags, settings):
    """Validate the complete edited batch before any export files are written."""
    columns, rows = capacity(settings)
    limit = settings.tags_per_plate or columns*rows
    tower = None
    if settings.tower_position:
        settings.validate_tower(True)
        tower = tower_shape(settings)
        if not box(0,0,settings.bed_width,settings.bed_depth).covers(tower):
            raise UserError('Башня с каймой выходит за рабочую область.')
    actual = [p.tag for plate in plates for p in plate]
    if not plates or len(actual) != len(set(actual)) or set(actual) != set(tags):
        raise UserError('Размещение должно содержать каждую метку партии ровно один раз.')
    for number, plate in enumerate(plates, 1):
        if not 1 <= len(plate) <= limit:
            raise UserError(f'Стол {number}: недопустимое количество меток.')
        shapes = []
        for p in plate:
            if not all(isfinite(v) for v in (p.x, p.y)):
                raise UserError(f'Стол {number}: координаты должны быть конечными числами.')
            m = settings.bed_margin
            if (p.x < m-1e-7 or p.y < m+settings.bed_front_reserve-1e-7 or
                    p.x+settings.footprint > settings.bed_width-m+1e-7 or
                    p.y+settings.footprint > settings.bed_depth-m+1e-7):
                raise UserError(f'Стол {number}: TAG {p.tag:08d} выходит за рабочую область с отступом.')
            shape = box(p.x, p.y, p.x+settings.footprint, p.y+settings.footprint)
            if tower is not None and (tower.intersects(shape) or tower.distance(shape) < settings.bed_gap-1e-7):
                raise UserError(f'Стол {number}: башня пересекается с TAG {p.tag:08d} или зазор меньше {settings.bed_gap:g} мм.')
            for other, other_tag in shapes:
                if shape.distance(other) < settings.bed_gap-1e-7:
                    raise UserError(f'Стол {number}: между TAG {other_tag:08d} и TAG {p.tag:08d} нужен зазор {settings.bed_gap:g} мм.')
            shapes.append((shape, p.tag))
    return plates


def export_plate(folder, number, placements, settings, progress=None):
    from agv_3d import Mesh, create_meshes, write_3mf, write_stl, part_bottom
    from agv_step import export_step_assembly, label_solids
    from agv_mount import part_specs, mount_solid
    if settings.tower_position:
        validate_layout([placements],[p.tag for p in placements],settings)
    # Translate once for all formats; manifests retain local editor coordinates.
    local_placements = placements
    placements = [replace(p, x=p.x+settings.bed_origin_x) for p in placements]
    specs=part_specs(settings); formats=settings.formats
    stem=f'PLATE_{number:04d}'; files=[]
    for kind in ('3MF','STL','STEP'):
        if kind in formats: (folder/kind).mkdir(exist_ok=True)
    if '3MF' in formats or 'STL' in formats:
        vertices=[[] for _ in specs]; faces=[[] for _ in specs]; offsets=[0]*len(specs)
        for placement in placements:
            if progress: progress()
            for i,mesh in enumerate(create_meshes(placement.tag,settings)):
                vertices[i].append(mesh.vertices+np.array([placement.x,placement.y,0]))
                faces[i].append(mesh.faces+offsets[i]); offsets[i]+=len(mesh.vertices)
        meshes=tuple(Mesh(np.vstack(v),np.vstack(f)) for v,f in zip(vertices,faces))
        if '3MF' in formats:
            file=f'3MF/{stem}.3mf'; write_3mf(folder/file,0,meshes,title=stem,specs=specs,settings=settings); files.append(file)
        if 'STL' in formats:
            for mesh,(name,suffix,_) in zip(meshes,specs):
                file=f'STL/{stem}_{suffix}.stl'; write_stl(folder/file,mesh,name); files.append(file)
    if 'STEP' in formats:
        if progress: progress()
        shapes=plate_shapes(placements,settings)
        solids=label_solids(*shapes,settings)
        if settings.container_mode:
            from OCP.gp import gp_Trsf, gp_Vec
            from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
            from OCP.BRep import BRep_Builder
            from OCP.TopoDS import TopoDS_Compound
            compound=TopoDS_Compound(); builder=BRep_Builder(); builder.MakeCompound(compound)
            mount=mount_solid(settings)
            for p in placements:
                transform=gp_Trsf(); transform.SetTranslation(gp_Vec(p.x,p.y,0))
                builder.Add(compound,BRepBuilderAPI_Transform(mount,transform,True).Shape())
            solids += (compound,)
        file=f'STEP/{stem}.step'; export_step_assembly(folder/file,stem,solids,specs); files.append(file)
    if progress: progress()
    return {'number':number,'placements':[asdict(p) for p in local_placements],'origin_x':settings.bed_origin_x,'files':files}
