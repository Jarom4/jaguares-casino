# H9 · VOGEL SLOTS — especificación y resultados (25-nov-2026)

Tragamonedas original de **5 rodillos × 3 filas** con **20 líneas fijas**, en `/juegos/slots` (juego `slots`, variante `vogel_5x3_20`, versión 1.0.0). Solo créditos virtuales. Decisión de diseño: [ADR-0008](adr/ADR-0008-tragamonedas-ronda-unica.md).

## 1. Cómo funciona
1. Eliges la apuesta total: 100, 200, 300, 500, 1 000, 1 500, 2 000, 3 000 o 5 000. El servidor admite cualquier múltiplo de 20 entre 100 y 5 000.
2. El servidor comprueba el saldo, **reserva** la apuesta, sortea con su CSPRNG una parada por rodillo, evalúa, **liquida** y responde.
3. Solo entonces giran los rodillos y frenan de izquierda a derecha hasta las paradas ya confirmadas. La animación no decide nada.
4. Se dibujan las líneas ganadoras sobre los rodillos y se muestra el premio. Un premio menor que la apuesta se anuncia como «menos de lo apostado», sin celebración.

El sorteo (`draw(params, rng)`) no recibe jugador, saldo, historial ni apuesta: no hay forma de adaptar el resultado.

## 2. Símbolos
Dibujados en SVG para este casino, sin imágenes externas. Cada rodillo tiene una tira de 40 posiciones con las mismas cantidades y distinto orden; tres posiciones seguidas nunca repiten símbolo.

| Símbolo | Por tira | Función |
|---|---:|---|
| VOGEL (escudo con la V de la casa) | 2 | Comodín (no sustituye al bono) y el premio más alto |
| Diamante | 3 | Premio alto |
| Corona | 3 | Premio alto |
| Lingote | 4 | Premio medio alto |
| Estrella | 5 | Premio medio |
| As de la casa | 6 | Premio medio bajo |
| Ficha | 7 | Premio bajo |
| Dado de cristal | 8 | Premio más bajo |
| Bono | 2 | Cuenta en cualquier posición; premio y giros gratis |

Las tiras están en `backend/app/modules/games/slots/model.py` y en la especificación publicada.

## 3. Líneas de pago y evaluación
20 líneas fijas (fila 1 arriba, 2 centro, 3 abajo, de rodillo 1 a 5):

| # | Filas | # | Filas | # | Filas | # | Filas |
|---:|---|---:|---|---:|---|---:|---|
| 1 | 22222 | 6 | 11233 | 11 | 32223 | 16 | 22122 |
| 2 | 11111 | 7 | 33211 | 12 | 21232 | 17 | 22322 |
| 3 | 33333 | 8 | 21112 | 13 | 23212 | 18 | 13131 |
| 4 | 12321 | 9 | 23332 | 14 | 12121 | 19 | 31313 |
| 5 | 32123 | 10 | 12221 | 15 | 32323 | 20 | 13331 |

- Cuentan 3, 4 o 5 símbolos **consecutivos desde el rodillo 1**.
- VOGEL sustituye a cualquier símbolo excepto el bono.
- **Cada línea paga una sola vez**: si puede leerse como racha de VOGEL o de otro símbolo con comodines, paga la mayor (en empate, VOGEL).
- Los premios de las distintas líneas se suman. El bono no forma líneas.
- Todo lo calcula el servidor; el cliente no envía parámetros (`params` debe ir vacío).

## 4. Tabla de premios
Unidades = veces la apuesta por línea (apuesta ÷ 20). `pago = (apuesta ÷ 20) × unidades`, siempre entero.

| Símbolo | ×3 | ×4 | ×5 |
|---|---:|---:|---:|
| VOGEL | 50 | 250 | 1 250 |
| Diamante | 25 | 120 | 500 |
| Corona | 20 | 80 | 275 |
| Lingote | 14 | 50 | 200 |
| Estrella | 10 | 40 | 120 |
| As de la casa | 8 | 25 | 80 |
| Ficha | 5 | 20 | 55 |
| Dado de cristal | 3 | 16 | 50 |

