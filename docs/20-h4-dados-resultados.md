# 20 · Resultados de H4: el juego de DADOS

> Fecha: 2026-11-24 · Base: commit `b44bc07` (H3 cerrada) · Proyecto **exclusivamente local y privado** (sin remoto, nada publicado).
> Decisiones económicas D-01 a D-20: **sin modificar**. **No se implementó ningún otro juego y no se inició H5.**

## Veredicto
**H4 queda APROBADA: 20 de 20 criterios APROBADOS** (§17). Dados funciona de principio a fin en el navegador: el jugador entra, abre Dados, elige una apuesta, ve los dados rodar, conoce el resultado que decidió el servidor y recibe sus créditos; todo con aritmética entera, el CSPRNG de H3, el compromiso D-06 y la billetera de H2. **783 pruebas de backend pasan (0 fallan) y 25 pruebas E2E pasan, 0 fallan (18 anteriores + 7 de Dados)**. El HIGH residual de Caddy sigue **sin resolver** y aceptado solo para uso local bajo las condiciones ya documentadas (§15).

## 1. Qué es el juego
**Dados · variante `suma_2d6`**: se lanzan **dos dados estándar de seis caras** y se apuesta a su **suma** (2 a 12). Los créditos son virtuales. Interfaz: dados 3D hechos con CSS (sin librerías ni estilos en línea, por la CSP), animación de agitado mientras el servidor decide, giros y rebote al llegar el resultado, panel de apuestas, vista previa del pago, estadísticas, historial, reglas y verificación D-06.

## 2. Reglas
- Dos dados de 6 caras, cada cara 1..6 con probabilidad exacta 1/6 e independientes; suma S = d1 + d2. Las **36** combinaciones ordenadas son equiprobables (1/36).
- **Modalidades** (una selección por ronda; no se admiten combinaciones ni selecciones contradictorias):
  - **Suma exacta**: gana si S = valor (2..12).
  - **Rango**: gana si desde ≤ S ≤ hasta (2 ≤ desde < hasta ≤ 12; un rango de un valor es «exacta»).
  - **Mayor que**: gana si S > valor (valor 2..11).
  - **Menor que**: gana si S < valor (valor 3..12).
- Solo se aceptan selecciones con **n ≤ 30** de 36 combinaciones ganadoras (probabilidad ≤ 5/6): con más, «ganar» pagaría menos que lo apostado o la apuesta sería casi segura. En total hay **74 selecciones válidas** (11 exactas, 47 rangos, 8 «mayor que», 8 «menor que»).
- Apuesta entera entre **100 y 5.000** créditos. Perder paga 0. **No hay empates ni condiciones especiales.**

## 3. Probabilidades exactas

### Distribución de la suma

| Suma | Combinaciones | Probabilidad | Decimal |
|---:|---:|---:|---:|
| 2 | 1 | 1/36 | 2.78 % |
| 3 | 2 | 2/36 | 5.56 % |
| 4 | 3 | 3/36 | 8.33 % |
| 5 | 4 | 4/36 | 11.11 % |
| 6 | 5 | 5/36 | 13.89 % |
| 7 | 6 | 6/36 | 16.67 % |
| 8 | 5 | 5/36 | 13.89 % |
| 9 | 4 | 4/36 | 11.11 % |
| 10 | 3 | 3/36 | 8.33 % |
| 11 | 2 | 2/36 | 5.56 % |
| 12 | 1 | 1/36 | 2.78 % |
| **Total** | **36** | **36/36 = 1** | **100 %** |

La suma de las probabilidades es **exactamente 1** (comprobado con `Fraction` en las pruebas). Cada dado se sortea con `randbelow(6)` del CSPRNG de H3 (muestreo por rechazo, sin sesgo): ver ADR-0002.

## 4. Tabla de pagos (fija y versionada: `paytable 1.0.0`)
**Fórmulas** (aritmética entera, redondeo hacia abajo = a favor de la casa):

```
multiplicador_centésimas(n) = ⌊3492 / n⌋          (3492 = 36 × 97  →  RTP nominal 97 %)
pago bruto (si gana)        = ⌊ apuesta × multiplicador_centésimas(n) / 100 ⌋
ganancia neta               = pago bruto − apuesta        (perder: pago 0, neto = −apuesta)
```
Es la misma tabla para todos: **no depende del saldo, la identidad ni el historial** (el sorteo ni siquiera recibe esos datos; hay una prueba de la firma). No se inventó ningún multiplicador: salen de la fórmula y se publican en la especificación versionada (`game_versions.spec`, inmutable por huella `spec_hash`). Sin números de punto flotante en el pago (una prueba recorre el árbol sintáctico y prohíbe `/` y literales `float`).

