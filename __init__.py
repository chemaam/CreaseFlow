# SPDX-License-Identifier: GPL-3.0-or-later
"""CreaseFlow: crease-guided retopology for noisy hard-surface meshes."""

import math
import time

import bmesh
import bpy
from bpy.props import FloatProperty, IntProperty, PointerProperty

from . import analysis, engine


class CreaseFlowSettings(bpy.types.PropertyGroup):
    rays: IntProperty(name="AO Rays", default=32, min=4, max=512,
                      description="Rays per vertex for the ambient occlusion. More is more precise and slower")
    distance: FloatProperty(name="AO Distance", default=0.5, min=0.0001, subtype='DISTANCE',
                            description="How far the rays reach. About the size of the grooves you want to detect")
    iterations: IntProperty(name="Smoothing", default=2, min=0, max=50,
                            description="Smoothing passes over the neighbors, to remove the scan noise")
    ao_full: FloatProperty(name="Full AO", default=0.3, min=0.01, max=1.0,
                           description="AO value that already counts as a full crease")
    angle_full: FloatProperty(name="Full Angle", default=math.radians(30), min=math.radians(1),
                              max=math.radians(180), subtype='ANGLE',
                              description="Angle that already counts as a full crease")
    threshold: FloatProperty(name="Threshold", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                             description="Lowest crease_score that marks an edge as Sharp")
    min_angle: FloatProperty(name="Min Angle", default=math.radians(20), min=0.0,
                             max=math.radians(180), subtype='ANGLE',
                             description="Lowest angle of the edge itself to mark it (picks the line inside the crease area)")
    target_faces: IntProperty(name="Target Faces", default=5000, min=10,
                              description="Approximate number of faces of the result. Each loose piece gets at least about 300")
    reduce_ratio: FloatProperty(name="Reduce Mesh", default=1.0, min=0.01, max=1.0, subtype='FACTOR',
                                description="Work on a reduced copy (Decimate) with this share of the faces. "
                                            "1 = not reduced. For scans of hundreds of thousands or millions of triangles try 0.1-0.3: "
                                            "much faster, and it removes noise. On light meshes it makes the result worse. "
                                            "Your object does not change")
    clean_noise: FloatProperty(name="Clean Noise", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                               description="Flatten a rough surface before remeshing, without rounding the ridges. "
                                           "For scans and AI models. Leave it at 0 on clean models: "
                                           "it flattens fine bevels. Your object does not change")


def _mesh_object_poll(context):
    obj = context.active_object
    return obj is not None and obj.type == 'MESH' and context.mode == 'OBJECT'


class CREASEFLOW_OT_analyze(bpy.types.Operator):
    bl_idname = "creaseflow.analyze"
    bl_label = "Analyze Creases"
    bl_description = "Compute crease_score (vertex color) and mark the Sharp edges. Replaces the existing Sharp marks"
    bl_options = {'REGISTER', 'UNDO'}

    poll = classmethod(lambda cls, context: _mesh_object_poll(context))

    def execute(self, context):
        s = context.scene.creaseflow
        obj = context.active_object
        # AO runs in local space; convert the world-space distance the user typed.
        # shortcut: averages the scale axes, so non-uniform scale is approximate; apply scale for exact results.
        scale = sum(obj.matrix_world.to_scale()) / 3
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        scores = analysis.analyze(bm, s.rays, s.distance / scale, s.iterations, s.ao_full, s.angle_full,
                                  s.reduce_ratio)
        count = analysis.mark_sharp(bm, scores, s.threshold, s.min_angle)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.color_attributes.active_color_name = "crease_score"
        obj.data.update()

        # Show the score in the viewport: Solid shading colored by the active color attribute.
        if context.space_data and context.space_data.type == 'VIEW_3D':
            context.space_data.shading.color_type = 'VERTEX'
        self.report({'INFO'}, f"CreaseFlow: {count} edges marked as Sharp")
        return {'FINISHED'}


