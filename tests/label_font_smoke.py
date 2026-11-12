"""Blender smoke tests for filled label outlines from Blender's font engine."""

import string
import sys
import unittest
from pathlib import Path

import bpy


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from dimensions import label_font
from dimensions.label_font import (
    LINE_ADVANCE,
    resolve_font,
    text_block_dimensions,
    text_block_extent,
    text_outlines,
)


def _bounds(polygons):
    points = [point for polygon in polygons for point in polygon]
    return tuple(min(point[index] for point in points) for index in range(3)), tuple(
        max(point[index] for point in points) for index in range(3)
    )


def _outline(text, height=1.0, align="CENTER", font=None):
    return text_outlines(text, (0, 0, 0), (1, 0, 0), (0, 1, 0), height, align, font)


def _filled(point, polygons):
    return any(label_font._point_in_polygon(point, [(x, y) for x, y, _z in polygon]) for polygon in polygons)


class LabelFontSmokeTests(unittest.TestCase):
    def test_default_font_is_the_viewport_interface_font(self):
        font = resolve_font(None)
        self.assertEqual(Path(font.filepath).name, label_font.INTERFACE_FONT_FILE)
        self.assertEqual(Path(bpy.path.abspath(font.filepath)), Path(label_font.interface_font_path()))

    def test_text_height_is_the_cap_height(self):
        lower, upper = _bounds(_outline("H", 2.0, "LEFT"))
        self.assertAlmostEqual(lower[1], 0.0, places=5)
        self.assertAlmostEqual(upper[1], 2.0, places=5)

    def test_lowercase_is_kept(self):
        self.assertNotEqual(_outline("mm"), _outline("MM"))

    def test_counters_stay_open(self):
        polygons = _outline("O", 1.0, "LEFT")
        lower, upper = _bounds(polygons)
        center = ((lower[0] + upper[0]) * 0.5, (lower[1] + upper[1]) * 0.5)
        stroke_point = (lower[0] + (upper[0] - lower[0]) * 0.03, center[1])
        self.assertFalse(_filled(center, polygons), "the hole inside O was filled")
        self.assertTrue(_filled(stroke_point, polygons))

    def test_every_polygon_is_closed_and_fillable(self):
        for polygon in _outline("08 B% Ø12.5 mm"):
            self.assertGreaterEqual(len(polygon), 3)

    def test_block_dimensions_include_line_spacing(self):
        single_width, single_height = text_block_dimensions("123", 2.0)
        multiline_width, multiline_height = text_block_dimensions("123\n4", 2.0)
        self.assertAlmostEqual(multiline_width, single_width)
        self.assertGreater(multiline_height, single_height + LINE_ADVANCE * 2.0 * 0.9)

    def test_numeric_metric_and_imperial_labels_have_outlines(self):
        for label in ("12.50 mm", '3 1/2"', "-0.125 in", "Area 2.50 m²", "45.0°", "±0.1"):
            self.assertTrue(_outline(label), label)

    def test_printable_ascii_and_technical_symbols_have_ink(self):
        for character in string.printable[:95] + "×Ø⌀µ≤≥∠⌒°²³±":
            if character == " ":
                continue
            with self.subTest(character=character):
                self.assertTrue(_outline(character))

    def test_alignment_uses_exact_ink_bounds(self):
        for label in ("I", "HI", "A B", "A\nHI", "Ø10"):
            width, _ = text_block_dimensions(label, 2.0)
            for line in label.split("\n"):
                for alignment in ("LEFT", "CENTER", "RIGHT"):
                    lower, upper = _bounds(_outline(line, 2.0, alignment))
                    self.assertLessEqual(upper[0] - lower[0], width + 1e-6)
                    if alignment == "LEFT":
                        self.assertAlmostEqual(lower[0], 0.0, places=6)
                    elif alignment == "CENTER":
                        self.assertAlmostEqual((lower[0] + upper[0]) / 2.0, 0.0, places=6)
                    else:
                        self.assertAlmostEqual(upper[0], 0.0, places=6)

    def test_extent_matches_outline_bounds(self):
        for label in ("12.5 mm", "Ag\nNOTE", "g"):
            width, bottom, top = text_block_extent(label, 3.0)
            lower, upper = _bounds(_outline(label, 3.0))
            self.assertAlmostEqual(upper[0] - lower[0], width, places=6)
            self.assertAlmostEqual(lower[1], bottom, places=6)
            self.assertAlmostEqual(upper[1], top, places=6)

    def test_multiline_text_advances_down_the_y_axis(self):
        lower, upper = _bounds(_outline("A\nB", 2.0))
        self.assertLess(lower[1], -2.0)
        self.assertAlmostEqual(upper[1], 2.0, delta=0.05)

    def test_newline_variants_have_identical_metrics_and_outlines(self):
        expected = (text_block_dimensions("A\nB", 1.0), _outline("A\nB"))
        for text in ("A\r\nB", "A\rB"):
            self.assertEqual((text_block_dimensions(text, 1.0), _outline(text)), expected)

    def test_axes_orient_points_in_world_space(self):
        polygons = text_outlines("I", (1, 2, 3), (0, 1, 0), (0, 0, 1), 2.0, "LEFT")
        lower, upper = _bounds(polygons)
        self.assertAlmostEqual(lower[0], 1.0)
        self.assertAlmostEqual(upper[0], 1.0)
        self.assertAlmostEqual(upper[2] - lower[2], 2.0, places=5)

    def test_blank_text_has_no_outline(self):
        self.assertEqual(_outline("   "), ())
        self.assertEqual(text_block_dimensions("", 1.0), (0.0, 0.0))

    def test_layout_leaves_no_data_behind(self):
        label_font.clear_cache()
        counts = (len(bpy.data.curves), len(bpy.data.objects), len(bpy.data.meshes))
        _outline("Leak check 123")
        self.assertEqual((len(bpy.data.curves), len(bpy.data.objects), len(bpy.data.meshes)), counts)

    def test_explicit_interface_font_matches_the_default(self):
        interface = bpy.data.fonts.load(label_font.interface_font_path(), check_existing=True)
        self.assertEqual(resolve_font(interface), interface)
        self.assertEqual(_outline("12", font=None), _outline("12", font=interface))

    def test_a_chosen_font_changes_the_outlines(self):
        builtin = bpy.data.fonts.load(label_font.BUILTIN_FONT_PATH, check_existing=True)
        self.assertEqual(resolve_font(builtin), builtin)
        self.assertNotEqual(_outline("12", font=None), _outline("12", font=builtin))

    def test_height_and_axes_must_be_positive_and_usable(self):
        with self.assertRaises(ValueError):
            _outline("1", 0.0)
        with self.assertRaises(ValueError):
            text_outlines("1", (0, 0, 0), (0, 0, 0), (0, 1, 0), 1.0)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LabelFontSmokeTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
