# H7 · Baccarat, Blackjack con división por valor y rediseño de la mesa — resultados (24-nov-2026)

## 1. Baccarat Punto Banco (`baccarat`, variante `punto_banco_8`, versión 1.0.0) — `/juegos/baccarat`

### Reglas
- 8 barajas (416 cartas), sin comodines. **Cada ronda usa una baraja completa recién barajada** (Fisher–Yates con el CSPRNG de H3, 415 extracciones en `rng_trace`): equivale a una barajadora continua; no se pueden contar cartas.
- As = 1; 2–9 su número; 10, J, Q, K = 0; la mano vale el último dígito. Reparto P, B, P, B; después las terceras (Player y luego Banker).
- Natural (8 o 9 con dos cartas en cualquiera): nadie pide. Player pide con 0–5 y se planta con 6–7. Si Player se planta, Banker pide con 0–5.
- Si Player pidió (tercera de valor t), Banker: 0–2 pide siempre; 3 salvo t=8; 4 con t 2–7; 5 con t 4–7; 6 con t 6–7; 7 se planta.
- El jugador no decide ninguna carta.

### Apuestas, pagos y economía
| Apuesta | Neto | Bruto con 100 | En empate |
|---|---:|---:|---|
| Player | 1:1 | 200 | devuelve |
| Banker | 0,95:1 | 195 | devuelve |
| Tie | 8:1 | 900 | gana |

100–5 000 por selección, **múltiplos de 20** (así 39A/20 es entero exacto), varias selecciones por ronda; el total es exactamente la suma y no supera el disponible. Reserva y liquidación por la billetera H2 y el ledger de H2. Sin migración. El servidor guarda **solo las cartas repartidas** y al reconstruirlas exige que sigan las reglas.

### Matemática (`evidencia/h7/matematica-baccarat.md`)
Supuestos: 416 cartas, baraja nueva por ronda, sin reposición dentro de la ronda.

| | Probabilidad |
|---|---:|
| Banker | 45,8597 % (`8954111587648/19524993263685`) |
| Player | 44,6247 % (`8712962041376/19524993263685`) |
| Tie | 9,5156 % (`619306544887/6508331087895`) |
| Natural en alguna mano | 34,3049 % (18,9435 % en cada lado) |

| Apuesta | Valor esperado | RTP | Ventaja de la casa |
|---|---:|---:|---:|
| Banker | −0,010579 | 98,9421 % | 1,0579 % |
| Player | −0,012351 | 98,7649 % | 1,2351 % |
| Tie | −0,143596 | 85,6404 % | 14,3596 % |

Efecto de la comisión: sin ella Banker tendría +1,2351 % a favor del jugador; el 5 % resta 0,05·P(Banker) = 0,022930. La distribución de puntuaciones finales y las cartas usadas (4: 37,89 %, 5: 30,34 %, 6: 31,77 %) están en la evidencia.
Contraste: dos cálculos **exactos independientes** (enumeración de 10⁶ secuencias de valores en la aplicación; árbol carta a carta con la tabla escrita como matriz en `tools/baccarat_math.py`) dan **las mismas fracciones**; coinciden con los valores publicados de Punto Banco; 3 000 000 de rondas simuladas sobre las 416 cartas quedan a menos de 1,1 σ.

### Interfaz
Mesa ovalada de fieltro con baranda de cuero y madera, sabot y descartes; zonas Player y Banker con marcadores; zonas de apuesta Player/Tie/Banker con fichas apiladas que se pagan o se retiran; reparto alterno boca abajo y volteo progresivo; tercera carta atravesada; marcador «bead road» (50 rondas; se advierte que no predice nada); saldo, total, resultado y comisión, estadísticas, historial, reglas con la tabla, y verificación. Movimiento reducido: resultado inmediato.

## 2. Blackjack: división por valor y versionado
- **Nueva variante `bj6_s17_value_split` (reglas 2.0.0)**: se dividen dos cartas del **mismo valor** aunque cambie el rango: 10, J, Q y K entre sí (10–K, Q–J, 10–J, K–Q…); 2–9 solo con el mismo número; As con As. 9–10, 8–9 o As–10 no. Todo lo demás igual (6 barajas, S17, 3:2, 1:1, empate, doblar tras dividir salvo ases, 4 manos, ases con una carta y sin re-dividir, sin seguro ni rendición, apuestas pares 100–5 000). La decide el **servidor**; el botón solo refleja lo que él permite.
- **`bj6_s17` queda inmutable**: su especificación conserva la huella publicada en H5 (`d3b54e8c8cc1d0373279cc9d6dc2d637fdac8171a9432d2948d31ac403ef3dc9`). Se registra **desactivada**: no admite apuestas nuevas, pero sus partidas (también una abierta) se terminan con sus reglas, se muestran y se verifican. Cada ronda guarda su variante y versión; el historial tiene la columna «Reglas»; `verify_blackjack.py` aplica las reglas de la variante de cada prueba y rechaza variantes desconocidas.
- **Matemática:** la regla no toca el generador (misma baraja con los mismos bytes). La estrategia de referencia nunca divide dieces, así que con las mismas barajas el resultado es **idéntico** en ambas variantes y la cifra de H5 (ventaja de la casa ≈0,3 %) no cambia para esa estrategia. Dividir dos dieces tiene, en baraja infinita, menor valor esperado que plantarse con 20 contra cualquier carta (comprobado exacto): quien use la nueva opción con dieces pierde más.

