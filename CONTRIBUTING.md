# Contributing

Thanks for taking a look. This is a small, opinionated project — reading this page first will save you rework.

## Scope

Dimensions is a **non-destructive annotation** tool. It may inspect Edit Mode topology to acquire anchors or compute values, but it never creates, cuts, merges, or otherwise modifies the user's mesh geometry. Its own construction meshes — guide-plane grids and native snap proxies — live in the Construction Guides collection, are never rendered, and never enter output.

The toolset is deliberately small. Since 0.7.0 a tool ships only with a workflow a first-time user can follow from its tooltip and the on-screen prompt; see [UX-10](docs/tickets/UX-10-focused-toolset.md) for what was removed and why.

Mesh-line drawing, face cutting, Push/Pull, Offset, arrays, and eraser-style editing are geometry-authoring tools. They are explicitly out of scope and belong in a separate project with its own interaction model and topology guarantees. An earlier experiment along those lines was removed for exactly this reason; please don't reintroduce it incrementally.

Beyond that, [docs/DESIGN.md](docs/DESIGN.md) lists the design invariants the codebase is expected to hold to. Changes that break one of them need to argue the case in the pull request, not just pass the tests.

## Building

You need Blender 5.1 or newer. The build scripts stage the extension with its license and README, invoke Blender's official extension builder, then validate the archive and reject missing release files or stray Python cache files. Keep the PowerShell and POSIX scripts behaviorally in sync when changing either one.

```bash
powershell -ExecutionPolicy Bypass -File scripts\build_extension.ps1
```

On Linux or macOS:

```bash
scripts/build_extension.sh --blender /path/to/blender
```

Pass `-Blender` if Blender isn't at the default install path:

```bash
powershell -ExecutionPolicy Bypass -File scripts\build_extension.ps1 -Blender "D:\blender\blender.exe"
```

The archive is written to `builds/dimensions-<version>.zip`. Install it through **Edit ▸ Preferences ▸ Add-ons ▸ Install from Disk**. The POSIX scripts use the standard `unzip` utility to inspect the release archive.

All local and CI build workflows write extension archives to `builds/`. Each commit that delivers a significant feature or changes the extension version must include its validated `dimensions-<version>.zip` archive from that folder; stage it with the rest of the commit. The `extension-stage/` subdirectory is temporary and remains ignored.

## Testing

`scripts/validate.ps1` runs everything CI runs: Python compilation, the Blender background test suites, manifest validation, and a full build-and-validate round trip.

```bash
powershell -ExecutionPolicy Bypass -File scripts\validate.ps1
```

On Linux or macOS:

```bash
scripts/validate.sh --blender /path/to/blender
```

To run one suite directly:

```bash
blender --background --factory-startup --python tests\blender_smoke.py
```

Tests run inside Blender because nearly everything here depends on `bpy`. CI covers Blender 5.1.2, 5.2.1, and 5.3.0 on Windows and Linux. macOS is not tested automatically, because GitHub often has no free Mac runner; fix macOS problems as they are reported. CI runs on every pull request, on every push to `main`, and before each release. Each matrix job retains only the current manifest version's validated archive; historical archives under `builds/` are not duplicated into CI artifacts.

`scripts/ci_install_blender.sh` installs Blender on the CI runners. `download.blender.org` sometimes refuses them, so it retries, falls back to mirrors, and checks every archive against `scripts/blender_checksums.txt`. To test another Blender version, add it to the matrix in `.github/workflows/validate.yml` and add its two archives' published SHA-256 values to that file.

`validate.ps1` and `validate.sh` accept an explicit Blender executable path; on POSIX systems the script falls back to `blender` on `PATH`.

### What to test

`tests/blender_smoke.py` is the main suite — anchor resolution, snapping, area and angle binding, unit parsing, geometry math, draw caching, and keymap registration. Add coverage there for anything you change.

