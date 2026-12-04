"""Export the Selected Mesh Size values to a text file for cutting lists."""

import os

import bpy
from bpy_extras.io_utils import ExportHelper

from .. import messages
from ..mesh_size_report import selected_size_objects, size_report_text


class DIMENSIONS_OT_ExportMeshSizes(bpy.types.Operator, ExportHelper):
    bl_idname = "dimensions.export_mesh_sizes"
    bl_label = "Export Sizes"
    bl_description = (
        "Save the name, Length, Width, and Thickness of every selected mesh object "
        "to a tab-separated text file, in the scene's display units"
    )

    filename_ext = ".txt"
    filter_glob: bpy.props.StringProperty(default="*.txt", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        if context.scene is None or context.mode not in {"OBJECT", "EDIT_MESH"}:
            return False
        if not selected_size_objects(context):
            cls.poll_message_set(messages.SELECT_MESH_OBJECTS_TO_EXPORT)
            return False
        return True

    def invoke(self, context, event):
        if not self.filepath:
            blend_path = bpy.data.filepath
            stem = os.path.splitext(blend_path)[0] if blend_path else "untitled"
            self.filepath = f"{stem}_sizes{self.filename_ext}"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        objects = selected_size_objects(context)
        if not objects:
            self.report(messages.WARNING, messages.SELECT_MESH_OBJECTS_TO_EXPORT)
            return {"CANCELLED"}
        settings = getattr(context.scene, "dimensions_settings", None)
        include_volume = bool(settings is not None and settings.show_overlay_volume)
        text = size_report_text(context, objects, include_volume=include_volume)
        try:
            with open(self.filepath, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except OSError as error:
            self.report(messages.ERROR, messages.mesh_size_export_failed(str(error)))
            return {"CANCELLED"}
        self.report(messages.INFO, messages.exported_mesh_sizes(len(objects), os.path.basename(self.filepath)))
        return {"FINISHED"}


classes = (DIMENSIONS_OT_ExportMeshSizes,)
