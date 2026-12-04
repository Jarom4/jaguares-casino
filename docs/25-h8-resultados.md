# H8 · Póker Texas Hold'em y doble aprobación administrativa — resultados (24 y 25-nov-2026)

## 1. Póker (`poker`, variante `holdem_nl_bots`, versión 1.0.0) — `/juegos/poker`

### Cómo funciona
Es Texas Hold'em No-Limit contra **bots del sistema**. No hay otros jugadores humanos (multijugador: H11) y la interfaz los identifica como bots. Te sientas con un buy-in, juegas las manos que quieras y al levantarte cobras tus fichas. El servidor baraja, reparte, controla turnos, valida jugadas, evalúa manos, forma los botes y liquida; el navegador solo pide jugadas.

| Ciegas | Buy-in (máximo de fichas por asiento al entrar) |
|---|---|
| 10/20 | 400–2 000 |
| 25/50 | 1 000–5 000 |
| 50/100 | 2 000–5 000 |

Mesas de 2 a 6 asientos, tú en el asiento inferior; 30, 60 o 120 segundos por decisión. Sin comisión (*rake*).

### Reglas y apuestas
- 52 cartas, 2 por jugador, flop, turn y river. Mejor mano de 5 entre 7.
- De mayor a menor: escalera de color (incluye la escalera real), póker, full, color, escalera, trío, doble pareja, pareja, carta alta. Desempate por rangos y *kickers*; los palos no desempatan; A-2-3-4-5 es la escalera más baja.
- El botón rota cada mano; en mano a mano el botón pone la ciega pequeña.
- Pasar, igualar, apostar, subir, retirarse y all-in. La subida mínima es la última subida completa; un all-in corto no reabre las apuestas a quien ya actuó.
- Botes secundarios por niveles de aportación; lo no igualado se devuelve; en empate se reparte y las fichas sueltas van al primer ganador a la izquierda del botón.
- Se ven las cartas de un rival solo en el *showdown* y solo si no se retiró.
- Si se agota el tiempo: pasa si es gratis; si no, se retira.
- Un bot sin fichas para la ciega grande vuelve a tener el buy-in. Si tú te quedas sin fichas, la mesa se cierra.

### Bots
Perfiles **Conservador, Equilibrado, Agresivo y Principiante**; dificultades principiante, mixta, exigente, conservadora y agresiva. Cambian cuánto juegan, suben, farolean y se equivocan; nunca las cartas. Son heurísticos: no calculan estrategia óptima ni aprenden.

**No hacen trampa:** su única entrada es una vista con sus dos cartas, las comunitarias abiertas y datos públicos. El módulo no importa el motor, la base, la billetera ni el generador de cartas, y usa una fuente de azar propia. Pruebas: análisis de importaciones y «barajas gemelas» (cambiar las cartas ocultas y futuras no cambia ninguna decisión con la misma información visible). Sus decisiones quedan registradas, así que la mano se reconstruye igual.

### Privacidad de las cartas y azar
La API, la verificación, el historial, la auditoría y los registros no entregan cartas ajenas no mostradas ni la baraja. No hay WebSocket de póker. La baraja no se guarda; sale de la semilla comprometida de D-06 (ADR-0007). La prueba se entrega solo con la mesa cerrada y la semilla revelada; `backend/tools/verify_poker.py` la comprueba con un evaluador independiente. Una vez revelada, se pueden reconstruir todas las cartas, también las no mostradas.

### Economía
Billetera y ledger de H2, sin saldo paralelo y sin escribir balances directamente. Una sesión = una ronda H3: **una reserva** al sentarse y **una liquidación** al levantarse (ADR-0007). Montos enteros. Cada jugada lleva (mano, paso), así que repetirla no la cobra dos veces; una sola mesa abierta por jugador. Al recargar se recupera la mesa. La recuperación de mesas abandonadas retira al jugador de la mano y paga sus fichas: no reembolsa apuestas perdidas. D-01 a D-20 no cambiaron. Migración `0008_poker`.

### Interfaz
Mesa ovalada de fieltro verde con baranda de madera y cuero, fichas apiladas, cartas y reversos propios, avatares geométricos originales, marcas de dealer y ciegas, botes principal y secundarios, saldo, apuesta actual, cantidad para igualar y subida mínima, reloj, historial, reglas y verificación. Las jugadas de los bots se muestran una por una; con movimiento reducido son inmediatas. Las animaciones representan lo que el servidor ya decidió.