### Tabla de pagos por número de combinaciones ganadoras (n)

| n | P(ganar) | Multiplicador | Pago bruto (apuesta 100) | Ganancia neta (100) | RTP real (100) | RTP real (1.000) | RTP real (5.000) | RTP mín. | RTP máx. | Ventaja máx. | Selecciones |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1/36 = 2.78 % | ×34.92 | 3492 | +3392 | 97.000 % | 97.000 % | 97.000 % | 96.975 % | 97.000 % | 3.025 % | 4 |
| 2 | 2/36 = 5.56 % | ×17.46 | 1746 | +1646 | 97.000 % | 97.000 % | 97.000 % | 96.950 % | 97.000 % | 3.050 % | 2 |
| 3 | 3/36 = 8.33 % | ×11.64 | 1164 | +1064 | 97.000 % | 97.000 % | 97.000 % | 96.926 % | 97.000 % | 3.074 % | 6 |
| 4 | 4/36 = 11.11 % | ×8.73 | 873 | +773 | 97.000 % | 97.000 % | 97.000 % | 96.902 % | 97.000 % | 3.098 % | 2 |
| 5 | 5/36 = 13.89 % | ×6.98 | 698 | +598 | 96.944 % | 96.944 % | 96.944 % | 96.810 % | 96.944 % | 3.190 % | 4 |
| 6 | 6/36 = 16.67 % | ×5.82 | 582 | +482 | 97.000 % | 97.000 % | 97.000 % | 96.855 % | 97.000 % | 3.145 % | 5 |
| 7 | 7/36 = 19.44 % | ×4.98 | 498 | +398 | 96.833 % | 96.833 % | 96.833 % | 96.645 % | 96.833 % | 3.355 % | 2 |
| 9 | 9/36 = 25.00 % | ×3.88 | 388 | +288 | 97.000 % | 97.000 % | 97.000 % | 96.782 % | 97.000 % | 3.218 % | 4 |
| 10 | 10/36 = 27.78 % | ×3.49 | 349 | +249 | 96.944 % | 96.944 % | 96.944 % | 96.678 % | 96.944 % | 3.322 % | 4 |
| 11 | 11/36 = 30.56 % | ×3.17 | 317 | +217 | 96.861 % | 96.861 % | 96.861 % | 96.614 % | 96.861 % | 3.386 % | 2 |
| 12 | 12/36 = 33.33 % | ×2.91 | 291 | +191 | 97.000 % | 97.000 % | 97.000 % | 96.700 % | 97.000 % | 3.300 % | 2 |
| 14 | 14/36 = 38.89 % | ×2.49 | 249 | +149 | 96.833 % | 96.833 % | 96.833 % | 96.460 % | 96.833 % | 3.540 % | 2 |
| 15 | 15/36 = 41.67 % | ×2.32 | 232 | +132 | 96.667 % | 96.667 % | 96.667 % | 96.278 % | 96.667 % | 3.722 % | 6 |
| 16 | 16/36 = 44.44 % | ×2.18 | 218 | +118 | 96.889 % | 96.889 % | 96.889 % | 96.496 % | 96.889 % | 3.504 % | 1 |
| 18 | 18/36 = 50.00 % | ×1.94 | 194 | +94 | 97.000 % | 97.000 % | 97.000 % | 96.535 % | 97.000 % | 3.465 % | 2 |
| 20 | 20/36 = 55.56 % | ×1.74 | 174 | +74 | 96.667 % | 96.667 % | 96.667 % | 96.154 % | 96.667 % | 3.846 % | 4 |
| 21 | 21/36 = 58.33 % | ×1.66 | 166 | +66 | 96.833 % | 96.833 % | 96.833 % | 96.278 % | 96.833 % | 3.722 % | 4 |
| 23 | 23/36 = 63.89 % | ×1.51 | 151 | +51 | 96.472 % | 96.472 % | 96.472 % | 96.048 % | 96.472 % | 3.952 % | 2 |
| 24 | 24/36 = 66.67 % | ×1.45 | 145 | +45 | 96.667 % | 96.667 % | 96.667 % | 96.078 % | 96.667 % | 3.922 % | 1 |
| 25 | 25/36 = 69.44 % | ×1.39 | 139 | +39 | 96.528 % | 96.528 % | 96.528 % | 95.899 % | 96.528 % | 4.101 % | 2 |
| 26 | 26/36 = 72.22 % | ×1.34 | 134 | +34 | 96.778 % | 96.778 % | 96.778 % | 96.296 % | 96.778 % | 3.704 % | 4 |
| 27 | 27/36 = 75.00 % | ×1.29 | 129 | +29 | 96.750 % | 96.750 % | 96.750 % | 96.117 % | 96.750 % | 3.883 % | 2 |
| 29 | 29/36 = 80.56 % | ×1.20 | 120 | +20 | 96.667 % | 96.667 % | 96.667 % | 96.047 % | 96.667 % | 3.953 % | 2 |
| 30 | 30/36 = 83.33 % | ×1.16 | 116 | +16 | 96.667 % | 96.667 % | 96.667 % | 95.912 % | 96.667 % | 4.088 % | 5 |