## 5. Bono y giros gratis
| Bonos en pantalla | Premio (veces la apuesta total) | Giros gratis |
|---:|---:|---:|
| 3 | 2 | 6 |
| 4 | 10 | 10 |
| 5 | 50 | 15 |

- Los giros gratis pagan **solo líneas, ×2**. No tienen premio de bono y **no se ganan más giros**.
- Usan las mismas tiras y la misma apuesta. Se sortean en la misma ronda, con la misma semilla comprometida, y se liquidan juntos: **una reserva y una liquidación**.

## 6. Matemática exacta
La matemática se calculó antes de integrar el juego. Supuestos: cada rodillo se detiene en una de sus 40 posiciones con igual probabilidad, independiente de los demás y de las otras rondas.

| Magnitud | Valor exacto | ≈ |
|---|---|---:|
| **RTP** | 629148128477 / 655360000000 | **96.000386 %** |
| **Ventaja de la casa** | 26211871523 / 655360000000 | **3.999614 %** |
| Valor esperado neto por apuesta *b* | −*b* × ventaja | −4.00 créditos por cada 100 |
| RTP de líneas del giro principal | 6780551 / 10240000 | 66.216318 % |
| RTP del premio de bono | 11853 / 160000 | 7.408125 % |
| RTP de giros gratis | 146642976477 / 655360000000 | 22.375942 % |
| Frecuencia de premio (paga algo) | 15270009 / 25600000 | 59.6485 % |
| Paga al menos la apuesta | 2945917 / 12800000 | 23.0150 % |
| Paga **más** que la apuesta | 20335547 / 102400000 | 19.8589 % |
| Probabilidad de bono (3 o más) | 42579 / 1600000 | 2.6612 % (1 de cada 37.6) |
| Giros gratis esperados por ronda | 21627 / 128000 | 0.16896 |
| Varianza (en unidades²) | 3211674620675350755830071 / 1073741824000000000000 | — |
| **Volatilidad** (desviación estándar ÷ apuesta) | — | **2.735 (media)** |
| Cota teórica de una ronda | 63 930 unidades | 3 196.5 × apuesta |

El objetivo ya fijado por el propietario era RTP 96 % con 20 líneas (`06`). Con premios enteros el valor exacto queda a **0.0004 puntos** por encima de 96 %.

**Importante para leer las cifras:** 59.6 % de los giros paga algo, pero 36.6 % paga **menos** que la apuesta. Solo 19.9 % termina en ganancia.

La cota teórica supone que cada uno de los 15 giros gratis alcance el máximo de líneas; su probabilidad es prácticamente nula. Con la apuesta máxima superaría el tope de la billetera: el sobrante iría al excedente (D-15).

### Dos métodos independientes
| Método | Qué hace | Resultado |
|---|---|---|
| Analítico (`slots/math.py`) | Programación dinámica rodillo a rodillo: cada línea para la esperanza y los 190 pares de líneas para la varianza | RTP, componentes y varianza |
| Exhaustivo (`tools/slots_enumerate.mjs`, otro lenguaje y otra forma de evaluar) | Recorre una por una las 40^5 = 102 400 000 combinaciones | **Las mismas fracciones** de RTP, líneas y varianza, y la misma distribución de bonos; además frecuencias y máximos |

Además: la esperanza por línea se vuelve a obtener solo con las cantidades de símbolos (sin tiras); las 59 049 secuencias posibles de una línea pagan igual en el juego y en el verificador independiente. Una **simulación** de 120 000 rondas queda dentro de 5 desviaciones: es un contraste, no la fuente del RTP. Los giros gratis son rondas independientes de líneas, por eso su aporte se calcula con la esperanza y los momentos exactos (la enumeración recorre el giro principal).

