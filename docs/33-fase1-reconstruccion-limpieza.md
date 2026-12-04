# 33 · Fase 1: reconstrucción y limpieza

Fecha: 2026-11-30. Parte de la auditoría (docs/31) y de R1 (docs/32). No cambia las reglas económicas generales (saldo
inicial, bonos, topes de saldo) ni los pagos de los juegos que se conservan. No incluye apuestas deportivas, rediseño
visual ni nube.

## 1. Los seis juegos

Dados, Blackjack, Ruleta, Baccarat, Póker y Crash. El catálogo, el menú y la portada solo ofrecen esos seis.

## 2. Póker contra la casa (Casino Hold'em, `casino_holdem` / `holdem_casa` 1.0.0)

Una persona contra el sistema, sin bots ni otros jugadores. El crupier no decide: sigue una regla fija.

| Paso | Regla |
|---|---|
| Ante | de 100 a 5 000. Para repartir hace falta disponible de 3 × ante |
| Reparto | 2 cartas tuyas, 2 del crupier (ocultas) y el flop |
| Decisión | **Retirarse** (pierdes el ante) o **igualar** (2 × ante más; turn y river) |
| Crupier califica | con pareja de 4 o mejor |
| No califica | el ante paga según la tabla; la apuesta de igualar se devuelve |
| Califica | si ganas: ante según tabla e igualar 1:1. Empate: se devuelven. Si pierdes: se pierden |
| Abandono | cuenta como retirada |

Tabla del ante (según tu mano): escalera real 100:1, escalera de color 20:1, póker 10:1, full house 3:1, color 2:1,
escalera o menos 1:1. Pago máximo: 35 veces lo apostado (tope también en la base de datos).

**Matemática (exacta).** `backend/tools/casino_holdem_ev/main.go`, independiente de la aplicación, recorre los
27 813 810 024 000 casos:

* ventaja de la casa con la estrategia óptima: **2.157646 % del ante**;
* se iguala en el 81.990581 % de las manos; apuesta media 2.639812 antes; retorno sobre lo apostado 99.182652 %;
* igualando siempre: −0.078996 antes (referencia de la simulación).

Verificador independiente de una partida: `python backend/tools/verify_casino_holdem.py prueba.json`.

## 3. Lo retirado y su historial

Slots, Plinko, Mines, póker contra bots y póker multijugador.

* **Se borró** el código de juego: bots, mesas, tiempo real (`/ws`), rutas de la API y pantallas.
* **Se conserva** solo lo necesario para ver y verificar: `app/modules/history/` (solo lectura) y los módulos puros de
  Slots, Plinko y Mines, registrados desactivados.
* **Bloqueo en tres capas:** el motor rechaza la apuesta; la base rechaza una ronda nueva
  (`game_rounds_retired`); la aplicación perdió la escritura en las 7 tablas de mesas.
* **Migración 0013:** no se aplica si hay una partida retirada abierta o alguien sentado. En filas existentes solo
  deshabilita el catálogo retirado y cierra las mesas compartidas vacías.
* **Pruebas de que no cambió:** huellas calculadas con el código anterior (`tests/unit/test_historial_congelado.py`).
* Ya no hay pantalla con el detalle mano por mano del póker antiguo. Los datos siguen en la base, las rondas aparecen
  en el historial general y `verify-rounds` las recalcula.

**Ensayo sobre una copia del casino real** (respaldo `vogel-casino-20261130-205531.dump`, entorno aislado):

| Comprobación | Resultado |
|---|---|
| Tablas que cambian al migrar (de 38) | 4: `alembic_version`, `game_catalog`, `game_payout_limits`, `mp_tables` |
| Rondas por juego antes y después | iguales |
| `verify-rounds` | OK, 2 008 rondas (818 de juegos retirados) |
| `verify-ledger`, `verify-audit`, `verify-guards` | OK (90 ajustes anteriores a R1 sin firma, ya conocidos) |
| Alterar una ronda de cada juego retirado | detectado en los 5 |

## 4. Defectos encontrados y corregidos

