# 08 · Análisis del saldo máximo y la cuenta de excedentes (D-15)

Versión 2 · 2026-11-23 · D-15 y D-20 aprobadas. Análisis de diseño. No hay código. Las pruebas descritas aquí **todavía no existen ni se han ejecutado**; son los criterios que deberá cumplir H2.

## 1. Regla aprobada por ti
- Existe un máximo de **1,000,000** créditos para jugar.
- Los premios legítimos se acreditan **íntegros**; nunca se pierden ni se rechazan por el tope.
- Lo que no cabe bajo el tope va a una **cuenta de excedentes** del mismo jugador.
- Los créditos excedentes **no se pueden apostar** mientras el saldo jugable esté en su límite.
- Todo movimiento queda en el ledger y en la auditoría.

## 2. Definiciones precisas (para evitar ambigüedades)
| Término | Significado |
|---|---|
| `A` disponible | Créditos que el jugador puede apostar ahora |
| `R` reservado | Créditos comprometidos en apuestas abiertas |
| `S` excedente | Créditos ganados que no caben bajo el tope |
| `W = A + R` | **Fondos jugables.** El tope de 1,000,000 se aplica a `W`, no solo a `A`; si se aplicara solo a `A`, un jugador podría tener 1,000,000 en `A` y otro tanto en `R` a la vez y duplicar el límite |
| `holgura = 1,000,000 − W` | Espacio libre bajo el tope |
| Patrimonio | `A + R + S` (lo que se usa para clasificaciones, para evitar que el excedente oculte o infle posiciones) |

Esta definición de `W = A + R` fue **aprobada por ti en D-20a**.

## 3. Reglas de movimiento
1. **Apostar:** `A → R` por el importe. Solo desde `A`; `S` nunca se apuesta directamente.
2. **Liquidar una apuesta con premio:** primero se consume la apuesta (`R` baja, la casa sube), luego se acredita el premio íntegro:
   - `a_A = min(premio, holgura)` a `A`
   - `a_S = premio − a_A` a `S`
   - donde `holgura` se calcula **después** de liberar la apuesta reservada.
3. **Reembolso o cancelación:** `R → A`. `W` no cambia, así que nunca desborda el tope.
4. **Bono diario:** solo se puede cobrar si `holgura ≥ 1,000`; si no, queda disponible sin consumir el enfriamiento. No se manda a `S` (sería emitir créditos solo para guardarlos).
5. **Recarga de recuperación:** solo con `A + R + S = 0` y sin apuestas abiertas. Mientras haya excedente, no hay recarga.
6. **Liberar excedente (aprobado D-20b):** `S → A` por `min(S, holgura)`, solo con acción explícita del jugador, nunca automática. Transacción atómica propia, idempotente por `Idempotency-Key`, sin parámetro de importe. Si `min(S, holgura) = 0` se rechaza sin crear transacción. Dos solicitudes distintas son dos liberaciones, cada una acotada por lo que hay en ese momento, así que nunca se libera más de `S` ni se supera el tope.
7. **Ajuste administrativo:** nunca puede dejar `W > tope`; si no cabe, se rechaza. No usa el excedente.

## 4. Ejemplo numérico
Estado: `A = 900,000`, `R = 100,000` (apuesta abierta), `S = 0`. `W = 1,000,000`.
Premio de 300,000 por esa apuesta de 100,000.

| Paso | Entradas del ledger (suman 0) |
|---|---|
| Consumir apuesta | `R −100,000`, `casa +100,000` |
| Calcular holgura | `W` pasa a 900,000 → holgura = 100,000 |
| Acreditar premio | `casa −300,000`, `A +100,000`, `S +200,000` |

Resultado: `A = 1,000,000`, `R = 0`, `S = 200,000`. El jugador ganó neto 200,000 (premio 300,000 menos apuesta 100,000) y esa cifra se refleja íntegra en `A + R + S`. Nada se perdió y nada se creó.

## 5. Implicaciones contables
- **Conservación:** cada transacción suma cero. El único origen de créditos nuevos es la cuenta de sistema `issuance` (saldo inicial, bono diario, recarga, ajuste aprobado). La cuenta `house` es contrapartida de apuestas y premios y puede quedar en negativo: representa el resultado neto de la casa, no un fondo real.
- **Identidad global verificable:** `Σ(A+R+S de todos los jugadores) + saldo(house) + saldo(issuance) = 0` en todo momento. Un job de conciliación la comprueba y alerta si falla.
- **El excedente no es un premio nuevo:** `A → S` por desbordamiento y `S → A` por liberación son movimientos internos del jugador; su suma de patrimonio no cambia.
- **Qué NO crea créditos:** el desbordamiento (suma cero), la liberación (suma cero), el reembolso (suma cero).
- **Qué sí crea créditos:** solo las cuatro vías de `issuance`, cada una con tipo propio, límite, idempotencia y auditoría.

