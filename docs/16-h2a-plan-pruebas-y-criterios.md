# 16 · H2-A · Estrategia de pruebas y criterios de aceptación de H2-B, H2-C y H2-D

Versión 1 · 2026-11-24 · **Todo lo de este documento es diseño: ninguna de estas pruebas existe ni se ha ejecutado.** No se afirma que nada «pase». Los criterios H2-1 a H2-16 son los de `07`; aquí se reparten entre sub-hitos y se hacen medibles. La arquitectura está en `15` y la decisión C-3 en `adr/ADR-0001-c3-wallets-derivadas.md`; los ejemplos suponen la alternativa recomendada (B′) y se ajustan si decides otra.

## 1. Principios
1. **PostgreSQL, Redis y el resto, reales** (como en H1). Nada de simular la base de datos.
2. **Una prueba secuencial no demuestra concurrencia.** Cada prueba concurrente debe (a) **forzar** el solapamiento, (b) repetirse, (c) comprobar **invariantes**, no un único resultado, y (d) tener **«dientes»**: debe fallar cuando se quita la protección (§3).
3. Las pruebas usan **usuarios nuevos** y nunca vacían el ledger (es inmutable); la identidad global se comprueba sobre todo el conjunto.
4. Importes enteros; los casos fijos de `08` §4 y los ejemplos de `15` §8 son pruebas de regresión con valores exactos.
5. Evidencia en `docs/evidencia/h2/` (resultado de cada ejecución), como en H0/H1.

## 2. Capas de prueba

### 2.1 Unitarias (sin base de datos)
| ID | Qué verifica |
|---|---|
| U-1 | Funciones puras de reglas: `holgura`, `split_premio(premio, holgura)` con `a_A + a_S = premio`, `max_liberable`, elegibilidad de bono y recarga (hora inyectada) |
| U-2 | Bordes numéricos: premio = holgura, holgura + 1, premio 0, premio > holgura; importes 0, negativos, > `bigint` rechazados antes de tocar la base |
| U-3 | Huella canónica de solicitud: mismo contenido → misma huella; cualquier cambio → distinta |
| U-4 | Hash de la cadena: determinista, sensible a cada campo y al orden de entradas |
| U-5 | Constantes de economía = valores aprobados; coincidencia con el `CHECK` real (leído de `pg_get_constraintdef`) |

### 2.2 Integración con PostgreSQL real
| ID | Qué verifica |
|---|---|
| I-1 | Saldo inicial: una vez por cuenta; segunda llamada = replay; `credit_grants` único |
| I-2 | Cada operación del ejemplo de `15` §8 produce exactamente las entradas, saldos y hash esperados |
| I-3 | Bono: concedido con holgura ≥ 1,000; con holgura < 1,000 **no** crea transacción ni fila de cobro y **no** consume enfriamiento (un cobro posterior, con holgura, sí procede inmediatamente) |
| I-4 | Recarga: solo con `A=R=S=0` y sin reservas abiertas; 12 h; 3 en 7 días móviles (reloj inyectado/ajustado en la base de pruebas); cada rechazo sin transacción |
| I-5 | Reserva/liquidación/reembolso: `reserved` = suma de reservas abiertas; cierre doble rechazado; `S` nunca se debita para apostar (prueba exhaustiva de rutas) |
| I-6 | Desbordamiento: premio justo en el límite, uno por encima y mayor que la holgura; `a_A+a_S = premio` y `Δ(A+R+S) = premio − apuesta` |
| I-7 | Liberación: `min(S, holgura)`; sin parámetro de importe; `x=0` rechaza sin transacción; reintento con la misma clave = replay |
| I-8 | Ajuste administrativo con doble aprobación: nadie aprueba lo propio, MFA reciente, no toca `R`/`S`, no supera el tope |
| I-9 | Reversión: asiento inverso exacto; una sola vez; rechazo si deja saldo negativo; no aplicable a transacciones ligadas a reservas |
| I-10 | Historial paginado: solo el propio; orden por `stream_seq`; sin huecos |
| I-11 | Autorización: BOLA en cada endpoint (leer o mover la billetera de otro → 404/403 uniforme); anónimo 401; CSRF/Origin en mutaciones |

