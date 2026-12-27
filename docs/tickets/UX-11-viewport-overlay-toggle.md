# UX-11 — Follow each viewport's Show Overlays toggle

**Milestone:** M2 Fluency
**Status:** ✅ Complete — released in 0.8.0 (December 4, 2026); CI passes on Windows, Linux, and macOS with Blender 5.1 and 5.2, and the foreground workflow checks (including the new overlay checks) pass on Windows. Closes GitHub #4.
**Effort:** S
**Depends on:** FND-01, FND-03
**Version impact:** Ships inside the 0.8.0 minor (see [OUT-08](OUT-08-mesh-size-export.md)). On its own this would be a patch: no saved data or keys change.

## Problem

GitHub [#4](https://github.com/jmayer90/Dimensions/issues/4): a user models in one window and watches a small second window in Rendered view. The Selected Mesh Size HUD and every annotation drew in both, covering the render preview. Blender calls add-on draw handlers even when a viewport's **Show Overlays** is off, so Dimensions had no per-viewport off switch.

## Approach

Use Blender's own per-viewport **Show Overlays** toggle rather than adding a setting. `drawing.viewport_overlays_shown(context)` reads `space_data.overlay.show_overlays`.

- Where overlays are off, saved annotations, guides, persistent guide points and measurements, selection handles, and the HUD are not drawn, and the click-select hit tests (`find_dimension_hit`, `find_guide_hit`, `find_annotation_handle_hit`) return nothing, so a hidden annotation cannot be selected.
- A tool running in that viewport still draws its preview, snap highlights, and corner badge. Tool state is already per viewport, so this never leaks into other windows.

## Acceptance criteria

- [x] With Show Overlays off, a viewport draws no saved Dimensions content and no HUD.
- [x] With Show Overlays on, drawing is unchanged.
- [x] Hidden annotations cannot be click-selected in that viewport.
- [x] A running tool's preview stays visible in a viewport with overlays off.

## Out of scope

- A separate per-viewport Dimensions toggle. Blender cannot store add-on properties on a 3D View space, and the overlay toggle already does the job.
- Snapping to hidden guides is unchanged; guide-plane grids are real meshes and stay visible in any case.

## Code map

- `dimensions/drawing.py` — `viewport_overlays_shown`, `draw_dimensions`, `draw_world_guides`, hit tests.

## Verification

- `DimensionsViewportOverlayTests` in `tests/blender_smoke.py`.
- `overlay_toggle_hides_hud` in `tests/foreground_workflows.py` toggles a real viewport's overlays and checks that the HUD stops and resumes drawing.
