# 06 · Juegos, economía virtual y contenido de apoyo

Versión 4 · 2026-11-23. Marcas: **[tuyo]** = decidido por ti; **[aprobado]** = recomendación mía que aprobaste (incluida D-20); **[propuesta]** = regla de un juego concreto que se confirmará en el hito de ese juego. Nada aquí es código.

## 1. Reglas de la economía virtual (definitivas: D-15, D-18 y D-20 aprobadas)

### 1.1 Parámetros
| Parámetro | Valor | Estado |
|---|---|---|
| Saldo inicial | 10,000 créditos, una sola vez por cuenta | **[tuyo]** |
| Bono diario | 1,000 créditos, 24 h contadas desde el último cobro | **[tuyo]** |
| Recarga de recuperación | 5,000 créditos | **[tuyo]** |
| Máximo de fondos jugables (`A + R`) | 1,000,000 créditos | **[tuyo]** |
| Excedentes (`S`) | Cuenta separada, sin tope, no apostable | **[tuyo]** |
| Dinero real o conversión de créditos | No existe, nunca | **[tuyo]** |

### 1.2 Cuentas del jugador
| Cuenta | Qué es | Uso |
|---|---|---|
| Disponible (`A`) | Créditos para apostar | Se puede apostar |
| Reservado (`R`) | Comprometidos en apuestas abiertas | No se puede gastar; se liquida o reembolsa |
| Excedente (`S`) | Premios que no cabían bajo el tope | No se puede apostar; se puede liberar a `A` cuando haya holgura |

`W = A + R ≤ 1,000,000` (siempre). Patrimonio = `A + R + S`.

### 1.3 Reglas
**Reservas**
1. Al apostar, el importe pasa de `A` a `R` en una sola transacción con bloqueo del monedero.
2. Solo se apuesta con `A`. Nunca con `S`.
3. Al terminar la ronda: la apuesta se consume (`R` baja) y el premio, si lo hay, se acredita **íntegro**: hasta la holgura a `A`, el resto a `S`.
4. Si la ronda se cancela o vence, se reembolsa `R → A`. Un proceso periódico cancela y reembolsa rondas abiertas vencidas.

**Bono diario**
5. Se puede cobrar cada 24 h desde el último cobro, con hora del servidor. No se acumulan bonos no cobrados.
6. **[aprobado, D-20c]** Solo se puede cobrar si la holgura es al menos 1,000. Si no, el cobro queda disponible y **no gasta el enfriamiento**. El bono no se envía nunca a `S`.
7. Cada cobro es una transacción única; su unicidad la garantiza `claim_seq` por usuario y tipo, calculado con el monedero bloqueado, y la elegibilidad se comprueba con la hora del servidor.

**Recarga de recuperación**
8. **[aprobado, D-20d]** Solo si `A + R + S = 0` y no hay apuestas abiertas. Mientras haya excedente no hay recarga.
9. **[aprobado, D-18]** Máximo 1 cada 12 horas y 3 por semana por cuenta.
10. Si se agotaron los límites, la interfaz indica cuándo estará disponible la siguiente.

**Saldo máximo y excedente**
11. Ningún movimiento puede dejar `A + R > 1,000,000`. La base de datos lo impide con una restricción.
12. Cuando un premio no cabe, la parte que cabe va a `A` y el resto **íntegro** a `S`. Nunca se pierde ni se rechaza un premio legítimo.
13. **Liberación [aprobado, D-20b]:** `S → A` por `min(S, holgura)`, solo por acción explícita del jugador, nunca automática. Es **una transacción atómica** (bloqueo del monedero, cálculo, entradas del ledger, actualización y evento de auditoría) e **idempotente** (`Idempotency-Key` por solicitud; un reintento devuelve el resultado original). No tiene parámetro de importe: siempre mueve `min(S, holgura)`. Si el resultado es 0 (sin excedente o sin holgura), se rechaza sin crear transacción. El excedente **nunca** se usa directamente para apostar.
14. Ajustes administrativos: no pueden superar el tope ni usan `S`; requieren doble aprobación.

