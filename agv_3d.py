"""Closed, oriented meshes and portable two-part 3MF/STL export in millimetres."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
import json
import math
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
from shapely import constrained_delaunay_triangles
from shapely.affinity import scale

from agv_core import LabelSettings, UserError, layer_geometry, polygons

CLEARANCE = 0.005
CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
# Applied through Bambu height ranges, after exactly two physical model layers.
# Keep material flow limits, three walls, shell thickness and fill density intact.
FAST_BACKING_OPTIONS = {
    **{key: ','.join([str(value)]*5) for key,value in (
        ('outer_wall_speed',200), ('inner_wall_speed',300),
        ('internal_solid_infill_speed',250), ('sparse_infill_speed',350),
        ('top_surface_speed',250), ('gap_infill_speed',150),
        ('small_perimeter_speed','100%'))},
    'outer_wall_line_width': '0.50', 'inner_wall_line_width': '0.60',
    'internal_solid_infill_line_width': '0.60', 'top_surface_line_width': '0.60',
    'sparse_infill_line_width': '0.60', 'skin_infill_line_width': '0.60',
    'skeleton_infill_line_width': '0.60',
}
# Wider walls add material and slow tall ribs. Keep their original shell width;
# only widen infill in the bulk range containing the mounting plate and ribs.
FAST_MOUNT_OPTIONS = {k:v for k,v in FAST_BACKING_OPTIONS.items()
                      if k not in ('outer_wall_line_width','inner_wall_line_width')}
PRINT_INSTRUCTIONS = """3MF открывайте как проект: H2D Pro / 0,4 мм, Arachne, ускорение после двух слоёв.
Рисунком к столу: первые два слоя сохраняют сбалансированное качество. Первый обычно 0,14 мм, 30/50 мм/с; второй до 0,28 мм, стенки 80/160 мм/с.
С третьего слоя: быстрые стенки 200/300 мм/с и заполнение 250/350 мм/с, дорожки основы 0,5–0,6 мм. Фактическую скорость ограничивает подача пластика.
У крепления MOUNT сохраняется исходная ширина трёх стенок; расширяется только заполнение. Плотность заполнения, температуры и предел подачи 12 мм³/с сохранены.
Рисунком вверх: первый слой 0,1 мм, 20/30 мм/с; цветные слои до 0,1 мм, стенки 40/80 мм/с.
Высоты подбираются под заданную толщину рисунка. Основа и крепление: слои до 0,28 мм.
Стол Textured PEI, Generic PLA. Выберите фактические катушки.
Обход стенок включён, предел обхода 50%; пропуск ретракции внутри заполнения отключён.
Откалибруйте Flow Dynamics и Flow Rate отдельно для чёрного и белого пластика.
Рисунок — 100% заполнение, MOUNT — материал 3, 15% gyroid, 3 периметра.
Для плотных сборок проверьте место башни очистки и границы печати.
Профиль качества требует проверки первого отпечатка на вашем пластике.
На каждый TAG: DXF, STEP, 3MF и отдельные STL для каждой части.

При включённом заполнении вырезы рисунка объединены с BLACK_BASE.
Это одно замкнутое чёрное тело без внутренней границы между базой и заполнением.
Верхняя поверхность ровная; общая толщина не увеличивается.
Отдельного BLACK_FILL / STL *_FILL нет.
Порядок печати задаётся в слайсере; для заполнения нужна смена материалов
внутри верхних слоёв, а не только однократная смена по высоте.

STEP содержит CAD-сборку BLACK_BASE и WHITE_PATTERN с объёмными телами,
именами и цветами. Контуры совпадают с объёмными файлами для печати.
Белая часть включает отдельные островки, опирающиеся на чёрную основу.

Для другого принтера импортируйте 3MF как модель и настройте печать самостоятельно.
Для H2D Pro открывайте как проект: импорт только модели не применяет профиль.
BLACK_BASE — цельная чёрная основа; WHITE_PATTERN — белый верхний рисунок.
Назначьте этим частям чёрный и белый материал в слайсере. Цвета 3MF служат
подсказкой; назначение экструдера зависит от слайсера и принтера.

STL не содержит цветов и единиц. Импортируйте BLACK.stl и WHITE.stl вместе,
в миллиметрах, как части одного объекта, сохраняя исходное взаимное положение.
Не размещайте белую часть отдельно на столе и не раскладывайте её островки.
Белый рисунок опирается на цельную чёрную основу.

