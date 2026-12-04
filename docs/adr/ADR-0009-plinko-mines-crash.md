# ADR-0009 · Plinko, Mines y Crash sobre H3, y el protocolo temporal de Crash

Fecha: 25-nov-2026 · Estado: aceptada (H10)

## Decisión
| Juego | Mecanismo de H3 | Qué se agregó |
|---|---|---|
| Plinko | Ronda instantánea | Nada en el motor |
| Mines | Ronda por pasos (la de Blackjack): una reserva, acciones *append-only*, liquidación reanudable | API propia |
| Crash | Ronda por pasos con **una** sola acción de cierre | `app/modules/crash` decide **cuándo** |

El motor por pasos tenía dos supuestos de Blackjack (el detalle de la evaluación y «plantarse» al abandonar). Ahora cada juego los define (`evaluation_details`, `abandon_action`, `accepts`); Blackjack se comporta igual y sus pruebas no cambiaron. La migración `0010` solo amplía la lista cerrada de acciones admitidas.

## Protocolo temporal de Crash
**Autoridad única: el reloj de PostgreSQL.** Nunca el del navegador ni el del proceso.

| Pregunta | Regla |
|---|---|
| ¿Cuándo se acepta una apuesta? | Si no hay otra ronda de Crash abierta del jugador y hay saldo. Reserva en la misma transacción |
| ¿Cuándo empieza? | Despegue = `created_at` + 3 s |
| ¿Qué es una ronda activa? | `RESERVED` y todavía antes del cierre determinado |
| ¿Cuándo se puede cobrar? | Después del despegue, con el multiplicador ≥ 1.01 |
| ¿Qué instante cuenta? | `recv`: la hora de PostgreSQL leída al **recibir** la solicitud, antes de esperar bloqueos |
| ¿Y si `recv` ≥ caída? | Se rechaza (`too_late`) y no se registra nada |
| ¿Y si `recv` ≥ auto-cobro o tope? | Se aplica el auto-cobro o el tope, no un valor mayor |
| ¿Cuándo se registra una caída o un auto-cobro? | Pasados 2 s del cierre (margen), en la primera consulta, cobro o recuperación |
| ¿Solicitudes simultáneas? | Bloqueo del monedero y de la ronda; la primera acción registrada gana y las demás reciben **ese mismo** resultado |
| ¿Se pierde la conexión? | La ronda sigue y se cierra sola con sus reglas. No hay reembolso |
| ¿Se reinicia el servidor? | No hay estado en memoria: punto (semilla + número de ronda), hora de inicio y acción salen de la base |

**Por qué el margen.** Sin él, una consulta hecha después de la caída podría registrar la pérdida antes de que se procesara un cobro recibido a tiempo pero en cola. Un cobro recibido después de la caída falla siempre por su hora, con o sin margen. La pantalla muestra la caída en cuanto ocurre (el punto ya no puede aprovecharse).

**Límites.** «Recibido» es el momento en que la solicitud llega a la lógica de Crash, después de sesión y CSRF; la latencia de red y esos pasos corren contra quien cobra tarde. Un cobro en cola más de 2 s (servidor saturado) podría perder contra una consulta posterior. El verificador independiente no puede comprobar horas: solo que el cierre es posible para el punto de caída. Quien controle el servidor controla el reloj.

**Registro automático.** No hay tarea programada: si nadie consulta, la ronda queda `RESERVED` hasta la siguiente visita o hasta `recover-rounds`, que la cierra con las mismas reglas (nunca reembolsa una caída).

## Distribución de Crash
`X = min(⌊99·N/(N−u)⌋, 100 000)`, `N = 2^52`. Con la regla «cobrar en c vale si c ≤ X» y la curva entera `M(n) = ⌊100·1.003^n⌋` que cae en el primer paso con `M(n) > X`, el cobro manual y el auto-cobro tienen la misma probabilidad: RTP 99 % para cualquier objetivo.

## Mines: reglas de parada
La partida se cobra sola al destapar todas las seguras o al llegar a 1 000× **pagando la fórmula en esa casilla** (no es un recorte, así que el RTP no cambia). Una partida abandonada se cobra con lo ganado; si no se destapó nada, se devuelve la apuesta: no se supo nada del campo, que además ya consumió su número de ronda.
