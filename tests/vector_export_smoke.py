"""Focused OUT-02 physical-scale SVG and PDF export checks."""

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from time import perf_counter

import bpy
from mathutils import Vector


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import dimensions
from dimensions.anchors import set_world_anchor
from dimensions.collections import create_dimension_object
from dimensions.grease_pencil_output import OutputStroke
from dimensions.operators.export_vector import (
    DIMENSIONS_OT_ExportSVG,
    build_scene_vector_document,
    vector_output_strokes,
)
from support.operator_harness import make_operator_harness
from dimensions.sheet_layout import SheetMetadata
from dimensions.vector_export import (
    RasterImage,
    VectorExportError,
    build_vector_document,
    paper_dimensions_mm,
    paper_ink,
    pdf_bytes,
    png_bytes,
    svg_text,
)


class DimensionsVectorExportTests(unittest.TestCase):
    def setUp(self):
        self.scene = bpy.context.scene
        self.created = []
        self.original_camera = self.scene.camera
        self.original_scale_length = self.scene.unit_settings.scale_length
        camera_data = bpy.data.cameras.new(f"OUT-02 Camera {self._testMethodName}")
        camera_data.type = "ORTHO"
        camera_data.ortho_scale = 1.0
        self.camera = bpy.data.objects.new(f"OUT-02 Camera {self._testMethodName}", camera_data)
        self.scene.collection.objects.link(self.camera)
        self.camera.location = (0.0, 0.0, 10.0)
        self.scene.camera = self.camera
        self.scene.render.resolution_x = 1000
        self.scene.render.resolution_y = 1000
        self.scene.render.resolution_percentage = 100
        self.scene.unit_settings.scale_length = 1.0
        settings = self.scene.dimensions_settings
        settings.output_scope = "VISIBLE"
        settings.vector_paper_size = "A4"
        settings.vector_orientation = "PORTRAIT"
        settings.vector_scale_denominator = 10.0
        settings.vector_line_width_mm = 0.25
        settings.vector_text_height_mm = 3.5
        settings.vector_arrow_size_mm = 2.5
        settings.sheet_border_enabled = False
        settings.sheet_title_block_enabled = False
        settings.sheet_margin_mm = 10.0
        settings.sheet_title_block_width_mm = 80.0
        settings.sheet_title_block_height_mm = 30.0
        settings.sheet_drawing_title = ""
        settings.sheet_drawing_number = ""
        settings.sheet_revision = ""
        settings.sheet_author = ""
        settings.sheet_date = ""
        settings.vector_include_render = False
        settings.label_font = None

    def tearDown(self):
        for obj in reversed(self.created):
            if bpy.data.objects.get(obj.name) is not None:
                bpy.data.objects.remove(obj, do_unlink=True)
        camera_data = self.camera.data
        if bpy.data.objects.get(self.camera.name) is not None:
            bpy.data.objects.remove(self.camera, do_unlink=True)
        if camera_data.users == 0:
            bpy.data.cameras.remove(camera_data)
        self.scene.camera = self.original_camera
        self.scene.unit_settings.scale_length = self.original_scale_length

    def _dimension(self, name, start=(-0.05, 0.0, 0.0), end=(0.05, 0.0, 0.0)):
        dimension = create_dimension_object(bpy.context, name)
        set_world_anchor(dimension.dimension_props.start, Vector(start))
        set_world_anchor(dimension.dimension_props.end, Vector(end))
        dimension.dimension_props.offset_distance = 0.0
        self.created.append(dimension)
        return dimension

    def _document_for_stroke(self, stroke, **overrides):
        options = {
            "paper_size": "A4",
            "orientation": "PORTRAIT",
            "scale_denominator": 10.0,
            "annotation_count": 1,
        }
        options.update(overrides)
        self.camera.data.ortho_scale = 0.2
        return build_vector_document(self.scene, self.camera, (stroke,), **options)

    def test_one_hundred_millimetres_at_one_to_ten_spans_ten_millimetres(self):
        document = self._document_for_stroke(OutputStroke(
            points=(Vector((-0.05, 0.0, 0.0)), Vector((0.05, 0.0, 0.0))),
            color=(0.2, 0.4, 0.6, 1.0),
            line_width=0.0025,
        ))
        root = ET.fromstring(svg_text(document))
        polyline = root.find(".//{http://www.w3.org/2000/svg}polyline")
        points = [tuple(map(float, value.split(","))) for value in polyline.attrib["points"].split()]
        self.assertAlmostEqual(abs(points[1][0] - points[0][0]), 10.0, places=5)
        self.assertEqual(root.attrib["width"], "210mm")
        self.assertEqual(root.attrib["height"], "297mm")
        self.assertEqual(polyline.attrib["stroke"], "#336699")
        self.assertAlmostEqual(float(polyline.attrib["stroke-width"]), 0.25, places=6)

    def test_paper_size_and_orientation_are_physical(self):
        self.assertEqual(paper_dimensions_mm("A4", "PORTRAIT"), (210.0, 297.0))
        self.assertEqual(paper_dimensions_mm("A4", "LANDSCAPE"), (297.0, 210.0))
        self.assertEqual(paper_dimensions_mm("A3", "PORTRAIT"), (297.0, 420.0))
        self.assertEqual(paper_dimensions_mm("LETTER", "LANDSCAPE"), (279.4, 215.9))

    def test_rgb_and_rgba_colors_normalize_before_serialization(self):
        points = (Vector((-0.05, 0.0, 0.0)), Vector((0.05, 0.0, 0.0)))
        rgb = self._document_for_stroke(OutputStroke(
            points=points, color=(0.2, 0.4, 0.6), line_width=0.0025,
        ))
        rgba = self._document_for_stroke(OutputStroke(
            points=points, color=(0.2, 0.4, 0.6, 1.0), line_width=0.0025,
        ))
        self.assertEqual(rgb.strokes, rgba.strokes)
        self.assertEqual(svg_text(rgb), svg_text(rgba))
        self.assertEqual(pdf_bytes(rgb), pdf_bytes(rgba))

    def test_invalid_color_channel_counts_fail_before_serialization(self):
        for color in (
            (0.2, 0.4),
            (0.2, 0.4, 0.6, 0.8, 1.0),
            (float("nan"), 0.4, 0.6),
            (float("inf"), 0.4, 0.6, 1.0),
        ):
            with self.subTest(color=color), self.assertRaisesRegex(
                VectorExportError, "three or four",
            ):
                self._document_for_stroke(OutputStroke(
                    points=(Vector((-0.05, 0, 0)), Vector((0.05, 0, 0))),
                    color=color,
                    line_width=0.0025,
                ))

        with self.assertRaisesRegex(VectorExportError, "three or four"):
            self._document_for_stroke(OutputStroke(
                points=(Vector((100, 100, 0)), Vector((101, 100, 0))),
                color=(0.2, 0.4),
                line_width=0.0025,
            ))

    def test_pdf_is_single_page_with_the_selected_media_box(self):
        document = self._document_for_stroke(OutputStroke(
            points=(Vector((-0.05, 0.0, 0.0)), Vector((0.05, 0.0, 0.0))),
            color=(1.0, 0.0, 0.0, 1.0),
            line_width=0.0025,
        ), paper_size="A3", orientation="LANDSCAPE")
        data = pdf_bytes(document)
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"/Count 1", data)
        self.assertIn(b"/MediaBox [0 0 1190.551181 841.889764]", data)

    def test_operator_exports_valid_svg_and_pdf_with_font_labels(self):
        dimension = self._dimension("DIM OUT-02 Operator")
        dimension.dimension_props.color = (0.1, 0.7, 0.3, 1.0)
        dimension.dimension_props.custom_text = "TEST"
        self.camera.data.ortho_scale = 1.0
        with tempfile.TemporaryDirectory(prefix="dimensions-vector-export-") as directory:
            svg_path = Path(directory) / "drawing.svg"
            pdf_path = Path(directory) / "drawing.pdf"
            self.assertEqual(
                bpy.ops.dimensions.export_svg(filepath=str(svg_path)),
                {"FINISHED"},
            )
            self.assertEqual(
                bpy.ops.dimensions.export_pdf(filepath=str(pdf_path)),
                {"FINISHED"},
            )
            root = ET.parse(svg_path).getroot()
            polylines = root.findall(".//{http://www.w3.org/2000/svg}polyline")
            polygons = root.findall(".//{http://www.w3.org/2000/svg}polygon")
            self.assertGreaterEqual(len(polylines), 3)
            self.assertGreaterEqual(len(polygons), 4, "TEST and the value are filled outlines")
            self.assertEqual({polygon.get("stroke") for polygon in polygons}, {"none"})
            self.assertEqual(root.findall(".//{http://www.w3.org/2000/svg}text"), [])
            self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF-1.4"))

    def test_sheet_controls_are_independent_and_svg_pdf_serialize_the_same_strokes(self):
        self._dimension("DIM OUT-05 Sheet Parity")
        settings = self.scene.dimensions_settings
        self.camera.data.ortho_scale = 1.0

        settings.sheet_border_enabled = True
        border_document = build_scene_vector_document(bpy.context)
        self.assertEqual(
            [stroke.role for stroke in border_document.strokes].count("BORDER"), 1,
        )
        self.assertFalse(any(
            stroke.role.startswith("TITLE") or stroke.role.startswith("TEXT_")
            for stroke in border_document.strokes
        ))

        settings.sheet_border_enabled = False
        settings.sheet_title_block_enabled = True
        settings.sheet_drawing_title = "BRACKET"
        settings.sheet_drawing_number = "D-100"
        settings.sheet_revision = "A"
        settings.sheet_author = "Ada Lovelace"
        settings.sheet_date = "2026-08-29"
        settings.vector_scale_denominator = 100000.0
        document = build_scene_vector_document(bpy.context)
        roles = {stroke.role for stroke in document.strokes}
        self.assertNotIn("BORDER", roles)
        self.assertIn("TITLE_BLOCK", roles)
        for role in (
            "TEXT_TITLE", "TEXT_DRAWING_NUMBER", "TEXT_REVISION",
            "TEXT_AUTHOR", "TEXT_DATE", "TEXT_SCALE",
        ):
            self.assertIn(role, roles)

        root = ET.fromstring(svg_text(document))
        polylines = root.findall(".//{http://www.w3.org/2000/svg}polyline")
        polygons = root.findall(".//{http://www.w3.org/2000/svg}polygon")
        pdf = pdf_bytes(document)
        fills = sum(1 for stroke in document.strokes if stroke.fill)
        self.assertGreater(fills, 0)
        self.assertEqual(len(polylines), len(document.strokes) - fills)
        self.assertEqual(len(polygons), fills)
        self.assertEqual(pdf.count(b"\nS\n"), len(document.strokes) - fills)
        self.assertEqual(pdf.count(b"\nh f\n"), fills)
        self.assertIn(b"/Count 1", pdf)

    def test_sheet_geometry_is_physical_and_moves_annotations_clear_of_furniture(self):
        self._dimension("DIM OUT-05 Physical Invariance")
        settings = self.scene.dimensions_settings
        self.camera.data.ortho_scale = 0.1
        baseline = build_scene_vector_document(bpy.context)
        baseline_annotations = tuple(
            stroke for stroke in baseline.strokes if stroke.role == "ANNOTATION"
        )

        settings.sheet_border_enabled = True
        settings.sheet_title_block_enabled = True
        settings.sheet_drawing_title = "PART"
        settings.sheet_drawing_number = "D-1"
        settings.sheet_revision = "A"
        settings.sheet_author = "ADA"
        settings.sheet_date = "2026-08-29"
        with_sheet = build_scene_vector_document(bpy.context)
        shifted_annotations = tuple(
            stroke for stroke in with_sheet.strokes if stroke.role == "ANNOTATION"
        )
        self.assertEqual(len(shifted_annotations), len(baseline_annotations))
        self.assertNotEqual(shifted_annotations, baseline_annotations)
        from dimensions.sheet_layout import annotation_bounds_for_frame, build_sheet_layout
        from dimensions.vector_export import _camera_frame_world_size

        frame_width, frame_height = _camera_frame_world_size(self.scene, self.camera)
        layout = build_sheet_layout(210, 297, metadata=SheetMetadata(
            title="PART", drawing_number="D-1", revision="A", author="ADA",
            date="2026-08-29", scale="1:10",
        ))
        left, top, right, bottom = annotation_bounds_for_frame(layout, frame_width, frame_height)
        for stroke in shifted_annotations:
            for x, y in stroke.points:
                self.assertGreaterEqual(x, left - 1e-6)
                self.assertLessEqual(x, right + 1e-6)
                self.assertGreaterEqual(y, top - 1e-6)
                self.assertLessEqual(y, bottom + 1e-6)

        invariant_roles = {"BORDER", "TITLE_BLOCK", "TITLE_GRID"}
        layouts = []
        for camera_scale, unit_scale, denominator in (
            (0.1, 1.0, 10.0),
            (0.2, 0.001, 10.0),
            (0.05, 1.0, 100.0),
        ):
            self.camera.data.ortho_scale = camera_scale
            self.scene.unit_settings.scale_length = unit_scale
            settings.vector_scale_denominator = denominator
            document = build_scene_vector_document(bpy.context)
            layouts.append(tuple(
                stroke for stroke in document.strokes if stroke.role in invariant_roles
            ))
        self.assertEqual(layouts[0], layouts[1])
        self.assertEqual(layouts[0], layouts[2])

    def test_invalid_sheet_layout_is_rejected_before_writing(self):
        self._dimension("DIM OUT-05 Invalid Sheet")
        settings = self.scene.dimensions_settings
        settings.sheet_title_block_enabled = True
        settings.sheet_title_block_width_mm = 300.0
        with self.assertRaisesRegex(VectorExportError, "does not fit"):
            build_scene_vector_document(bpy.context)
        with tempfile.TemporaryDirectory(prefix="dimensions-invalid-sheet-") as directory:
            filepath = Path(directory) / "invalid.svg"
            self.assertEqual(
                bpy.ops.dimensions.export_svg(filepath=str(filepath)),
                {"CANCELLED"},
            )
            self.assertFalse(filepath.exists())

    def test_fallback_and_needs_repair_annotations_are_skipped(self):
        live = self._dimension("DIM OUT-02 Live", start=(-0.2, 0.0, 0.0), end=(-0.1, 0.0, 0.0))
        fallback = self._dimension("DIM OUT-02 Fallback", start=(0.0, 0.0, 0.0), end=(0.1, 0.0, 0.0))
        repair = self._dimension("DIM OUT-02 Repair", start=(0.2, 0.0, 0.0), end=(0.3, 0.0, 0.0))
        live.dimension_props.measurement_state = "LIVE"
        fallback.dimension_props.measurement_state = "FALLBACK"
        repair.dimension_props.measurement_state = "NEEDS_REPAIR"
        settings = self.scene.dimensions_settings
        settings.sheet_border_enabled = True
        settings.sheet_title_block_enabled = True
        strokes, exported, skipped = vector_output_strokes(bpy.context)
        self.assertTrue(strokes)
        self.assertEqual(exported, 1)
        self.assertEqual(skipped, 2)
        document = build_scene_vector_document(bpy.context)
        self.assertEqual(document.annotation_count, 1)
        self.assertEqual(document.skipped_count, 2)

    def test_annotations_outside_the_camera_frame_are_not_counted_as_exported(self):
        self.camera.data.ortho_scale = 1.0
        self._dimension("DIM OUT-02 Inside Frame")
        self._dimension("DIM OUT-02 Outside Frame", start=(50.0, 0.0, 0.0), end=(50.1, 0.0, 0.0))
        document = build_scene_vector_document(bpy.context)
        self.assertEqual(document.annotation_count, 1)
        self.assertEqual(document.outside_count, 1)
        self.assertIn("annotations=1;", svg_text(document))
        with tempfile.TemporaryDirectory(prefix="dimensions-vector-outside-") as directory:
            operator = make_operator_harness(
                DIMENSIONS_OT_ExportSVG, filepath=str(Path(directory) / "outside.svg"),
            )
            self.assertEqual(operator.execute(bpy.context), {"FINISHED"})
        message = operator.reports[-1][1]
        self.assertIn("Exported 1 annotation(s)", message)
        self.assertIn("1 annotation(s) lie outside the camera frame", message)

    def test_exporting_one_hundred_annotations_stays_interactive(self):
        self.camera.data.ortho_scale = 1.0
        settings = self.scene.dimensions_settings
        settings.sheet_border_enabled = True
        settings.sheet_title_block_enabled = True
        settings.sheet_drawing_title = "100 ANNOTATIONS"
        settings.sheet_drawing_number = "BENCH-100"
        settings.sheet_revision = "A"
        settings.sheet_author = "TEST"
        settings.sheet_date = "2026-08-29"
        for index in range(100):
            y = -0.45 + index * 0.009
            self._dimension(
                f"DIM OUT-02 Benchmark {index:03d}",
                start=(-0.05, y, 0.0),
                end=(0.05, y, 0.0),
            )
        with tempfile.TemporaryDirectory(prefix="dimensions-vector-benchmark-") as directory:
            filepath = Path(directory) / "hundred.svg"
            started = perf_counter()
            self.assertEqual(
                bpy.ops.dimensions.export_svg(filepath=str(filepath)),
                {"FINISHED"},
            )
            elapsed = perf_counter() - started
            root = ET.parse(filepath).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
            self.assertLess(elapsed, 5.0)
            print(f"OUT-05 exported 100 annotations with a drawing sheet in {elapsed:.3f} s")

    def test_sheet_populate_date_sets_today_iso_date(self):
        import datetime
        self.scene.dimensions_settings.sheet_date = "1970-01-01"
        self.assertEqual(bpy.ops.dimensions.sheet_populate_date(), {"FINISHED"})
        self.assertEqual(
            self.scene.dimensions_settings.sheet_date,
            datetime.date.today().isoformat(),
        )

    def test_sheet_sync_scale_updates_denominator_from_ortho_camera(self):
        self.camera.data.ortho_scale = 2.0
        settings = self.scene.dimensions_settings
        settings.vector_paper_size = "A4"
        settings.vector_orientation = "PORTRAIT"
        settings.sheet_border_enabled = False
        self.assertEqual(bpy.ops.dimensions.sheet_sync_scale(), {"FINISHED"})
        self.assertAlmostEqual(settings.vector_scale_denominator, 9.53, places=2)
        build_vector_document(
            self.scene,
            self.camera,
            (OutputStroke(
                points=(Vector((-0.05, 0, 0)), Vector((0.05, 0, 0))),
                color=(0.0, 0.0, 0.0),
                line_width=0.0025,
            ),),
            scale_denominator=settings.vector_scale_denominator,
        )

    def test_fit_scale_and_export_share_the_title_block_rectangle(self):
        self._dimension("DIM OUT-06 Fitted Sheet")
        self.camera.data.ortho_scale = 2.0
        settings = self.scene.dimensions_settings
        settings.sheet_border_enabled = True
        settings.sheet_title_block_enabled = True
        settings.sheet_date = "2026-09-28"
        self.assertEqual(bpy.ops.dimensions.sheet_sync_scale(), {"FINISHED"})
        document = build_scene_vector_document(bpy.context)
        self.assertTrue(any(stroke.role == "ANNOTATION" for stroke in document.strokes))
        self.assertTrue(any(stroke.role == "TITLE_BLOCK" for stroke in document.strokes))

    def test_default_white_annotations_print_black_on_paper(self):
        dimension = self._dimension("DIM White On Paper")
        self.assertEqual(tuple(dimension.dimension_props.color), (1.0, 1.0, 1.0, 1.0))
        self.camera.data.ortho_scale = 1.0
        document = build_scene_vector_document(bpy.context)
        annotation = [stroke for stroke in document.strokes if stroke.role == "ANNOTATION"]
        self.assertTrue(annotation)
        self.assertEqual({stroke.color for stroke in annotation}, {(0.0, 0.0, 0.0, 1.0)})
        root = ET.fromstring(svg_text(document))
        painted = [
            element.get("stroke") if element.tag.endswith("polyline") else element.get("fill")
            for element in root.iter()
            if element.tag.endswith(("polyline", "polygon"))
        ]
        self.assertEqual(set(painted), {"#000000"})
        self.assertNotIn(b"1.000000 1.000000 1.000000", pdf_bytes(document))

    def test_paper_ink_keeps_readable_colors_and_opacity(self):
        self.assertEqual(paper_ink((1.0, 1.0, 1.0, 0.5)), (0.0, 0.0, 0.0, 0.5))
        self.assertEqual(paper_ink((1.0, 1.0, 0.2)), (0.0, 0.0, 0.0, 1.0))
        self.assertEqual(paper_ink((0.8, 0.1, 0.1, 1.0)), (0.8, 0.1, 0.1, 1.0))
        self.assertEqual(paper_ink((0.0, 0.0, 0.0, 1.0)), (0.0, 0.0, 0.0, 1.0))

    def test_light_colors_stay_light_over_a_dark_render_only(self):
        stroke = OutputStroke(
            points=(Vector((-0.05, 0.0, 0.0)), Vector((0.05, 0.0, 0.0))),
            color=(1.0, 1.0, 1.0, 1.0),
            line_width=0.0025,
        )
        dark = RasterImage(4, 2, bytes((20, 20, 20)) * 8)
        light = RasterImage(4, 2, bytes((235, 235, 235)) * 8)
        self.assertLess(dark.mean_luminance(), 0.1)
        self.assertGreater(light.mean_luminance(), 0.9)
        self.assertEqual(
            self._document_for_stroke(stroke, underlay=dark).strokes[0].color,
            (1.0, 1.0, 1.0, 1.0),
        )
        self.assertEqual(
            self._document_for_stroke(stroke, underlay=light).strokes[0].color,
            (0.0, 0.0, 0.0, 1.0),
        )
        self.assertEqual(self._document_for_stroke(stroke).strokes[0].color, (0.0, 0.0, 0.0, 1.0))

    def test_filled_labels_are_clipped_to_the_camera_frame(self):
        square = tuple(Vector(point) for point in ((-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)))
        document = self._document_for_stroke(OutputStroke(
            points=square, color=(0.2, 0.2, 0.2), line_width=0.001, fill=True,
        ))
        (stroke,) = document.strokes
        self.assertTrue(stroke.fill)
        xs = [x for x, _y in stroke.points]
        ys = [y for _x, y in stroke.points]
        self.assertAlmostEqual(max(xs) - min(xs), 20.0, places=4)
        self.assertAlmostEqual(max(ys) - min(ys), 20.0, places=4)

    def test_label_font_setting_changes_label_and_title_block_outlines(self):
        self._dimension("DIM Label Font")
        self.camera.data.ortho_scale = 1.0
        settings = self.scene.dimensions_settings
        settings.sheet_title_block_enabled = True
        settings.sheet_date = "2026-11-12"
        settings.vector_scale_denominator = 100.0

        def fills(role_prefix):
            return [
                stroke.points for stroke in build_scene_vector_document(bpy.context).strokes
                if stroke.fill and stroke.role.startswith(role_prefix)
            ]

        default_labels = fills("ANNOTATION")
        default_title = fills("TEXT_")
        fonts = Path(bpy.utils.system_resource("DATAFILES", path="fonts"))
        mono = bpy.data.fonts.load(str(fonts / "DejaVuSansMono.woff2"), check_existing=True)
        try:
            settings.label_font = mono
            self.assertNotEqual(fills("ANNOTATION"), default_labels)
            self.assertNotEqual(fills("TEXT_"), default_title)
            settings.label_font = None
            self.assertEqual(fills("ANNOTATION"), default_labels)
        finally:
            settings.label_font = None
            bpy.data.fonts.remove(mono)

    def _render_underlay_scene(self):
        render = self.scene.render
        shading = self.scene.display.shading
        state = (
            render.engine, render.resolution_x, render.resolution_y,
            render.image_settings.file_format, self.scene.view_settings.view_transform,
            self.scene.world, shading.light, shading.color_type, tuple(shading.single_color),
        )
        render.engine = "BLENDER_WORKBENCH"
        render.resolution_x = 40
        render.resolution_y = 20
        render.image_settings.file_format = "JPEG"
        self.scene.view_settings.view_transform = "Standard"
        shading.light = "FLAT"
        shading.color_type = "SINGLE"
        shading.single_color = (0.0, 0.0, 1.0)
        world = bpy.data.worlds.new("Underlay Test World")
        world.color = (1.0, 0.0, 0.0)
        self.scene.world = world
        others = [
            obj for obj in self.scene.objects
            if obj.type == "MESH" and not obj.hide_render
        ]
        for obj in others:
            obj.hide_render = True
        mesh = bpy.data.meshes.new("Underlay Top Half")
        mesh.from_pydata([(-5, 0, 0), (5, 0, 0), (5, 5, 0), (-5, 5, 0)], [], [(0, 1, 2, 3)])
        top_half = bpy.data.objects.new("Underlay Top Half", mesh)
        self.scene.collection.objects.link(top_half)
        self.created.append(top_half)

        def restore():
            (
                render.engine, render.resolution_x, render.resolution_y,
                render.image_settings.file_format, self.scene.view_settings.view_transform,
                self.scene.world, shading.light, shading.color_type, shading.single_color,
            ) = state
            bpy.data.worlds.remove(world)
            for obj in others:
                obj.hide_render = False

        return restore

    @unittest.skipIf(
        os.environ.get("DIMENSIONS_SKIP_RENDER_TESTS") == "1",
        "GPU render engines are unavailable on this runner",
    )
    def test_include_render_places_the_camera_render_under_the_frame(self):
        self._dimension("DIM Render Underlay")
        self.camera.data.ortho_scale = 1.0
        settings = self.scene.dimensions_settings
        restore = self._render_underlay_scene()
        try:
            settings.vector_include_render = True
            document = build_scene_vector_document(bpy.context)
            self.assertEqual(self.scene.render.image_settings.file_format, "JPEG")
            underlay = document.underlay
            self.assertIsNotNone(underlay)
            image = underlay.image
            self.assertEqual((image.width_px, image.height_px), (40, 20))
            for pixel, expected, meaning in (
                (image.rgb[:3], (0, 0, 255), "the top half is the blue plane"),
                (image.rgb[-3:], (255, 0, 0), "the bottom half is the red world"),
            ):
                for channel, target in zip(pixel, expected):
                    self.assertAlmostEqual(channel, target, delta=3, msg=meaning)
            left, top, width, height = underlay.bounds_mm
            self.assertAlmostEqual(width, 100.0, places=4)
            self.assertAlmostEqual(height, 50.0, places=4)
            self.assertAlmostEqual(left + width * 0.5, 105.0, places=4)
            self.assertAlmostEqual(top + height * 0.5, 148.5, places=4)

            root = ET.fromstring(svg_text(document))
            (svg_image,) = root.findall("{http://www.w3.org/2000/svg}image")
            self.assertAlmostEqual(float(svg_image.get("width")), 100.0, places=4)
            self.assertTrue(svg_image.get("{http://www.w3.org/1999/xlink}href").startswith(
                "data:image/png;base64,"
            ))
            self.assertLess(
                list(root).index(svg_image),
                list(root).index(root.find("{http://www.w3.org/2000/svg}g")),
                "the render sits under the annotations",
            )
            pdf = pdf_bytes(document)
            self.assertIn(b"/Subtype /Image /Width 40 /Height 20", pdf)
            self.assertIn(b"/XObject << /Underlay 5 0 R >>", pdf)
            self.assertLess(pdf.index(b"/Underlay Do"), pdf.index(b"\nS\n"))

            settings.vector_include_render = False
            self.assertIsNone(build_scene_vector_document(bpy.context).underlay)
        finally:
            settings.vector_include_render = False
            restore()

    def test_png_encoder_round_trips_through_blender(self):
        image = RasterImage(2, 2, bytes((255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255)))
        with tempfile.TemporaryDirectory(prefix="dimensions-png-") as directory:
            path = Path(directory) / "underlay.png"
            path.write_bytes(png_bytes(image))
            loaded = bpy.data.images.load(str(path))
            try:
                pixels = [round(value * 255) for value in loaded.pixels[:]]
            finally:
                bpy.data.images.remove(loaded)
        # Blender stores rows bottom first.
        self.assertEqual(pixels[:8], [0, 0, 255, 255, 255, 255, 255, 255])
        self.assertEqual(pixels[8:], [255, 0, 0, 255, 0, 255, 0, 255])


def main():
    dimensions.register()
    try:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(DimensionsVectorExportTests)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    finally:
        dimensions.unregister()


if __name__ == "__main__":
    sys.exit(main())
