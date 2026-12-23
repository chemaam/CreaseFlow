# SPDX-License-Identifier: GPL-3.0-or-later
"""CreaseFlow: crease-guided retopology for noisy hard-surface meshes."""

import math
import time

import bmesh
import bpy
from bpy.props import FloatProperty, IntProperty, PointerProperty

from . import analysis, engine


class CreaseFlowSettings(bpy.types.PropertyGroup):
    rays: IntProperty(name="Rayos AO", default=32, min=4, max=512,
                      description="Rayos por vértice para la oclusión ambiental. Más = más preciso y más lento")
    distance: FloatProperty(name="Distancia AO", default=0.5, min=0.0001, subtype='DISTANCE',
                            description="Hasta dónde llegan los rayos. Del tamaño de las ranuras que quieres detectar")
    iterations: IntProperty(name="Suavizado", default=2, min=0, max=50,
                            description="Pasadas de suavizado con los vecinos para borrar el ruido del escaneo")
    ao_full: FloatProperty(name="AO pliegue completo", default=0.3, min=0.01, max=1.0,
                           description="Valor de AO que ya cuenta como pliegue completo")
    angle_full: FloatProperty(name="Ángulo pliegue completo", default=math.radians(30), min=math.radians(1),
                              max=math.radians(180), subtype='ANGLE',
                              description="Ángulo que ya cuenta como pliegue completo")
    threshold: FloatProperty(name="Umbral Sharp", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                             description="crease_score mínimo para marcar un borde como Sharp")
    min_angle: FloatProperty(name="Ángulo mínimo Sharp", default=math.radians(20), min=0.0,
                             max=math.radians(180), subtype='ANGLE',
                             description="Ángulo propio mínimo del borde para marcarlo (elige la línea dentro de la zona)")
    target_faces: IntProperty(name="Caras objetivo", default=5000, min=10,
                              description="Número aproximado de caras del resultado. Cada pieza suelta recibe al menos unas 300")
    reduce_ratio: FloatProperty(name="Reducir malla", default=1.0, min=0.01, max=1.0, subtype='FACTOR',
                                description="Trabaja sobre una copia reducida (Decimate) a esta fracción de caras. "
                                            "1 = sin reducir. Para escaneos de cientos de miles o millones de triángulos prueba 0.1-0.3: "
                                            "mucho más rápido y limpia ruido. En mallas ya ligeras empeora el resultado. "
                                            "Tu objeto no cambia")
    clean_noise: FloatProperty(name="Limpiar ruido", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                               description="Alisa la superficie rugosa antes de remallar, sin redondear los filos. "
                                           "Para escaneos y modelos de IA. En modelos limpios déjalo en 0: "
                                           "se come los biseles finos. Tu objeto no cambia")


def _mesh_object_poll(context):
    obj = context.active_object
    return obj is not None and obj.type == 'MESH' and context.mode == 'OBJECT'


class CREASEFLOW_OT_analyze(bpy.types.Operator):
    bl_idname = "creaseflow.analyze"
    bl_label = "Analizar pliegues"
    bl_description = "Calcula crease_score (color de vértice) y marca los bordes Sharp. Reemplaza las marcas Sharp existentes"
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
        self.report({'INFO'}, f"CreaseFlow: {count} bordes marcados como Sharp")
        return {'FINISHED'}


# What the engine says, for the user.
MESSAGES = {
    "The mesh has no surface to remesh": "El modelo no tiene superficie que remallar",
    "The mesh has vertices with broken coordinates": "El modelo tiene vértices con coordenadas dañadas",
    "The result does not keep the shape of the model":
        "El resultado no conservaba la forma del modelo. Prueba con más caras objetivo",
}


class RemeshTask:
    """A remesh in progress. It keeps names, not references: meanwhile the user may delete things or undo."""

    def __init__(self, context):
        obj = context.active_object
        self.name, self.matrix = obj.name, engine.placement(obj)
        self.collection = next((c.name for c in obj.users_collection), "")
        self.job = engine.Job(engine.read(obj), context.scene.creaseflow.target_faces,
                              context.scene.creaseflow.reduce_ratio, context.scene.creaseflow.clean_noise)

    def text(self):
        share, done, total = self.job.progress()
        pieces = f", pieza {min(done + 1, total)} de {total}" if total > 1 else ""
        return f"CreaseFlow: remallando {self.name}, {share:.0%}{pieces}. Esc para cancelar"

    def poll(self, context):
        """None while it runs, then the new object, selected and active."""
        data = self.job.poll()
        if data is None:
            return None
        collection = bpy.data.collections.get(self.collection, context.scene.collection)
        result = engine.build(data, self.name, self.matrix, collection)
        context.view_layer.update()  # until then the view layer does not know the new object
        if result.name in context.view_layer.objects:
            for other in context.view_layer.objects:
                other.select_set(other == result)
            context.view_layer.objects.active = result
        return result


class CREASEFLOW_OT_remesh(bpy.types.Operator):
    bl_idname = "creaseflow.remesh"
    bl_label = "Remallar"
    bl_description = ("Crea <nombre>_CreaseFlow: quads con bucles sobre los filos del modelo, tal como se ve "
                      "(con modificadores y escala). El original no cambia. Puedes seguir trabajando; Esc cancela")
    bl_options = {'REGISTER', 'UNDO'}

    running = False

    @classmethod
    def poll(cls, context):
        return _mesh_object_poll(context) and not CREASEFLOW_OT_remesh.running

    @staticmethod
    def message(result, wanted):
        text = f"CreaseFlow: {len(result.data.polygons)} caras en {result.name} (pedidas {wanted})"
        kept = result["creaseflow_kept_pieces"]
        if not kept:
            return 'INFO', text
        return 'WARNING', f"{text}. Piezas que no se pudieron remallar y quedaron como estaban: {kept}"

    def _fail(self, err):
        text = str(err)
        self.report({'ERROR'}, MESSAGES.get(text, f"CreaseFlow no pudo remallar: {text}"))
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
            self.report({'INFO'}, "CreaseFlow: remallado cancelado")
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
        col = layout.column(heading="Detección")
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
