# ADR-0001 · C-3: cómo se actualiza `wallets` a partir del ledger

- **Estado:** **APROBADA por el propietario (alternativa B′) el 2026-11-24 e IMPLEMENTADA y DEMOSTRADA en H2-B** (ver `17-h2b-resultados.md`). Redactada en H2-A como propuesta.
- **Contexto de decisión:** propuesta C-3 de `04-riesgos-decisiones.md`. No modifica D-01 a D-20; es un detalle de mecanismo.
- **Documentos relacionados:** `15-h2a-arquitectura-billetera.md` (modelo y operaciones), `16-h2a-plan-pruebas-y-criterios.md` (pruebas), `08` (reglas del excedente).

## 1. Contexto
`wallets` guarda `available`, `reserved` y `surplus` de cada jugador para leer el saldo rápido y permitir bloqueos de fila. La **fuente de verdad** es el ledger de doble entrada, inmutable. Hoy el diseño dice «`wallets` solo cambia con una transacción del ledger», pero el rol de la aplicación necesita poder escribir `wallets`: un error de código (o una inyección SQL con las credenciales de la aplicación) podría **cambiar saldos sin dejar movimientos**. La propuesta C-3 sugiere que sea la base de datos la que derive los saldos.

Hechos comprobados que condicionan la decisión:
- PostgreSQL 18.7 real; permisos por rol ya usados en H1 (`vc_app` solo `SELECT/INSERT` por defecto; `UPDATE` tabla por tabla).
- La aplicación **siempre** necesita leer y bloquear el monedero **antes** de decidir importes (cálculo de la holgura); esto no cambia con ninguna alternativa.
- Toda transacción de ledger afecta a **un solo** monedero (`08` §6) y suma cero (restricción diferida, ya exigida por H2-1).
- Ya existe el patrón de disparadores de inmutabilidad y SQL en migraciones (H1: `audit_inmutable`).
- SQLAlchemy 2.1 + asyncpg; las migraciones se escriben en SQL.

## 2. Alternativas

### A. La aplicación inserta el ledger y actualiza `wallets` en la misma transacción
La aplicación bloquea el monedero, calcula, inserta cabecera y entradas, y hace `UPDATE wallets`. El `UPDATE` está permitido para `vc_app`.

### B. Disparador por fila al insertar `ledger_entries`
Un `AFTER INSERT … FOR EACH ROW` actualiza `wallets` por cada entrada. La aplicación solo inserta el ledger; `vc_app` no tiene `UPDATE` sobre `wallets` (la función es `SECURITY DEFINER`).

### C. (tercera alternativa) A + verificación al confirmar
Igual que A, pero con una restricción diferida que, al `COMMIT`, comprueba que `wallets` coincide con lo que el ledger implica (saldos declarados en la cabecera). `vc_app` conserva el `UPDATE`.

### B′. (cuarta alternativa, la recomendada) Disparador por sentencia con tablas de transición + saldos declarados y verificados
Refina B: la aplicación inserta **todas las entradas de la transacción en una sola sentencia**; un `AFTER INSERT … FOR EACH STATEMENT … REFERENCING NEW TABLE` agrega los importes por monedero y hace **un único** `UPDATE` (una versión de fila por transacción). Además, la cabecera lleva los saldos resultantes **declarados** por la aplicación y una restricción diferida comprueba al `COMMIT` que coinciden con los **derivados** por la base, que `version = stream_seq`, que la suma es cero y que solo hay cuentas del mismo jugador. Un disparador de guardia rechaza todo `UPDATE` sobre `wallets` que no venga de la propia derivación (`pg_trigger_depth()`), incluso del dueño del esquema. Funciones `SECURITY DEFINER` mínimas, propiedad de un rol sin inicio de sesión.

*(Se descartó una alternativa D «sin tabla `wallets`, saldo por `SUM`»: aun así habría que bloquear alguna fila por jugador, cada lectura de saldo sería una agregación y no resuelve nada que B′ no resuelva.)*

## 3. Matriz comparativa
Escala 1 (débil) a 5 (fuerte); es un juicio de ingeniería, no una medición. La suma orienta pero no decide: pesan más *consistencia*, *permisos* y *modificación accidental* (activo A1: integridad de saldos).

