# SPDX-License-Identifier: GPL-3.0-or-later
"""CreaseFlow: crease-guided retopology for noisy hard-surface meshes."""

import math

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty

from . import analysis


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
                              description="Número aproximado de quads del resultado")
    denoise_iterations: IntProperty(name="Limpieza: pasadas", default=10, min=0, max=200,
                                    description="Pasadas de limpieza antes de QuadriFlow")
    denoise_strength: FloatProperty(name="Limpieza: fuerza", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                    description="Cuánto se suavizan las zonas planas en cada pasada")
    reduce_ratio: FloatProperty(name="Reducir malla", default=1.0, min=0.01, max=1.0, subtype='FACTOR',
                                description="Trabaja sobre una copia reducida (Decimate) a esta fracción de caras. "
                                            "1 = sin reducir. Para escaneos de cientos de miles o millones de triángulos prueba 0.1-0.3: "
                                            "mucho más rápido y limpia ruido. En mallas ya ligeras empeora el resultado. "
                                            "Tu objeto no cambia")
    fit_original: BoolProperty(name="Ajustar al original", default=True,
                               description="Pega el resultado a la superficie original (conserva el detalle). "
                                           "Desactivado: lo pega a la copia limpia (más suave, pero derrite detalles finos)")
    timeout: IntProperty(name="Tiempo límite (s)", default=120, min=5,
                         description="Si QuadriFlow tarda más, se detiene y se reintenta con otra semilla (3 intentos). "
                                     "Súbelo para mallas muy grandes")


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


class CREASEFLOW_OT_remesh(bpy.types.Operator):
    bl_idname = "creaseflow.remesh"
    bl_label = "Remallar"
    bl_description = "Limpia una copia guiada por crease_score, la remalla con QuadriFlow y crea <nombre>_CreaseFlow. El original no cambia"
    bl_options = {'REGISTER', 'UNDO'}

    poll = classmethod(lambda cls, context: _mesh_object_poll(context))

    def execute(self, context):
        s = context.scene.creaseflow
        obj = context.active_object
        try:
            result = analysis.remesh(obj, s.target_faces, s.denoise_iterations, s.denoise_strength, s.timeout,
                                     reduce_ratio=s.reduce_ratio, fit_original=s.fit_original)
        except (ValueError, RuntimeError) as err:
            self.report({'ERROR'}, str(err))
            return {'CANCELLED'}
        obj.select_set(False)
        result.select_set(True)
        context.view_layer.objects.active = result
        self.report({'INFO'}, f"CreaseFlow: {len(result.data.polygons)} quads en {result.name}")
        return {'FINISHED'}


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
        col = layout.column(heading="Remallado")
        for name in ("target_faces", "denoise_iterations", "denoise_strength", "fit_original", "timeout"):
            col.prop(s, name)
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