Tablas por combinación y distribución de premios: [`evidencia/h9/matematica-tablas.md`](evidencia/h9/matematica-tablas.md). Salida exhaustiva: `evidencia/h9/enumeracion-exhaustiva.json`.

## 7. Economía
Billetera y ledger de H2, sin cambios, sin billetera paralela ni escrituras directas. Sin migraciones. D-01 a D-20 intactas. Montos enteros.

Reserva → sorteo → liquidación; el resultado se escribe y liquida en la misma transacción y solo se responde tras confirmarla. Cada ronda guarda apuesta, paradas, desglose, pago, huella, semilla y número de ronda.

| Situación | Qué pasa |
|---|---|
| Se pierde la respuesta | El giro ya está liquidado; «Recuperar mi giro» repite la misma clave y devuelve el mismo resultado sin cobrar |
| La solicitud no llegó | «Recuperar mi giro» lo juega una sola vez (el aviso lo advierte); también se puede descartar |
| Se cierra el navegador | El giro está en el historial y los rodillos muestran el último resultado real |
| El servidor cae a mitad | Queda reservado **sin resultado**; el reintento lo completa o `recover-rounds` reembolsa una vez |
| Doble clic, repetición | Una sola ronda; la misma clave con otra apuesta se rechaza |

## 8. Seguridad y D-06
Reutiliza H1 y H3: sesión, CSRF, origen, límite de 60 apuestas por minuto, parámetros estrictos, rondas ajenas inexistentes, tablas inmutables y CSPRNG del sistema (sin `random` ni `Math.random`). El cliente solo envía variante y apuesta.

**Verificación:** `GET /api/v1/games/fairness/rounds/{id}` entrega la semilla y la traza solo cuando la semilla está revelada. `backend/tools/verify_slots.py` (solo biblioteca estándar, con su propia copia de las tiras) reconstruye paradas, giros gratis, líneas y pago.

**Límites de la verificación:** demuestra que la semilla no cambió después de publicarse su huella y que el resultado sale de ella. **No** demuestra que el operador no eligiera la semilla antes de comprometerla (no hay semilla del jugador), ni que las tiras sean «justas»: para eso están publicadas y sus cifras son recalculables. Quien controle el servidor puede alterar el código que se ejecuta.

## 9. Interfaz
Máquina con marco de cobre y grafito, rótulo dorado, ventana de rodillos con borde cian, 9 símbolos originales, cinta de cada rodillo construida con su tira real, frenado escalonado con rebote, líneas ganadoras sobre los rodillos (todas y luego una por una), casillas ganadoras resaltadas, secuencia de giros gratis con acumulado y botón «Ver resultado», medidores de apuesta, premio y saldo, botón principal GIRAR, tabla de premios en créditos según la apuesta, diagramas de las 20 líneas, reglas con la matemática, historial y verificación. Con movimiento reducido el resultado aparece de inmediato.

Solo se animan `transform` y `opacity`; no hay filtros (lección de H8). No hay «casi premios» fabricados ni suspenso adicional según el resultado: los rodillos frenan siempre al mismo ritmo.

