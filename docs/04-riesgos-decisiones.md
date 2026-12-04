# 04 · Riesgos, contradicciones y decisiones

Versión 3 · 2026-11-23. Versiones anteriores en `_historial/`.

## A. Decisiones D-01 a D-20 consolidadas

Estados: **APROBADA** (dicha por ti con fecha). Las 20 decisiones están aprobadas el 2026-11-23: D-01 a D-08, D-10 a D-14 y D-16 a D-19 con mis recomendaciones; D-09 y D-15 con tus aclaraciones; D-20 con tus condiciones adicionales. No queda ninguna decisión D-xx pendiente. Sí queda una propuesta técnica interna (C-3) para el ADR de H2.

| ID | Decisión | Resultado definitivo | Estado |
|---|---|---|---|
| D-01 | Ubicación | `C:\Users\Kidin\.gemini\antigravity\scratch\vogel-casino` | APROBADA |
| D-02 | Sesiones | Sesión de servidor con token opaco, cookie `__Host-`, hash en BD, caché en Redis | APROBADA |
| D-03 | Python en contenedores | 3.14 (paridad con tu equipo); 3.13 de respaldo si H0 no resuelve el conjunto de dependencias | APROBADA |
| D-04 | Driver PostgreSQL | asyncpg | APROBADA |
| D-05 | Rate limiting | Propio en Redis con Lua, más un límite básico en Caddy | APROBADA |
| D-06 | Equidad en mesas | CSPRNG de servidor; mazo registrado y revelado al cerrar la mano. Provably fair completo en juegos instantáneos | APROBADA |
| D-07 | Registro | Correo verificado obligatorio | APROBADA |
| D-08 | Economía | Saldo inicial 10,000; diario 1,000; recarga 5,000; tope 1,000,000; sin dinero real | APROBADA (valores tuyos) |
| D-09 | Edad | **Declaración de mayoría de edad (18 años).** No es verificación efectiva de edad. Cualquier publicación requiere revisión legal independiente. Aviso permanente de créditos virtuales | APROBADA con tu aclaración |
| D-10 | Repositorio | Privado al inicio | APROBADA |
| D-11 | MFA de administradores | WebAuthn + TOTP de respaldo + códigos de recuperación | APROBADA |
| D-12 | Primer hito | Hasta el piloto de Dados (H0 a H4) y detenerse | APROBADA |
| D-13 | Idioma | Español, textos separados para añadir inglés | APROBADA |
| D-14 | Producción | Solo local hasta pasar el endurecimiento | APROBADA |
| D-15 | Saldo máximo y premios | **Cuenta de excedentes:** máximo de 1,000,000 en fondos jugables (`A + R`); los premios se acreditan íntegros; lo que no cabe va a `S`; `S` no se apuesta mientras el saldo esté en su límite; todo en el ledger. Análisis en `08` | APROBADA con tu regla (analizada; ver D-20) |
| D-16 | PostgreSQL | Versión 18 (confirmar etiqueta en H0) | APROBADA |
| D-17 | Versiones mayores nuevas | Probar el conjunto completo en H0 y fijar solo lo que funcione junto | APROBADA |
| D-18 | Parámetros propuestos en `06` | Recarga 1 cada 12 h y 3 por semana; “cero” = disponible + reservado + excedente = 0 (ajustado por D-15); Dados RTP 99 %, apuesta 10–1,000; Baccarat banker con comisión del 5 % | APROBADA |
| D-19 | Secretos | Archivos de entorno fuera de Git en local; GitHub Secrets en CI | APROBADA |
| D-20 | Detalles del excedente | Las seis decisiones a–f de la tabla de abajo, con las seis condiciones adicionales | APROBADA (definitiva, 2026-11-23) |

### D-20 · Decisión aprobada y definitiva (detalle de D-15)
| Punto | Decisión aprobada | Consecuencia |
|---|---|---|
| a) A qué se aplica el tope | A fondos jugables `W = A + R` | Con el tope solo sobre `A` se podría duplicar el límite apostando con `R` y `A` a la vez |
| b) Liberar `S → A` | **Manual**, por acción del jugador, por `min(S, holgura)` | El excedente nunca vuelve a apostarse sin que el jugador lo decida |
| c) Bono diario con holgura < 1,000 | No se puede cobrar y no gasta el enfriamiento | No se emiten créditos solo para guardarlos |
| d) Recarga con excedente | Solo si `A + R + S = 0` y sin apuestas abiertas | No se crean créditos a quien ya tiene excedente |
| e) Tope en `S` | Sin tope | No se reintroduce la pérdida de premios |
| f) Clasificaciones | Por patrimonio total `A + R + S` | El excedente no oculta a quien más ganó |