## 3. Rediseño visual
- **Cartas** (compartidas): SVG con proporción de casino, borde y esquinas, índices en dos esquinas, palos tradicionales, distribución clásica de pips (inferiores invertidos), J/Q/K ilustradas a doble cabeza, As de picas ornamentado y reverso propio. Reparto desde el sabot con deslizamiento y volteo 3D.
- **Mesa de Blackjack:** baranda curva de cuero/madera con filete de cobre, paño verde con trama e iluminación, serigrafía en arco, sabot y bandeja, zona del crupier, una casilla con círculo de apuesta por mano (fichas que entran, se cobran, se retiran o se quedan), mano activa en cian, resultado por mano. En teléfono las manos divididas van en dos columnas.
- Dados y Ruleta no se rediseñaron. La navegación completa aparece desde 1280 px (con cuatro juegos se desbordaba en tablet).
- Las animaciones representan lo que el servidor ya decidió y liquidó; no pueden cambiarlo; con movimiento reducido son instantáneas. Sin `Math.random` (comprobado).

## 4. Seguridad
Sin cambios en H1/H2/H3: CSPRNG del servidor, D-06, idempotencia, transacciones atómicas, un ledger por transacción, BOLA, CSRF, origen, CSP con nonce sin estilos en línea. El navegador nunca recibe la baraja ni cartas futuras: en Blackjack la oculta no sale durante el turno; en Baccarat la respuesta solo trae las cartas repartidas de una ronda ya liquidada y en el DOM cada carta llega boca abajo y sin valor. El modo LAN sigue **apagado** (no se tocó; su validación física queda para el final).

## 5. Pruebas
| Batería | Resultado |
|---|---|
| Pytest completo (PostgreSQL y Redis reales) | **1482 pasan**, 0 fallos (1187 previas + 295 nuevas) |
| E2E Playwright | **55 pasan** (25 H1/H4 + 8 H5 + 9 H6 + 13 H7) |
| check-backend / scan-security / verify-h0 | todo OK / 0 HIGH-CRITICAL en las 6 imágenes; 0 en npm, pip, Semgrep y Gitleaks / 105 |
| Ledger, rondas, auditoría, respaldo y restauración | OK; 418 rondas (116 de `bj6_s17` y 98 de la variante nueva en la base real), 0 reservas cerradas dos veces, 0 pagos que no cuadren, 0 saldos negativos; restauración verificada |

Cambios en pruebas anteriores: las listas del catálogo/registro incluyen `baccarat` y la variante retirada; las pruebas por API de Blackjack apuestan ahora con la variante vigente (las reglas de `bj6_s17` siguen probadas en unitarias y motor); una prueba de doble clic de H5 era **intermitente** (contaba liquidaciones de todas las manos, y a veces `_open_hand` reparte antes una mano que termina sola): ahora cuenta solo la ronda probada. No se debilitó ninguna.

## 6. Problemas encontrados y corregidos
- Botón Tie demasiado angosto a 360 px (62 px) → tercios iguales en teléfono.
- Barra de navegación desbordada 33 px en tablet → menú completo desde 1280 px.
- El E2E de administrador de H1 falló una vez: la base de desarrollo acumula 450 cuentas de pruebas y la víctima quedaba en la página 30; la prueba dejaba de pulsar «Cargar más» a las 20. Se subió el tope y el tiempo máximo; la comprobación es la misma.
- Fichas descentradas y sus animaciones sin efecto (envueltas en elementos en línea) → capas centradas; el E2E comprueba su posición.
- Cuatro manos apiladas en una columna y aviso recortado por la curva en teléfono → 2×2 y baranda menos cerrada.
- El óvalo de Baccarat recortaba las zonas de apuesta → radio y márgenes ajustados.

## 7. Limitaciones pendientes
- La distribución de cuatro manos largas se comprobó con una respuesta sustituida en el navegador de prueba (no es fácil provocarla con azar real); las reglas de cuatro manos se probaron en el motor con barajas guionizadas y en 30 000 partidas diferenciales.
- La división de dieces distintos desde la interfaz se prueba con azar real (se reparte hasta que sale).
- Figuras J/Q/K dibujadas en vector propio: estilizadas, no son el diseño tradicional francés/inglés.
- No se probó en teléfono físico ni se activó la LAN (reservado para el final).
- Baccarat usa baraja nueva por ronda (no hay zapato persistente ni «carta de corte»).
- Siguen las limitaciones de H6 (CA local, dependencia de `smallstep/certificates` sin versión publicada).
- Multijugador: no implementado (H11). Baccarat es una función pura de la baraja y las apuestas, y Blackjack sigue sobre el contrato interactivo; las mesas compartidas requerirán rondas con varios jugadores, que hoy no existen.

## 8. Veredicto
| Parte | Veredicto |
|---|---|
| Baccarat Punto Banco | **APROBADO** |
| Blackjack: división por valor y versionado | **APROBADO** |
| Blackjack: rediseño visual | **APROBADO** en navegador de pruebas (escritorio, 768, 390 y 360 px); su aspecto queda sujeto al gusto del propietario |

Pendiente fuera de H7 (reservado para el final): validación con teléfono físico y acceso LAN.

No se inició H8 ni ningún otro juego.
