# CreaseFlow 0.2: motor propio con líneas guía

Estado: aprobado el 2026-12-23.

## Qué y por qué

CreaseFlow pasa a tener un único motor, propio, basado en el método de AutoRemesher.
El mapa de pliegues (AO + ángulo) decide de forma automática; los trazos del artista corrigen o añaden
lo que el mapa no ve.

Hoy el mapa de AO es una mancha degradada, y las líneas marcadas nunca llegan a
QuadriFlow. Por eso los resultados no respetan ojos, orejas ni pliegues.

## Objetivos

- Los quads se alinean con los trazos; un trazo cerrado puede dar un anillo cerrado.
- Más caras donde hay detalle, sin que el usuario tenga que configurarlo.
- El número de caras obtenido se acerca al pedido (±15 %).
- Nada que instalar aparte: el motor va dentro del zip.

## Quién decide qué

| Decisión | Automático (AO + ángulo) | Trazos del artista |
|---|---|---|
| Dónde poner más caras | Sí: el degradado de `crease_score` se usa tal cual | Refuerzan junto al trazo |
| Hacia dónde van los quads | Sí: líneas finas extraídas del mapa | Mandan si hay conflicto |

El degradado sirve para la cantidad de caras, que es gradual. Para la dirección hace falta una línea.

## El mapa, con Niveles (idea del usuario)

Un solo mapa en tres tonos: **negro** = esquinas y surcos (AO + ángulo cóncavo), **blanco** = filos (ángulo
convexo), **gris** = plano. El AO solo no basta: deja igual de blancos los filos y las zonas planas.
Hoy `crease_score` descarta el signo; hay que conservarlo.

Como en Photoshop, unos Niveles aclaran el gris y refuerzan los extremos. Los puntos negro y blanco se calculan solos
por percentiles de cada modelo, con dos controles para corregirlos. Mover los controles no recalcula los rayos.
Probado en el busto: dos tercios de los vértices quedan en gris neutro; boca, oreja, ojos y solapa quedan marcados. Quedan
algunas motas sueltas en la piel, que se filtrarán por tamaño.

**Cómo se mide:** filos y cavidades por separado, como dos canales. En cada punto se mide la curvatura por direcciones (la
media anula las uniones curvas, que se hunden en un sentido y sobresalen en otro), sobre muestras repartidas por
área y con la orientación media de la zona. Cavidades: dos radios más AO de corto alcance. Probado en la pieza de la bici:
filos continuos incluso biselados, y cavidades visibles en las uniones.

La densidad usa la distancia al gris. Las líneas automáticas salen de los extremos.

## Los filos mandan (dibujo del usuario)

Requisito central: una arista **sobre** cada filo principal, bucles paralelos a cada lado y peldaños que los cruzan.

El motor original no lo cumple porque solo reconoce filos por el ángulo de una arista (pierde los biselados), suaviza al final
todos los vértices, también los de los filos, y los proyecta sobre una copia simplificada. Solución:
1. **Extraer las crestas:** encadenar las aristas con pliegue, de la más fuerte a la más débil, y descartar las paralelas
   más cercanas que 0,7 quads. Un bisel queda en una sola línea.
2. **Orientar** los quads con esas crestas.
3. **Clavar** la fila de vértices más cercana sobre la cresta. El suavizado final no la mueve.
4. **Proyectar** el resto sobre el modelo original.
5. **Procesar cada pieza** separada con un mínimo de caras.

Probado en una pieza de la bici (~2.500-3.000 caras): crestas con una arista encima, 18 % con el motor original, 33 % con QuadriFlow, 65 %
con este método. Distancia media al original: de 0,101 a 0,061 quads. Pendiente: 26 caras volteadas, crestas sueltas
sobrantes y el 35 % que falta.

**Regla acordada:** los filos (naranja) mandan y llevan una arista encima. Las cavidades (azul) solo orientan, con una línea
por su centro y sin clavar vértices.

**Líneas desde el mapa (probado):** la línea sale del centro de la banda del mapa, y sustituye a las aristas con pliegue. Los filos salen
continuos. Con ellas, 74 % de los filos tienen arista encima (motor original 21 %, QuadriFlow 25 %), pero clavar los vértices *después*
de remallar dejó 95 caras volteadas, y desaparecieron las puntas finas de los tubos. Por eso el filo debe ser una restricción
**dentro** del motor (`computeCornerConstraints`), no un retoque final. Las líneas de cavidad aún salen cortas y sueltas.

**Confirmado en el prototipo:** con el filo como restricción interna y las líneas unidas (18 en vez de 316 trozos), 91 % de los filos con arista
encima con 2.813 caras y 96 % con 4.302. QuadriFlow: 23 % con 3.007. Quedan 7 y 13 caras volteadas, y el motor cierra los agujeros abiertos.

## Fuera de alcance

- Elegir entre motores en el panel.
- Mac y Linux en esta versión (el panel lo avisará).
- Arquitectura y ciudad (Fase 2, basada en planos), STL e impresión.
- Simetría y pinceles interactivos como los de RetopoFlow.

Sería un fracaso si hubiera que tocar muchos ajustes para obtener un buen resultado.

## Cómo se usa