**Condiciones adicionales aprobadas**
| # | Condición | Cómo se cumple en el diseño |
|---|---|---|
| 1 | La liberación es una transacción **atómica** | Una sola transacción de BD: bloqueo del monedero, cálculo de `min(S, holgura)`, entradas del ledger, actualización del monedero y evento de auditoría. Todo se confirma o nada |
| 2 | La liberación es **idempotente** | `Idempotency-Key` obligatoria y única por solicitud. Un reintento devuelve el resultado original sin mover créditos. La liberación mueve siempre `min(S, holgura)` completo, sin parámetro de importe, para que no haya montos ambiguos |
| 3 | El excedente **nunca** se usa directamente para apostar | Las apuestas solo debitan `available`; ninguna ruta de código debita `surplus` hacia una apuesta; se prueba |
| 4 | Clasificaciones por patrimonio total | `A + R + S`, calculado por el módulo `stats`, sin bots |
| 5 | Todo movimiento en el ledger inmutable **y** en la auditoría | Cada `ledger_transaction` tiene exactamente un evento de auditoría con `ledger_tx_id`, escrito en la misma transacción de BD (`01` §5) |
| 6 | H2 incluye pruebas de concurrencia, límites, premios, liberaciones y recargas | Criterios H2-11 a H2-16 en `07` |

## A bis. Inconsistencias detectadas al revisar D-20 y cómo se resolvieron

| # | Problema encontrado | Dónde | Solución | Estado |
|---|---|---|---|---|
| C-1 | Los documentos pedían una **cadena de hashes global** (cada transacción referencia “la anterior”) en el ledger y en la auditoría. Eso obliga a que todas las apuestas de todos los jugadores esperen a la misma fila para conocer el último hash, y contradice el diseño de concurrencia de `08` (bloqueo solo por monedero) | `01`, `02`, `03` | Cadena **por flujo** (`stream_id` = monedero del jugador; flujos `admin` y `system`) y un punto de control periódico que firma los extremos de todas las cadenas. Mantiene la inmutabilidad verificable sin serializar el sistema | **Corregido en los documentos.** Es un cambio de detalle de mecanismo, no de ninguna decisión D-xx; lo explico aquí para tu revisión |
| C-2 | “Clave de idempotencia por periodo” (`period_key`) para el bono diario no encaja con “24 h desde el último cobro” (ventana móvil, no calendario) ni con “1 recarga cada 12 h y 3 por semana” | `01`, `02`, `06` | `claim_seq` (1, 2, 3… por usuario y tipo) calculado con el monedero bloqueado; la elegibilidad se comprueba contra `claimed_at` con la hora del servidor; el tope semanal se cuenta dentro de la misma transacción | **Corregido** |
| C-3 | Se dice “`wallets` solo cambia con una transacción del ledger” pero el rol de la aplicación necesita poder escribir `wallets`, así que un error de código podría cambiarlo sin entradas | `01`, `08` | **Propuesta:** que `wallets` se actualice por un disparador al insertar `ledger_entries` (el rol de la aplicación sin `UPDATE` sobre `wallets`), y las `CHECK` abortan la transacción si se rompe un límite | **Propuesta, a confirmar en el ADR de H2.** No se hizo nada. *H2-A (2026-11-24):* el ADR está redactado en `adr/ADR-0001-c3-wallets-derivadas.md` con cuatro alternativas y una recomendación (B′); **APROBADA (B′) por el propietario el 2026-11-24; implementada y demostrada en H2-B** (`17-h2b-resultados.md`) |
| C-4 | Doble sentido de “cero” para la recarga (D-18 decía disponible + reservado) | `04`, `06` | Unificado: `A + R + S = 0` y sin apuestas abiertas | **Corregido** |
| C-5 | Mensajes que decían “pendiente” o “sujeto a D-20” en `04`, `05`, `06`, `07`, `08` | varios | Actualizados a decisión aprobada | **Corregido** |
| C-6 | “Todos los movimientos en ledger y auditoría” no decía cómo asegurar que ninguno quede sin el otro | `01` | Mismo `COMMIT` de BD y prueba que cuenta ambos | **Corregido** y exigido por H2-14 |

