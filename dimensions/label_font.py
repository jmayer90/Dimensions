"""Filled vector label outlines from Blender's own font engine.

Generated output and vector export draw labels in the same typeface as the
viewport overlay — Blender's interface font, Inter unless Preferences name a
custom Interface Font — unless the scene names a Label Font. A temporary
Blender text curve lays out each line and is converted to its
filled mesh; the mesh boundary becomes closed outline polygons. Holes, such as
the counter of an ``O``, are bridged into their outer contour, so every backend
can fill each polygon on its own without a fill rule.

Text heights are cap heights: a height of 3.5 makes a capital ``H`` 3.5 units
tall, following drafting lettering practice. ``origin`` is the horizontal
alignment point on the first line's baseline, and further lines advance along
``-y_axis``.
"""

import os
from math import sqrt

import bpy


BUILTIN_FONT_PATH = "<builtin>"
INTERFACE_FONT_FILE = "Inter.woff2"
# Segments per glyph curve span; smooth at drafting sizes with half Blender's default points.
CURVE_RESOLUTION = 6
LINE_ADVANCE = 1.45
_FALLBACK_CAP_HEIGHT = 0.7
_CACHE_LIMIT = 4096
_LAYOUT_NAME = "Dimensions Label Layout"

_line_cache = {}
_cap_height_cache = {}


def interface_font_path():
    """Return the font file the viewport overlay draws with.

    That is the custom Interface Font from Preferences when one is set and
    exists, otherwise Blender's bundled Inter, otherwise Blender's built-in text
    font.
    """
    try:
        custom = bpy.context.preferences.view.font_path_ui
    except AttributeError:
        custom = ""
    if custom and os.path.isfile(bpy.path.abspath(custom)):
        return bpy.path.abspath(custom)
    fonts = bpy.utils.system_resource("DATAFILES", path="fonts")
    bundled = os.path.join(fonts, INTERFACE_FONT_FILE) if fonts else ""
    return bundled if bundled and os.path.isfile(bundled) else BUILTIN_FONT_PATH


def _usable(font):
    try:
        return font.name_full in bpy.data.fonts and not getattr(font, "is_missing", False)
    except ReferenceError:
        return False


def resolve_font(font=None):
    """Return ``font`` when it is a usable VectorFont, otherwise the interface font."""
    if font is not None and _usable(font):
        return font
    path = interface_font_path()
    try:
        return bpy.data.fonts.load(path, check_existing=True)
    except RuntimeError:
        return bpy.data.fonts.load(BUILTIN_FONT_PATH, check_existing=True)


def scene_label_font(scene):
    """Return the Label Font chosen for ``scene``, or None for the interface font."""
    settings = getattr(scene, "dimensions_settings", None)
    return getattr(settings, "label_font", None) if settings is not None else None


def _font_key(font):
    return (font.name_full, font.filepath)


def _remember(cache, key, value):
    if len(cache) >= _CACHE_LIMIT:
        cache.clear()
    cache[key] = value
    return value


class _LineLayout:
    """One temporary Blender text object reused for every line of a label."""

    def __init__(self, font):
        self.font = font
        self.curve = None
        self.object = None

    def __enter__(self):
        self.curve = bpy.data.curves.new(_LAYOUT_NAME, "FONT")
        self.curve.font = self.font
        self.curve.size = 1.0
        self.curve.align_x = "LEFT"
        self.curve.align_y = "TOP_BASELINE"
        self.curve.resolution_u = CURVE_RESOLUTION
        self.object = bpy.data.objects.new(_LAYOUT_NAME, self.curve)
        return self

    def outline(self, line):
        self.curve.body = line
        mesh = bpy.data.meshes.new_from_object(self.object)
        try:
            return _boundary_polygons(mesh)
        finally:
            bpy.data.meshes.remove(mesh)

    def __exit__(self, *_exc):
        if self.object is not None:
            bpy.data.objects.remove(self.object)
        if self.curve is not None:
            bpy.data.curves.remove(self.curve)
        return False


def _signed_area(loop):
    return 0.5 * sum(
        x0 * y1 - x1 * y0
        for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1])
    )