| Criterio | A · aplicación | B · disparador por fila | C · A + verificación | **B′ · por sentencia + declarado/verificado** |
|---|:-:|:-:|:-:|:-:|
| Atomicidad | 4 | 5 | 5 | **5** |
| Consistencia wallet↔ledger imposible de romper | 2 | 5 | 4 | **5** |
| Idempotencia (independiente del mecanismo) | 4 | 4 | 4 | **4** |
| Concurrencia | 5 | 4 | 5 | **5** |
| Bloqueos | 5 | 4 | 5 | **5** |
| Interbloqueos | 5 | 5 | 5 | **5** |
| Rendimiento | 5 | 3 | 4 | **4** |
| Recuperación ante fallos | 4 | 5 | 5 | **5** |
| Facilidad de auditoría | 3 | 5 | 4 | **5** |
| Facilidad de pruebas | 5 | 3 | 4 | **3** |
| Riesgo de errores de código | 2 | 4 | 4 | **5** |
| Complejidad de mantenimiento | 5 | 3 | 3 | **3** |
| Permisos de BD (mínimo privilegio) | 2 | 5 | 2 | **5** |
| Riesgo de modificar el saldo/ledger por accidente | 2 | 5 | 3 | **5** |
| Compatibilidad SQLAlchemy/PostgreSQL | 5 | 4 | 4 | **4** |
| **Suma (indicativa)** | **58** | **64** | **60** | **68** |

### Notas por criterio
- **Atomicidad.** En A las dos escrituras comparten transacción, pero nada impide al código olvidar una. En B/B′ la derivación ocurre dentro de la misma sentencia de inserción.
- **Consistencia.** A depende de la disciplina del código: un `UPDATE wallets` suelto crea saldo sin ledger. C lo detecta solo si la transacción lo declara; un `UPDATE` directo fuera de una transacción de ledger no pasa por la restricción diferida. B′ lo impide (sin privilegio y con guardia).
- **Idempotencia.** Es la misma en todas: índice único `(stream_id, idempotency_key)` más huella de la solicitud; ningún mecanismo de saldo la sustituye.
- **Concurrencia y bloqueos.** En todas la aplicación toma `FOR NO KEY UPDATE` sobre la fila del monedero antes de calcular; el disparador actualiza una fila **ya bloqueada por la misma transacción**, así que no añade esperas. B (por fila) actualiza la misma fila 2–5 veces por transacción (más versiones de tupla). B′ la actualiza una vez.
- **Interbloqueos.** Cada transacción toca un solo monedero; ninguna alternativa cambia eso.
- **Rendimiento.** A: un `UPDATE`. B: de 2 a 5 por transacción. B′/C: uno, más una comprobación diferida. Con millones de operaciones por hora no sería problema en un solo equipo; se medirá en H10, no se promete aquí.
- **Recuperación.** Un fallo a mitad de transacción revierte todo en cualquier alternativa; B′ añade que un `wallets` divergente se **rechaza** al confirmar.
- **Auditoría.** B′ deja en cada cabecera los saldos resultantes y la base los verifica: se obtiene una segunda fuente (anotación declarada) para detectar manipulaciones.
- **Pruebas.** A se prueba solo con Python; B/B′ exigen pruebas contra PostgreSQL real (que ya usa el proyecto) y pruebas «con dientes» (desactivar el disparador y comprobar que la prueba falla).
- **Errores de código.** En A, un error de cálculo en Python escribe un saldo equivocado **y** un ledger coherente con él; nadie lo cuestiona. En B′ hay dos cálculos independientes (Python declara, SQL deriva) y el desacuerdo aborta.
- **Mantenimiento.** B/B′/C añaden PL/pgSQL (unas decenas de líneas), SQL en migraciones y pruebas específicas. Es un coste real para un equipo de una persona.
- **Permisos.** Solo B/B′ permiten quitar `UPDATE` sobre `wallets` a la aplicación (D-20 cond. 3 y H2-3 apuntan a ese mínimo privilegio).
- **Compatibilidad.** `INSERT` de varias filas en una sola sentencia con Core (`insert().values([...])`); el ORM no debe cargar `wallets` para modificarlo (modelo de solo lectura; tras insertar se vuelve a leer el saldo con una consulta).

## 4. Decisión recomendada
**Adoptar B′** para la ruta de escritura del ledger, **manteniendo** la lógica de negocio (holgura, topes, bonos, recargas) en la aplicación y **usando la base como última barrera**:

1. La aplicación bloquea el monedero, decide y declara; la base deriva y verifica.
2. `vc_app` **sin** `INSERT`/`UPDATE` en `wallets`.
3. El `UPDATE` de `wallets` solo ocurre desde la función `SECURITY DEFINER` disparada por la inserción de entradas.
4. Restricciones diferidas: suma cero, saldos declarados = derivados, mismo jugador y «gramática de asientos» por tipo (se añade con cada operación en H2-C).
5. `CHECK` de saldos no negativos y de tope en `wallets`.