| Defecto | Corrección |
|---|---|
| R-05: sin el código de un juego, `verify-rounds` decía «OK» sin recalcular | ahora informa `no_verificable` |
| Nuevo: un resultado guardado malformado tumbaba `verify-rounds` | se informa como fallo de `recalculo` |
| R-20: un cobro de Crash a tiempo podía perderse si el servidor tardaba | cuenta la hora de **llegada** (reloj del servidor) y el cierre automático espera. Las pruebas nuevas fallan sin la corrección. Válido con una réplica del backend |
| R-19: ventaja de Blackjack sin demostrar | simulación independiente (`tools/blackjack_sim`), estrategia básica, 2 000 millones de rondas: **0.408 %** (IC 95 %: 0.403–0.413). Es simulación, no cálculo exacto |
| R-07: la batería fallaba con una base nueva | el guion espera a que los servicios estén sanos. El archivo de CI sigue sin arreglar |
| R-06 / R-24: pruebas intermitentes o engañosas | grupo de conexiones dentro del límite de PostgreSQL; esperas de Crash y Blackjack; la prueba de administración solo toca su propia cuenta |

## 5. Pruebas

Las pruebas de los módulos borrados se reemplazaron por: «no se puede jugar» (API, motor y base), verificación del
historial y las pruebas del Póker nuevo (reglas, 4 000 partidas contra el verificador independiente, 6 000 comparaciones
de manos, API con PostgreSQL real: repetición, concurrencia, saldo, abandono y caída al liquidar).

* Backend, batería completa: **1 875 de 1 875** (`docs/evidencia/fase1/pytest-backend.txt`).
* Estilo, tipos, 8 contratos de capas y compilación de la interfaz: sin errores.
* Navegador (versión corta pedida por el propietario): primera corrida de h1, h5, h8, h10 y h10b: **58 de 61**. De los 3 fallos,
  2 eran un defecto real de la pantalla nueva (a 360 px y a 1280×800 la barra de botones tapaba tus cartas; corregido
  compactando solo la mesa de Póker) y 1 era la prueba de administración mal armada (no buscaba su cuenta al volver al
  panel). Repetición de esos 3 junto con las demás de Póker y las de «botón siempre a la vista»: **9 de 9**. Después de
  esa corrección no se repitieron las 61 (`docs/evidencia/fase1/`).

## 6. No probado y pendientes

* Navegador: no se repitieron los archivos propios de Dados (h4), Ruleta (h6) y Baccarat (h7).
* No se repitió el escaneo de seguridad (Trivy, Semgrep, secretos) ni las 10 corridas seguidas que cierran R-06.
* No se corrieron las simulaciones largas de todos los juegos.
* El Póker nuevo no tiene mano a mano en el historial más allá de cartas, resultado y prueba.
* `websockets` sigue instalado como dependencia de `uvicorn[standard]` (el servidor arranca con `--ws none`).
* R-07 (CI), R-08 en adelante y las apuestas deportivas siguen para fases posteriores.

## 7. Aplicada al casino local (2026-11-30, con autorización del propietario)

| Paso | Resultado |
|---|---|
| Antes de aplicar | sin partidas abiertas, nadie sentado, sin sesiones activas; web detenida |
| Respaldo | `backups/vogel-casino-20261130-213757.dump`; `restore-verify -NegativeTest` correcto |
| Imágenes anteriores | guardadas como `vogel-casino/backend:pre-f1` y `vogel-casino/frontend:pre-f1` |
| Migración 0013 | cambiaron solo `alembic_version`, `game_catalog`, `game_payout_limits` y `mp_tables` |
| Al arrancar | se publicó el Póker nuevo (`game_versions`, `game_catalog`); catálogo habilitado: los seis juegos |
| `verify-guards`, `verify-ledger`, `verify-audit`, `verify-rounds` | OK; 2 008 rondas, 8 261 transacciones |
| Rutas retiradas | 404 |

**Para regresar:** la 0013 no se revierte si ya hay partidas del Póker nuevo. Se detiene la web, se restaura el
respaldo y se vuelven a etiquetar las imágenes `pre-f1` como `h0`. Se perdería lo jugado después del respaldo.