**Generales**
15. Toda entrada o salida de créditos es una transacción del ledger con identificador único e idempotencia.
16. Los bots y las cuentas del laboratorio no reciben bonos reales ni aparecen en clasificaciones.
17. **[aprobado, D-20f]** Las clasificaciones usan el patrimonio total (`A + R + S`).
18b. Cada movimiento queda en el ledger inmutable y, en la misma transacción de BD, en la auditoría con su `ledger_tx_id`.
18. El cliente nunca aporta fechas, saldos ni importes de premio; todo lo calcula el servidor.

### 1.4 Ejemplo de desbordamiento
`A = 900,000`, `R = 100,000`, `S = 0`. Gana 300,000 con esa apuesta de 100,000.
Se consume la apuesta (holgura pasa a 100,000); `A + 100,000`, `S + 200,000`. Resultado: `A = 1,000,000`, `R = 0`, `S = 200,000`. Patrimonio: +200,000 neto. El análisis completo, con las pruebas exigidas, está en `08`.

### 1.5 Edad y aviso legal
Al registrarse, el usuario declara ser mayor de 18 años. **Esto no constituye verificación efectiva de edad.** Es una declaración propia de un entorno académico y local. **Cualquier publicación requerirá una revisión legal independiente** (edad, tiendas de aplicaciones, protección de datos y normativa de juegos). En la interfaz aparece permanentemente el aviso de que los créditos son virtuales y no tienen valor real.

## 2. Reglas y probabilidades por juego

Cada juego documentará aquí sus probabilidades antes de implementarse.

### Dados (piloto) **[tuyo]: mayor/menor con umbral**
- Se genera un número uniforme entre 0.00 y 99.99 (10,000 resultados equiprobables).
- El jugador elige **por encima** o **por debajo** de un umbral.
- Probabilidad de ganar `p` = proporción de resultados ganadores.
- Pago neto sobre la apuesta = `(RTP / p) − 1`, redondeado hacia abajo a créditos enteros.
- **[aprobado, D-18]** RTP 99 % (ventaja de la casa 1 %), `p` entre 1 % y 98 %, apuesta mínima 10 y máxima 1,000 créditos.
- A probar: distribución uniforme; `p × pago ≈ RTP`; el premio máximo posible se calcula antes de aceptar la apuesta.

### Ruleta europea
37 casillas (0–36), ventaja de la casa 2.70 % en apuestas válidas. Apuestas internas y externas con pagos estándar. Tabla completa al llegar su hito.

### Blackjack **[tuyo]: cada jugador contra la banca, mesa compartida**
**[propuesta]** 6 mazos, la banca pide hasta 16 y se planta en 17 (también 17 blando), blackjack paga 3:2, doblar y dividir con reglas fijas, sin seguro.

### Póker **[tuyo]: Texas Hold'em, mesas pequeñas**
**[propuesta]** 2–6 asientos, ciegas fijas, bote principal y laterales, tiempo máximo por turno, desconexión = retirarse de la mano. Cartas privadas solo al dueño. Va al final de la fase multijugador.

### Baccarat
Player, Banker, Tie; tercera carta estándar. **[aprobado, D-18]** Banker 1:1 con comisión del 5 %; Tie 8:1.

### Tragamonedas **[tuyo]: RTP 96 %, 20 líneas**
5 rodillos × 3 filas, 20 líneas fijas. Tiras y tabla de pagos diseñadas para un RTP teórico exacto del 96 %, verificado por cálculo exacto y simulación de millones de giros.

**Implementada en H9** como VOGEL SLOTS: RTP exacto 96.000386 % (`26-h9-resultados.md`).

### Plinko, Crash, Mines
Se definen en su hito (multiplicadores, RTP objetivo propuesto de 96–99 %, probabilidades). Crash y Mines usarán equidad comprobable.

**Implementados en H10** con RTP objetivo 99 % y equidad comprobable (`27-h10-resultados.md`).

## 3. Perfiles, notificaciones, estadísticas e invitaciones **[tuyo]**
- **Perfiles:** alias visible, avatar de lista cerrada (sin subir imágenes en v1), privacidad de estadísticas.
- **Notificaciones:** en la app y por correo para eventos de cuenta.
- **Estadísticas y clasificaciones:** por juego y globales, sin bots ni cuentas suspendidas, actualización diferida.
- **Invitaciones y salas privadas:** códigos de un solo uso con caducidad y límite por hora; las salas privadas solo son visibles para invitados.
- **Correo:** Mailpit en desarrollo; adaptador configurable (SMTP o API) en producción.
