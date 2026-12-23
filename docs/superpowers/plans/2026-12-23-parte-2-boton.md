# Parte 2: botón Remallar con el motor propio

**Goal:** El botón Remallar usa `engine.py`, sin congelar Blender y con cancelación; QuadriFlow se retira.

**Spec:** `docs/superpowers/specs/2026-12-23-motor-propio-guias-design.md`, parte 2.

**Architecture:** `engine.read` saca los datos de lo que se ve, `engine.compute` calcula sin tocar la escena y
`engine.build` crea el objeto. `engine.Job` ejecuta `compute` en otro Blender (`remesh_worker.py`); el operador
modal consulta su avance.

## Decisiones

- Se remalla la malla evaluada (modificadores, shape keys) con la escala ya aplicada: con escala (10, 1, 1) los quads
  también deben salir cuadrados. El resultado tiene la posición y rotación del original, y escala 1.
- Durante el cálculo se puede seguir trabajando; Esc cancela y no deja procesos ni objetos.
- El operador guarda nombres, no referencias: el usuario puede borrar el original o deshacer mientras tanto.
- Ajustes de remallado: Caras objetivo y Reducir malla. Limpieza, ajuste al original y tiempo límite eran de QuadriFlow.

## Review Focus

- Objeto con escala negativa: caras hacia fuera.
- Padre con escala no uniforme e hijo girado: el resultado coincide en su sitio.
- Cancelar a mitad: no quedan motores en marcha.
- Original borrado durante el cálculo.
- Modelo con todas las piezas imposibles: mensaje claro.

## Tareas

- [x] 1. `read`/`compute`/`build`, con `remesh(obj, faces)` como atajo. Pruebas: `test_what_you_see`, `test_placement`.
- [x] 2. `Job` y `remesh_worker.py`. Pruebas: `test_job`, `test_job_cancel`.
- [x] 3. Cubo con ruido: aristas de 90° al menos tan bien como QuadriFlow. Prueba: `test_noisy_cube`.
  Ruido de 0,004 (12 % de la arista): 99 % frente a 100 %. Ruido de 0,01 (30 %): 58 % frente a 86 %; con Reducir malla
  a 0,1, 79 % frente a 81 %. Resuelto con el control "Limpiar ruido"
  (`analysis.clean_noise`, apagado por defecto porque aplana los biseles finos): 99 %.
- [x] 4a. Operador modal, panel, README y manifiesto. Prueba: `test_addon.py`.
- [x] 4b. Borrar QuadriFlow (código, worker y prueba), con el visto bueno del usuario aunque la tarea 3 siga abierta.
- [x] 5. Zip instalado en un Blender limpio y botón probado con la pieza real.
