"""Render the active camera for use as an SVG or PDF underlay.

The render uses the scene's own engine, resolution, and color management, so
the underlay looks like any other render of the scene. Dimensions' generated
Grease Pencil output is hidden for the render, because the vector annotations
are drawn over it. Every scene setting changed here is restored afterwards.
"""

import os
import tempfile

import bpy

from . import messages
from .grease_pencil_output import generated_output_objects
from .vector_export import RasterImage, VectorExportError


def _image_settings_state(settings):
    names = ("media_type", "file_format", "color_mode", "color_depth", "compression")
    return [(name, getattr(settings, name)) for name in names if hasattr(settings, name)]


def _restore(owner, state):
    for name, value in state:
        try:
            setattr(owner, name, value)
        except (AttributeError, TypeError, ValueError):
            pass


def _use_png(settings):
    if hasattr(settings, "media_type"):
        settings.media_type = "IMAGE"
    settings.file_format = "PNG"
    settings.color_mode = "RGBA"
    settings.color_depth = "8"


def _rgb_over_white(image):
    """Return the image's pixels composited over white, top row first."""
    import numpy

    width, height = image.size
    pixels = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, 4)[::-1]
    alpha = pixels[:, :, 3:4]
    rgb = pixels[:, :, :3] * alpha + (1.0 - alpha)
    return RasterImage(
        width, height,
        numpy.clip(numpy.rint(rgb * 255.0), 0, 255).astype(numpy.uint8).tobytes(),
    )


def render_camera_underlay(scene):
    """Render ``scene.camera`` and return the result as a :class:`RasterImage`."""
    if scene.camera is None:
        raise VectorExportError(messages.VECTOR_CAMERA_REQUIRED)
    render = scene.render
    image_state = _image_settings_state(render.image_settings)
    border_state = [("use_border", render.use_border)]
    hidden = [obj for obj in generated_output_objects(scene) if not obj.hide_render]
    descriptor, path = tempfile.mkstemp(prefix="dimensions-underlay-", suffix=".png")
    os.close(descriptor)
    loaded = None
    try:
        for obj in hidden:
            obj.hide_render = True
        render.use_border = False
        result = bpy.ops.render.render(write_still=False, scene=scene.name)
        if "FINISHED" not in result:
            raise VectorExportError(messages.VECTOR_RENDER_FAILED)
        render_result = bpy.data.images.get("Render Result")
        if render_result is None:
            raise VectorExportError(messages.VECTOR_RENDER_FAILED)
        _use_png(render.image_settings)
        render_result.save_render(path, scene=scene)
        loaded = bpy.data.images.load(path)
        return _rgb_over_white(loaded)
    except RuntimeError as error:
        raise VectorExportError(f"{messages.VECTOR_RENDER_FAILED}: {error}") from error
    finally:
        for obj in hidden:
            obj.hide_render = False
        _restore(render, border_state)
        _restore(render.image_settings, image_state)
        if loaded is not None:
            bpy.data.images.remove(loaded)
        try:
            os.remove(path)
        except OSError:
            pass
