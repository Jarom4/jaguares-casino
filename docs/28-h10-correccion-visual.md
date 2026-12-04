# H10 — Corrección visual y de experiencia de Mines, Crash y Plinko

Fecha: 2026-11-25. Es una corrección de calidad de H10: **no es una fase nueva y no autoriza H11**.

## Alcance

Solo cambió la presentación (`frontend/`), la prueba nueva y el número de jugadores de prueba en `ops/scripts/e2e.ps1`. **No hay cambios en `backend/`, `infra/` ni en `docker-compose.yml`**: probabilidades, RTP, tablas, reglas de apuesta y cobro, semillas, verificación, CSPRNG, billetera, ledger, motor H3, D-01 a D-20 y autenticación quedan como estaban.

## Mines: tablero estable

Causas encontradas midiendo la posición de cada elemento entre estados:

| Causa | Corrección |
|---|---|
| Al empezar, la página se desplazaba sola (33 px) | Solo se desplaza si el tablero no se ve entero |
| El selector de minas se ocultaba al jugar y la barra pasaba de 124 a 77 px | Siempre visible; deshabilitado durante la partida |
| El texto de estado cambiaba de tamaño y de número de líneas (a 320 px subía todo el tablero) | Línea de estado de alto fijo |
| El ancho del saldo y el alto de la tabla de premios variaban | Ancho mínimo del saldo y cajas de alto fijo |
| Historial y estadísticas cambiaban el alto de la página | Alto reservado, también para «Ver más» |
| Las casillas se desplazaban al pasar el cursor | Se quitó el desplazamiento |
| Avisos de error y de conexión empujaban el contenido | Flotan sobre el tablero |
| En 375×667 el tablero no cabía y la página se movía al empezar | El tablero se ajusta al alto de la pantalla |

## Crash: rediseño

- `components/crash/FlightScene.tsx` y `plane.ts` sustituyen a `Curve.tsx`. El protagonista es un avión propio dibujado en lienzo, con estela, llamas, cielo, estrellas con paralaje y cifras grandes.
- Estados: esperando apuesta, cuenta atrás, en vuelo, confirmando (auto-cobro), recorrido hasta el punto confirmado, cobrado, caída y preparación de la siguiente ronda (el resultado anterior se desvanece y queda escrito).

### Animación al cobrar

1. Al pulsar «Cobrar» no se decide nada en el navegador: la solicitud va sin cuerpo y el servidor pone hora y multiplicador.
2. Con la respuesta confirmada, el avión **no desaparece**: va desde donde está dibujado hasta el punto de la curva del multiplicador confirmado (0.75–1.6 s) y se detiene exactamente ahí, con la marca «Retiraste en X×».
3. Si el dibujo iba por delante del valor confirmado, el avión retrocede hasta él: manda el servidor. Si venía por detrás, nunca lo rebasa.
4. Con auto-cobro, el avión espera en el objetivo con «CONFIRMANDO»; solo dice «COBRADO» cuando el servidor lo confirma.
5. Un cobro tardío muestra la caída y el aviso bajo el vuelo; nunca un cobro.
6. Con movimiento reducido el punto final aparece directamente.

La animación es posterior a la liquidación: no añade esperas a ninguna solicitud ni cambia cuándo el servidor acepta un cobro.

### Error previo corregido

Tres clics en el mismo instante sobre «Cobrar» enviaban **tres solicitudes**, porque el bloqueo dependía del estado de React. Ahora hay un candado inmediato y sale una sola. Era un defecto de la interfaz; las comprobaciones de integridad no muestran cobros ni cierres duplicados.

## Plinko: multiplicadores en teléfono

- Componente nuevo `components/plinko/Buckets.tsx`: cada casilla está alineada con su columna de pivotes. Cuando el texto no cabe, las casillas se alternan en dos filas para disponer del doble de ancho.
- En teléfono la mesa usa casi todo el ancho; filas y riesgo van en un solo renglón.
- Las etiquetas muestran el valor exacto. Antes, los valores de 100 o más perdían el decimal en las casillas (111.8 se veía como 111). La tabla de premios y los pagos no cambiaron.
- En escritorio el tablero es un poco más bajo para que la barra no tape el resultado.

## Pruebas

| Prueba | Resultado |
|---|---|
| Pruebas de backend (completas) | 1873 pasan |
| Pruebas de navegador (completas) | 127 pasan (89 anteriores sin modificar y 38 nuevas en `h10b.spec.ts`) |
| ruff, formato, mypy, import-linter, bandit, pip-audit | pasan |
| Trivy, pip-audit, npm audit, Semgrep, Gitleaks | sin hallazgos HIGH/CRITICAL ni secretos |
| Verificación de infraestructura | 105 comprobaciones pasan |
| Ledger, rondas, auditoría e integridad SQL | correctos (ver nota) |
| Respaldo y restauración | verificados |

**Nota sobre las rondas:** al acabar las pruebas, la primera revisión marcó 19 partidas por pasos abiertas más allá del plazo, dejadas a medias por las propias pruebas. `recover-rounds` completó las partidas pendientes según sus reglas (0 reembolsadas, 0 fallidas) y la segunda revisión quedó en `Rondas: OK`.

**Primeras corridas:** la prueba nueva falló al principio (17 de 38) y destapó defectos reales: movimientos en Mines, la triple solicitud de cobro, el avión sobre las cifras a 320 px y la etiqueta `894.9` sin caber a 320 y 360 px. Se corrigieron. Dos ajustes fueron de la propia prueba: medir la caja fija de la tabla de premios (no sus filas) y esperar a que termine la inclinación del avión al caer.

**Qué es real y qué es simulado en Crash:** un cobro manual se prueba contra el servidor real, cuadro por cuadro. Los casos de valores exactos (dibujo adelantado, cobro tardío, auto-cobro en espera, 990×, triple clic) sustituyen las respuestas **solo en el navegador de prueba**.

**Anchos comprobados** en Mines, Crash y Plinko: 320, 360, 375, 390, 414, 430, 768, 1024, 1280 y 1440 px. En Plinko, las 9 tablas en cada ancho.

Evidencia: `docs/evidencia/h10-ux/`.

## Límites y pendientes

- Probado solo en Chromium con tamaños emulados. No se probó en teléfonos físicos ni en Safari; el acceso por LAN sigue sin activarse.
- En pantallas bajas (por ejemplo 320×640 o 375×667), la línea de detalle bajo la mesa de Mines puede quedar tras la barra de juego hasta desplazar la página. El resultado principal se lee arriba, en la línea de estado.
- La fluidez se juzga en un equipo real; las pruebas comprueban posiciones, valores y orden de los cuadros, no la sensación visual.