### 2.3 Pruebas de base de datos y permisos
| ID | Qué verifica |
|---|---|
| D-1 | `vc_app`: `INSERT` en `ledger_transactions`/`ledger_entries` sí; `UPDATE`/`DELETE`/`TRUNCATE` en cualquier tabla del ledger → rechazados; `UPDATE`/`INSERT` directo en `wallets` → rechazados |
| D-2 | El **dueño** (`vc_migrator`) tampoco puede `UPDATE`/`DELETE`/`TRUNCATE` el ledger (disparadores) ni modificar `wallets` directamente (guardia) |
| D-3 | `vc_readonly`: solo `SELECT`; `vc_maintenance`: sin ningún acceso al ledger/monedero |
| D-4 | Comparación de ACL reales (`information_schema`/`pg_catalog`) con la lista esperada: detecta privilegios heredados de los `DEFAULT PRIVILEGES` (que dan `INSERT` por defecto) |
| D-5 | `CHECK`: disponible/reservado/excedente < 0 y `A+R > 1,000,000` rechazados por SQL directo (con un rol de prueba que simula una derivación defectuosa) |
| D-6 | Restricción diferida: asiento descuadrado, una sola entrada, cuentas de dos jugadores, saldos declarados ≠ derivados, dos transacciones de ledger en una de PostgreSQL → abortan el `COMMIT` |
| D-7 | Gramática por tipo: cada tipo rechaza entradas no permitidas (p. ej. `S → house`, `A` de X → `A` de Y, `bet_place` desde `S`) |
| D-8 | `SECURITY DEFINER`: `search_path` fijo; `EXECUTE` revocado a `PUBLIC`; intento de suplantar una función por esquema propio no la desvía |
| D-9 | Guardia de `wallets` (`pg_trigger_depth()`): una prueba demuestra que el `UPDATE` directo falla y el derivado funciona. **Esta prueba se hace primero**: si no se comporta como se espera, se cambia el mecanismo (ADR §7) |
| D-10 | El rollback de una transacción de ledger no deja transacción, entradas, saldo ni evento de auditoría |

### 2.4 Idempotencia
| ID | Qué verifica |
|---|---|
| ID-1 | Misma clave y misma solicitud, 2 veces seguidas → un solo efecto; la respuesta repetida es idéntica y marca `replayed` |
| ID-2 | Misma clave con otra solicitud → `idempotency_conflict`, sin efectos |
| ID-3 | Misma clave por jugadores distintos → no interfieren (alcance por monedero) |
| ID-4 | Rechazos no consumen clave: reintento tras cambiar el estado se evalúa de nuevo |
| ID-5 | Cada operación del sistema usa su clave derivada (`signup:`, `settle:`, `refund:`) y la repetición no duplica |

### 2.5 Concurrencia (ver §3 para el método)
| ID | Escenario | Invariantes y resultado aceptable |
|---|---|---|
| C-1 | **Dos apuestas simultáneas con el mismo saldo** (cada una pide más de la mitad de `A`) | Exactamente una se acepta; `A ≥ 0`; `R` = apuesta aceptada; la otra recibe error de saldo insuficiente |
| C-2 | **Dos solicitudes con la misma clave de idempotencia** (mismo cuerpo) | Una sola transacción de ledger; ambas respuestas son idénticas; saldo movido una vez |
| C-3 | **Dos bonos simultáneos** (claves distintas) | Exactamente uno concedido (+1,000); el otro, rechazado por enfriamiento; un único `claim_seq` |
| C-4 | **Liberación simultánea** (claves distintas) con `S` y holgura | Ninguna combinación supera `S` ni el tope; `A+R ≤ 1,000,000`; `S` baja exactamente lo que `A` sube; si la holgura solo cabe una, la segunda se rechaza |
| C-5 | **Premio y apuesta concurrentes** sobre el mismo monedero | Cualquier orden válido; el resultado es **uno de los dos** órdenes serializados posibles (se enumeran y se compara); invariantes intactas |
| C-6 | **Dos operaciones que intentan superar el tope** (premios, liberación, bono, ajuste) | El tope nunca se supera; el excedente de cada premio queda íntegro en `S` |
| C-7 | **Reintentos tras una interrupción** (el cliente repite con la misma clave tras cortar la conexión en distintos puntos) | Antes del `COMMIT`: se ejecuta una vez. Después del `COMMIT`: replay, sin segundo efecto |
| C-8 | **Rollback durante una operación** (error forzado entre el asiento y la auditoría) | No hay ledger, saldo ni auditoría parciales; la clave sigue libre y un reintento funciona |
| C-9 | **Caída de la aplicación tras confirmar** (proceso terminado con `SIGKILL` justo después del `COMMIT`, antes de responder) | El efecto existe una sola vez; el reintento con la misma clave devuelve el resultado original |
| C-10 | Cierre doble de una reserva (liquidar y reembolsar a la vez) | Solo un cierre; `R` y `A` coherentes |
| C-11 | **Recarga simultánea** de dos solicitudes | Una sola |
| C-12 | Jugadores distintos en paralelo | Sin esperas cruzadas ni interbloqueos; rendimiento por jugador independiente |