### Preparado para multijugador (no implementado)
El motor de reglas es puro, admite cualquier asiento y ya da una vista distinta por observador. Faltan, para H11: tablas multiusuario, invitaciones y códigos de sala, reservas por jugador, tiempo real, turnos entre humanos y controles contra colusión.

## 2. Doble aprobación administrativa (H2-10)
1. El administrador A crea la solicitud (usuario, importe o transacción a revertir y motivo obligatorio). Queda **pendiente**; no mueve créditos.
2. Un administrador B distinto revisa el detalle y aprueba o rechaza. A solo puede cancelarla.
3. Aprobar ejecuta el ajuste con la billetera H2, en la misma transacción que cierra la solicitud.

| Riesgo | Defensa |
|---|---|
| Autoaprobarse | API, servicio y base de datos |
| Cambiar importe o usuario | Datos inmutables en la base; la aprobación presenta la huella SHA-256 de lo revisado |
| Doble clic, repetición, concurrencia | Bloqueo de fila, solo se sale de «pendiente» una vez, idempotencia al crear |
| Ajuste directo sin solicitud | La base rechaza todo `admin_adjust` o `reversal` sin solicitud ejecutada y coincidente |
| Usuario sin permiso | MFA completa, permiso, CSRF y verificación reciente en el servidor |
| Roles manipulados | El solicitante debe seguir siendo administrador activo al ejecutar |
| Fallos | Rechazo de negocio → «fallida»; fallo de infraestructura → sigue «pendiente», sin efecto parcial |

Todo queda auditado y las solicitudes no se pueden borrar. Estados: pendiente, ejecutada, rechazada, fallida y cancelada. El panel muestra solicitante, usuario, importe, motivo, fechas, quién decidió, ejecución e historial. Migración `0009_doble_aprobacion`.

La base de **pruebas** tiene un autoaprobador para que las pruebas contables anteriores sigan publicando ajustes; ninguna migración lo crea y las pruebas de aprobación lo desactivan (ADR-0007).

## 3. Arreglos pedidos durante H8
- **Blackjack:** las cartas aparecían de golpe. Eran tres causas: (1) al refrescarse el saldo, la carta se redibujaba y cortaba su animación; (2) si la mano terminaba al repartir (un blackjack), la cuarta carta no se animaba; (3) la sombra de las cartas (`filter: drop-shadow`) congeló el dibujo 4 s en el navegador de pruebas, sin tarjeta gráfica, y al volver la animación ya había terminado. Con `box-shadow`, en la misma medición, el mayor hueco bajó a 0,9 s y la cuarta carta apareció a su tiempo (1,6 s). Ahora los botones y el resultado esperan al final del reparto. No se midió en el equipo ni en el teléfono del propietario.
- **Botón de jugar:** en los cinco juegos está en una barra fija al pie de la pantalla y al empezar la página se coloca en la mesa.

## 4. Pruebas
| Batería | Resultado |
|---|---|
| Pytest completo sobre el código final (PostgreSQL y Redis reales) | **1618 pasan**, 0 fallos (1482 previas + 136 nuevas: evaluador 37, reglas y botes 21, bots 9, API de póker 35, doble aprobación 34) |
| E2E Playwright, corrida completa final | **66 pasan**, 0 fallos (55 de H1–H7 + 11 de H8) |
| ruff, formato, mypy, import-linter, bandit, pip-audit | OK |
| Escaneos | 0 HIGH/CRITICAL en las 6 imágenes y en la configuración; 0 hallazgos en pip-audit, npm audit, Semgrep y Gitleaks (historial) |
| `verify-h0` | 105 comprobaciones pasan |
| Ledger y auditoría (base de desarrollo) | OK; 1177 monederos, 2831 transacciones, 6330 entradas |
| Rondas | 766 correctas tras `recover-rounds`. Antes, `verify-rounds` marcó 53 partidas por pasos que las pruebas dejaron abiertas fuera de plazo; la recuperación las completó sin reembolsar ninguna |
| SQL directo (`evidencia/h8/integridad.sql`) | 0 reservas cerradas dos veces, 0 saldos negativos, 0 asientos reutilizados, 0 autoaprobaciones, 0 ajustes sin solicitud ejecutada desde la 0009; sin autoaprobador de pruebas en desarrollo; 41 mesas de póker liquidadas y 24 solicitudes ejecutadas |
| Respaldo y restauración | Restauración verificada sin movimientos perdidos ni duplicados |
| LAN | Apagada: solo escucha `127.0.0.1:8443` y `:8080` |