По умолчанию: 87 × 87 мм, R6; чёрный слой 0–0,9 мм, белый 0,9–1,2 мм.
Точные параметры конкретной партии указаны в manifest.json.
Режим «Рисунком к столу» поворачивает всю модель на 180° вокруг оси X:
белый рисунок и заполнение снизу, чёрная база сверху. Общая высота та же.
DXF сохраняет исходный вид со стороны рисунка.
Сборки PLATE сохраняют заданное размещение и ориентацию. Не применяйте
авторасстановку в слайсере, если хотите сохранить рассчитанные зазоры.
Для одного экструдера возможна смена пластика после чёрной основы:
граница слоёв печати должна совпадать с заданной толщиной основы.

В 3D вырезы расширены на 0,005 мм, чтобы диагональные ячейки не образовывали
рёбер с нулевой толщиной. DXF сохраняет исходные размеры ячеек.
Скругления и буквы представлены мелкими отрезками / треугольниками.
Печатайте в масштабе 100%. Перед партией проверьте одну метку датчиком AGV.
"""


@dataclass(frozen=True)
class Mesh:
    vertices: np.ndarray
    faces: np.ndarray

    @property
    def volume(self):
        t = self.vertices[self.faces]
        return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)

    def validate(self):
        if not len(self.faces) or not np.isfinite(self.vertices).all():
            raise UserError("Не удалось построить объёмную геометрию.")
        edges = self.faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
        _, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
        directed = np.unique(edges, axis=0)
        if not np.all(counts == 2) or len(directed) != len(edges) or self.volume <= 0:
            raise UserError("Объёмная модель не замкнута. Проверьте геометрию метки.")
        triangles = self.vertices[self.faces]
        areas = np.linalg.norm(np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0]), axis=1)
        if np.any(areas < 1e-12):
            raise UserError("В объёмной модели обнаружена вырожденная грань.")


def extrude(shape, bottom: float, height: float) -> Mesh:
    """Use constrained triangles, with side walls derived from their open edges."""
    vertices, faces, indices = [], [], {}
    for polygon in polygons(shape):
        for triangle in constrained_delaunay_triangles(polygon).geoms:
            points = list(triangle.exterior.coords)[:3]
            (x0, y0), (x1, y1), (x2, y2) = points
            if (x1-x0)*(y2-y0)-(y1-y0)*(x2-x0) < 0:
                points.reverse()
            face = []
            for point in points:
                if point not in indices:
                    indices[point] = len(vertices)
                    vertices.append(point)
                face.append(indices[point])
            faces.append(face)
    if not faces:
        raise UserError("Пустой слой для 3D-печати.")
    planar = np.asarray(vertices, dtype=np.float64)
    top = np.asarray(faces, dtype=np.int64)
    n = len(planar)
    edges = top[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
    _, first, counts = np.unique(np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True)
    boundary = edges[first[counts == 1]]
    a, b = boundary.T
    side1 = np.column_stack((a, b, b+n))
    side2 = np.column_stack((a, b+n, a+n))
    xyz = np.vstack((np.column_stack((planar, np.full(n, bottom))),
                     np.column_stack((planar, np.full(n, bottom+height)))))
    mesh = Mesh(xyz, np.vstack((top[:, ::-1], top+n, side1, side2)))
    mesh.validate()
    if not np.isclose(mesh.volume, shape.area*height, rtol=1e-8, atol=1e-7):
        raise UserError("Объём слоя не соответствует его плоской геометрии.")
    return mesh


def print_shapes(tag: int, settings: LabelSettings):
    base, white = layer_geometry(tag, settings)
    # Expand the cutouts by 5 microns to remove zero-width corner contacts.
    # This keeps the exterior of the white plate on the original outline.
    white = base.difference(base.difference(white).buffer(CLEARANCE, join_style="mitre"))
    if settings.print_face_down:
        base = scale(base, xfact=1, yfact=-1, origin=(0, settings.footprint/2))
        white = scale(white, xfact=1, yfact=-1, origin=(0, settings.footprint/2))
    return base, white


def part_bottom(index, settings):
    if settings.print_face_down:
        return settings.white_thickness if index == 0 else 0
    return 0 if index == 0 else settings.base_thickness


def filled_base_mesh(base, white, settings):
    """A single closed shell, without the internal base/fill contact faces."""
    h=settings.base_thickness; t=settings.white_thickness
    lower=extrude(base,0,h); upper=extrude(base.difference(white),h,t)
    cap=extrude(white,h,t)
    chunks=[]
    for mesh,z,keep,reverse in ((lower,h,False,False),(upper,h,False,False),(cap,h,True,True)):
        on_plane=np.all(np.isclose(mesh.vertices[mesh.faces][:,:,2],z,rtol=0,atol=1e-10),axis=1)
        faces=mesh.faces[on_plane if keep else ~on_plane]
        chunks.append(mesh.vertices[faces[:,::-1] if reverse else faces])
    triangles=np.concatenate(chunks)
    vertices,inverse=np.unique(np.round(triangles.reshape(-1,3),10),axis=0,return_inverse=True)
    faces=inverse.reshape(-1,3)
    if settings.print_face_down:
        vertices[:,2]=h+t-vertices[:,2]; faces=faces[:,::-1]
    mesh=Mesh(vertices,faces); mesh.validate()
    return mesh


def create_meshes(tag: int, settings: LabelSettings):
    base, white = print_shapes(tag, settings)
    meshes = (extrude(base, part_bottom(0, settings), settings.base_thickness),
              extrude(white, part_bottom(1, settings), settings.white_thickness))
    if settings.without_base:
        meshes = (extrude(base.difference(white),0,settings.white_thickness),meshes[1])
    elif settings.fill_voids:
        meshes = (filled_base_mesh(base,white,settings),meshes[1])
    if settings.container_mode:
        from agv_mount import mount_mesh
        meshes += (mount_mesh(settings),)
    return meshes


def write_stl(path: Path, mesh: Mesh, name: str):
    triangles = mesh.vertices[mesh.faces]
    normals = np.cross(triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    data = np.zeros(len(triangles), dtype=[("normal", "<f4", (3,)), ("vertices", "<f4", (3, 3)), ("attr", "<u2")])
    data["normal"], data["vertices"] = normals, triangles
    with path.open("wb") as file:
        file.write(("AGV | millimetres | " + name).encode("ascii")[:80].ljust(80, b"\0"))
        file.write(struct.pack("<I", len(triangles)))
        file.write(data.tobytes())


def apply_fast_backing(range_object, first_height, mount_bulk_from=None):
    """Split existing height ranges at layer two without moving any layer plane."""
    from copy import deepcopy
    intervals=sorted(range_object,key=lambda r:float(r.get('min_z')))
    second=next((r for r in intervals if float(r.get('min_z'))<=first_height+1e-8
                 and float(r.get('max_z'))>first_height+1e-8),None)
    if second is None:
        return
    height=float(second.find('option[@opt_key="layer_height"]').text)
    boundary=min(float(second.get('max_z')),first_height+height)
    for interval in intervals:
        low,high=float(interval.get('min_z')),float(interval.get('max_z'))
        if low<boundary-1e-8 and high>boundary+1e-8:
            protected=deepcopy(interval)
            protected.set('max_z',f'{boundary:.9f}')
            range_object.insert(list(range_object).index(interval),protected)
            interval.set('min_z',f'{boundary:.9f}')
            low=boundary
        if low>=boundary-1e-8:
            options=FAST_MOUNT_OPTIONS if mount_bulk_from is not None and low>=mount_bulk_from-1e-8 else FAST_BACKING_OPTIONS
            for key,value in options.items():
                ET.SubElement(interval,'option',opt_key=key).text=value


def write_3mf(path: Path, tag: int, meshes: tuple[Mesh, ...], title=None, specs=None, settings=None):
    model = ET.Element("model", {"xmlns": CORE, "unit": "millimeter", "xml:lang": "en-US"})
    ET.SubElement(model, "metadata", name="Title").text = title or f"TAG {tag:08d}"
    # Bambu uses the Application prefix to enable its project/part metadata.
    ET.SubElement(model, "metadata", name="Application").text = "BambuStudio-02.08.02.61"
    ET.SubElement(model, "metadata", name="BambuStudio:3mfVersion").text = "1"
    ET.SubElement(model, "metadata", name="AGV:Generator").text = "AGV Метки"
    resources = ET.SubElement(model, "resources")
    materials = ET.SubElement(resources, "basematerials", id="1")
    ET.SubElement(materials, "base", name="Black", displaycolor="#000000FF")
    ET.SubElement(materials, "base", name="White", displaycolor="#FFFFFFFF")
    specs=specs or [(n,"",(0,0,0)) for n in ("BLACK_BASE","WHITE_PATTERN")]
    if any(n=="MOUNT" for n,_,_ in specs):
        ET.SubElement(materials,"base",name="Mount",displaycolor="#F2731FFF")
    for index, ((name,_,_), mesh) in enumerate(zip(specs, meshes)):
        material=2 if name=="MOUNT" else (1 if name=="WHITE_PATTERN" else 0)
        obj = ET.SubElement(resources, "object", id=str(index+2), type="model", name=name, pid="1", pindex=str(material))
        element = ET.SubElement(obj, "mesh")
        vertices = ET.SubElement(element, "vertices")
        for x, y, z in mesh.vertices:
            ET.SubElement(vertices, "vertex", x=f"{x:.9f}", y=f"{y:.9f}", z=f"{z:.9f}")
        triangles = ET.SubElement(element, "triangles")
        for a, b, c in mesh.faces:
            ET.SubElement(triangles, "triangle", v1=str(a), v2=str(b), v3=str(c))
    assembly = ET.SubElement(resources, "object", id=str(len(meshes)+2), type="model", name=title or f"TAG_{tag:08d}")
    components = ET.SubElement(assembly, "components")
    for oid in map(str, range(2, len(meshes)+2)):
        ET.SubElement(components, "component", objectid=oid)
    item = ET.SubElement(ET.SubElement(model, "build"), "item", objectid=str(len(meshes)+2))
    if title is None:
        bounds = np.vstack([m.vertices for m in meshes])
        cx, cy = (bounds.min(axis=0)+bounds.max(axis=0))[:2]/2
        item.set('transform', f'1 0 0 0 1 0 0 0 1 {150-cx:.9f} {160-cy:.9f} 0')
    config = ET.Element('config')
    obj = ET.SubElement(config, 'object', id=str(len(meshes)+2))
    def meta(parent, key, value):
        ET.SubElement(parent, 'metadata', key=key, value=str(value))
    meta(obj, 'name', title or f'TAG_{tag:08d}')
    meta(obj, 'extruder', 1)
    face_on_bed = any(name=='WHITE_PATTERN' and mesh.vertices[:,2].min()<1e-8
                      for (name,_,_),mesh in zip(specs,meshes))
    for index, (name, _, _) in enumerate(specs):
        part = ET.SubElement(obj, 'part', id=str(index+2), subtype='normal_part')
        meta(part, 'name', name)
        meta(part, 'extruder', 3 if name=='MOUNT' else (2 if name=='WHITE_PATTERN' else 1))
        if name != 'MOUNT':
            for key in ('sparse_infill_density','skin_infill_density','skeleton_infill_density'):
                meta(part, key, '100%')
            meta(part, 'sparse_infill_pattern', 'zig-zag')
            # Balanced face-down profile verified by the user; face-up retains fine detail.
            meta(part, 'outer_wall_speed', ','.join([str(80 if face_on_bed else 40)]*5))
            meta(part, 'inner_wall_speed', ','.join([str(160 if face_on_bed else 80)]*5))
        else:
            # Standard H2D Pro speeds, still capped by the PLA volumetric limit.
            for key,value in (('outer_wall_speed',200),('inner_wall_speed',300),
                              ('sparse_infill_speed',350),('internal_solid_infill_speed',250)):
                meta(part,key,','.join([str(value)]*5))
    plate = ET.SubElement(config, 'plate')
    meta(plate, 'plater_id', 1)
    meta(plate, 'plater_name', title or f'TAG_{tag:08d}')
    meta(plate, 'locked', 'false')
    xmin = min(m.vertices[:,0].min() for m in meshes)
    xmax = max(m.vertices[:,0].max() for m in meshes)
    if title is None:
        shift = 150-(xmin+xmax)/2
        xmin += shift; xmax += shift
    # Both nozzles can reach X=25..325. Keep edge-plate placement unchanged;
    # Bambu must choose a reachable nozzle for plates outside the shared area.
    map_mode = 'Manual' if xmin>=25-1e-6 and xmax<=325+1e-6 else 'Auto For Flush'
    meta(plate, 'filament_map_mode', map_mode)
    if map_mode == 'Manual':
        meta(plate, 'filament_maps', '1 2 1')
        meta(plate, 'filament_volume_maps', '0 0 0')
    instance = ET.SubElement(plate, 'model_instance')
    meta(instance, 'object_id', len(meshes)+2)
    meta(instance, 'instance_id', 0)
    meta(instance, 'identify_id', 1)
    profile = json.loads((Path(__file__).resolve().parent/'assets/h2d_pro_04.json').read_text(encoding='utf-8'))
    profile['filament_map_mode'] = map_mode
    if face_on_bed:
        profile['initial_layer_speed'] = '30'
        profile['initial_layer_infill_speed'] = '50'
    if title is not None:
        bounds = np.vstack([m.vertices for m in meshes])
        if bounds[:,0].max() < 240:
            profile['wipe_tower_x'] = ['245']
    if settings is not None and settings.tower_position:
        # Bambu stores tower origins in physical bed coordinates, not editor coordinates.
        tx, ty, tw = settings.tower_x, settings.tower_y, settings.tower_width
        settings.validate_tower(title is not None)
        profile['wipe_tower_x'] = [f'{tx:g}']
        profile['wipe_tower_y'] = [f'{ty:g}']
        # Rib-wall mode ignores prime_tower_width and generates a square tower.
        # Use a rectangular tower so the editor width matches the slicer.
        profile['prime_tower_rib_wall'] = '0'
        profile['prime_tower_width'] = f'{tw:g}'
        profile['wipe_tower_rotation_angle'] = '0'
        profile['prime_tower_brim_width'] = '3'
    # Align layer boundaries with the colour interface and overall height.
    ranges = ET.Element('objects')
    range_object = ET.SubElement(ranges, 'object', id='1')
    for (name, _, _), mesh in zip(specs, meshes):
        if name == 'WHITE_PATTERN':
            low, high = mesh.vertices[:,2].min(), mesh.vertices[:,2].max()
            layer_range = ET.SubElement(range_object, 'range', min_z=f'{low:.9f}', max_z=f'{high:.9f}')
            height = (high-low) / max(1, math.ceil((high-low)/.1 - 1e-8))
            if low < 1e-8:
                first=min(.14,high)
                remaining=high-first
                # Avoid a residual layer thinner than the H2D 0.08 mm minimum.
                if 1e-8 < remaining < .08-1e-8:
                    first=high-.08 if high>=.16-1e-8 else high
                    remaining=high-first
                profile['initial_layer_print_height'] = f'{first:.6f}'
                height=remaining/max(1,math.ceil(remaining/.28-1e-8)) if remaining>1e-8 else first
            ET.SubElement(layer_range, 'option', opt_key='layer_height').text = f'{height:.6f}'
            if low > 1e-8:
                if low < .18:
                    profile['initial_layer_print_height'] = f'{low:.6f}'
                else:
                    base_range = ET.SubElement(range_object, 'range', min_z='0', max_z=f'{low:.9f}')
                    height = (low-.1)/max(1,math.ceil((low-.1)/.28-1e-8))
                    ET.SubElement(base_range, 'option', opt_key='layer_height').text=f'{height:.6f}'
            top = max(m.vertices[:,2].max() for m in meshes)
            if top-high > 1e-8:
                bulk_range = ET.SubElement(range_object, 'range', min_z=f'{high:.9f}', max_z=f'{top:.9f}')
                height=(top-high)/max(1,math.ceil((top-high)/.28-1e-8))
                ET.SubElement(bulk_range, 'option', opt_key='layer_height').text=f'{height:.6f}'
    if face_on_bed:
        mount_bulk_from=high if any(n=='MOUNT' for n,_,_ in specs) else None
        apply_fast_backing(range_object,float(profile['initial_layer_print_height']),mount_bulk_from)
        profile['print_settings_id'] = 'AGV Labels - H2D Pro 0.4 - Fast after 2 layers'
    profile = json.dumps(profile, ensure_ascii=False, indent=2).encode('utf-8')
    content_types = b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
    relationships = b'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("3D/3dmodel.model", ET.tostring(model, encoding="utf-8", xml_declaration=True))
        archive.writestr('Metadata/project_settings.config', profile)
        archive.writestr('Metadata/model_settings.config', ET.tostring(config, encoding='utf-8', xml_declaration=True))
        archive.writestr('Metadata/layer_config_ranges.xml', ET.tostring(ranges, encoding='utf-8', xml_declaration=True))


def export_print_files(folder: Path, tag: int, settings: LabelSettings, grouped: bool = False):
    def target(kind, name):
        directory = folder / kind if grouped else folder
        directory.mkdir(parents=True, exist_ok=True)
        return directory / name
    from agv_mount import part_specs
    specs=part_specs(settings); stem=f"TAG_{tag:08d}"; formats=settings.formats
    if 'STL' in formats or '3MF' in formats:
        meshes=create_meshes(tag,settings)
        if 'STL' in formats:
            for mesh,(name,suffix,_) in zip(meshes,specs):
                write_stl(target('STL',stem+'_'+suffix+'.stl'),mesh,name)
        if '3MF' in formats: write_3mf(target('3MF',stem+'.3mf'),tag,meshes,specs=specs,settings=settings)
    if 'STEP' in formats:
        from agv_step import export_step_file
        export_step_file(target('STEP',stem+'.step'),tag,settings)


def combine_plate_projects(paths, destination):
    """Merge our single-plate projects into Bambu's 36-plate project grid."""
    from copy import deepcopy
    from agv_core import UserError
    if not 1 <= len(paths) <= 36:
        raise UserError('Один проект Bambu Studio вмещает от 1 до 36 столов.')
    ET.register_namespace('', CORE)
    ns = '{' + CORE + '}'
    cols = math.ceil(math.sqrt(len(paths)))
    merged = config = ranges = profile = None
    next_id = 2
    towers_x, towers_y = [], []
    for index, path in enumerate(paths):
        with zipfile.ZipFile(path) as src:
            model = ET.fromstring(src.read('3D/3dmodel.model'))
            local_config = ET.fromstring(src.read('Metadata/model_settings.config'))
            local_ranges = ET.fromstring(src.read('Metadata/layer_config_ranges.xml'))
            local_profile = json.loads(src.read('Metadata/project_settings.config'))
            if merged is None:
                merged = deepcopy(model)
                merged.find(ns+'resources').clear()
                merged.find(ns+'resources').append(deepcopy(model.find(ns+'resources/'+ns+'basematerials')))
                merged.find(ns+'build').clear()
                merged.find(ns+'metadata[@name="Title"]').text = 'AGV — вся партия'
                config, ranges, profile = ET.Element('config'), ET.Element('objects'), local_profile.copy()
                types, rels = src.read('[Content_Types].xml'), src.read('_rels/.rels')
        objects = model.findall(ns+'resources/'+ns+'object')
        ids = {o.get('id'): str(next_id+i) for i,o in enumerate(objects)}
        next_id += len(objects)
        for obj in objects:
            obj.set('id', ids[obj.get('id')])
            for component in obj.findall(ns+'components/'+ns+'component'):
                component.set('objectid', ids[component.get('objectid')])
            merged.find(ns+'resources').append(obj)
        # Bambu H2D Pro physical bed 350x320, 20% spacing; editor origin is
        # already included in the source meshes, so only shift between beds.
        dx, dy = (index % cols)*420, -(index // cols)*384
        for item in model.findall(ns+'build/'+ns+'item'):
            item.set('objectid',ids[item.get('objectid')])
            item.set('transform',f'1 0 0 0 1 0 0 0 1 {dx} {dy} 0')
            merged.find(ns+'build').append(item)
        for obj in local_config.findall('object'):
            obj.set('id',ids[obj.get('id')])
            for part in obj.findall('part'): part.set('id',ids[part.get('id')])
            config.append(obj)
        plate = local_config.find('plate')
        plate.find('metadata[@key="plater_id"]').set('value',str(index+1))
        for instance in plate.findall('model_instance'):
            field=instance.find('metadata[@key="object_id"]')
            field.set('value',ids[field.get('value')])
            instance.find('metadata[@key="identify_id"]').set('value',str(index+1))
        config.append(plate)
        for obj in local_ranges.findall('object'):
            # Bambu layer ranges use model ordinal (1-based), not resource IDs.
            obj.set('id',str(index+1)); ranges.append(obj)
        towers_x.append(local_profile['wipe_tower_x'][0])
        towers_y.append(local_profile['wipe_tower_y'][0])
    profile.update(wipe_tower_x=towers_x,wipe_tower_y=towers_y)
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as dst:
        dst.writestr('[Content_Types].xml',types); dst.writestr('_rels/.rels',rels)
        for name,root in [('3D/3dmodel.model',merged),('Metadata/model_settings.config',config),('Metadata/layer_config_ranges.xml',ranges)]:
            dst.writestr(name,ET.tostring(root,encoding='utf-8',xml_declaration=True))
        dst.writestr('Metadata/project_settings.config',json.dumps(profile,ensure_ascii=False,indent=2))