```
CreaseFlow
  1. Guías
     [ Analizar pliegues ]  mapa negro / gris / blanco
     Negros (esquinas)      ajusta el punto negro
     Blancos (filos)        ajusta el punto blanco
     [ Dibujar guías ]      crea "<nombre>_Guias" y activa el lápiz sobre la superficie
     [ Ver crestas ]        convierte los pliegues en trazos editables
  2. Remallar
     Caras objetivo         5000
     Fuerza del detalle     quads más pequeños junto a las guías
     [ Remallar ]           crea "<nombre>_CreaseFlow"; el original no cambia
  > Avanzado                ángulo de borde, reducir malla, tiempo límite, ajustes de detección
```

Sin trazos también funciona: el motor usa el mapa de pliegues y la curvatura.

## Enfoques considerados

- **A. Adaptar el núcleo C++ de AutoRemesher (elegido por el usuario).** Conserva su calidad y
  deja añadir guías. Hay que compilar por sistema.
- **B. Reescribirlo en Python.** Multiplataforma, pero unas 8.900 líneas, lento y arriesgado.
- **C. Seguir con QuadriFlow.** En Blender no admite dirección ni densidad.

Para las guías, el usuario eligió **trazos sobre la superficie** en vez de marcar aristas, que
en un escaneo denso salen en zigzag.

## Piezas

**Motor (`engine/`).** Copia del núcleo de AutoRemesher 1.2.0 sin interfaz, con sus dependencias
(Eigen, TBB, meshoptimizer, isotropicremesher) y un programa de consola. Recibe malla, `crease_score` y guías. Dos cambios:
1. `framefield.cpp`: las caras cercanas a una guía toman su dirección como fija.
2. `parameterizer.cpp`: el tamaño del quad se reduce según `crease_score` y junto a las guías.

Las guías se aplican por distancia después de rehacer los triángulos, así que no se pierden en
ese paso. Solo afectan a caras cuya superficie mira como la del trazo, para que en zonas finas
(oreja, párpado) no pasen al otro lado. El radio se calcula a partir del tamaño del quad.

**Ejecutable.** `bin/windows-x64/creaseflow_engine.exe`, incluido en el repo y en el zip.
El manifiesto se limita a `windows-x64`. El código fuente no va en el zip.

**Python.** El addon lanza el motor en otro proceso, con tiempo límite, como ya hace con
QuadriFlow. Lee las curvas evaluadas, en el espacio local de la malla. Si el número de caras se
desvía más del 15 %, corrige el objetivo y repite una sola vez.

**Se conserva:** detección de pliegues, reparación de la malla y reducción previa.
**Se retira:** QuadriFlow, su worker, su prueba, la limpieza previa y sus ajustes. Solo cuando el motor
nuevo pase las pruebas, incluida la del cubo con ruido.

## Errores

El original nunca se modifica. Si el motor falla, agota el tiempo o devuelve una malla vacía, se
borra lo temporal y se muestra un mensaje claro. Si una guía queda lejos de la superficie, se avisa.

## Partes (una a una, con visto bueno)

1. Motor compilado en `engine/`, con crestas automáticas y vértices clavados. Se valida por consola con la pieza de la bici:
   al menos un 90 % de las crestas con arista encima y ninguna cara volteada.
2. Botón Remallar con el motor nuevo, pieza a pieza; retirar QuadriFlow.
3. Mapa con signo y Niveles: controla la densidad y qué crestas cuentan.
4. Trazos del artista: añadir o corregir crestas, y ajustar la densidad (en la prueba del ojo, la extra rompió el anillo).
5. Licencias, README, versión 0.2.0 y zip.

## Pruebas

- Cubo biselado y cubo con ruido: mantener las aristas de 90° tan bien como hoy.
- Esfera con un trazo circular: debe salir al menos un anillo cerrado; sin trazo, comparar.
- Objeto con escala y rotación: las guías caen en su sitio.
- Tiempo límite y malla inválida: error claro y ningún objeto a medias.
- Comparación visual con el busto; después, la iglesia.

## Riesgos conocidos

- El AO aún no se ha probado con este motor, ni para la densidad ni para la dirección.
- Superficie dura: probado en un cuadro de bici (53 piezas, malla limpia de quads, ~15.000 caras de salida). Ni el motor
  nuevo ni QuadriFlow conservan tornillos, anillos y piezas pequeñas; QuadriFlow queda algo más cerca del original. Bajar el
  ángulo de borde a 35° mejoró poco y dejó más triángulos y bordes abiertos. Hace falta un mínimo de caras por pieza.
- El mapa pierde filos ya biselados: reparte el ángulo entre varias aristas. Hay que medir la curvatura por distancia y
  calcular los percentiles por área, no por vértice.
- Solo se ha probado un ojo de un busto. Anillo cerrado: sí con guía, no sin ella.
- Los bordes duros de 90° no se han probado: el motor original usa ese mismo ángulo como límite,
  así que habrá que bajarlo.
- Un `.exe` sin firmar puede activar avisos de Windows, y es probable que la web oficial de extensiones de
  Blender no lo acepte. Se distribuiría desde GitHub, como hasta ahora.

## Licencias

AutoRemesher, isotropicremesher y meshoptimizer: MIT. TBB: Apache 2.0. Eigen: MPL 2.0. Compatibles con GPL 3 o
posterior; sus avisos se añaden a `THIRD_PARTY_LICENSES.md`.
