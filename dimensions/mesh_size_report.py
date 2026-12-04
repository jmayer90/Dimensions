"""Sizes of the selected mesh objects, shared by the HUD and its text export.

Length, Width, and Thickness are an object's evaluated bounding-box
dimensions sorted from largest to smallest, so a board reads the same way
however it is rotated in its own axes.
"""

from .properties import is_dimension_object, is_guide_object
from .units import format_length, format_volume
from .volume import VOLUME_APPROXIMATE, get_mesh_volume

SIZE_PRECISION = 3
TEXT_COLUMNS = ("Object", "Length", "Width", "Thickness")


def selected_size_objects(context):
    """Return the selected mesh objects the HUD reports, in selection order."""
    return [
        obj for obj in context.selected_objects
        if obj.type == "MESH" and not is_dimension_object(obj) and not is_guide_object(obj)
    ]


def sorted_dimensions(obj):
    """Return (length, width, thickness) in scene units, largest first."""
    return tuple(sorted((obj.dimensions.x, obj.dimensions.y, obj.dimensions.z), reverse=True))


def formatted_size(context, obj):
    """Return the Length, Width, and Thickness labels as the HUD shows them."""
    return tuple(format_length(context, value, SIZE_PRECISION) for value in sorted_dimensions(obj))


def formatted_volume(context, obj, depsgraph):
    volume, status = get_mesh_volume(obj, depsgraph)
    if volume is None:
        return "N/A"
    approximation = "~" if status == VOLUME_APPROXIMATE else ""
    return f"{approximation}{format_volume(context, volume, SIZE_PRECISION)}"


def _text_cell(value):
    return " ".join(str(value).replace("\t", " ").splitlines())


def size_report_text(context, objects, include_volume=False):
    """Return a tab-separated table of object sizes, one object per line.

    Tabs keep the file readable in a text editor and let it paste or open
    directly into a spreadsheet as a cutting list.
    """
    columns = TEXT_COLUMNS + (("Volume",) if include_volume else ())
    depsgraph = context.evaluated_depsgraph_get() if include_volume else None
    lines = ["\t".join(columns)]
    for obj in objects:
        cells = [obj.name, *formatted_size(context, obj)]
        if include_volume:
            cells.append(formatted_volume(context, obj, depsgraph))
        lines.append("\t".join(_text_cell(cell) for cell in cells))
    return "\n".join(lines) + "\n"