Evidencia y capturas en `docs/evidencia/h8/`.

### Cambios en pruebas anteriores
Las listas de juegos registrados incluyen `poker`; la lista exacta de disparadores del ledger incluye el de doble aprobación (se excluye por nombre solo el autoaprobador de pruebas). El E2E de H7 de cuatro manos esperaba ver «Repartir» durante una mano: ahora, con la barra de juego, exige que estén las jugadas y que «Repartir» esté oculto; las comprobaciones de distribución son las mismas. El jugador de saldo bajo de los E2E se prepara con la doble aprobación real y se crean cuatro administradores de prueba.

### Evaluador (determinista y exhaustivo)
Las **2 598 960** manos de 5 cartas: conteo por categoría correcto (40 escaleras de color, 4 de ellas reales), 7 462 clases distintas y el mismo orden que un evaluador independiente; además 50 000 manos de 7 cartas diferenciales. El motor de botes se contrasta con un cálculo independiente en 12 000 manos aleatorias.

## 5. Problemas encontrados y corregidos
- El verificador del servidor rechazaba sesiones de póker (huella de ronda distinta y falta de auditoría) → usa la huella del motor y registra los eventos de reserva y liquidación.
- Doble aprobación: la auditoría rechazaba un campo llamado `payload_hash` (→ `reviewed_digest`); las sumas de PostgreSQL llegaban como texto.
- Panel de administración: buscar dos veces el mismo correo vaciaba la lista.
- La primera batería completa de navegador dio 58 de 65: además de los dos casos de Blackjack anteriores y la prueba antigua de cuatro manos (4 fallos):
  - Administración: una respuesta atrasada podía dejar vacía la pestaña «Aprobadas» → solo cuenta la consulta más reciente (con prueba que fuerza el retraso).
  - Baccarat: con el equipo lento, repartir y voltear la tercera carta podían juntarse y llegar ya boca arriba (la ronda ya estaba liquidada; no revelaba nada pendiente) → cada paso se programa después del anterior.
  - La siguiente corrida de H7 y H8 dio 23 de 24 y llevó a la causa de la sombra; la batería completa final dio 66 de 66.
- Semgrep marcó 2 falsos positivos (consulta armada con texto constante) → una sola consulta literal con parámetros; 0 hallazgos.
- Escritorio: tu asiento salía a la izquierda (`grid-column: auto` anulaba su posición); los bots de las esquinas quedaban recortados por el óvalo.
- La barra de juego tapaba tus cartas (hasta 62 px en teléfono) → mesa compacta; nombres de bots recortados → completos salvo los más largos a 360 px. Las pruebas ahora lo exigen a 1280, 390 y 360 px.
- La limpieza de las pruebas de navegador intentaba borrar administradores de prueba citados en solicitudes; la base lo impidió. Ahora se cierran.

## 6. Limitaciones
- La base no puede demostrar que dos cuentas sean dos personas; no protege contra quien controle el servidor o el rol de la aplicación (ADR-0007). Hacen falta dos administradores.
- Bots heurísticos y sin comisión: un jugador hábil podría ganarles de forma sostenida y acumular créditos virtuales.
- Tras revelar la semilla se conocen también las cartas que los bots no mostraron.
- Los créditos de una mesa figuran como reservados hasta levantarte.
- Fichas e ilustraciones propias y estilizadas. En 360 px un nombre largo puede abreviarse; la vista de teléfono está pensada en vertical y se comprobó en navegador de pruebas.
- Sin validación en teléfono físico; LAN apagada. Sin multijugador.

## 7. Veredicto
| Parte | Veredicto |
|---|---|
| Póker Texas Hold'em contra bots (reglas, bots, privacidad, economía) | **APROBADO** |
| Doble aprobación administrativa (H2-10) | **APROBADO**, con los límites del ADR-0007 |
| Interfaz de póker y barra de juego | **APROBADO** (navegador de pruebas a 1280, 820, 390 y 360 px; y revisión visual del propietario en su equipo el 25-nov-2026) |
| Animación de reparto en Blackjack | **APROBADO** (navegador de pruebas y revisión visual del propietario en su equipo el 25-nov-2026) |

**H8 cerrada y aprobada por el propietario el 25-nov-2026.**

Pendiente fuera de H8 (reservado para el final): validación con teléfono físico y acceso LAN. No se inició H9, H10 ni H11.