RTP real mínimo sobre todas las selecciones y apuestas enteras de 100 a 5.000: **95.899 %**; máximo: **97.000 %**; ventaja de la casa entre **3.000 %** y **4.101 %**.


## 5. RTP y ventaja de la casa (sobre los pagos REALES)
- **RTP nominal 97 % / ventaja nominal 3 %.** El RTP **real** se calcula siempre con los pagos reales (con los dos suelos), nunca con el teórico: `RTP(n, apuesta) = n × ⌊apuesta × ⌊3492/n⌋ / 100⌋ / (36 × apuesta)`.
- Con apuestas «redondas» y n donde 3492/n es exacto el RTP es exactamente 97 %; en el resto es **algo menor** (el redondeo solo favorece a la casa). Sobre **todas** las selecciones y **todas** las apuestas enteras de 100 a 5.000 (7,4·10⁵ casos recorridos por una prueba): **RTP real entre 95,899 % y 97,000 %; ventaja de la casa entre 3,000 % y 4,101 %.** Nunca por debajo de la ventaja nominal.
- La apuesta mínima es 100 precisamente para limitar el efecto del redondeo (con apuestas muy pequeñas pesaría mucho más).
- Magnitudes de ejemplo (suma exacta = 7, apuesta 1.000): P(ganar)=1/6, pago bruto 5.820, neto +4.820, E[pago]=970, **RTP = 97/100**, varianza 4.704.500, desviación estándar 2.168,99, volatilidad 2,169.
- Validado además de forma **estadística** con el generador real: 3,6·10⁵ tiradas (uniformidad de cada dado, 36 combinaciones, 11 sumas, independencia entre dados y entre tiradas) y RTP empírico de 5 apuestas contra el exacto (z con la desviación exacta), alfa = 1e-9.

## 6. Arquitectura
```
Navegador  /juegos/dados   (Next.js; dados 3D en CSS; sin azar, sin estilos en línea)
   │  intenciones: {variante, apuesta, selección}  +  Idempotency-Key  +  CSRF
API  /api/v1/games/...      valida todo, BOLA, límites, errores genéricos
   │
Engine (H3)  place_bet → resolve → settle   (CSPRNG + compromiso D-06 + máquina de estados)
   │  DiceGame (app/modules/games/dice/game.py): parse_params · draw · evaluate · payout · outcomes · public_view
   └─ wallet.build_* → ledger.post   (H2; única vía a los créditos; sin escribir ledger ni wallets)
PostgreSQL  game_versions (inmutable) · game_catalog · game_rounds · game_round_events · fairness_seeds · ledger
```
`DiceGame` es **puro** (no importa billetera, ledger, auditoría ni base de datos; import-linter lo exige). Archivos: `backend/app/modules/games/dice/game.py`, `games/builtin.py`, `game_engine/bootstrap.py`; frontend: `src/lib/dice.ts`, `src/components/dice/Die3D.tsx`, `DiceGame.tsx`, `src/app/juegos/dados/page.tsx`, estilos 3D en `globals.css`.