def _point_in_polygon(point, polygon):
    x, y = point
    inside = False
    for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def _boundary_loops(mesh):
    """Return the mesh's boundary loops, following face winding."""
    import numpy

    loop_count = len(mesh.loops)
    polygon_count = len(mesh.polygons)
    if not loop_count or not polygon_count:
        return []
    loop_vertices = numpy.empty(loop_count, dtype=numpy.int32)
    loop_edges = numpy.empty(loop_count, dtype=numpy.int32)
    starts = numpy.empty(polygon_count, dtype=numpy.int32)
    totals = numpy.empty(polygon_count, dtype=numpy.int32)
    coordinates = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.loops.foreach_get("vertex_index", loop_vertices)
    mesh.loops.foreach_get("edge_index", loop_edges)
    mesh.polygons.foreach_get("loop_start", starts)
    mesh.polygons.foreach_get("loop_total", totals)
    mesh.vertices.foreach_get("co", coordinates)

    edge_use = numpy.bincount(loop_edges, minlength=len(mesh.edges))
    owner = numpy.repeat(numpy.arange(polygon_count), totals)
    position = numpy.arange(loop_count) - starts[owner]
    next_loop = starts[owner] + (position + 1) % totals[owner]
    boundary = edge_use[loop_edges] == 1
    following = {}
    for source, target in zip(
        loop_vertices[boundary].tolist(), loop_vertices[next_loop[boundary]].tolist(),
    ):
        following.setdefault(source, []).append(target)

    coordinates = [tuple(point) for point in coordinates.reshape(-1, 3)[:, :2].tolist()]
    loops = []
    while following:
        first = next(iter(following))
        vertex = first
        loop = []
        while True:
            targets = following.get(vertex)
            if not targets:
                break
            loop.append(coordinates[vertex])
            target = targets.pop()
            if not targets:
                del following[vertex]
            vertex = target
            if vertex == first:
                break
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def _segments_cross(a, b, c, d):
    def orientation(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    d1 = orientation(c, d, a)
    d2 = orientation(c, d, b)
    d3 = orientation(a, b, c)
    d4 = orientation(a, b, d)
    return d1 * d2 < 0.0 and d3 * d4 < 0.0


def _loop_edges(loop):
    return list(zip(loop, loop[1:] + loop[:1]))


def _bridge_vertex(outer, point, obstacles):
    """Return the index of an outer vertex reachable from ``point`` without crossing an edge."""
    candidates = sorted(
        range(len(outer)),
        key=lambda index: (outer[index][0] - point[0]) ** 2 + (outer[index][1] - point[1]) ** 2,
    )
    edges = _loop_edges(outer) + obstacles
    for index in candidates:
        target = outer[index]
        if all(
            not _segments_cross(point, target, first, second)
            for first, second in edges
            if target not in (first, second) and point not in (first, second)
        ):
            return index
    return candidates[0]


def _bridge_holes(outer, holes):
    """Merge holes into one simple polygon with zero-width bridges."""
    merged = list(outer)
    pending = sorted(holes, key=lambda loop: -max(x for x, _y in loop))
    for position, hole in enumerate(pending):
        hole_index = max(range(len(hole)), key=lambda index: (hole[index][0], -hole[index][1]))
        point = hole[hole_index]
        obstacles = [edge for loop in pending[position:] for edge in _loop_edges(loop)]
        outer_index = _bridge_vertex(merged, point, obstacles)
        rotated = hole[hole_index:] + hole[:hole_index]
        merged = (
            merged[:outer_index + 1]
            + rotated
            + [point, merged[outer_index]]
            + merged[outer_index + 1:]
        )
    return tuple(merged)


def _boundary_polygons(mesh):
    """Return closed fill polygons with holes bridged into their outer contour."""
    loops = _boundary_loops(mesh)
    if not loops:
        return ()
    areas = [_signed_area(loop) for loop in loops]
    if sum(areas) < 0.0:
        loops = [loop[::-1] for loop in loops]
        areas = [-area for area in areas]
    outers = [index for index, area in enumerate(areas) if area > 0.0]
    holes = {index: [] for index in outers}
    for index, area in enumerate(areas):
        if area >= 0.0:
            continue
        containing = [
            outer for outer in outers
            if _point_in_polygon(loops[index][0], loops[outer])
        ]
        if containing:
            holes[min(containing, key=lambda outer: areas[outer])].append(loops[index])
    return tuple(_bridge_holes(loops[outer], holes[outer]) for outer in outers)


def _cap_height(font, layout):
    key = _font_key(font)
    cached = _cap_height_cache.get(key)
    if cached is not None:
        return cached
    polygons = layout.outline("H")
    height = max((y for polygon in polygons for _x, y in polygon), default=0.0)
    return _remember(_cap_height_cache, key, height if height > 1e-6 else _FALLBACK_CAP_HEIGHT)


def _line_outline(font, layout, line):
    """Return ``(polygons, ink bounds)`` for one line in cap-height units."""
    key = (_font_key(font), line)
    cached = _line_cache.get(key)
    if cached is not None:
        return cached
    cap_height = _cap_height(font, layout)
    polygons = tuple(
        tuple((x / cap_height, y / cap_height) for x, y in polygon)
        for polygon in (layout.outline(line) if line.strip() else ())
    )
    points = [point for polygon in polygons for point in polygon]
    bounds = None if not points else (
        min(x for x, _y in points),
        max(x for x, _y in points),
        min(y for _x, y in points),
        max(y for _x, y in points),
    )
    return _remember(_line_cache, key, (polygons, bounds))


def _normalized_lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _layout_lines(text, font):
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    font = resolve_font(font)
    lines = _normalized_lines(text)
    cached = [_line_cache.get((_font_key(font), line)) for line in lines]
    if all(entry is not None for entry in cached) and _font_key(font) in _cap_height_cache:
        return cached
    with _LineLayout(font) as layout:
        return [_line_outline(font, layout, line) for line in lines]


def _positive_height(height):
    try:
        height = float(height)
    except (TypeError, ValueError):
        raise ValueError("height must be greater than zero") from None
    if height <= 0.0:
        raise ValueError("height must be greater than zero")
    return height


def text_block_extent(text, height, font=None):
    """Return ``(width, bottom, top)`` of the inked block relative to the first baseline."""
    height = _positive_height(height)
    lines = _layout_lines(text, font)
    width = 0.0
    bottom = top = None
    for index, (_polygons, bounds) in enumerate(lines):
        if bounds is None:
            continue
        left, right, low, high = bounds
        width = max(width, right - left)
        offset = -index * LINE_ADVANCE
        bottom = low + offset if bottom is None else min(bottom, low + offset)
        top = high + offset if top is None else max(top, high + offset)
    if bottom is None:
        return 0.0, 0.0, 0.0
    return width * height, bottom * height, top * height


def text_block_dimensions(text, height, font=None):
    """Return the inked width and height of a text block."""
    width, bottom, top = text_block_extent(text, height, font)
    return width, top - bottom


def _vector(value, name):
    try:
        vector = tuple(float(component) for component in value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must contain three numeric components") from None
    if len(vector) != 3:
        raise ValueError(f"{name} must contain three numeric components")
    return vector


def _unit_vector(value, name):
    vector = _vector(value, name)
    length = sqrt(sum(component * component for component in vector))
    if length <= 1e-9:
        raise ValueError(f"{name} must be non-zero")
    return tuple(component / length for component in vector)


def text_outlines(text, origin, x_axis, y_axis, height, align="CENTER", font=None):
    """Return closed world-space fill polygons for ``text``."""
    height = _positive_height(height)
    align = str(align).upper()
    if align not in {"CENTER", "LEFT", "RIGHT"}:
        raise ValueError("align must be CENTER, LEFT, or RIGHT")
    origin = _vector(origin, "origin")
    x_axis = _unit_vector(x_axis, "x_axis")
    y_axis = _unit_vector(y_axis, "y_axis")
    polygons = []
    for index, (line_polygons, bounds) in enumerate(_layout_lines(text, font)):
        if bounds is None:
            continue
        left, right, _low, _high = bounds
        if align == "CENTER":
            shift = -(left + right) * 0.5
        elif align == "RIGHT":
            shift = -right
        else:
            shift = -left
        baseline = -index * LINE_ADVANCE
        for polygon in line_polygons:
            polygons.append(tuple(
                tuple(
                    origin[axis]
                    + (x_axis[axis] * (x + shift) + y_axis[axis] * (y + baseline)) * height
                    for axis in range(3)
                )
                for x, y in polygon
            ))
    return tuple(polygons)


def clear_cache():
    """Forget cached outlines, for example after a font file is replaced."""
    _line_cache.clear()
    _cap_height_cache.clear()