## 10. Pruebas
| Batería | Resultado |
|---|---|
| Pytest completo (PostgreSQL y Redis reales) | **1694 pasan**, 0 fallos (1618 de H0–H8 + 76 de H9: 44 de motor y matemática, 32 de API, economía, seguridad y D-06) |
| E2E Playwright, corrida completa | **78 pasan**, 0 fallos (66 anteriores + 12 de H9) |
| ruff, formato, mypy, import-linter, bandit, pip-audit | OK |
| Escaneos | 0 HIGH/CRITICAL en las 6 imágenes y en la configuración; 0 hallazgos en pip-audit, npm audit, Semgrep y Gitleaks |
| `verify-h0` | 105 comprobaciones pasan |
| Matemática analítica y enumeración exhaustiva sobre el código final | Coinciden entre sí y con las constantes publicadas |
| Simulación de contraste, 3 000 000 de giros con el generador de producción | RTP 96.03 % observado frente a 96.00 % exacto (+0.19 errores estándar); la mayor desviación de las cuatro medidas es 1.44 |
| Ledger y auditoría (base de desarrollo) | OK: 1326 monederos, 3258 transacciones, 7302 entradas |
| Rondas | 896 correctas tras `recover-rounds`. Antes, `verify-rounds` marcó 9 partidas por pasos que las pruebas dejaron abiertas; la recuperación completó 16 (esas y otras recientes) sin reembolsar ninguna |
| SQL directo (`evidencia/h9/integridad.sql`) | 35 giros en desarrollo: 0 pagos distintos de (apuesta÷20)×unidades, 0 apuestas inválidas, 0 giros gratis que no cuadren, 0 rondas sin exactamente una reserva y una liquidación, 0 sin traza. Se mantienen en 0 las comprobaciones de H8 |
| Respaldo y restauración | Verificada sin movimientos perdidos ni duplicados |
| LAN | Apagada: solo escucha `127.0.0.1:8443` y `:8080` |

Evidencia y capturas en `docs/evidencia/h9/`.

**Cambios en pruebas anteriores:** solo las listas exactas de juegos registrados ahora incluyen `slots`. Los E2E crean 48 jugadores de prueba en lugar de 40.

## 11. Problemas encontrados y corregidos
- Diseño: la primera tabla de premios daba **101.4 %** de RTP (a favor del jugador). Se detectó con el cálculo exacto antes de integrar el juego y se ajustaron los premios.
- En pantallas bajas (1280×720) el veredicto quedaba detrás de la barra de juego → ahora va en la línea de estado, sobre los rodillos; las pruebas lo exigen en las cuatro anchuras.
- El texto de las estadísticas decía «1 jugados».
- El mensaje genérico de apuesta inválida decía que debía ser «una cantidad par» (propio de Blackjack) → ahora es genérico.
- La portada seguía anunciando Póker y Tragamonedas como «Después».
- Una herramienta nueva quedó sin formato; se corrigió y se repitió el análisis estático.

La primera corrida de las 76 pruebas de backend de H9, las de navegador de H9 y las dos baterías completas finales pasaron sin fallos.

Durante el trabajo Docker descargó la imagen oficial `node:24-alpine` para la enumeración; se borró después y la corrida final usó la imagen local `node:24.22.3-alpine`, sin red.

## 12. Limitaciones
- El RTP es un promedio a muy largo plazo; una sesión corta puede quedar muy por encima o por debajo.
- Sin giro automático, turbo ni sonido.
- La secuencia de giros gratis es una presentación: ya están decididos y cobrados.
- Si el navegador no permite almacenamiento local, no aparece «Recuperar mi giro»; el resultado sigue en el historial.
- No hay recuperación automática programada: una ronda reservada por una caída del servidor espera el reintento o `recover-rounds` (igual que Dados, Ruleta y Baccarat).
- Las pruebas de líneas y bono en el navegador usan respuestas de ejemplo calculadas con el modelo real (no se puede provocar un bono con azar real en poco tiempo); el bono real está probado en el motor y la API.
- Comprobado en navegador de pruebas (1280, 820, 390 y 360 px). No se probó en teléfono físico y la LAN sigue apagada.

## 13. Veredicto
| Parte | Veredicto |
|---|---|
| Matemática y RTP | **APROBADO**: dos métodos independientes con las mismas fracciones |
| Motor, líneas, bono y D-06 | **APROBADO** |
| Economía e integridad del ledger | **APROBADO** |
| Seguridad | **APROBADO**, con los límites de verificación de §8 |
| Interfaz | **APROBADO** en navegador de pruebas; el gusto visual queda sujeto a la revisión del propietario |
| Regresión H0–H8 | **APROBADO** |

**H9: APROBADA.** No quedan criterios críticos pendientes. No se inició H10 ni ningún otro juego.
