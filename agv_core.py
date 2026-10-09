"""Map import, number allocation and vector Data Matrix export. No map writes."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sys
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Callable

import ezdxf
import numpy as np
import zxingcpp
from ezdxf.enums import TextEntityAlignment
from ezdxf.fonts.fonts import TrueTypeFont
from shapely.affinity import translate
from shapely.geometry import Polygon, LineString, GeometryCollection, box
from shapely.ops import unary_union

VERSION = "2.4.0"
# DXF requires layer 0; use it for the base so the file has exactly two layers.
BLACK_LAYER = "0"
WHITE_LAYER = "WHITE_PATTERN"
MAX_TAG = 99_999_999
PREFIXES = ("36", "46", "56", "66", "35", "45", "55", "65", "34", "44", "54", "64", "33", "43", "53", "63")
REGISTRY = "AGV_DXF_registry.json"


class UserError(ValueError):
    pass


@dataclass(frozen=True)
class MapInfo:
    path: str
    digest: str
    kind: str
    node_count: int
    tags: frozenset[int]
    duplicates: tuple[int, ...]

    @property
    def maximum(self) -> int:
        return max(self.tags, default=0)


@dataclass(frozen=True)
class LabelSettings:
    size: float = 87.0
    code_size: float = 15.0
    pitch: float = 20.0
    axes: bool = True
    frame: bool = False
    caption: bool = True
    fill: bool = True
    corner_radius: float = 6.0
    base_thickness: float = 0.9
    white_thickness: float = 0.3
    export_3d: bool = True
    fill_voids: bool = False
    plate_layout: bool = False
    bed_width: float = 220.0
    bed_depth: float = 220.0
    bed_margin: float = 5.0
    bed_gap: float = 5.0
    face_down: bool = False
    tags_per_plate: int = 0

    def validate(self):
        for v in (self.size, self.code_size, self.pitch):
            if not math.isfinite(v) or v <= 0:
                raise UserError("Размеры должны быть положительными числами.")
        if not 20 <= self.size <= 1000:
            raise UserError("Размер метки должен быть от 20 до 1000 мм.")
        if self.code_size < 3:
            raise UserError("Сторона одного Data Matrix должна быть не меньше 3 мм.")
        if not math.isfinite(self.corner_radius) or not 0 <= self.corner_radius <= self.size / 2:
            raise UserError("Радиус скругления должен быть от 0 до половины стороны метки.")
        for thickness in (self.base_thickness, self.white_thickness):
            if not math.isfinite(thickness) or not 0.1 <= thickness <= 20:
                raise UserError("Толщина каждого слоя должна быть от 0,1 до 20 мм.")
        if self.plate_layout:
            if not self.export_3d:
                raise UserError("Для размещения на столе включите экспорт STEP, 3MF и STL.")
            from agv_plates import capacity
            capacity(self)
        module = self.code_size / 12
        if self.pitch - self.code_size < 2 * module + (0.5 if self.axes else 0):
            raise UserError("Недостаточно белого поля между кодами. Увеличьте шаг или уменьшите код.")
        margin = (self.size - 3 * self.pitch - self.code_size) / 2
        required = max(2 * module, 6.0 if self.caption else 0.0, 4.0 if self.axes else 0.0)
        if margin < required:
            raise UserError("Матрица не помещается с полями для подписи и осей. Увеличьте метку или уменьшите шаг/код.")
        half_field = (3 * self.pitch + self.code_size) / 2 + module
        c = self.size / 2
        if not outline(self.size, self.corner_radius).covers(box(c-half_field, c-half_field, c+half_field, c+half_field)):
            raise UserError("Скругления заходят на белые поля кодов. Уменьшите радиус или увеличьте метку.")


@dataclass(frozen=True)
class Plan:
    tags: tuple[int, ...]
    gap_count: int
    continuation_count: int
    available_gaps: int | None


@dataclass(frozen=True)
class ExportResult:
    folder: str
    tags: tuple[int, ...]
    warning: str = ""


def read_map(path: str | Path) -> MapInfo:
    path = Path(path)
    try:
        if path.stat().st_size > 32_000_000:
            raise UserError("Карта больше 32 МБ. Выберите файл меньшего размера.")
        raw = path.read_bytes()
    except OSError as e:
        raise UserError(f"Не удалось прочитать карту: {e}") from e
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        try:
            text = raw.decode("utf-16")
        except UnicodeError as e:
            raise UserError("Кодировка карты не распознана. Ожидается UTF-8 или UTF-16.") from e
    if text.lstrip().startswith("<"):
        try:
            root = ET.fromstring(text)
            nodes = root.findall("./NodeSaveList/NodeSave")
            names = [n.findtext("IdN", "") for n in nodes]
        except ET.ParseError as e:
            raise UserError(f"Некорректная XML-карта: {e}") from e
        kind = "JT XML"
    else:
        try:
            records = json.loads(text)
        except json.JSONDecodeError as e:
            raise UserError(f"Некорректная JTD-карта: строка {e.lineno}, {e.msg}.") from e
        if not isinstance(records, list):
            raise UserError("Неизвестная структура JTD. Ожидается список объектов карты.")
        nodes = [r for r in records if isinstance(r, dict) and str(r.get("Type")) == "4096"]
        names = [str(n.get("IdN") or "") for n in nodes]
        kind = "JTD / JSON"
    if not names:
        raise UserError("В карте не найдены узлы с номерами TAG. Файл не будет считаться пустой картой.")
    tags = []
    invalid = []
    for name in names:
        match = re.fullmatch(r"[A-Za-zА-Яа-яЁё]?(\d{1,8})", name.strip(), flags=re.ASCII)
        if match:
            tags.append(int(match.group(1)))
        else:
            invalid.append(name or "<пустое IdN>")
    if invalid:
        raise UserError("Не удалось распознать IdN узлов: " + ", ".join(invalid[:8]) +
                        ". Нельзя надёжно определить занятые номера.")
    counts = Counter(tags)
    return MapInfo(str(path.resolve()), hashlib.sha256(raw).hexdigest(), kind, len(nodes),
                   frozenset(tags), tuple(sorted(t for t, n in counts.items() if n > 1)))


def read_registry(folder: Path) -> dict:
    file = folder / REGISTRY
    if not file.exists():
        return {"schema": 1, "issued_tags": [], "manual_tags": [], "batches": []}
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        if data.get("schema") != 1 or not isinstance(data.get("issued_tags"), list) or not isinstance(data.get("batches"), list):
            raise ValueError("неизвестная структура")
        if any(type(n) is not int or not 0 <= n <= MAX_TAG for n in data["issued_tags"]):
            raise ValueError("некорректные номера")
        data.setdefault("manual_tags", [])
        if not isinstance(data["manual_tags"], list) or any(type(n) is not int or not 0 <= n <= MAX_TAG for n in data["manual_tags"]):
            raise ValueError("некорректный список существующих меток")
        released = data.get('released_files', {})
        if not isinstance(data.get('release_history',[]),list):
            raise ValueError('некорректная история снятия с учёта')
        if not isinstance(released, dict) or any(not isinstance(k,str) or not k.isascii() or not k.isdigit() or not 0 <= int(k) <= MAX_TAG or
                not isinstance(v,list) or any(not isinstance(p,str) for p in v) for k,v in released.items()):
            raise ValueError('некорректный список снятых с учёта меток')
        return data
    except (OSError, ValueError, TypeError, AttributeError) as e:
        raise UserError(f"Не удалось прочитать учёт созданных меток ({REGISTRY}): {e}") from e


def issued_tags(folder: str | Path, include_manual: bool = True) -> set[int]:
    folder = Path(folder)
    registry = read_registry(folder)
    tags = set(registry["issued_tags"])
    if include_manual:
        tags.update(registry["manual_tags"])
    released = {int(k):set(v) for k,v in registry.get('released_files',{}).items()}
    # Only historical files explicitly released by the user are ignored. A new
    # batch still reserves its tags even if its registry update fails.
    for tag, name in tag_files(folder):
        if name not in released.get(tag,set()): tags.add(tag)
    return tags


def tag_files(folder):
    for file in folder.rglob('TAG_*.*'):
        relative=file.relative_to(folder)
        if not file.is_file() or any(p.startswith('.AGV_pending_') for p in relative.parts): continue
        match=re.fullmatch(r'TAG_(\d{8})(?:_(?:BLACK|WHITE|FILL))?\.(?:dxf|step|stp|3mf|stl)',file.name,re.IGNORECASE)
        if match: yield int(match[1]),relative.as_posix()


def release_issued_tags(folder, tags):
    """Remove issued reservations, retaining files, history, map/manual exclusions."""
    tags=set(tags)
    if not tags or any(type(n) is not int or not 0 <= n <= MAX_TAG for n in tags):
        raise UserError('Выберите созданные метки для удаления из учёта.')
    folder=Path(folder).resolve()
    with folder_lock(folder):
        registry=read_registry(folder)
        active=issued_tags(folder,include_manual=False)
        removed=tags & active
        if not removed: raise UserError('Выбранные метки уже отсутствуют в учёте созданных.')
        released={int(k):set(v) for k,v in registry.get('released_files',{}).items()}
        for tag,name in tag_files(folder):
            if tag in removed: released.setdefault(tag,set()).add(name)
        registry['released_files']={str(k):sorted(v) for k,v in released.items()}
        registry['issued_tags']=sorted(active-removed)
        registry.setdefault('release_history',[]).append({'tags':sorted(removed),'created_at':datetime.now().astimezone().isoformat()})
        temp=folder/('.registry_'+uuid.uuid4().hex+'.tmp')
        try:
            temp.write_text(json.dumps(registry,ensure_ascii=False,indent=2),encoding='utf-8')
            os.replace(temp,folder/REGISTRY)
        finally:
            temp.unlink(missing_ok=True)
        return removed


def explicit_plan(text):
    tags=parse_manual_tags(text)
    if not 1 <= len(tags) <= 5000:
        raise UserError('Укажите от 1 до 5000 TAG для печати. Например: 519, 600–605.')
    return Plan(tuple(sorted(tags)),0,0,None)


def parse_manual_tags(text: str) -> set[int]:
    text = re.sub(r"(?i)\bTAG[\s_:]*", "", text)
    text = re.sub(r"(?<=\d)\s*[-–—]\s*(?=\d)", "-", text)
    result = set()
    for token in re.split(r"[,;\s]+", text.strip()):
        if not token:
            continue
        match = re.fullmatch(r"(\d{1,8})(?:-(\d{1,8}))?", token, flags=re.ASCII)
        if not match:
            raise UserError(f"Неверный номер или диапазон: {token[:60]}. Пример: 519, 600–620.")
        first, last = int(match[1]), int(match[2] or match[1])
        if first > last:
            raise UserError(f"Начало диапазона больше конца: {token}.")
        if last-first+1 > 100_000:
            raise UserError("В ручном списке допускается до 100 000 номеров.")
        result.update(range(first, last+1))
        if len(result) > 100_000:
            raise UserError("В ручном списке допускается до 100 000 номеров.")
    return result


def format_manual_tags(tags) -> str:
    values = sorted(set(tags))
    ranges = []
    i = 0
    while i < len(values):
        j = i
        while j+1 < len(values) and values[j+1] == values[j]+1:
            j += 1
        ranges.append(str(values[i]) if i == j else f"{values[i]}–{values[j]}")
        i = j+1
    return ", ".join(ranges)


def save_manual_tags(folder: str | Path, tags):
    tags = set(tags)
    if len(tags) > 100_000 or any(type(n) is not int or not 0 <= n <= MAX_TAG for n in tags):
        raise UserError("Некорректный список существующих меток.")
    folder = Path(folder).resolve()
    with folder_lock(folder):
        registry = read_registry(folder)
        registry["manual_tags"] = sorted(tags)
        temp = folder / (".registry_" + uuid.uuid4().hex + ".tmp")
        try:
            temp.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, folder / REGISTRY)
        finally:
            if temp.exists():
                temp.unlink()


def allocate(info: MapInfo | None, count: int, start: int = 1,
             allow_continuation: bool = False, reserved=()) -> Plan:
    if type(count) is not int or not 1 <= count <= 5000:
        raise UserError("Количество должно быть от 1 до 5000.")
    if type(start) is not int or not 0 <= start <= MAX_TAG:
        raise UserError("Начальный TAG должен содержать от 1 до 8 цифр.")
    blocked = set(reserved) | (set(info.tags) if info else set())
    maximum = info.maximum if info else None
    ceiling = MAX_TAG if info is None or allow_continuation else maximum
    available_gaps = None if info is None else max(0, maximum - start + 1) - sum(start <= t <= maximum for t in blocked)
    available = max(0, ceiling - start + 1) - sum(start <= t <= ceiling for t in blocked)
    if available < count:
        if info is not None and not allow_continuation:
            raise UserError(f"В выбранном диапазоне свободно {available} номеров, запрошено {count}. "
                            "Уменьшите количество или разрешите продолжение нумерации.")
        raise UserError(f"В диапазоне восьмизначных TAG осталось {available} свободных номеров.")
    chosen = []
    candidate = start
    # Iterate across blocked intervals, not across the entire eight-digit space.
    for obstacle in sorted(t for t in blocked if start <= t <= ceiling) + [ceiling + 1]:
        take = min(count - len(chosen), max(0, obstacle - candidate))
        chosen.extend(range(candidate, candidate + take))
        if len(chosen) == count:
            break
        candidate = obstacle + 1
    gaps = sum(n <= maximum for n in chosen) if maximum is not None else 0
    return Plan(tuple(chosen), gaps, len(chosen) - gaps if info else 0, available_gaps)


def payloads(tag: int) -> tuple[str, ...]:
    if type(tag) is not int or not 0 <= tag <= MAX_TAG:
        raise UserError("TAG должен быть целым числом от 0 до 99999999.")
    return tuple(prefix + f"{tag:08d}" for prefix in PREFIXES)


@lru_cache(maxsize=128)
def matrices(tag: int) -> tuple[np.ndarray, ...]:
    result = []
    for value in payloads(tag):
        barcode = zxingcpp.create_barcode(value, zxingcpp.BarcodeFormat.DataMatrix)
        pixels = np.asarray(zxingcpp.write_barcode_to_image(barcode, scale=1, add_quiet_zones=False))
        matrix = pixels < 128
        if matrix.shape != (12, 12):
            raise UserError(f"Неожиданный размер Data Matrix для {value}: {matrix.shape}.")
        matrix.setflags(write=False)
        result.append(matrix)
    return tuple(result)


def black_rectangles(matrix: np.ndarray):
    """Merge equal horizontal runs vertically; integer cell coordinates, top down."""
    active = {}
    result = []
    for row in range(13):
        spans = []
        if row < 12:
            column = 0
            while column < 12:
                if not matrix[row, column]:
                    column += 1
                    continue
                start = column
                while column < 12 and matrix[row, column]:
                    column += 1
                spans.append((start, column))
        for span in list(active):
            if span not in spans:
                result.append((span[0], active.pop(span), span[1], row))
        for span in spans:
            active.setdefault(span, row)
    return tuple(result)


def vector_rectangles(tag: int, settings: LabelSettings):
    module = settings.code_size / 12
    for i, matrix in enumerate(matrices(tag)):
        cx = settings.size / 2 + ((i % 4) - 1.5) * settings.pitch
        cy = settings.size / 2 + (1.5 - (i // 4)) * settings.pitch
        left = cx - settings.code_size / 2
        top = cy + settings.code_size / 2
        for x0, y0, x1, y1 in black_rectangles(matrix):
            yield i, (left + x0 * module, top - y1 * module,
                      left + x1 * module, top - y0 * module)


def polygons(shape):
    """Yield non-empty polygons, including disconnected white islands."""
    if shape.is_empty:
        return
    if shape.geom_type == "Polygon":
        yield shape
    else:
        for part in shape.geoms:
            yield from polygons(part)


@lru_cache(maxsize=256)
def text_shape(text: str, height: float, bold: bool = False):
    # The generated DXF contains contours, so no fonts are needed to open it.
    directory = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = ("arialbd.ttf", "segoeuib.ttf") if bold else ("arial.ttf", "segoeui.ttf")
    font_path = next((directory / name for name in names
                      if (directory / name).is_file()), None)
    if font_path is None:
        raise UserError("Не найден Arial или Segoe UI. Отключите подпись и оси либо восстановите шрифты Windows.")
    font = TrueTypeFont(str(font_path), height)
    result = GeometryCollection()
    # Even-odd contour combination retains the counters in 0, 8, A, etc.
    for path in font.text_path(text).sub_paths():
        points = [(p.x, p.y) for p in path.flattening(0.01)]
        if len(points) >= 3:
            result = result.symmetric_difference(Polygon(points))
    return result


def placed_text(text, height, x, y, align="top_center", bold=False):
    shape = text_shape(text, height, bold)
    x0, y0, x1, y1 = shape.bounds
    dx = x - ((x0 + x1) / 2 if align == "top_center" else x1)
    dy = y - (y0 if align == "bottom_right" else y1)
    return translate(shape, xoff=dx, yoff=dy)


def outline(size: float, radius: float):
    """Rounded plate; 32 chords per quadrant (R6 deviation below 0.002 mm)."""
    if radius == 0:
        return box(0, 0, size, size)
    return box(radius, radius, size-radius, size-radius).buffer(radius, quad_segs=32)


@lru_cache(maxsize=128)
def layer_geometry(tag: int, settings: LabelSettings):
    """Solid black base and its white overlay, in the same XY plane."""
    settings.validate()
    s, c = settings.size, settings.size / 2
    base = outline(s, settings.corner_radius)
    black = [box(*rect) for _, rect in vector_rectangles(tag, settings)]
    if settings.frame:
        black.append(base.difference(base.buffer(-.2)))
    if settings.axes:
        inset, tip, length = 1.5, 1.75, 2.5
        for points in (
            [(inset, c), (s-inset, c)], [(c, inset), (c, s-inset)],
            [(inset+length, c-tip), (inset, c), (inset+length, c+tip), (inset+length, c-tip)],
            [(c-tip, inset+length), (c, inset), (c+tip, inset+length), (c-tip, inset+length)],
            [(s-inset-length, c-tip), (s-inset, c), (s-inset-length, c+tip), (s-inset-length, c-tip)],
            [(c-tip, s-inset-length), (c, s-inset), (c+tip, s-inset-length), (c-tip, s-inset-length)],
        ):
            black.append(LineString(points).buffer(.1, cap_style="flat", join_style="mitre"))
        black.extend([
            placed_text("X", 2.5, s-2.0, c+2.5, "bottom_right"),
            placed_text("Y", 2.5, c-2.5, s-1.5, "top_right"),
        ])
    if settings.caption:
        black.append(placed_text(f"TAG {tag:08d}", 2.8, s-max(3, settings.corner_radius),
                                 s-1.5, align="top_right", bold=True))
    white = base.difference(unary_union(black))
    if not white.is_valid or white.is_empty:
        raise UserError("Не удалось построить белый слой метки.")
    return base, white


def create_dxf(tag: int, settings: LabelSettings):
    base, white = layer_geometry(tag, settings)
    doc = ezdxf.new("R2010", setup=False)
    doc.units = 4  # millimetres
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LUNITS"] = 2
    doc.header["$INSBASE"] = (0, 0, 0)
    doc.header["$FILLMODE"] = 1
    doc.header["$SORTENTS"] = 127
    doc.appids.add("AGV_DXF")
    if "Defpoints" in doc.layers:
        doc.layers.remove("Defpoints")
    doc.layers.get(BLACK_LAYER).rgb = (0, 0, 0)
    doc.layers.new(WHITE_LAYER, dxfattribs={"color": 7}).rgb = (255, 255, 255)
    msp = doc.modelspace()
    layers = [(BLACK_LAYER, base, (0, 0, 0)), (WHITE_LAYER, white, (255, 255, 255))]
    if settings.fill_voids:
        doc.layers.new("BLACK_FILL", dxfattribs={"color": 7}).rgb = (0, 0, 0)
        layers.append(("BLACK_FILL", base.difference(white), (0, 0, 0)))
    for layer, shape, rgb in layers:
        for polygon in polygons(shape):
            rings = [polygon.exterior, *polygon.interiors]
            # HATCH normal island detection preserves the black holes below.
            if settings.fill:
                hatch = msp.add_hatch(color=256, dxfattribs={"layer": layer})
                hatch.set_solid_fill(color=256, style=0, rgb=rgb)
                for index, ring in enumerate(rings):
                    hatch.paths.add_polyline_path(list(ring.coords)[:-1], is_closed=True,
                                                  flags=1 if index == 0 else 0)
            for ring in rings:
                entity = msp.add_lwpolyline(list(ring.coords)[:-1], close=True,
                                          dxfattribs={"layer": layer, "lineweight": 0})
                entity.rgb = rgb
                entity.set_xdata("AGV_DXF", [(1000, f"TAG {tag:08d}"), (1000, layer)])
    # Layer table order alone does not determine painting order in CAD.
    msp.set_redraw_order({e.dxf.handle: format(index, "X") for index, e in enumerate(msp, 1)})
    doc.set_modelspace_vport(height=settings.size*1.15, center=(settings.size/2, settings.size/2))
    return doc


@contextmanager
def folder_lock(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".AGV_DXF.lock").open("a+b") as file:
        file.seek(0, 2)
        if file.tell() == 0:
            file.write(b"0")
            file.flush()
        file.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise UserError("В эту папку уже выполняется экспорт. Дождитесь его завершения.") from e
        try:
            yield
        finally:
            file.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(file, fcntl.LOCK_UN)


def export_batch(folder: str | Path, plan: Plan, settings: LabelSettings,
                 info: MapInfo | None = None, progress: Callable | None = None, custom_plates=None, allow_repeats=False) -> ExportResult:
    settings.validate()
    if not plan.tags or len(set(plan.tags)) != len(plan.tags):
        raise UserError("Список меток пуст или содержит повторы.")
    for tag in plan.tags:
        payloads(tag)
    layouts = None
    if settings.plate_layout:
        from agv_plates import layout, validate_layout
        layouts = validate_layout(custom_plates if custom_plates is not None else layout(plan.tags, settings), plan.tags, settings)
    elif custom_plates is not None:
        raise UserError('Для ручного размещения включите сохранение сборок на столах.')
    if info and not allow_repeats:
        if hashlib.sha256(Path(info.path).read_bytes()).hexdigest() != info.digest:
            raise UserError("Карта изменилась после загрузки. Загрузите её заново перед экспортом.")
        if set(plan.tags) & info.tags:
            raise UserError("Список содержит занятые на карте номера. Пересчитайте номера.")
    folder = Path(folder).resolve()
    with folder_lock(folder):
        reserved_issued = issued_tags(folder, include_manual=False)
        manual_tags = read_registry(folder)["manual_tags"]
        reserved = reserved_issued | set(manual_tags)
        conflict = reserved & set(plan.tags)
        if conflict and not allow_repeats:
            raise UserError("Эти номера уже созданы в выбранной папке: " + ", ".join(map(str, sorted(conflict)[:12])) + ". Обновите список.")
        batch_id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_" + uuid.uuid4().hex[:6]
        staging = folder / (".AGV_pending_" + batch_id)
        destination = folder / ("Метки_" + batch_id)
        # Both paths are direct children of the explicitly selected export root.
        if staging.resolve().parent != folder or destination.resolve().parent != folder:
            raise UserError("Некорректная папка экспорта.")
        staging.mkdir()
        committed = False
        try:
            (staging / "DXF").mkdir()
            for index, tag in enumerate(plan.tags):
                if progress:
                    progress(index, len(plan.tags), tag)
                doc = create_dxf(tag, settings)
                doc.saveas(staging / "DXF" / f"TAG_{tag:08d}.dxf")
                if settings.export_3d:
                    from agv_3d import export_print_files
                    export_print_files(staging, tag, settings, grouped=True)
                if progress:
                    progress(index+1, len(plan.tags), tag)
            plates = []
            if settings.plate_layout:
                from agv_plates import export_plate
                for number, placements in enumerate(layouts, 1):
                    callback = (lambda: progress(len(plan.tags)+number-1, len(plan.tags)+len(layouts), placements[0].tag)) if progress else None
                    plates.append(export_plate(staging, number, placements, settings, callback))
                if progress: progress(len(plan.tags)+len(layouts), len(plan.tags)+len(layouts), plan.tags[-1])
            manifest = {
                "application": "AGV DXF Generator", "version": VERSION,
                "created_at": datetime.now().astimezone().isoformat(),
                "map": {"filename": Path(info.path).name, "sha256": info.digest, "tag_count": len(info.tags)} if info else None,
                "units": "mm", "settings": asdict(settings),
                "numbering_mode": "explicit_allow_repeats" if allow_repeats else "free_tags",
                "manual_tags": manual_tags,
                "plates": plates,
                "formats": (["DXF", "STEP", "3MF", "STL_BLACK", "STL_WHITE"] + (["STL_FILL"] if settings.fill_voids else [])) if settings.export_3d else ["DXF"],
                "print_geometry": {"face_down": settings.face_down,
                                   "base_z": [settings.white_thickness, settings.white_thickness+settings.base_thickness] if settings.face_down else [0, settings.base_thickness],
                                   "white_z": [0, settings.white_thickness] if settings.face_down else [settings.base_thickness, settings.base_thickness+settings.white_thickness],
                                   "fill_z": ([0, settings.white_thickness] if settings.face_down else [settings.base_thickness, settings.base_thickness+settings.white_thickness]) if settings.fill_voids else None,
                                   "cutout_clearance_mm": 0.005} if settings.export_3d else None,
                "layers": [{"name": BLACK_LAYER, "role": "black_base", "rgb": [0, 0, 0]},
                           {"name": WHITE_LAYER, "role": "white_overlay", "rgb": [255, 255, 255]}] + ([{"name": "BLACK_FILL", "role": "black_fill", "rgb": [0, 0, 0]}] if settings.fill_voids else []),
                "tags": [{"tag": tag, "filename": f"DXF/TAG_{tag:08d}.dxf", "payloads": payloads(tag),
                          "print_files": ([f"STEP/TAG_{tag:08d}.step", f"3MF/TAG_{tag:08d}.3mf", f"STL/TAG_{tag:08d}_BLACK.stl", f"STL/TAG_{tag:08d}_WHITE.stl"] + ([f"STL/TAG_{tag:08d}_FILL.stl"] if settings.fill_voids else [])) if settings.export_3d else []} for tag in plan.tags],
            }
            (staging / "manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
            (staging / "Список_меток.txt").write_text("\n".join(f"{n:08d}" for n in plan.tags)+"\n", encoding="utf-8-sig")
            if settings.export_3d:
                from agv_3d import PRINT_INSTRUCTIONS
                (staging / "Печать.txt").write_text(PRINT_INSTRUCTIONS, encoding="utf-8-sig")
            os.replace(staging, destination)
            committed = True
            warning = ""
            try:
                registry = read_registry(folder)
                registry["issued_tags"] = sorted(reserved_issued | set(plan.tags))
                for tag in plan.tags:
                    registry.get('released_files',{}).pop(str(tag),None)
                registry["batches"].append({"folder": destination.name, "tags": plan.tags, "created_at":manifest["created_at"]})
                temp = folder / (".registry_" + uuid.uuid4().hex + ".tmp")
                try:
                    temp.write_text(json.dumps(registry,ensure_ascii=False,indent=2),encoding="utf-8")
                    os.replace(temp, folder / REGISTRY)
                finally:
                    if temp.exists(): temp.unlink()
            except OSError:
                warning = "DXF созданы. Реестр не обновлён; номера учитываются по созданным файлам. Не переносите их из этой папки до обновления карты."
            return ExportResult(str(destination), plan.tags, warning)
        finally:
            if not committed and staging.is_dir() and staging.resolve().parent == folder and staging.name.startswith(".AGV_pending_"):
                shutil.rmtree(staging)