`tests/blender_modal.py` covers modal interaction: stage transitions, axis locks, typed distances, step-back, and cancellation. It runs headlessly using `tests/support/`, which provides a fake viewport context, a scripted snap provider, and an operator harness that binds an operator's methods without instantiating a `bpy` type. If you're changing a modal tool, put the decision logic in the state machine in `dimensions/modal_state.py` and drive it from there rather than adding another untested `modal()` branch.

`tests/blender_lifecycle.py` covers persistent data: measurement proxies, save/reload, and schema migration against the released-file fixtures in `tests/fixtures/`.

`tests/foreground_workflows.py` drives real window events — mouse moves, clicks, and keys — through the core tools in a foreground Blender. Blender's event simulator cannot drive the viewport's own navigation, so the modal suite checks that every tool passes navigation events through. It needs a window, so it is not part of `validate.ps1` or CI; run it before a release and after any change to a modal tool, snapping, or Edit Mode code:

```bash
blender --factory-startup --enable-event-simulate --window-geometry 0 0 1600 1000 --python tests/foreground_workflows.py
```

`tests/label_font_smoke.py`, `tests/output_geometry_smoke.py`, `tests/output_smoke.py`, `tests/output_operator_smoke.py`, and `tests/vector_export_smoke.py` cover render output: font-outline labels, live linear-annotation translation, camera/world sizing, scene isolation, deterministic regeneration, rollback, minimal EEVEE/Cycles renders, and SVG/PDF export with its render underlay.

These Blender behaviors have hidden real bugs from the background suites:

- **Registered classes must not subclass each other.** When one registered operator subclasses another, Blender loses the parent's Python class and invoking it silently does nothing. Share code through an unregistered base class instead; `DimensionsPackagingTests` checks every operator.
- **Edit Mode BMesh elements die with their wrapper.** Blender invalidates every BMesh element object when the `bmesh.from_edit_mesh()` object that produced it is freed. Keep that object alive for as long as you use its elements. Tests can hide this bug because they often hold their own reference; the foreground script covers the Edit Mode paths.
- **Adding a BMesh custom-data layer invalidates element wrappers too.** Creating a vertex or face layer (as the anchor and Area ID helpers do on first use) invalidates every existing Python wrapper of that domain even while the `bmesh.from_edit_mesh()` object is alive. Read what you need from elements before an ID helper can add a layer.
- **Edit Mode belongs to the mesh, not the object.** When an `Alt+D` duplicate is in Edit Mode, its twin shares the mesh but reports `obj.mode == "OBJECT"`, and its `mesh.vertices` are stale. Branch on `obj.data.is_editmode` before choosing between BMesh and mesh data.
- **Saved enum options are stored as numbers.** Reordering an `EnumProperty`'s items silently changes what saved files mean. Give persisted items explicit numbers; `test_persisted_enum_item_numbers_never_move` guards every saved enum.
- **Every icon name must exist in the running Blender.** An unknown icon stops the whole panel from drawing; `DimensionsPackagingTests` checks them.
- **Never put a separator inside one of Blender's tool groups.** `register_tool(..., separator=True)` with an `after` tool that belongs to a group inserts `None` into that group, and Blender's tool cycling raises on it for every group from there on. Register with `group=True` to get a separate toolbar button; `DimensionsToolbarTests` checks this.
- **`gpu.state.line_width_set` does nothing on macOS.** Blender's Metal backend ignores it, and some OpenGL drivers cap it. Draw every overlay line through `_draw_lines` in `dimensions/drawing.py`, which uses the polyline shader; `DimensionsLineWidthTests` checks this, and the foreground script measures the drawn thickness.

Two differences between the test environment and a real install have also hidden real bugs, and `DimensionsPackagingTests` guards both. The suites import the add-on as a top-level `dimensions` package, but Blender installs it as `bl_ext.<repository>.dimensions` — so anything deriving an identifier from `__package__` must use the full name. And Blender restricts `bpy.data` while an add-on registers, so registration must not read scene data directly.

