"""Scale-correct SVG and PDF documents from Dimensions output strokes.

Annotations print on white paper, so a color too light to read there (the
default white, for example) prints black, as white prints black in CAD plotting.
An optional raster underlay — a render of the camera frame — is placed exactly
under the camera frame on the page; over a predominantly dark render the
annotation colors are kept as chosen.
"""

from base64 import b64encode
from dataclasses import dataclass
from html import escape
from math import isfinite
from struct import pack
from zlib import compress, crc32

from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

from .grease_pencil_output import OutputStroke
from .sheet_layout import SheetStroke


PAPER_SIZES_MM = {
    "A4": (210.0, 297.0),
    "A3": (297.0, 420.0),
    "LETTER": (215.9, 279.4),
}
PAPER_INK_LUMINANCE_LIMIT = 0.6
DARK_UNDERLAY_LUMINANCE = 0.5
_UNDERLAY_SAMPLES = 4096


class VectorExportError(ValueError):
    """Expected configuration or framing error suitable for an operator warning."""


@dataclass(frozen=True)
class PageStroke:
    points: tuple
    color: tuple
    line_width_mm: float
    role: str = "ANNOTATION"
    fill: bool = False


@dataclass(frozen=True)
class RasterImage:
    """An 8-bit RGB image stored top row first, as ``width × height × 3`` bytes."""

    width_px: int
    height_px: int
    rgb: bytes

    def __post_init__(self):
        if self.width_px <= 0 or self.height_px <= 0:
            raise VectorExportError("The render underlay has no pixels")
        if len(self.rgb) != self.width_px * self.height_px * 3:
            raise VectorExportError("The render underlay pixel data is incomplete")

    def mean_luminance(self):
        """Return the approximate mean luminance, 0 to 1, from evenly spaced pixels."""
        pixel_count = self.width_px * self.height_px
        step = max(1, pixel_count // _UNDERLAY_SAMPLES)
        total = 0.0
        samples = 0
        for index in range(0, pixel_count, step):
            offset = index * 3
            red, green, blue = self.rgb[offset:offset + 3]
            total += 0.2126 * red + 0.7152 * green + 0.0722 * blue
            samples += 1
        return total / (samples * 255.0)


@dataclass(frozen=True)
class PageImage:
    """A raster placed on the page at ``bounds_mm`` = (left, top, width, height)."""

    image: RasterImage
    bounds_mm: tuple


@dataclass(frozen=True)
class VectorDocument:
    width_mm: float
    height_mm: float
    strokes: tuple
    annotation_count: int = 0
    skipped_count: int = 0
    outside_count: int = 0
    underlay: PageImage = None


def _normalized_color(color):
    try:
        channels = tuple(float(channel) for channel in color)
    except (TypeError, ValueError):
        raise VectorExportError("Stroke color must contain three or four numeric channels") from None
    if len(channels) not in {3, 4} or not all(isfinite(channel) for channel in channels):
        raise VectorExportError("Stroke color must contain three or four finite numeric channels")
    if len(channels) == 3:
        channels += (1.0,)
    return tuple(max(0.0, min(1.0, channel)) for channel in channels)


def paper_ink(color):
    """Return the color an annotation prints in on white paper.

    Colors whose luminance makes them unreadable on white — Dimensions' default
    white among them — print black. Other colors and opacity are kept.
    """
    red, green, blue, alpha = _normalized_color(color)
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    if luminance >= PAPER_INK_LUMINANCE_LIMIT:
        return (0.0, 0.0, 0.0, alpha)
    return (red, green, blue, alpha)


def paper_dimensions_mm(paper_size, orientation):
    try:
        width, height = PAPER_SIZES_MM[paper_size]
    except KeyError as error:
        raise VectorExportError(f"Unsupported paper size: {paper_size}") from error
    if orientation == "LANDSCAPE":
        return height, width
    if orientation != "PORTRAIT":
        raise VectorExportError(f"Unsupported paper orientation: {orientation}")
    return width, height


def model_to_paper_factor(scene, scale_denominator):
    """Return paper millimetres per Blender unit at a 1:N drawing scale."""
    denominator = float(scale_denominator)
    if not isfinite(denominator) or denominator <= 0.0:
        raise VectorExportError("Drawing scale must be greater than zero")
    scale_length = float(getattr(scene.unit_settings, "scale_length", 1.0))
    if not isfinite(scale_length) or scale_length <= 0.0:
        raise VectorExportError("Scene unit scale must be greater than zero")
    return scale_length * 1000.0 / denominator


def paper_mm_to_model(scene, paper_mm, scale_denominator):
    return float(paper_mm) / model_to_paper_factor(scene, scale_denominator)


def _camera_frame_world_size(scene, camera):
    if camera is None or camera.type != "CAMERA":
        raise VectorExportError("Set an active camera before exporting")
    if camera.data.type != "ORTHO":
        raise VectorExportError("Use an orthographic camera for scale-correct vector export")

    rotation = camera.matrix_world.to_quaternion()
    center = camera.matrix_world.translation + rotation @ Vector((0.0, 0.0, -1.0))
    center_ndc = world_to_camera_view(scene, camera, center)
    x_ndc = world_to_camera_view(scene, camera, center + rotation @ Vector((1.0, 0.0, 0.0)))
    y_ndc = world_to_camera_view(scene, camera, center + rotation @ Vector((0.0, 1.0, 0.0)))
    x_delta = abs(float(x_ndc.x - center_ndc.x))
    y_delta = abs(float(y_ndc.y - center_ndc.y))
    if x_delta <= 1e-12 or y_delta <= 1e-12:
        raise VectorExportError("The active camera frame could not be resolved")
    return 1.0 / x_delta, 1.0 / y_delta


def camera_frame_fits_page(scene, camera, width_mm, height_mm, scale_denominator, annotation_bounds=None):
    factor = model_to_paper_factor(scene, scale_denominator)
    frame_width_world, frame_height_world = _camera_frame_world_size(scene, camera)
    if annotation_bounds is not None:
        left, top, right, bottom = annotation_bounds
        width_mm, height_mm = right - left, bottom - top
    return (
        frame_width_world * factor <= float(width_mm) + 1e-6
        and frame_height_world * factor <= float(height_mm) + 1e-6
    )


def _clip_segment(first, second):
    """Liang-Barsky clip against the normalized camera frame."""
    x0, y0 = first
    x1, y1 = second
    dx = x1 - x0
    dy = y1 - y0
    lower = 0.0
    upper = 1.0
    for p, q in ((-dx, x0), (dx, 1.0 - x0), (-dy, y0), (dy, 1.0 - y0)):
        if abs(p) <= 1e-15:
            if q < 0.0:
                return None
            continue
        ratio = q / p
        if p < 0.0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
        if lower > upper:
            return None
    return (
        (x0 + lower * dx, y0 + lower * dy),
        (x0 + upper * dx, y0 + upper * dy),
    )


def _cross_x(first, second, x):
    ratio = (x - first[0]) / (second[0] - first[0])
    return (x, first[1] + (second[1] - first[1]) * ratio)


def _cross_y(first, second, y):
    ratio = (y - first[1]) / (second[1] - first[1])
    return (first[0] + (second[0] - first[0]) * ratio, y)


_FRAME_EDGES = (
    (lambda point: point[0] >= 0.0, lambda a, b: _cross_x(a, b, 0.0)),
    (lambda point: point[0] <= 1.0, lambda a, b: _cross_x(a, b, 1.0)),
    (lambda point: point[1] >= 0.0, lambda a, b: _cross_y(a, b, 0.0)),
    (lambda point: point[1] <= 1.0, lambda a, b: _cross_y(a, b, 1.0)),
)


def _clip_polygon(points):
    """Sutherland-Hodgman clip of a closed polygon against the normalized frame."""
    output = list(points)
    for inside, intersect in _FRAME_EDGES:
        source, output = output, []
        for index, current in enumerate(source):
            previous = source[index - 1]
            if inside(current):
                if not inside(previous):
                    output.append(intersect(previous, current))
                output.append(current)
            elif inside(previous):
                output.append(intersect(previous, current))
        if len(output) < 3:
            return None
    return tuple(output)


def _framed_fill(scene, camera, stroke):
    """Return the part of a filled world outline inside the normalized frame."""
    projected = [world_to_camera_view(scene, camera, Vector(point)) for point in stroke.points]
    if any(point.z < 0.0 for point in projected):
        return None
    return _clip_polygon([(point.x, point.y) for point in projected])


def _framed_segments(scene, camera, stroke):
    """Yield the parts of a world stroke inside the normalized camera frame."""
    projected = [world_to_camera_view(scene, camera, Vector(point)) for point in stroke.points]
    for first, second in zip(projected, projected[1:]):
        if first.z < 0.0 or second.z < 0.0:
            continue
        clipped = _clip_segment((first.x, first.y), (second.x, second.y))
        if clipped is not None:
            yield clipped


def _stroke_in_frame(scene, camera, stroke):
    if getattr(stroke, "fill", False):
        return _framed_fill(scene, camera, stroke) is not None
    return next(_framed_segments(scene, camera, stroke), None) is not None


def strokes_inside_camera_frame(scene, camera, strokes):
    """Return whether any part of ``strokes`` would appear on the exported page."""
    return any(_stroke_in_frame(scene, camera, stroke) for stroke in strokes)


def build_vector_document(
    scene,
    camera,
    strokes,
    *,
    paper_size="A4",
    orientation="PORTRAIT",
    scale_denominator=10.0,
    annotation_count=0,
    skipped_count=0,
    sheet_strokes=(),
    annotation_bounds=None,
    underlay=None,
):
    """Project world strokes through an orthographic camera onto a physical page.

    ``underlay`` is an optional :class:`RasterImage` of the camera frame, placed
    under the annotations at the same page rectangle as the frame.
    """
    width_mm, height_mm = paper_dimensions_mm(paper_size, orientation)
    factor = model_to_paper_factor(scene, scale_denominator)
    frame_width_world, frame_height_world = _camera_frame_world_size(scene, camera)
    frame_width_mm = frame_width_world * factor
    frame_height_mm = frame_height_world * factor
    if sheet_strokes and annotation_bounds is None:
        raise VectorExportError("Specify printable annotation bounds when exporting sheet furniture")
    if annotation_bounds is None:
        annotation_bounds = (0.0, 0.0, width_mm, height_mm)
    left_bound, top_bound, right_bound, bottom_bound = annotation_bounds
    if not (0.0 <= left_bound < right_bound <= width_mm and 0.0 <= top_bound < bottom_bound <= height_mm):
        raise VectorExportError("Printable annotation bounds must lie inside the page")
    if not camera_frame_fits_page(
        scene, camera, width_mm, height_mm, scale_denominator, annotation_bounds,
    ):
        raise VectorExportError(
            f"Camera frame is {frame_width_mm:.1f} × {frame_height_mm:.1f} mm at 1:{scale_denominator:g}; "
            "increase the drawing scale denominator, enlarge the printable area, or tighten the camera frame"
        )
    if underlay is not None and not isinstance(underlay, RasterImage):
        raise TypeError("underlay must be a RasterImage")

    left = left_bound + (right_bound - left_bound - frame_width_mm) * 0.5
    top = top_bound + (bottom_bound - top_bound - frame_height_mm) * 0.5

    def to_page(points):
        return tuple(
            (left + x * frame_width_mm, top + (1.0 - y) * frame_height_mm)
            for x, y in points
        )

    on_dark_render = underlay is not None and underlay.mean_luminance() < DARK_UNDERLAY_LUMINANCE
    page_strokes = []
    for stroke in strokes:
        if not isinstance(stroke, OutputStroke):
            raise TypeError("strokes must contain OutputStroke values")
        color = _normalized_color(stroke.color) if on_dark_render else paper_ink(stroke.color)
        line_width_mm = float(stroke.line_width) * factor
        if stroke.fill:
            clipped = _framed_fill(scene, camera, stroke)
            if clipped is not None:
                page_strokes.append(PageStroke(
                    points=to_page(clipped),
                    color=color,
                    line_width_mm=line_width_mm,
                    fill=True,
                ))
            continue
        for clipped in _framed_segments(scene, camera, stroke):
            page_strokes.append(PageStroke(
                points=to_page(clipped),
                color=color,
                line_width_mm=line_width_mm,
            ))
    if not page_strokes:
        raise VectorExportError("No valid annotation strokes fall inside the camera frame")
    for stroke in sheet_strokes:
        if not isinstance(stroke, SheetStroke):
            raise TypeError("sheet_strokes must contain SheetStroke values")
        page_strokes.append(PageStroke(
            points=stroke.points,
            color=_normalized_color(stroke.color),
            line_width_mm=stroke.line_width_mm,
            role=stroke.role,
            fill=stroke.fill,
        ))
    return VectorDocument(
        width_mm=width_mm,
        height_mm=height_mm,
        strokes=tuple(page_strokes),
        annotation_count=int(annotation_count),
        skipped_count=int(skipped_count),
        underlay=None if underlay is None else PageImage(
            underlay, (left, top, frame_width_mm, frame_height_mm),
        ),
    )


def png_bytes(image):
    """Encode a :class:`RasterImage` as an 8-bit RGB PNG."""
    row_length = image.width_px * 3
    raw = b"".join(
        b"\x00" + image.rgb[row * row_length:(row + 1) * row_length]
        for row in range(image.height_px)
    )

    def chunk(kind, data):
        return pack(">I", len(data)) + kind + data + pack(">I", crc32(kind + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", pack(">IIBBBBB", image.width_px, image.height_px, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def _hex_color(color):
    return "#{:02x}{:02x}{:02x}".format(
        *(round(max(0.0, min(1.0, channel)) * 255) for channel in color[:3])
    )


def svg_text(document):
    """Serialize a physical-size SVG using millimetres for page and stroke units."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" '
            f'width="{document.width_mm:g}mm" height="{document.height_mm:g}mm" '
            f'viewBox="0 0 {document.width_mm:g} {document.height_mm:g}">'
        ),
        (
            f'  <metadata>Dimensions vector export; annotations={document.annotation_count}; '
            f'skipped={document.skipped_count}</metadata>'
        ),
    ]
    if document.underlay is not None:
        left, top, width, height = document.underlay.bounds_mm
        encoded = b64encode(png_bytes(document.underlay.image)).decode("ascii")
        lines.append(
            f'  <image x="{left:.6f}" y="{top:.6f}" width="{width:.6f}" height="{height:.6f}" '
            f'preserveAspectRatio="none" xlink:href="data:image/png;base64,{encoded}" />'
        )
    lines.append('  <g fill="none" stroke-linecap="round" stroke-linejoin="round">')
    for stroke in document.strokes:
        points = " ".join(f"{x:.6f},{y:.6f}" for x, y in stroke.points)
        color = _hex_color(stroke.color)
        opacity = max(0.0, min(1.0, stroke.color[3]))
        if stroke.fill:
            lines.append(
                f'    <polygon points="{escape(points)}" fill="{color}" '
                f'fill-opacity="{opacity:.6f}" stroke="none" />'
            )
            continue
        lines.append(
            f'    <polyline points="{escape(points)}" stroke="{color}" '
            f'stroke-opacity="{opacity:.6f}" '
            f'stroke-width="{stroke.line_width_mm:.6f}" />'
        )
    lines.extend(("  </g>", "</svg>", ""))
    return "\n".join(lines)


def pdf_bytes(document):
    """Serialize a single-page PDF 1.4 with vector paths and an optional underlay."""
    points_per_mm = 72.0 / 25.4
    content = ["1 J", "1 j"]
    if document.underlay is not None:
        left, top, width, height = document.underlay.bounds_mm
        content.append(
            f"q {width * points_per_mm:.6f} 0 0 {height * points_per_mm:.6f} "
            f"{left * points_per_mm:.6f} {(document.height_mm - top - height) * points_per_mm:.6f} cm "
            "/Underlay Do Q"
        )
    for stroke in document.strokes:
        red = max(0.0, min(1.0, float(stroke.color[0])))
        green = max(0.0, min(1.0, float(stroke.color[1])))
        blue = max(0.0, min(1.0, float(stroke.color[2])))
        if stroke.fill:
            content.append(f"{red:.6f} {green:.6f} {blue:.6f} rg")
        else:
            content.append(f"{red:.6f} {green:.6f} {blue:.6f} RG")
            content.append(f"{stroke.line_width_mm * points_per_mm:.6f} w")
        first_x, first_y = stroke.points[0]
        content.append(
            f"{first_x * points_per_mm:.6f} "
            f"{(document.height_mm - first_y) * points_per_mm:.6f} m"
        )
        for x, y in stroke.points[1:]:
            content.append(
                f"{x * points_per_mm:.6f} "
                f"{(document.height_mm - y) * points_per_mm:.6f} l"
            )
        content.append("h f" if stroke.fill else "S")
    stream = ("\n".join(content) + "\n").encode("ascii")
    width_points = document.width_mm * points_per_mm
    height_points = document.height_mm * points_per_mm
    resources = "<< >>"
    if document.underlay is not None:
        resources = "<< /XObject << /Underlay 5 0 R >> >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_points:.6f} {height_points:.6f}] "
            f"/Resources {resources} /Contents 4 0 R >>"
        ).encode("ascii"),
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"endstream",
    ]
    if document.underlay is not None:
        image = document.underlay.image
        pixels = compress(image.rgb, 6)
        objects.append(
            (
                f"<< /Type /XObject /Subtype /Image /Width {image.width_px} "
                f"/Height {image.height_px} /ColorSpace /DeviceRGB /BitsPerComponent 8 "
                f"/Filter /FlateDecode /Length {len(pixels)} >>\nstream\n"
            ).encode("ascii")
            + pixels
            + b"\nendstream"
        )
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(output)


def write_svg(filepath, document):
    with open(filepath, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(svg_text(document))


def write_pdf(filepath, document):
    with open(filepath, "wb") as handle:
        handle.write(pdf_bytes(document))
