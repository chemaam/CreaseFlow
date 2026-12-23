# Parte 1: motor propio con filos internos — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un motor de CreaseFlow que construye los quads a partir de los filos del modelo, validado por consola.

**Architecture:** `ridges.py` mide el mapa de filos y cavidades y lo convierte en líneas. Un ejecutable C++ (núcleo de AutoRemesher adaptado) recibe malla y líneas, incrusta los filos como aristas y obliga a que haya un bucle encima. `engine.py` lanza el ejecutable por pieza y ajusta el resultado al original.

**Tech Stack:** Python de Blender 5.2 (bmesh, numpy, mathutils), C++14, MSVC 2022 BuildTools con su CMake y Ninja, TBB estático, Eigen.

**Spec:** `docs/superpowers/specs/2026-12-23-motor-propio-guias-design.md`
**Prototipo (referencia, no producto):** `docs/superpowers/prototype/` — `engine.patch` contra AutoRemesher, `lines.py`, `poly.py`, `ev.py`.

## Global Constraints

- El objeto original nunca se modifica. Ningún objeto o malla temporal queda en la escena si algo falla.
- No tocar el panel ni QuadriFlow en esta parte. `tests/test_beveled_cube.py`, `test_addon.py` y `test_projection.py` siguen pasando.
- Solo `windows-x64`. Ninguna dependencia nueva que instale el usuario.
- El repo es público: no subir la bici, el busto ni datos derivados. Las pruebas del repo usan formas generadas.
- Los avisos MIT, Apache 2.0 y MPL 2.0 de cada dependencia se añaden a `THIRD_PARTY_LICENSES.md` en el mismo commit que su código.
- Commits con el autor local del repo (chemaam), nunca la identidad global.
- Cada prueba termina en menos de un minuto.

## Review Focus

- Malla sin ningún filo (esfera): remalla igual, sin error. → Tarea 3
- Modelo de varias piezas, algunas diminutas: ninguna desaparece. → Tarea 4
- Agujeros abiertos (tubo sin tapas): siguen abiertos; el prototipo los cerró. → Tarea 4
- Dos filos más juntos que un quad: sin caras volteadas ni bloqueo. → Tarea 3
- Modelo muy lejos del origen (escaneo georreferenciado) o muy pequeño: mismo resultado que centrado. → Tarea 4

---

### Task 1: Motor compilado en el repo

**Files:**
- Create: `engine/` (de AutoRemesher, commit fijado en `engine/README.md`: `src/AutoRemesher`, `include`, `thirdparty/{eigen/Eigen,tbb,meshoptimizer,isotropicremesher}` con sus licencias), `engine/CMakeLists.txt`, `engine/build.bat`, `engine/src/main.cpp`, `bin/windows-x64/creaseflow_engine.exe`
- Create: `engine.py`; Test: `tests/test_engine.py`
- Modify: `blender_manifest.toml` (excluir `engine/`, `docs/`, `tests/` del zip), `THIRD_PARTY_LICENSES.md`, `.gitignore` (`engine/build/`)

**Interfaces:**
- Produces: CLI `creaseflow_engine IN.obj OUT.obj --triangles N [--ridges R.txt] [--cavities C.txt] [--sharp 60]`; salida 0 correcto, 2 fallo con motivo en stderr. Los `.txt` llevan una línea por polilínea: `x y z x y z ...`
- Produces: `engine.run(verts: ndarray(n,3), tris: ndarray(m,3), triangles: int, ridges: list[ndarray], cavities: list[ndarray], timeout: int) -> tuple[ndarray, list[list[int]]]`; lanza `RuntimeError` con el motivo.

- [ ] Prueba que falla, `test_plain_sphere`: icosfera de 5.120 caras, `triangles=4000` → más del 95 % quads, 0 aristas no manifold. `test_bad_input`: malla vacía → `RuntimeError`.
- [ ] Traer el código y `CMakeLists.txt` del prototipo, sin los cambios de guías; `main.cpp` con las opciones de arriba.
- [ ] Compilar con `engine\build.bat`, que copia el `.exe` a `bin/`; pasar las pruebas; commit.

### Task 2: Del modelo a las líneas

**Files:** Create: `ridges.py`; Test: `tests/test_ridges.py`

**Interfaces:**
- Produces: `ridges.measure(bm, quad: float) -> tuple[ndarray, ndarray]` (filos y cavidades, 0-1 por vértice)
- Produces: `ridges.lines(bm, values, threshold: float, min_length: float) -> list[ndarray(k,3)]` (los anillos repiten el primer punto)
- Produces: `ridges.find(bm, quad: float) -> tuple[list, list]` (filos, cavidades), usando las dos anteriores