### 2.6 Propiedades y modelo (Hypothesis)
| ID | Qué verifica |
|---|---|
| P-1 | Máquina de estados (`RuleBasedStateMachine`) con apuestas, premios, reembolsos, bonos, recargas, liberaciones, ajustes y reversiones sobre PostgreSQL real, comparada con un **modelo puro en Python** paso a paso |
| P-2 | Invariantes tras cada paso: no negatividad; `A+R ≤ tope`; `Σ=0`; `reserved = Σ reservas abiertas`; `Δ(A+R+S) = premio − apuesta`; el saldo reconstruido desde el ledger = `wallets`; cadena de hashes válida |
| P-3 | `S` solo disminuye por liberación; nunca por una apuesta (invariante de D-20 cond. 3) |
| P-4 | Secuencias aleatorias repetidas con semillas guardadas (reproducibles) |

### 2.7 Recuperación, integridad contable y auditoría
| ID | Qué verifica |
|---|---|
| R-1 | Conciliación: la herramienta reporta 0 diferencias en un estado sano y **detecta** diferencias introducidas a propósito (saldo alterado, entrada borrada con el dueño, hash cambiado, evento de auditoría ausente, grant sin transacción) |
| R-2 | `verify-ledger`: distingue hueco, enlace roto y contenido alterado; la cabeza de cada cadena coincide con los puntos de control |
| R-3 | Reconstrucción de `wallets` desde el ledger (operación administrativa) deja saldos idénticos y deja evento de auditoría |
| R-4 | Respaldo y restauración: `pg_dump` → restauración en base temporal → mismas sumas, mismas cadenas, conciliación en cero |
| R-5 | Caída del contenedor de PostgreSQL durante una carga: tras reiniciar, ninguna transacción parcial; conciliación en cero |
| A-1 | **Uno a uno:** cada transacción tiene exactamente un evento de auditoría `entity_type='ledger_tx'` con su identificador, y cada uno de esos eventos apunta a una transacción existente |
| A-2 | Los datos auditados no contienen contraseñas, tokens ni códigos; los nombres de campo respetan las restricciones de `audit/service.py` |
| A-3 | Un rechazo registra el evento sin dinero (`*_rejected`) y no deja transacción |
| A-4 | La cadena de auditoría de H1 sigue verificando correctamente tras operaciones de billetera (sin regresión) |
| A-5 | Cada lectura administrativa de otra billetera deja un evento |

### 2.8 Seguridad, regresión y calidad
- Pruebas de H1 (173 backend y 15 E2E) siguen en verde; `verify-h0` (comprobaciones de infraestructura) actualizado a los nuevos roles.
- Semgrep, bandit, mypy estricto, ruff, import-linter con **contratos nuevos**: un juego no importa `wallet`; solo `wallet` referencia tablas del ledger (prueba de texto que busca nombres de tablas fuera del módulo).
- pip-audit, npm audit, Trivy, gitleaks como en H1.
- Mapeo ASVS actualizado: V2.3.1–V2.3.5, V2.1.2–V2.1.3, V2.4.1 (billetera), V16.4.2 (ledger inmutable).