## 7. Integración con H3
- Implementa el **contrato** `Game` y se registra en el registro de producción (`games/builtin.py`); el arranque lo **publica de forma inmutable e idempotente** (`bootstrap.publish_builtin_games`): si la especificación cambia sin cambiar de versión, no se publica (queda NO disponible, nunca se sobrescribe). La variante se habilita en el catálogo; el propietario puede desactivarla (`game_catalog.enabled`).
- Rondas con máquina de estados guardada por PostgreSQL, liquidación atómica e idempotente, reintentos seguros y recuperación (`recover-rounds`).
- **D-06**: cada tirada usa la semilla comprometida; los dos dados **son** las dos extracciones de la traza (`dado = valor + 1`), lo que permite repetirlos con `backend/tools/verify_fairness.py` (probado también desde el navegador con una réplica independiente).
- Cambios en H3 necesarios para el juego (sin tocar su lógica): `Game.public_info()` (datos públicos de reglas), `RoundOut` añade `params` y `fairness.seed_revealed`, el historial admite `?game_id=`, nuevo `GET /api/v1/games/{game_id}/stats`, el catálogo solo lista variantes publicadas **y habilitadas**, y un `PoolTimeoutError` de la base de datos responde 503 «ocupado» (antes 500) con el pool de conexiones ampliado de 5+5 a 8+8.

## 8. Integración con H2 (billetera)
Solo la interfaz de H2: reserva `bet_place`, liquidación `bet_settle` (con el reparto entre disponible y excedente y el tope de 1.000.000), reembolso `refund`. Sin saldos paralelos ni escrituras directas al ledger. Se comprobó: saldo inicial 10.000, la billetera muestra los mismos movimientos, premio grande cerca del tope (el exceso va al excedente sin perder créditos), saldo insuficiente (409, nada se crea), sin saldos negativos, conservación exacta `disponible + excedente = inicial − apuestas + premios` tras apuestas simultáneas.

## 9. Endpoints (todos con sesión completa; mutaciones con CSRF + `Idempotency-Key`)
| Método y ruta | Uso |
|---|---|
| `GET /api/v1/games` | catálogo (solo juegos publicados y habilitados) con `info` pública de reglas y pagos |
| `POST /api/v1/games/dados/rounds` | apostar; devuelve la ronda **ya liquidada** con el resultado autorizado |
| `GET /api/v1/games/rounds?game_id=dados&limit&before` | historial propio paginado |
| `GET /api/v1/games/rounds/{id}` | una ronda propia (ajena = 404 idéntico a inexistente) |
| `GET /api/v1/games/dados/stats` | estadísticas personales derivadas de las rondas |
| `POST /api/v1/games/fairness/commit` · `POST .../rotate` · `GET .../seeds` · `GET .../rounds/{id}` | D-06: compromiso, revelación, historial de semillas y prueba por ronda |
Cuerpo de la apuesta (campos extra prohibidos): `{"variant_id":"suma_2d6","bet":100,"params":{"mode":"exact","value":7}}` (`range`: `low`/`high`; `over`/`under`: `value`).

## 10. Experiencia visual verificada
Capturas reales del navegador (`docs/evidencia/h1/e2e/capturas/12-dados-escritorio.png`, `13-dados-resultado.png`, `movil-dados.png`, `movil-dados-resultado.png`; copiadas a `docs/evidencia/h4/`). Se comprobó con Playwright: dados visibles (3D con puntos cian y cobre), estado «esperando» sin valor, giros y rebote tras la respuesta del servidor, reposo exacto sobre las caras recibidas, banner de victoria/derrota, saldo e historial actualizados, reglas con tablas, modo móvil sin desbordamiento, movimiento reducido (resultado inmediato), accesibilidad (`role="img"` con etiqueta, regiones en vivo, botones de 44 px mínimo).

