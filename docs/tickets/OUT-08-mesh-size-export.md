# OUT-08 — Export selected mesh sizes as a cutting list

**Milestone:** M4 Output
**Status:** ✅ Complete — released in 0.8.0 (December 4, 2026); CI passes on Windows, Linux, and macOS with Blender 5.1 and 5.2. Closes GitHub #3.
**Effort:** S
**Depends on:** —
**Version impact:** Minor (0.8.0) under trigger 3: Dimensions now writes a parts list, a new kind of output beyond annotations and drawings. No schema change.

## Problem

GitHub [#3](https://github.com/jmayer90/Dimensions/issues/3): the Selected Mesh Size HUD shows each selected object's Length, Width, and Thickness, but the only way to get them into a cutting list for CNC work was to copy them by hand. The HUD also lists only the first six objects.

## Approach

- `dimensions/mesh_size_report.py` holds the HUD's values: which objects count (selected meshes that are not annotations or guides), the sorted bounding-box dimensions, and their formatting. The HUD and the export both use it, so the file always matches the viewport.
- `dimensions.export_mesh_sizes` (**Export Sizes**, in the Selected Mesh Size HUD panel) opens a file browser and writes a tab-separated `.txt` file: a header row, then one row per selected mesh with name, Length, Width, Thickness, plus Volume when **Show Volume** is on. Values use the scene's display units and the HUD's precision. Tabs and line breaks in object names become spaces so columns never split.

## Acceptance criteria

- [x] Every selected mesh is exported, not only the HUD's first six; annotations and guides are skipped.
- [x] Values match the HUD exactly, in the scene's display units.
- [x] The button is unavailable with no mesh selected, and its tooltip says so.
- [x] The file opens as plain text and pastes into a spreadsheet as columns.

## Out of scope

- CSV or other formats, unit-free numeric columns, grouping identical parts, and grain direction. Add them only from user demand.

## Code map

- `dimensions/mesh_size_report.py`, `dimensions/operators/export_mesh_sizes.py`, `dimensions/ui.py` (`CADDIM_PT_MeshSizeHUD`), `dimensions/drawing.py` (`_draw_selected_object_overlay`).

## Verification

- `DimensionsMeshSizeExportTests` in `tests/blender_smoke.py`.