## 5. Justificación
- El activo de mayor prioridad (A1, integridad de saldos) y el riesgo K-1 (doble gasto o corrupción) justifican **reducir lo que puede salir mal por un descuido**, aunque cueste algo de complejidad.
- Cierra la brecha que motivó C-3 (la aplicación puede escribir `wallets`) sin quitarle a la aplicación el control del negocio.
- Aprovecha herramientas que el proyecto ya domina (SQL en migraciones, disparadores de inmutabilidad, PostgreSQL real en pruebas).
- La verificación declarado/derivado convierte un error de cálculo silencioso en un error ruidoso.

## 6. Consecuencias
**Positivas:** saldos imposibles de alterar sin asiento; menos privilegios; mejor trazabilidad; reconstrucción simple.
**Negativas / costes:** más SQL y pruebas de base de datos; depuración de PL/pgSQL; las inserciones del ledger deben ser **una sentencia por transacción**; el ORM no gestiona `wallets`; los usuarios con billetera ya no pueden borrarse (cierre de cuenta); la limpieza de pruebas y de E2E cambia (ver `15` §11.4).
**Neutras:** el rendimiento por operación es similar al de A; se medirá en H10.

## 7. Riesgos
| Riesgo | Respuesta |
|---|---|
| Error en el disparador (derivación incorrecta) | Pruebas con valores fijos de `08` §4, propiedades (Hypothesis) y el chequeo declarado/derivado |
| `SECURITY DEFINER` explotable | `search_path=''`, nombres calificados, `REVOKE … FROM PUBLIC`, ACL probada |
| `pg_trigger_depth()` no se comporta como se espera para la guardia | Se valida con una prueba en H2-B **antes** de apoyarse en ella; si falla, la guardia se reemplaza por permisos + conciliación |
| Una aplicación comprometida postea asientos válidos | Limitación reconocida en `15` §11.3; no la resuelve ninguna alternativa |
| Dos sentencias de inserción en una transacción | La restricción diferida lo rechaza (la versión del monedero no coincidiría) |
| Reversión cuando el jugador ya gastó | Política P-6 |

## 8. Pruebas necesarias (se diseñan en `16`, no se han ejecutado)
Permisos (`vc_app` sin `UPDATE`/`INSERT` en `wallets`; guardia del dueño), derivación con casos fijos de `08` §4, rechazo de saldos declarados distintos de los derivados, una sentencia por transacción, `CHECK` de tope y no negatividad por SQL directo, inmutabilidad del ledger, concurrencia con coreografías deterministas, pruebas «con dientes» (sin disparador debe fallar), reconstrucción del monedero desde el ledger y detección de manipulación hecha por el dueño del esquema.

## 9. Preguntas pendientes
- **P-1 (principal):** ¿apruebas B′? Si prefieres menos complejidad, **A** es viable pero deja la brecha de C-3 abierta y se compensa con conciliación; **C** detecta (no impide) algunos desvíos y deja `UPDATE` a la aplicación.
- ¿Autorizas, llegado H2-D, el índice parcial sobre `audit_log` y las cabezas del ledger en los puntos de control (P-2 y P-10 de `15`)?

## 10. Resultado de H2-B (actualización posterior a la aprobación)
B′ se implementó con la migración `0003_ledger_base` y se demostró con pruebas reales contra PostgreSQL 18.7 (113 pruebas del ledger, 286 en total, 0 fallos; incluidas pruebas «con dientes»). Condiciones del propietario: cumplidas (la aplicación controla el negocio, PostgreSQL deriva y verifica, la aplicación no modifica `wallets`, funciones con permisos mínimos, estrategia de consistencia con `verify-ledger`).

Lo que la implementación **añadió o corrigió** respecto a este ADR:
- La aplicación necesita **`UPDATE(updated_at)`** sobre `wallets` solo para poder ejecutar `SELECT … FOR NO KEY UPDATE`; cualquier `UPDATE` real lo rechaza la guardia (`pg_trigger_depth()`, validada). Es un compromiso de seguridad acotado y probado.
- `ledger_grammar` necesita `EXECUTE` para quien confirma (solo lectura).
- Se añadió `txid xid8` en la cabecera (las entradas solo entran con su cabecera en la misma transacción), `wallets.kind` y cuentas de sistema separadas para bots de simulación.
- La «gramática de asientos» se implementó para los nueve tipos (estructura contable; las reglas económicas de H2-C se apoyan en ella).
- No apareció ningún problema de seguridad, integridad o mantenimiento que obligara a sustituir B′.