### Benchmarks

`tests/draw_benchmark.py` and `tests/snap_benchmark.py` generate deterministic scenes and report timings. They do not gate CI, but they must stay runnable by hand, and any change that moves the numbers in [docs/DESIGN.md](docs/DESIGN.md#measured-performance) should update that table in the same PR.

## Pull requests

- Keep the change focused. Interaction changes and refactors in the same PR are hard to review.
- Match the surrounding style. The codebase avoids abbreviations, uses full words in names, and keeps comments sparse.
- Run `scripts/validate.ps1` before pushing.
- Work on a branch and open a pull request; a pushed branch is not tested until it has one. Merge once every CI job passes. If a job failed only because Blender could not be downloaded or no runner was available, re-run it.

### Documentation

Docs are treated as part of the change, not a follow-up. If your change alters product behavior, a workflow, or the architecture, update the relevant durable documentation in the same PR — `README.md`, files under `docs/`, the extension manifest, and this file.

In particular:

- **Every user-visible change gets a `docs/CHANGELOG.md` entry.**
- Bug fixes need a docs update when the fix changes user-visible behavior or corrects something the docs currently claim.
- New limitations discovered along the way belong in the README's limitations list and `docs/DESIGN.md`'s known risks.
- A change that sets a clear product direction should update the roadmap in `docs/DESIGN.md`.
- Ticket delivery state is maintained in two places: the ticket's `Status` header and the matching row in `docs/tickets/README.md`. Update both in the same change, using **Complete**, **Partial**, **Next**, **Planned**, or **Blocked** from the index legend.

### Operator reports

Use the shared messages in `dimensions/messages.py` for every `self.report()` call. `INFO` confirms a completed action, `WARNING` tells the user how to correct a condition that prevented an action, and `ERROR` is reserved for unexpected failures or conditions a user cannot resolve. Keep short messages actionable and without trailing periods.

## Versioning

Read [docs/VERSIONING.md](docs/VERSIONING.md) before choosing a version number. The short version: most changes are patches, and the minor component only moves when a change breaks saved data, breaks the documented interaction contract, or adds a new product surface. Shipping a lot of work is not a reason to bump.

The property schema is not yet frozen. Every schema change must add an idempotent migration in `dimensions/migrations.py` and a released-file fixture under `tests/fixtures/`; breaking changes must be called out loudly in the changelog.

## Releasing

Releases are published by `.github/workflows/release.yml` when a `v*` tag is pushed. Nothing is built by hand.

1. Set the version in `dimensions/blender_manifest.toml` per [docs/VERSIONING.md](docs/VERSIONING.md).
2. Change the changelog's `## <version> — Unreleased` heading to `## <version> — <date>`.
3. Merge the change through a pull request, then tag the merged commit on `main` and push the tag:

```bash
git tag v0.4.0
git push origin v0.4.0
```

The workflow refuses to publish if the tag does not match the manifest version, if the changelog has no section for it, or if that section is still marked Unreleased. It then runs the full validation suite on Windows and Linux with every Blender version in the matrix, publishes only if all of them pass, and attaches the archive the Linux Blender 5.2.1 job produced, so the released ZIP is the one that was tested rather than a separate build. Release notes come from that changelog section.

The version-changing commit must also contain the validated archive under `builds/`, as described in [Building](#building). The checked-in archive is a durable snapshot for the commit; the tagged release asset remains the archive produced and tested by the release workflow.

## Where to start

[docs/tickets/](docs/tickets/) holds structured, self-contained tickets on the path to 1.0 — problem statement, approach, acceptance criteria, code map, and tests for each. `FND-09` (POSIX build scripts) and `UX-05` (snap target toggles) are reasonable first contributions.

## License

Contributions are accepted under GPL-3.0-or-later, matching the project license.