## 6. Implicaciones de concurrencia
| Riesgo | Cómo se evita |
|---|---|
| Dos premios simultáneos calculan la misma holgura y ambos llenan `A` | Cada operación bloquea la fila `wallets` del jugador (`SELECT … FOR UPDATE`), que contiene `A`, `R` y `S`. La segunda espera y ve los saldos ya actualizados |
| Doble liberación de excedente (`S → A`) | Mismo bloqueo; la holgura se recalcula con los valores bloqueados; clave de idempotencia única |
| Apuesta y liberación al mismo tiempo | Mismo bloqueo; se serializan |
| Cuenta `house` como punto caliente (todas las apuestas la actualizan) | Las cuentas de sistema **no mantienen saldo en una fila actualizada**; solo reciben inserciones en el ledger. Su saldo se calcula por agregación periódica |
| Interbloqueos | Cada transacción toca el monedero de **un solo jugador**. La liquidación de una mesa con varios jugadores se hace como **una transacción por jugador**, cada una idempotente por (ronda, jugador) |
| Reintento de red | Clave de idempotencia obligatoria; el reintento devuelve el resultado original sin duplicar |
| Cálculo desde datos del cliente o de una caché | Prohibido: la holgura se calcula en el servidor con valores leídos dentro de la transacción bloqueada |
| Cadena de hashes del ledger como cuello de botella | La cadena es **por monedero** (`stream_id`); el punto de control global es periódico, no por transacción. La cadena de auditoría sigue el mismo esquema |

Nivel de aislamiento: `READ COMMITTED` con bloqueo de fila es suficiente porque todo el cálculo se hace con la fila bloqueada. No se requiere `SERIALIZABLE`.

## 7. Restricciones que debe hacer cumplir la base de datos
- `CHECK (available >= 0)`, `CHECK (reserved >= 0)`, `CHECK (surplus >= 0)`.
- `CHECK (available + reserved <= 1000000)`.
- Trigger diferido: la suma de `ledger_entries.amount` por transacción es 0.
- El rol de la aplicación no tiene `UPDATE`/`DELETE` sobre `ledger_*`.
- La fila `wallets` solo cambia dentro de la misma transacción que inserta las entradas.

## 8. Pruebas que H2 deberá cumplir (criterio de aceptación)
1. **Propiedades (Hypothesis):** para secuencias aleatorias de apuestas, premios, reembolsos, bonos, recargas y liberaciones: nunca negativos, `W` nunca supera el tope, la identidad global se mantiene, y para cada liquidación `Δ(A+R+S) = premio − apuesta`.
2. **Concurrencia:** cientos de liquidaciones, liberaciones y apuestas simultáneas sobre una misma cuenta cerca del tope; al final, el ledger concilia con la fila y ninguna regla se rompe.
3. **Idempotencia:** repetir cualquier operación con la misma clave no cambia saldos.
4. **Manipulación directa:** intentar `UPDATE/DELETE` en el ledger o sobrepasar el tope por SQL directo es rechazado.
5. **Conciliación:** el job detecta una diferencia introducida a propósito.

## 9. Riesgos y puntos abiertos
- **El tope se vuelve irrelevante si `S` se libera automáticamente tras cada liquidación.** Por eso la liberación es manual (D-20b aprobada).
- **Cadena de hashes por monedero, no global** (C-1 en `04`): una cadena global serializaría todas las apuestas.
- **`wallets` derivada por disparador** (C-3 en `04`): propuesta pendiente para el ADR de H2; no está aprobada. *(H2-A: analizada en `adr/ADR-0001-c3-wallets-derivadas.md`; sigue sin aprobarse.)*
- **Sin tope para `S`:** puede crecer mucho. No es un riesgo de integridad, pero aparecerá en estadísticas.
- **Clasificaciones:** se calculan por patrimonio (`A+R+S`), no solo por `A`.
- **Entender al usuario:** la interfaz debe mostrar siempre disponible, reservado y excedente por separado, con una explicación corta.

## 10. Conclusión
Con las reglas anteriores, la cuenta de excedentes **no permite crear créditos ni gastar dos veces el mismo crédito**, siempre que se cumplan los siete puntos de §7 y las pruebas de §8. Esto es un análisis de diseño: se demostrará con pruebas en H2, no se da por demostrado ahora.
