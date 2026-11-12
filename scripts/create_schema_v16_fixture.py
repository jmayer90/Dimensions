"""Create the released 0.7.1/schema-v16 migration fixture inside Blender.

The retained 0.7.1 archive is the authority for the saved shape. The script
registers that released extension and builds one scene with a styled linear
dimension, a guide line, a guide point, and non-default vector-export and sheet
settings, so the schema-v17 Label Font and Include Render step can be verified
against data written by the released code rather than by the current working tree.
"""

from pathlib import Path
import sys
import tempfile
import zipfile

import bpy
from mathutils import Vector


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = REPOSITORY_ROOT / "builds" / "dimensions-0.7.1.zip"
OUTPUT_FIXTURE = REPOSITORY_ROOT / "tests" / "fixtures" / "schema-v16-0.7.1.blend"
EXPECTED_SCHEMA_VERSION = 16


def _build_scene():
    from dimensions.anchors import set_anchor
    from dimensions.collections import (
        create_dimension_object,
        create_guide_object,
        create_guide_point_object,
    )
    from dimensions.scene_sync import sync_scene_objects

    context = bpy.context
    scene = context.scene
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    mesh = bpy.data.meshes.new("Fixture Block")
    mesh.from_pydata(
        [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)],
        [],
        [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],
    )
    block = bpy.data.objects.new("Fixture Block", mesh)
    scene.collection.objects.link(block)

    linear = create_dimension_object(context, "DIM Linear 0.7.1")
    props = linear.dimension_props
    set_anchor(props.start, block, 0)
    set_anchor(props.end, block, 1)
    props.dimension_type = "X"
    props.offset_distance = 0.4
    props.override_color = True
    props.color = (0.1, 0.3, 0.8, 1.0)
    props.custom_text = "Fixture note"

    guide = create_guide_object(context, "Guide Line 0.7.1")
    guide.location = (0.0, -3.0, 0.0)
    point = create_guide_point_object(context, "Guide Point 0.7.1")
    point.location = Vector((2.0, -3.0, 0.0))

    settings = scene.dimensions_settings
    settings.vector_paper_size = "A3"
    settings.vector_orientation = "LANDSCAPE"
    settings.vector_scale_denominator = 25.0
    settings.vector_text_height_mm = 5.0
    settings.sheet_title_block_enabled = True
    settings.sheet_drawing_title = "Fixture Sheet"
    settings.sheet_date = "2026-10-02"

    sync_scene_objects(scene)
    sync_scene_objects(scene)


def main():
    if not ARCHIVE.is_file():
        raise FileNotFoundError(f"Required released artifact is missing: {ARCHIVE}")
    if OUTPUT_FIXTURE.exists():
        raise FileExistsError(f"Refusing to overwrite the released-file fixture: {OUTPUT_FIXTURE}")

    with tempfile.TemporaryDirectory(prefix="dimensions-schema-v16-") as temporary:
        package_directory = Path(temporary) / "dimensions"
        package_directory.mkdir()
        with zipfile.ZipFile(ARCHIVE) as archive:
            archive.extractall(package_directory)

        sys.path.insert(0, temporary)
        try:
            import dimensions

            imported_package = Path(dimensions.__file__).resolve().parent
            if imported_package != package_directory.resolve():
                raise RuntimeError(
                    f"Fixture generation imported the wrong Dimensions package: {imported_package}"
                )
            dimensions.register()
            _build_scene()
            actual_version = bpy.context.scene.dimensions_settings.schema_version
            if actual_version != EXPECTED_SCHEMA_VERSION:
                raise RuntimeError(
                    f"The retained 0.7.1 extension did not produce schema v16: got schema v{actual_version}"
                )
            bpy.ops.wm.save_as_mainfile(filepath=str(OUTPUT_FIXTURE))
        finally:
            sys.path.remove(temporary)

    print(f"Created released migration fixture: {OUTPUT_FIXTURE}")


if __name__ == "__main__":
    main()
