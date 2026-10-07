"""Rectangular, centred print-bed layouts. Coordinates are millimetres from lower left."""
from dataclasses import dataclass, asdict
from math import floor, ceil, isfinite
from pathlib import Path

import numpy as np
from shapely.affinity import translate
from shapely.geometry import MultiPolygon, box

from agv_core import UserError, polygons


@dataclass(frozen=True)
class Placement:
    tag: int
    x: float
    y: float


def capacity(settings):
    values = (settings.bed_width, settings.bed_depth, settings.bed_margin, settings.bed_gap)
    if not all(isfinite(v) for v in values):
        raise UserError('Параметры стола должны быть конечными числами.')
    if not 20 <= settings.bed_width <= 2000 or not 20 <= settings.bed_depth <= 2000:
        raise UserError('Ширина и глубина стола должны быть от 20 до 2000 мм.')
    if not 0 <= settings.bed_margin <= 500 or not .1 <= settings.bed_gap <= 100:
        raise UserError('Отступ от края: 0–500 мм; зазор между метками: 0,1–100 мм.')
    columns = floor((settings.bed_width-2*settings.bed_margin+settings.bed_gap+1e-9)/(settings.size+settings.bed_gap))
    rows = floor((settings.bed_depth-2*settings.bed_margin+settings.bed_gap+1e-9)/(settings.size+settings.bed_gap))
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
        y0 = (settings.bed_depth-(used_rows*settings.size+(used_rows-1)*settings.bed_gap))/2
        plate = []
        for r in range(used_rows):
            row_tags = group[r*columns:(r+1)*columns]
            x0 = (settings.bed_width-(len(row_tags)*settings.size+(len(row_tags)-1)*settings.bed_gap))/2
            for c, tag in enumerate(row_tags):
                plate.append(Placement(tag, x0+c*(settings.size+settings.bed_gap), y0+r*(settings.size+settings.bed_gap)))
        result.append(plate)
    return result


def plate_shapes(placements, settings):
    from agv_3d import print_shapes
    parts = [[] for _ in range(3 if settings.fill_voids else 2)]
    for placement in placements:
        base, white = print_shapes(placement.tag, settings)
        shapes = (base, white, base.difference(white)) if settings.fill_voids else (base, white)
        for bucket, shape in zip(parts, shapes):
            bucket.extend(polygons(translate(shape, xoff=placement.x, yoff=placement.y)))
    return tuple(MultiPolygon(bucket) for bucket in parts)


def validate_layout(plates, tags, settings):
    """Validate the complete edited batch before any export files are written."""
    columns, rows = capacity(settings)
    limit = settings.tags_per_plate or columns*rows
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
            if (p.x < m-1e-7 or p.y < m-1e-7 or
                    p.x+settings.size > settings.bed_width-m+1e-7 or
                    p.y+settings.size > settings.bed_depth-m+1e-7):
                raise UserError(f'Стол {number}: TAG {p.tag:08d} выходит за рабочую область с отступом.')
            shape = box(p.x, p.y, p.x+settings.size, p.y+settings.size)
            for other, other_tag in shapes:
                if shape.distance(other) < settings.bed_gap-1e-7:
                    raise UserError(f'Стол {number}: между TAG {other_tag:08d} и TAG {p.tag:08d} нужен зазор {settings.bed_gap:g} мм.')
            shapes.append((shape, p.tag))
    return plates


def export_plate(folder, number, placements, settings, progress=None):
    from agv_3d import Mesh, create_meshes, write_3mf, write_stl, part_bottom
    from agv_step import export_step_assembly, solid_part
    vertices = [[] for _ in range(3 if settings.fill_voids else 2)]
    faces = [[] for _ in vertices]; offsets = [0]*len(vertices)
    for placement in placements:
        if progress: progress()
        for i, mesh in enumerate(create_meshes(placement.tag, settings)):
            vertices[i].append(mesh.vertices + np.array([placement.x, placement.y, 0]))
            faces[i].append(mesh.faces+offsets[i]); offsets[i] += len(mesh.vertices)
    meshes = tuple(Mesh(np.vstack(v), np.vstack(f)) for v,f in zip(vertices,faces))
    stem=f'PLATE_{number:04d}'
    for kind in ('3MF','STL','STEP'): (folder/kind).mkdir(exist_ok=True)
    files=[f'3MF/{stem}.3mf', f'STEP/{stem}.step']
    write_3mf(folder/files[0], 0, meshes, title=stem)
    for mesh, suffix, name in zip(meshes, ('BLACK','WHITE','FILL'), ('BLACK_BASE','WHITE_PATTERN','BLACK_FILL')):
        file=f'STL/{stem}_{suffix}.stl'; write_stl(folder/file, mesh, name); files.append(file)
    if progress: progress()
    shapes=plate_shapes(placements, settings)
    solids=tuple(solid_part(shape, part_bottom(i, settings),
                            settings.base_thickness if i==0 else settings.white_thickness)
                 for i,shape in enumerate(shapes))
    export_step_assembly(folder/files[1], stem, solids)
    if progress: progress()
    return {'number': number, 'placements': [asdict(p) for p in placements], 'files': files}
