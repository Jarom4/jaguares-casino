# ADR-0004 · D-06: compromiso criptográfico (commit-reveal) con semilla del servidor

- **Estado:** **IMPLEMENTADA y PROBADA en el cierre de H3** (migración `0006_compromiso_semillas`, `game_engine/fairness.py`, `fairness_service.py`; pruebas `test_fairness*.py`, verificador independiente `backend/tools/verify_fairness.py`).
- **Autorizada por el propietario** en el «Prompt maestro de cierre definitivo de H3». No modifica D-01 a D-20 ni el CSPRNG de ADR-0002. **No** introduce semillas del jugador.
- **Documentos relacionados:** `19-h3-resultados.md`, ADR-0002 (CSPRNG), ADR-0003 (estados).

## 1. Contexto
D-06 pedía que el jugador pudiera comprobar que un resultado no se modificó después de generarse. H3 había diferido el mecanismo porque su prompt prohibía semillas del cliente. El cierre autoriza un compromiso con **semilla generada exclusivamente por el servidor**.

## 2. Decisión
1. **Semilla** `S` de 32 bytes de `os.urandom` (el mismo CSPRNG de ADR-0002), una **activa por jugador** (índice 1, 2, 3…). El cliente no la elige, no la envía y no puede influir en ella.
2. **Compromiso** `C = SHA-256(S)`. Se registra (tabla `fairness_seeds`, auditoría `fairness.committed`) **antes** de cualquier ronda que use `S` y el jugador puede consultarlo (`POST /api/v1/games/fairness/commit`, o en cada ronda: `fairness.commitment`). Idempotente.
3. **Número de ronda** `nonce`: contador consecutivo por semilla, **asignado por el servidor** bajo el bloqueo del monedero (no depende de la clave de idempotencia ni de la apuesta, así que el jugador no puede «elegir» posición en el flujo).
4. **Flujo de azar de una ronda:** `B_i = HMAC-SHA256(S, "vogel-rng-v1" ‖ nonce(8) ‖ i(8))` concatenado; sobre ese flujo se aplica el **mismo** `SecureRng.randbelow` (rechazo con máscara). `SecureRng` y `OsEntropy` **no se modificaron**: se añade una fuente (`SeededEntropy`) y un RNG con traza (`TracedRng`, que solo anota `(n, valor)`).
5. **Traza:** cada ronda con resultado guarda `rng_trace` (extracciones) escrita **una vez** junto al resultado (disparador). Permite repetir el sorteo sin conocer el código del juego.
6. **Revelación (`POST /fairness/rotate`, y automática a las 1000 rondas):** solo si **no hay rondas abiertas** con esa semilla (lo exige PostgreSQL). Se publica `S`, se crea otra semilla nueva con su compromiso. Una semilla revelada nunca se usa otra vez y es inmutable; PostgreSQL exige `SHA-256(revelada) = compromiso`.
7. **Verificación:** `GET /fairness/rounds/{id}` entrega el paquete (compromiso, `nonce`, versión de reglas, parámetros, resultado y, **solo tras revelar**, `seed` y `rng_trace`). Se comprueba con `backend/tools/verify_fairness.py` (solo biblioteca estándar, **no importa nada del proyecto**) o con `verify-rounds` (que además vuelve a ejecutar el juego con la semilla).
8. **Secreto mientras está activa:** la semilla se guarda **cifrada** (AES-256-GCM, clave del secreto `app_encryption_key`, `aad` = id de semilla + jugador). No sale en ninguna respuesta de la API, ni en auditoría, ni en eventos; `vc_readonly` no puede leer `seed_sealed`. Si no se puede abrir (clave distinta, dato alterado) la ronda **falla cerrada**: queda reservada y se reembolsa; no se genera resultado.

## 3. Garantías (lo que SÍ demuestra)
- **Integridad:** tras publicar `C`, el servidor no puede cambiar `S` ni los resultados de las rondas de esa semilla sin que la comprobación `SHA-256(S) = C` o la repetición de la traza falle.
- **Orden:** el compromiso queda registrado antes del resultado (`verify-rounds` comprueba que `created_at` de la semilla es anterior al paso a `RUNNING`).
- **Independencia del jugador:** semilla y `nonce` los decide el servidor; el sorteo no depende de la apuesta, el saldo, el historial ni la clave de idempotencia.
- **No hay predicción hacia delante:** revelar `S` solo permite reproducir rondas **ya terminadas** de esa semilla; las siguientes usan una semilla nueva, no derivable de la anterior (independiente, de `os.urandom`).
- **Verificación independiente** de la parte criptográfica sin confiar en el código del servidor.

## 4. Limitaciones (lo que NO demuestra) — no afirmar más
- **El compromiso no prueba que la semilla se eligiera «al azar».** Un operador malicioso podría generar muchas semillas, mirar qué resultados darían y publicar el compromiso de una favorable. Sin una aportación del jugador (prohibida aquí) o de un tercero imparcial, esto **no se puede descartar** con este esquema; se mitiga solo con confianza en el operador, la auditoría y el hecho de que el operador es el propietario de un casino de créditos virtuales sin dinero real.
- **Antes de revelar no se puede verificar el resultado**: solo se tiene el compromiso. Por eso se revela por ciclos.
- **Quien robe la clave `app_encryption_key` y lea la base de datos podría predecir las rondas futuras de las semillas activas.** Mitigado por separar la clave de la base de datos (secreto de Docker), cifrado autenticado, rotación periódica y por la rareza del ataque en un entorno local.
- La conversión de la traza en el resultado del juego (p. ej. «el número sorteado») depende de las reglas publicadas de cada juego; `verify_fairness.py` comprueba la parte criptográfica y `verify-rounds` la del juego exacto.
- Si se pierde la clave de cifrado, las semillas **activas** no se pueden abrir (las rondas fallan cerradas y se reembolsan); las ya reveladas siguen verificables.

## 5. Alternativas descartadas
| Alternativa | Motivo |
|---|---|
| Semilla del cliente combinada | Prohibida en este cierre. |
| Semilla por ronda | Obliga a publicar el compromiso de cada ronda antes de apostar (más viajes) y a revelar tras cada una; el esquema por ciclo es el habitual y más simple. |
| Derivar semillas de una cadena de hashes | Revelar una semilla revelaría las anteriores/siguientes según el sentido; se prefiere independencia total. |
| Guardar la semilla en claro | Una lectura de la base permitiría predecir resultados. |
| Modificar `SecureRng` | Innecesario: la fuente es intercambiable y ADR-0002 exige no tocar el CSPRNG. |