## 11. Pruebas (783 de backend y 25 E2E)
| Grupo | Archivo | Qué cubre |
|---|---|---|
| Matemáticas | `tests/unit/test_dice_math.py` | las 36 combinaciones y 11 sumas; probabilidades exactas; 74 selecciones; 2.664 evaluaciones (selección × combinación); tabla de pagos y pagos a mano; RTP real exacto, varianza, volatilidad; RTP en todas las apuestas posibles; selecciones inválidas/contradictorias (30 casos); sin flotantes ni `random` |
| Estadística | `tests/unit/test_dice_statistics.py` | CSPRNG real: 3,6·10⁵ tiradas, χ² por dado, 36 combinaciones, 11 sumas, independencia, RTP empírico (z exacto), independencia de la racha y de la apuesta |
| Juego + economía | `tests/integration/test_dice_game.py` | 13 resultados guionizados (cada modalidad, bordes «>9 con 9», «<5 con 5»), liquidación y asientos exactos, límites 99/5000/5001, saldo insuficiente, premio cerca del tope, repetición, doble liquidación, doble clic (10 simultáneas), fondos justos concurrentes, fallo a mitad de la liquidación, 30 rondas reales verificables con D-06 y estadísticas |
| API y seguridad | `tests/integration/test_dice_api.py` | catálogo y publicación idempotente, tirada completa, 4 modalidades, historial paginado y estadísticas, 41 cuerpos manipulados o inválidos (todos rechazados sin efectos), BOLA, CSRF/origen/sin sesión, administración vedada, repetición y conflicto de clave, concurrencia, verificación D-06 |
| Interfaz (E2E) | `frontend/e2e/tests/h4.spec.ts` | jugar de punta a punta con animación (agitado sin valor → rodar → reposo), cero usos de `Math.random`, compromiso antes de jugar + revelación + repetición independiente, movimiento reducido, validaciones y doble clic, reglas y manipulación desde el navegador, saldo insuficiente, móvil |
Se conservan todas las pruebas anteriores. **Cambios a pruebas anteriores (declarados):** `test_game_contract` y `test_games_api` ya no esperan un registro de producción vacío (ahora contiene exactamente `dados` y sigue sin contener herramientas de prueba); `test_games_api` añade `info` al catálogo. `e2e.ps1` crea los jugadores del E2E de Dados por la vía contable (`ops/scripts/e2e_make_players.py`) porque el registro por la interfaz tiene un límite de 10 por hora y por IP que la batería ya agotaba; **el límite no se debilitó**.

## 12. Resultados reales
| Control | Resultado |
|---|---|
| Pytest (PostgreSQL, Redis y Mailpit reales) | **783 pasaron, 0 fallaron** (150 nuevas sobre las 633 de H3) |
| E2E Playwright | 25 pruebas E2E pasan, 0 fallan (18 anteriores + 7 de Dados) |
| Ruff / format / mypy estricto (85 archivos) / import-linter (6 contratos) / bandit / pip-audit | todo limpio |
| Semgrep (265 reglas, 137 archivos) · Gitleaks (historial) · npm audit | 0 hallazgos · sin fugas · 0 vulnerabilidades |
| Trivy (imágenes y configuración) | 0 HIGH/CRITICAL en backend, frontend, postgres, redis y mailpit; **1 HIGH en Caddy (go-jose), sin corrección: el residual aceptado solo en local** |
| `verify-h0` (infraestructura) | 105 de 105 comprobaciones |
| `verify-ledger` · `verify-rounds` (exige y reproduce el compromiso de cada ronda) · `verify-audit` · `recover-rounds` (base de desarrollo, tras las pruebas E2E) | OK · OK (11 rondas) · OK · 0 pendientes |
| Respaldo y restauración (con prueba negativa) | RESTAURACIÓN VERIFICADA |

## 13. Seguridad revisada
BOLA (rondas, pruebas y estadísticas ajenas = 404 idéntico), resultados/pagos/semillas/variante enviados por el cliente (422, sin efectos), CSRF/origen, sin sesión (401), administración vedada, repetición con la misma clave (misma ronda), clave con otra apuesta (conflicto), doble clic y concurrencia (una ronda, conservación exacta), saldo insuficiente, límites de apuesta, mensajes genéricos (sin SQL, rutas ni trazas), agotamiento del pool → 503 con `Retry-After`, y que el navegador no use `Math.random` durante la tirada.

## 14. Decisiones técnicas
Dos suelos documentados en la tabla (multiplicador en centésimas y pago) en lugar de fracciones: pago entero, publicable y verificable; mínimo de apuesta 100 para acotar el redondeo; máximo 5.000 (premio máximo 174.600, lejos del tope); selecciones con n ≤ 30; compromiso D-06 por ciclo (rotación manual o a las 1.000 rondas); animación solo con CSS y atributos `data-*` (la CSP prohíbe estilos en línea); estado «esperando» sin ningún valor y animación de aterrizaje solo tras la respuesta del servidor.