## B. Contradicciones del Prompt Maestro

| # | Contradicción o hueco | Resolución | Estado |
|---|---|---|---|
| P-1 | Créditos reservados | `reserved` en el monedero; reserva y liquidación en una transacción | Resuelto |
| P-2 | Perfiles, notificaciones, estadísticas | Módulos y tablas añadidos | Resuelto |
| P-3 | Invitaciones y salas privadas | Tablas y códigos de un solo uso | Resuelto |
| P-4 | Panel gestiona bots vs. laboratorio aislado | El panel solo consulta; ejecutar es por línea de comandos con controles reforzados | Resuelto |
| P-5 | “No avances con juegos hasta que la billetera pase pruebas” vs. juego piloto | El piloto de Dados empieza al cerrar H2 | Resuelto |
| P-6 | Saldo máximo vs. premios | Cuenta de excedentes (D-15) con los detalles de D-20 | Resuelto |
| P-7 | “Recarga al llegar a cero” vs. reservas y excedentes | “Cero” = `A + R + S = 0` y sin apuestas abiertas | Resuelto |
| P-8 | PWA y mouse/teclado/táctil en juegos con física visual | Una base web; la física es solo visual | Resuelto |
| P-9 | HTTPS vs. ejecución local | Caddy con certificado local; HTTPS real solo al desplegar | Resuelto |
| P-10 | Clasificaciones vs. privacidad | Alias públicos, visibilidad configurable, sin bots | Resuelto |

## C. Riesgos

| ID | Riesgo | Prob. | Impacto | Respuesta |
|---|---|---|---|---|
| K-1 | Doble gasto o corrupción del ledger | Media | Crítico | Ledger y billetera se prueban antes de cualquier juego (H2) |
| K-2 | Alcance enorme | Alta | Alto | Hitos con puerta; piloto de Dados primero |
| K-3 | Póker muy complejo | Alta | Alto | Al final de la fase multijugador |
| K-4 | Python 3.14 sin ruedas | Baja | Medio | 6 de 6 librerías críticas con ruedas para 3.13 y 3.14; prueba del conjunto en H0 |
| K-5 | 13.3 GB de RAM | Media | Medio | Suites por separado, límites de memoria |
| K-6 | Docker Desktop/WSL2 apagados | Media | Medio | Verificar al iniciar H0 (con tu autorización) |
| K-7 | Abuso de créditos gratuitos | Alta | Medio | Límites, `claim_seq` único por tipo de concesión, señales de riesgo |
| K-8 | Aspectos legales y de tiendas de apps | Media | Alto | Revisión legal independiente antes de publicar |
| K-9 | Fatiga de herramientas de seguridad | Media | Medio | Pocas herramientas bien configuradas |
| K-10 | Pérdida del ledger | Baja | Crítico | Respaldo y restauración probados desde H2 |
| K-11 | Versiones mayores muy recientes sin compatibilidad conjunta | Media | Medio | Probar el conjunto en H0; si falla, bajar un mayor |
| K-12 | Complejidad del desbordamiento a excedentes (errores de redondeo o de orden) | Media | Alto | Importes enteros, cálculo con monedero bloqueado, pruebas de propiedades y concurrencia (`08` §8) |
| K-14 | Una liberación de excedente y una apuesta se ejecutan a la vez y una se queda esperando mucho tiempo bloqueada | Baja | Medio | Transacciones cortas, sin llamadas externas dentro del bloqueo, tiempo máximo de espera de bloqueo y reintento seguro por idempotencia |
| K-15 | Un error en el cálculo de la holgura (orden de operaciones al liquidar) crea o destruye créditos | Media | Crítico | Importes enteros, pruebas de propiedades de la identidad global, ejemplos numéricos fijos de `08` §4 como pruebas de regresión |
| K-16 | Jugadores que acumulan excedente enorme y desequilibran clasificaciones o economía | Media | Medio | Clasificación por patrimonio total y revisión de la economía con bots jugadores en H10 |
| K-13 | Aviso de “edad” confundido con verificación real | Media | Alto | Texto explícito en la interfaz y en `06` §1.5; revisión legal antes de publicar |

## D. Qué NO se asume
- No existe código previo, repositorio ni base de datos de este proyecto.
- Las versiones y estándares de `00` se vuelven a verificar en H0.
- No soy asesor jurídico.
