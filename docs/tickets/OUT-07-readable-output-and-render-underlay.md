# OUT-07 — Readable output labels and render underlay

**Milestone:** M4 Output
**Status:** ✅ Complete — delivered for 0.7.2; Windows Blender 5.1.2 background suites and a real-window walkthrough (dimension, Include Render, title block, PDF/SVG export, Grease Pencil render) pass; cross-platform release QA pending.
**Effort:** M
**Depends on:** OUT-02, OUT-05, OUT-06
**Version impact:** Patch. Schema v17 adds two scene settings with an idempotent migration; nothing existing is reinterpreted.

## Problem

Two user reports against 0.7.1:

- *"Either exported PDF or conversion to grease pencil changes font from default to some technical font which is very unreadable … maybe one could choose custom font."* Output labels used a bundled single-line stroke font: seven-segment digits, all capitals, and crude letterforms. The viewport overlay uses Blender's interface font, so the output looked nothing like what the user saw.
- *"I can't seem to output dims and rendered objects to PDF? Sheets and title blocks show up but not the objects or dims."* Two causes. Annotation color defaults to white, and export copied it unchanged onto white paper, so the dimensions were in the file but invisible. And export contained only annotations and sheet furniture, never the model.

## Approach

- **Labels from Blender's font engine.** A temporary Blender text curve lays out each label line in the chosen font; its filled mesh boundary becomes closed outline polygons, with holes bridged into their outer contour so every backend fills one polygon without a fill rule. Text height is the cap height, as in drafting lettering. The default is the font the overlay draws with — Blender's interface font, bundled Inter or the custom Interface Font from Preferences; Blender's built-in text font (Bfont) is a different face. A scene **Label Font** can name any loaded font. Grease Pencil output, SVG, PDF, and the title block all use it.
- **Filled shapes in every backend.** `OutputStroke.fill` marks a closed outline. Grease Pencil gives each one a cyclic, unstroked stroke with its own `fill_id` (Blender 5 fills only strokes with a fill ID). SVG writes `<polygon>`; PDF fills the path. Vector export clips fills to the camera frame with Sutherland–Hodgman.
- **Paper ink.** An annotation color whose luminance is 0.6 or more prints black, as white prints black in CAD plotting, unless it sits on a predominantly dark render underlay. Darker colors and opacity are kept.
- **Include Render.** An opt-in scene setting renders the active camera with the scene's engine, resolution, and color management and places the image exactly in the camera-frame rectangle, under the annotations. Generated Grease Pencil output is hidden for that render, and every changed render setting is restored. SVG embeds a PNG; PDF embeds a Flate-compressed RGB image XObject. Transparent film is composited over white paper.

## Acceptance criteria

- [x] Grease Pencil, SVG, PDF, and title-block text use the viewport's interface font by default, keep lowercase, and render counters (`0`, `8`, `B`, `Ø`) open.
- [x] A chosen Label Font changes labels and title-block text; clearing it restores the interface font.
- [x] Default white annotations print black in SVG and PDF on paper and light renders, and stay white over a dark render; readable colors are preserved.
- [x] Include Render places the render under the annotations at the camera-frame rectangle in both SVG and PDF, in the correct orientation, and leaves render settings unchanged.
- [x] Schema v17 initializes the new settings idempotently from a released 0.7.1 fixture, and 0.7 objects appended into a v17 scene are not converted a second time.
- [x] The 100-annotation export benchmark stays within its 5 s budget (0.52 s with the interface font on Windows Blender 5.1.2).

## Code map

- `dimensions/label_font.py` — font resolution, outline extraction, hole bridging, metrics.
- `dimensions/output_geometry.py`, `dimensions/sheet_layout.py` — filled label strokes.
- `dimensions/grease_pencil_output.py` — fill strokes and fill IDs.
- `dimensions/vector_export.py` — paper ink, fill clipping, SVG/PDF fills and underlay images.
- `dimensions/render_underlay.py` — camera render capture.
- `dimensions/properties.py`, `dimensions/ui.py`, `dimensions/migrations.py` — `label_font`, `vector_include_render`, schema v17.

## Verification

- `tests/label_font_smoke.py` — cap height, alignment, extents, multi-line, open counters, ASCII and drafting-symbol coverage, no leaked data-blocks.
- `tests/output_smoke.py` — an EEVEE render of a generated `0` label is filled with an open center.
- `tests/vector_export_smoke.py` — white prints black, fill clipping, Label Font changes outlines, render underlay placement and orientation, PNG round trip.
- `tests/blender_lifecycle.py` — `schema-v16-0.7.1.blend` migration and the append guard.
- 100 labeled annotations with a drawing sheet export in 0.268 s on Windows Blender 5.1.2 (0.084 s with the stroke font).

## Out of scope

- Selectable or searchable text in SVG/PDF. Labels remain filled vector outlines.
- Vector model linework (hidden-line drawings). The underlay is a raster render; a Line Art path would be a separate ticket.
- Using the Label Font in the live viewport overlay, which keeps Blender's interface font.

## Invariants

- **Source/presentation separation.** Export renders and reads the scene but never modifies model geometry or annotations; render settings it changes are restored.
- **Physical output.** The underlay occupies exactly the camera frame at the drawing scale, so annotations stay registered to the rendered model.