## 3. Cómo se hace confiable una prueba de concurrencia
1. **Coreografía determinista.** Una conexión de la prueba toma el bloqueo del monedero a mano; se lanzan las operaciones; se comprueba en `pg_locks`/`pg_stat_activity` que están **esperando**; se libera y se verifica el orden y el resultado. Así se prueba el mecanismo, no la suerte.
2. **Carrera real.** `asyncio.Barrier` para arrancar N tareas a la vez desde conexiones separadas, `≥ 50` repeticiones por escenario y, en la campaña de H2-D, cientos de operaciones concurrentes.
3. **Invariantes + conjunto de resultados válidos.** No se espera un solo valor: se enumeran los órdenes serializados posibles y se exige que el resultado coincida con alguno.
4. **«Pruebas de las pruebas» (mutación).** Variantes **solo de prueba** (fuera del código de producción) que quitan una protección: sin `FOR NO KEY UPDATE`, sin la búsqueda de idempotencia, sin el `CHECK`, sin la restricción diferida, con el disparador desactivado. La prueba correspondiente **debe fallar**; si pasa con la protección quitada, la prueba no sirve y se corrige. Se exige que el 100 % de las mutaciones definidas sea detectado.
5. **Fallos inyectados.** Excepción forzada antes del `COMMIT`; terminación del proceso tras el `COMMIT` (variable de prueba que solo existe con `ENV=test`); `pg_terminate_backend` a mitad de transacción; reinicio del contenedor de PostgreSQL.
6. **Sin dependencia del reloj real** para bono/recarga: el reloj de reglas se inyecta; en integración se desplaza el reloj de la base de pruebas con datos ya insertados con fechas pasadas (los asientos históricos son de prueba y se crean con el dueño en la base de pruebas).
7. Semillas y resultados guardados; un fallo intermitente **se investiga como defecto real**, no se repite hasta que pase.

## 4. Criterios objetivos de aprobación

Un sub-hito **no se aprueba** si algún criterio falla, no se ejecutó o su evidencia no está guardada. El resultado se informa criterio por criterio (APROBADO/PARCIAL/FALLIDO/NO VERIFICADO), como en H0 y H1.

### 4.1 H2-B · Fundamentos del ledger (esquema y garantías de la base)
Contenido: migración `0003`, roles, tablas, inmutabilidad, derivación de saldos, restricciones diferidas, `wallet_open`, saldo inicial, cadena de hashes, vínculo de auditoría, permisos. Sin bonos, recargas, apuestas ni endpoints económicos (solo, si hace falta, una lectura `GET /wallet`).

| # | Criterio | Pasa si… |
|---|---|---|
| B-1 | H2-1 doble entrada | D-6 completa en verde; 0 asientos descuadrados aceptados en ≥ 1,000 casos aleatorios |
| B-2 | H2-2 restricciones | D-5 en verde (tres no-negativos y el tope, por SQL directo) |
| B-3 | H2-3 inmutabilidad y permisos | D-1, D-2, D-3, D-4 y D-9 en verde; ningún `UPDATE/DELETE/TRUNCATE` posible para `vc_app`, `vc_readonly`, `vc_maintenance` ni el dueño |
| B-4 | C-3 implementada según el ADR aprobado | D-6, D-8, D-9 y prueba «con dientes» (sin disparador, la prueba falla) |
| B-5 | Saldo inicial idempotente | I-1, ID-1, ID-5 y C-2 sobre el saldo inicial |
| B-6 | Auditoría atómica | A-1, A-2, A-4 y D-10 en verde |
| B-7 | Cadena de hashes por monedero | U-4, R-2 y detección de alteración hecha por el dueño |
| B-8 | Sin regresiones de H1 | Las 173 + 15 pruebas, ruff, mypy, import-linter, bandit, Semgrep, pip-audit, npm audit, Trivy, gitleaks y `verify-h0` ajustado, todo en verde |
| B-9 | Migración reversible con seguridad | `downgrade` rechaza borrar un ledger con datos; `upgrade` repetible en base nueva; no se cambia el esquema de H1 salvo lo autorizado (P-2) |
| B-10 | Documentación | Operación local actualizada (roles, secretos nuevos, cómo aprovisionar) |

### 4.2 H2-C · Operaciones económicas
Contenido: bono, recarga, reserva/liquidación/reembolso con desbordamiento, liberación, ajuste y reversión con doble aprobación, endpoints, gramática de asientos por tipo.