Decisiones fijadas por el prototipo (`lines.py`, `poly.py`): curvatura por direcciones, no la media; muestras repartidas por área; orientación media de las 24 muestras más cercanas; percentiles por área; esqueleto de la banda, abrir triángulos, podar ramas de menos de un quad y seguir recto en los cruces. Los radios se expresan en quads: 1,65 y 3,3. Umbrales: filos 0,22, cavidades 0,25.

- [ ] Pruebas que fallan:
  - `test_beveled_cube`: cubo de lado 2 con bisel de 0,1 y 2 segmentos → todo punto de línea a menos de 0,1 de una arista ideal, y al menos el 90 % de la longitud de las 12 aristas cubierta.
  - `test_saddle`: dos cilindros unidos con chaflán → hay cavidad en la unión.
  - `test_sphere`: ninguna línea. Los percentiles siempre marcan algo, así que hace falta además un mínimo absoluto de curvatura.
  - `test_continuous`: un cilindro biselado da exactamente 2 anillos cerrados.
- [ ] Implementar, pasar las pruebas y commit.

### Task 3: Filos obligatorios dentro del motor

**Files:** Create: `engine/src/AutoRemesher/guides.{h,cpp}`; Modify: `autoremesher`, `framefield`, `quadparameterizer`, `singularitysimplifier`, `quadextractor` (`.cpp`/`.h`); Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: CLI de la tarea 1; `ridges.find` de la tarea 2.
- Produces: `struct Guides` pasado por parámetro a cada pieza. Sin estado global: el del prototipo solo vale para una pieza.
- Produces en `tests/quality.py`: `ridge_coverage(verts, faces, ridges, quad) -> float` y `flipped(verts, faces, source_bm) -> int`, con el criterio de `ev.py` (arista a menos de 0,12 quads y menos de 18° de desvío).

- [ ] Pruebas que fallan: `test_ridges_covered` (cubo biselado, unas 1.500 caras: cobertura ≥ 0,90 y 0 volteadas), `test_no_ridges` (esfera sin líneas), `test_close_ridges` (placa con dos filos a 0,4 quads: termina, 0 volteadas).
- [ ] Portar `engine.patch`: incrustar el filo en los triángulos, restricción dura, y que el suavizado final deslice esos vértices a lo largo del filo. Las cavidades solo fijan dirección.
- [ ] Compilar, pasar las pruebas y commit.

### Task 4: Resultado completo sobre el original

**Files:** Modify: `engine.py`; Test: `tests/test_engine.py`

**Interfaces:**
- Produces: `engine.remesh(obj, target_faces: int, timeout: int = 120) -> bpy.types.Object`, crea `<nombre>_CreaseFlow`.

Reparto: caras por pieza según su área, con un mínimo de 60. Cada pieza se centra en el origen y se escala a tamaño 1 antes del motor. Si el total se desvía más del 15 %, corrige y repite una sola vez. El ajuste final proyecta sobre el original todo menos los filos y relaja las caras volteadas, sin soltar los filos salvo que no haya otra forma.

**Relax final (pedido por el usuario al ver el prototipo):** tras proyectar, igualar los quads deslizando los vértices sobre la superficie; los de
los filos solo se deslizan a lo largo del filo. Zonas a vigilar en la bici: la esquina junto al escalón y la onda donde el puente se une al tubo.
Prueba `test_relax`: baja el percentil 95 del desvío de ángulos respecto a 90°, sin que la cobertura de filos baje de 0,90.

- [ ] Pruebas que fallan: `test_many_pieces` (cubo grande y 5 cubos de 1/50: salen 6 piezas), `test_open_tube` (2 bordes abiertos antes y después), `test_far_and_small` (a 1e6 del origen y a escala 0,001: mismo número de caras ±2 %), `test_target` (dentro del ±15 %), `test_failure_is_clean` (tiempo límite agotado: error y misma cantidad de objetos y mallas).
- [ ] Implementar, pasar todas las pruebas del repo y commit.

### Task 5: Validación con los modelos reales

**Files:** Create: `tests/compare_real.py` (recibe la ruta por argumento; no guarda rutas ni datos en el repo)

- [ ] Pieza de la bici, unas 2.800 caras: cobertura ≥ 0,90, 0 volteadas y puntas de los tubos presentes.
- [ ] Bici completa: 53 piezas, sin perder tornillos ni anillos. Busto: cara y oreja al menos como en la prueba.
- [ ] Imágenes comparativas para el usuario. Se para aquí hasta tener su visto bueno; después, plan de la parte 2.