class RemeshTask:
    """A remesh in progress. It keeps names, not references: meanwhile the user may delete things or undo."""

    def __init__(self, context):
        obj = context.active_object
        self.name, self.matrix, self.walls = obj.name, engine.placement(obj), engine.walls(obj)
        self.collection = next((c.name for c in obj.users_collection), "")
        self.job = engine.Job(engine.read(obj), context.scene.creaseflow.target_faces,
                              context.scene.creaseflow.reduce_ratio, context.scene.creaseflow.clean_noise)

    def text(self):
        share, done, total = self.job.progress()
        pieces = f", piece {min(done + 1, total)} of {total}" if total > 1 else ""
        return f"CreaseFlow: remeshing {self.name}, {share:.0%}{pieces}. Esc to cancel"

    def poll(self, context):
        """None while it runs, then the new object, selected and active."""
        data = self.job.poll()
        if data is None:
            return None
        collection = bpy.data.collections.get(self.collection, context.scene.collection)
        result = engine.build(data, self.name, self.matrix, collection, self.walls)
        context.view_layer.update()  # until then the view layer does not know the new object
        if result.name in context.view_layer.objects:
            for other in context.view_layer.objects:
                other.select_set(other == result)
            context.view_layer.objects.active = result
        return result


class CREASEFLOW_OT_remesh(bpy.types.Operator):
    bl_idname = "creaseflow.remesh"
    bl_label = "Remesh"
    bl_description = ("Create <name>_CreaseFlow: quads with edge loops on the ridges of the model, as you see it "
                      "(with modifiers and scale). The original does not change. You can keep working; Esc cancels")
    bl_options = {'REGISTER', 'UNDO'}

    running = False

    @classmethod
    def poll(cls, context):
        return _mesh_object_poll(context) and not CREASEFLOW_OT_remesh.running

    @staticmethod
    def message(result, wanted):
        text = f"CreaseFlow: {len(result.data.polygons)} faces in {result.name} ({wanted} requested)"
        kept = result["creaseflow_kept_pieces"]
        if not kept:
            return 'INFO', text
        return 'WARNING', f"{text}. Pieces that could not be remeshed and stay as they were: {kept}"

    def _fail(self, err):
        self.report({'ERROR'}, f"CreaseFlow could not remesh: {err}")
        return {'CANCELLED'}

    def execute(self, context):  # from a script: wait until it is done
        try:
            task = RemeshTask(context)
            while (result := task.poll(context)) is None:
                time.sleep(0.1)
        except (RuntimeError, OSError) as err:
            return self._fail(err)
        self.report(*self._report(result, context))
        return {'FINISHED'}

    def _report(self, result, context):
        kind, text = self.message(result, context.scene.creaseflow.target_faces)
        return {kind}, text

    def invoke(self, context, event):
        try:
            self._task = RemeshTask(context)
        except (RuntimeError, OSError) as err:
            return self._fail(err)
        CREASEFLOW_OT_remesh.running = True
        self._timer = context.window_manager.event_timer_add(0.25, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        CREASEFLOW_OT_remesh.running = False
        context.window_manager.event_timer_remove(self._timer)
        context.workspace.status_text_set(None)

    def modal(self, context, event):
        if event.type == 'ESC' and event.value == 'PRESS':
            self.cancel(context)
            self.report({'INFO'}, "CreaseFlow: remesh cancelled")
            return {'CANCELLED'}
        if event.type != 'TIMER' or context.mode != 'OBJECT':  # the new object waits until the user leaves edit mode
            return {'PASS_THROUGH'}
        try:
            result = self._task.poll(context)
        except (RuntimeError, OSError) as err:
            self._end(context)
            return self._fail(err)
        if result is None:
            context.workspace.status_text_set(self._task.text())
            return {'PASS_THROUGH'}
        self._end(context)
        self.report(*self._report(result, context))
        return {'FINISHED'}

    def cancel(self, context):  # Blender also calls this when it closes
        self._task.job.cancel()
        self._end(context)


class CREASEFLOW_PT_panel(bpy.types.Panel):
    bl_label = "CreaseFlow"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "CreaseFlow"

    def draw(self, context):
        s = context.scene.creaseflow
        layout = self.layout
        layout.use_property_split = True

        layout.prop(s, "reduce_ratio")
        col = layout.column(heading="Detection")
        for name in ("rays", "distance", "iterations", "ao_full", "angle_full", "threshold", "min_angle"):
            col.prop(s, name)
        layout.operator(CREASEFLOW_OT_analyze.bl_idname, icon='VIEWZOOM')

        layout.separator()
        layout.prop(s, "clean_noise")
        layout.prop(s, "target_faces")
        layout.operator(CREASEFLOW_OT_remesh.bl_idname, icon='MOD_REMESH')


classes = (CreaseFlowSettings, CREASEFLOW_OT_analyze, CREASEFLOW_OT_remesh, CREASEFLOW_PT_panel)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.creaseflow = PointerProperty(type=CreaseFlowSettings)


def unregister():
    del bpy.types.Scene.creaseflow
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