| # | Criterio | Pasa si… |
|---|---|---|
| C-A | H2-4 idempotencia | ID-1…ID-5 en verde para **todas** las operaciones |
| C-B | H2-7 reglas de `06` §1.3 | I-2…I-7 en verde, con los valores de `15` §8 |
| C-C | H2-12 límites | I-6, D-5, D-7; importes 0/negativos/desbordamiento de entero rechazados; el tope no se supera por ninguna vía (premio, reembolso, bono, recarga, liberación, ajuste, SQL directo) |
| C-D | H2-13 premios | Casos fijos de `08` §4; `a_A + a_S = premio` en todos los casos; borde exacto, +1 y premio mayor que la holgura |
| C-E | H2-14 liberaciones | I-7, C-4 y A-1: atómicas, idempotentes, nunca superan `min(S, holgura)`, `S` nunca se apuesta; un evento de auditoría por movimiento en el mismo `COMMIT` |
| C-F | H2-15 recargas y bonos | I-3, I-4, C-3, C-11 en verde |
| C-G | H2-10 ajustes con doble aprobación | I-8: nadie aprueba lo propio; MFA reciente; trazabilidad solicitante/aprobador; sin uso de `S`/`R` |
| C-H | Autorización | I-11 en cada endpoint nuevo (BOLA, 401, CSRF); sin `user_id` en el cuerpo |
| C-I | Concurrencia básica | C-1, C-2, C-3, C-4, C-10, C-11 en verde, con coreografía determinista y repeticiones (≥ 50) |
| C-J | Reversión | I-9 en verde |
| C-K | Regresión y calidad | Igual que B-8 más contratos de importación nuevos |

### 4.3 H2-D · Verificación y cierre
Contenido: campaña de concurrencia y propiedades, conciliación y `verify-ledger`, respaldo y restauración, clasificaciones, informe final.

| # | Criterio | Pasa si… |
|---|---|---|
| D-A | H2-5 y H2-11 concurrencia | C-1…C-12 en verde; campaña de **≥ 500 operaciones concurrentes** sobre un mismo monedero cerca del tope y ≥ 100 monederos en paralelo; 0 violaciones de invariantes; 0 interbloqueos no recuperados; repetida ≥ 20 veces |
| D-B | Pruebas «con dientes» | 100 % de las mutaciones definidas en §3.4 son detectadas |
| D-C | H2-6 propiedades | P-1…P-4 con ≥ 1,000 secuencias por ejecución y semillas guardadas, sin contraejemplos |
| D-D | H2-8 conciliación y cadena | R-1, R-2, R-3 en verde: sano = 0 diferencias; cada manipulación introducida se detecta |
| D-E | H2-9 respaldo y restauración | R-4 y R-5 con resultado verificado y guardado |
| D-F | H2-16 clasificaciones | Cálculo por `A+R+S` verificado con casos fijos; excluye bots y cuentas suspendidas; el excedente no oculta posiciones |
| D-G | Auditoría | A-1…A-5 en verde; cabezas del ledger en los puntos de control (si se autoriza P-10) |
| D-H | Sin regresiones y ASVS | Todo lo de B-8; mapeo ASVS regenerado con estado actualizado de V2.3.x y afines |
| D-I | Informe | `docs/17-h2-resultados.md` con cada criterio, evidencia y riesgos residuales, **sin marcar APROBADO nada que no se ejecutó** |

### 4.4 Qué no puede cerrar un sub-hito
Un `CRITICAL` abierto; una prueba de dinero que se salta; una prueba concurrente sin «dientes»; un cambio no autorizado a D-01…D-20; cualquier acceso a servicios externos; cualquier dato real.

## 5. Evidencia y trazabilidad
- Resultados en `docs/evidencia/h2/` (pytest, E2E, escaneos, conciliación, respaldo/restauración).
- Cada criterio apunta a archivo de prueba y comando. Los mapeos ASVS se regeneran con `ops/scripts/gen-asvs.py`.
- Registro de mutaciones y de semillas de Hypothesis guardado junto a la evidencia.

## 6. Orden recomendado dentro de cada sub-hito
1. Escribir primero las pruebas D-9 y D-6 (determinan si el mecanismo del ADR funciona como se espera).
2. Implementar el mínimo que las haga pasar.
3. Añadir las pruebas «con dientes» antes de las campañas grandes.
4. Ejecutar toda la suite de H1 en cada entrega.