## 15. Riesgos y limitaciones
- **HIGH de Caddy (go-jose, CVE-2026-116587): sin resolver**, aceptado solo en uso local con las condiciones establecidas (Caddy en localhost, API de administración desactivada, sin root, límites de recursos, escaneo continuo; si aparece un exploit real o cambia el contexto, detener y corregir).
- D-06 conserva sus límites (ADR-0004): un compromiso no prueba que la semilla se eligiera al azar.
- El RTP real depende de la apuesta (95,899 %–97,000 %); se publica íntegro.
- Un jugador que se queda sin créditos solo puede usar bono diario / recarga de recuperación (reglas de H2); no hay límites de pérdida ni herramientas de juego responsable (fuera del alcance).
- Las capturas se hacen con Chromium en un contenedor; no se probó en Safari/Firefox ni en dispositivos físicos.
- El mapeo ASVS no se regeneró en H4.
- La verificación D-06 desde la interfaz entrega un JSON y la orden para el verificador local: no incluye un verificador integrado en el navegador (intencional: un verificador servido por el propio servidor no sería independiente).

## 16. Evidencias
`docs/evidencia/h4/` (pytest, Playwright, tablas matemáticas, escaneos, verificaciones, capturas), `docs/evidencia/h1/e2e/capturas/` y los comandos de §18.

## 17. Criterios de aprobación (§15 del prompt)
| # | Criterio | Estado | Evidencia |
|---|---|---|---|
| 1 | Dados completamente implementado | **APROBADO** | §1–§9; E2E de punta a punta |
| 2 | Interfaz terminada | **APROBADO** | §10; capturas y E2E |
| 3 | Animaciones funcionan | **APROBADO** | E2E: agitado → rodar → reposo exacto; movimiento reducido |
| 4 | Apuestas funcionan | **APROBADO** | 4 modalidades por API y navegador |
| 5 | Probabilidades correctas | **APROBADO** | §3; pruebas exactas y estadísticas |
| 6 | Pagos exactos | **APROBADO** | §4; 2.664 evaluaciones y liquidaciones contra PostgreSQL |
| 7 | RTP y ventaja documentados | **APROBADO** | §5 (RTP real 95,899–97,000 %) |
| 8 | CSPRNG de H3 genera los resultados | **APROBADO** | `draw` solo usa `randbelow`; prueba estática y traza |
| 9 | D-06 permite verificar las rondas | **APROBADO** | dados = traza; verificador independiente y réplica en el navegador |
| 10 | Billetera funciona | **APROBADO** | §8 |
| 11 | Ledger conserva integridad | **APROBADO** | `verify-ledger`, `verify-rounds` y auditoría OK |
| 12 | Historial funciona | **APROBADO** | API y E2E |
| 13 | Estadísticas correctas | **APROBADO** | derivadas de las rondas; comprobadas contra el cálculo manual |
| 14 | API protegida | **APROBADO** | §13 |
| 15 | Pruebas matemáticas pasan | **APROBADO** | `test_dice_math.py` |
| 16 | Pruebas de seguridad pasan | **APROBADO** | `test_dice_api.py`, E2E |
| 17 | Pruebas de concurrencia pasan | **APROBADO** | doble clic, fondos justos, 8–10 simultáneas |
| 18 | E2E pasan | **APROBADO** | 25 pruebas E2E pasan, 0 fallan (18 anteriores + 7 de Dados) |
| 19 | H0, H1, H2 y H3 siguen funcionando | **APROBADO** | 633 pruebas previas pasan; `verify-h0`; E2E previos |
| 20 | Documentación completa | **APROBADO** | este informe, README, roadmap y `docs/20-plantilla-especificacion-matematica.md` |
**Resumen:** 20 APROBADO · 0 PARCIAL · 0 FALLIDO.

## 18. Operación
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/test-backend.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/e2e.ps1
docker compose exec backend python -m app.cli verify-rounds
```
Tablas matemáticas: `docker run --rm -v "<repo>/backend:/srv" -w /srv -e PYTHONPATH=/srv vogel-casino/backend:dev python tools/dice_tables.py`.
Para que Dados aparezca, el backend lo publica al arrancar. Para retirarlo: `UPDATE game_catalog SET enabled = false WHERE game_id = 'dados'` (rol del propietario).

## 19. Recomendaciones para el siguiente juego
Una especificación según `20-plantilla-especificacion-matematica.md` antes de codificar; reutilizar el patrón de `DiceGame` (parámetros estrictos, `outcomes` exacto, `public_info`); publicar deshabilitado hasta aprobar; repetir el simulacro de caída de PostgreSQL (`ops/scripts/drill-postgres.ps1`) y regenerar el mapeo ASVS.
