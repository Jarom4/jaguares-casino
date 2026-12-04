# M · Registro de riesgos — auditoría 2026-11-30

Escala: CRÍTICO, ALTO, MEDIO, BAJO, INFORMATIVO. Probabilidad estimada en el **uso local actual**; en un despliegue
público varias subirían. Prioridad: P0 (antes que nada) a P3. Tipo: confirmado (demostrado o visto), potencial (deducido
del código, sin probar) o arquitectónico. No hay hallazgos CRÍTICOS.

| ID | Nivel | Tipo | Prio | Componente | Descripción |
|---|---|---|---|---|---|
| R-01 | ALTO | Confirmado | P0 | Ledger | El rol de la app puede acreditar cualquier premio con una reserva sin juego |
| R-02 | ALTO | Confirmado | P0 | RBAC, base | El rol de la app puede fabricar la doble aprobación |
| R-03 | ALTO | Arquitectónico | P0 | Auditoría | La manipulación hecha por ese rol no se detecta |
| R-04 | ALTO | Confirmado | P1 | Póker | El Póker conservado depende de los bots que se retiran |
| R-05 | ALTO | Confirmado | P1 | Verificador | Sin el código del juego, sus rondas dejan de recalcularse sin aviso |
| R-06 | MEDIO | Confirmado | P0 | Pruebas | Cuatro pruebas intermitentes |
| R-07 | MEDIO | Confirmado | P0 | Scripts, CI | La batería no arranca en un volumen nuevo; el CI no puede funcionar |
| R-08 | MEDIO | Confirmado | P2 | Administración | Administración incompleta |
| R-09 | MEDIO | Confirmado | P2 | Observabilidad | Sin métricas, alertas ni tareas programadas |
| R-10 | MEDIO | Arquitectónico | P2 | Proxy | Confianza amplia y restricción de administración que falla abierta |
| R-11 | MEDIO | Arquitectónico | P2 | Secretos | Sin rotación ni versión de claves; dominio fijo |
| R-12 | MEDIO | Arquitectónico | P2 | PostgreSQL | Sin TLS, PITR ni respaldos cifrados externos |
| R-13 | MEDIO | Arquitectónico | P2 | Despliegue | No hay perfil de producción |
| R-14 | BAJO | Confirmado | P2 | Caddy | Registros con tokens CSRF, claves de idempotencia y un correo en la URL |
| R-15 | BAJO | Potencial | P3 | Redis | Contadores expulsables o reiniciables; clave visible como argumento |
| R-16 | BAJO | Confirmado | P2 | Privacidad | Sin borrado, exportación ni política de retención completa |
| R-17 | BAJO | Confirmado | P3 | Contraseñas | Sin comprobación contra contraseñas filtradas |
| R-18 | INFORMATIVO | Confirmado | P3 | Repositorio | Restos y carpetas de pruebas vacías |
| R-19 | MEDIO | Confirmado | P1 | Blackjack | Ventaja de la casa sin demostrar |
| R-20 | MEDIO | Potencial | P1 | Crash | Un cobro a tiempo podría perderse con el servidor saturado |
| R-21 | INFORMATIVO | Arquitectónico | P3 | D-06 | El compromiso no prueba que la semilla no se haya preseleccionado |
| R-22 | MEDIO | Potencial | P2 | Deportes | El candidato no documenta aplazados ni cancelados |
| R-23 | INFORMATIVO | Confirmado | P3 | Pruebas | Atajos de prueba que limitan lo demostrado |
| R-24 | MEDIO | Confirmado | P0 | Pruebas E2E | La prueba de administración daba un falso positivo |

## Detalle

### R-01 · Créditos sin partida (ALTO, P0)
* **Evidencia:** `ledger_game_link` (migración 0007) retorna sin comprobar si la reserva no es de un juego; PoC 1: +50 000 000 con 1 crédito reservado.
* **Impacto:** emisión ilimitada hacia el excedente; la casa queda en negativo; clasificación falsa.
* **Probabilidad:** baja; exige código en el backend, sus credenciales o un defecto que llame a esas funciones. No vi ruta que lo permita.
* **Recomendación:** exigir en la base que toda reserva liquidada pertenezca a una ronda, apuesta adicional o boleto; tope de pago por juego y versión; reserva de pruebas solo en la base de pruebas.
* **Dependencias:** diseño de boletos deportivos. **Cierre:** la PoC 1 falla en la base y hay prueba permanente.
* **Residual:** el rol de la app seguiría escribiendo el pago de una ronda; limitarlo requiere topes y verificación independiente.

### R-02 · Doble aprobación fabricable (ALTO, P0)
* **Evidencia:** `vc_app` tiene `INSERT` en `users`, `user_roles`, `roles`, `permissions`, `role_permissions`, `admin_requests`, y `UPDATE` en `users` y en la decisión; PoC 2.
* **Impacto:** ajustes de hasta 1 000 000 por solicitud, repetibles; toma de cuentas.
* **Probabilidad:** baja (mismo requisito que R-01). **Recomendación:** quitar a `vc_app` la escritura de roles y permisos (el registro solo asigna «jugador» mediante función controlada); administradores creados por otro rol; evidencia de MFA que la base pueda comprobar, o decisión firmada fuera del proceso.
* **Dependencias:** creación de administradores por CLI y E2E. **Cierre:** la PoC 2 falla.

### R-03 · Detección insuficiente (ALTO, P0)
* **Evidencia:** huellas SHA-256 sin clave calculadas por la aplicación; 0 filas en `audit_checkpoints`; el comando existe pero nada lo programa; verificadores en OK tras las PoC.
* **Impacto:** una manipulación no deja alarma; el dueño del esquema podría reescribir cadenas completas.
* **Recomendación:** puntos de control firmados con una clave que el backend no tenga, programados y copiados fuera; conciliación de emisión y casa; «sin puntos de control» no debe decir OK.
* **Cierre:** una alteración en una copia se detecta.

### R-04 · Póker sin rivales (ALTO, P1)
* **Evidencia:** `modules/poker/service.py` importa y ejecuta `bots`; las dificultades son listas de perfiles.
* **Impacto:** al cumplir el alcance, el juego deja de existir. **Probabilidad:** segura.
* **Recomendación:** variante contra la casa (informe C.5). **Dependencias:** tu decisión. **Cierre:** criterios de R4.

### R-05 · Verificación que se omite (ALTO, P1)
* **Evidencia:** `verify.py` solo recalcula `if game is not None`; PoC 3: sin Slots, Plinko y Mines, 600 rondas, 0 avisos. Además importa `check_seat` y `check_session` de módulos a retirar.
* **Impacto:** falsa seguridad sobre el historial o verificador roto. **Recomendación:** informar «no verificable» y conservar código histórico. **Cierre:** criterios de R3.

### R-06 · Pruebas intermitentes (MEDIO, P0)
* **Evidencia:** backend: 2 fallos en 1 951 y 10/10 pasan solas (la de monederos también falló en H12). Navegador: 2 de Crash fallan unas veces sí y otras no sin cambios (`e2e-repeticiones.txt`).
* **Impacto:** una corrida verde no es fiable; posible límite real de capacidad. **Recomendación:** investigar el 503 bajo carga y dimensionar la prueba de conexiones sin perder su intención. **Cierre:** 10 corridas completas seguidas.

### R-07 · Reproducibilidad (MEDIO, P0)
* **Evidencia:** `provision-maintenance-role.ps1` falló en volumen nuevo; `ci.yml` ejecuta `pytest` sin PostgreSQL ni Redis (deducido del archivo y de `conftest`; no se ejecutó) y no incluye todos los secretos.
* **Recomendación:** esperar a que la base esté sana; arreglar o retirar el CI. **Cierre:** arranque limpio con un comando.

### R-08 · Administración incompleta (MEDIO, P2)
* **Evidencia:** 10 rutas de administración (informe H). **Impacto:** no se puede suspender una cuenta ni apagar un juego ante un incidente. **Cierre:** criterios de R7.

### R-09 · Observabilidad (MEDIO, P2)
* **Evidencia:** sin librerías ni rutas de métricas; tareas manuales; logs rotados a 30 MB por contenedor. **Impacto:** los incidentes pasan inadvertidos. **Cierre:** métricas, alertas, retención y tareas programadas probadas.

### R-10 · Proxy y canal (MEDIO, P2)
* **Evidencia:** `trusted_proxy_cidrs` incluye todas las redes privadas; `is_lan_request` devuelve falso si falta `X-Vogel-Channel`.
* **Impacto:** en otra topología, la administración quedaría permitida desde fuera y podría confiarse en IP ajenas. Hoy Caddy sobrescribe la cabecera. **Cierre:** denegar por defecto y rango exacto, con pruebas.

### R-11 · Claves y dominio (MEDIO, P2)
* **Evidencia:** el cifrado no guarda identificador de clave; los códigos de recuperación dependen de `app_secret_key`; el RP ID sale de `localhost`.
* **Impacto:** rotar rompe semillas, TOTP o códigos; cambiar de dominio invalida llaves. **Cierre:** rotación ensayada.

### R-12 · Base para producción (MEDIO, P2)
* **Evidencia:** `ssl=off`, `archive_mode=off`, respaldos manuales sin cifrar en el mismo disco (en `backups/` queda además un volcado marcado inválido), 50 conexiones, instancia única.
* **Cierre:** TLS, PITR, respaldo cifrado externo y restauración cronometrada.

### R-13 · Sin perfil de producción (MEDIO, P2)
* **Evidencia:** `localhost` fijo, CA interna, ruta de Mailpit, correo sin TLS, imágenes locales. **Cierre:** criterios de R10.

### R-14 · Datos en registros (BAJO, P2)
* **Evidencia:** registros de Caddy: 8 584 cabeceras `Cookie` redactadas (bien), pero 302 `X-CSRF-Token`, 181 `Idempotency-Key` y `Referer` sin redactar; 2 búsquedas administrativas con correo en la URL (de cuentas de prueba).
* **Impacto:** un lector de logs obtiene datos personales y tokens CSRF (solos no bastan sin la cookie). **Cierre:** redacción comprobada y búsqueda fuera de la URL.

### R-15 · Redis (BAJO, P3)
* **Evidencia:** `--requirepass` en la línea de órdenes, `allkeys-lru`, sin persistencia. No se probó forzar la expulsión.
* **Impacto:** reinicio o presión de memoria podrían borrar bloqueos de acceso. **Cierre:** configuración por archivo y política decidida.

### R-16 · Privacidad (BAJO local, P2)
* **Evidencia:** no hay rutas de borrado ni exportación; la purga cubre sesiones y tokens. El ledger impide borrar usuarios con billetera: habrá que anonimizar. **Cierre:** política y función probadas antes de usuarios reales.

### R-17 · Contraseñas filtradas (BAJO, P3)
* **Evidencia:** limitación declarada en `passwords.py` y criterio H1-1 parcial. **Cierre:** lista local actualizada o aceptación escrita.

### R-18 · Restos (INFORMATIVO, P3)
* `backend;C`, `lab/`, `tests/security`, `tests/concurrency`, `tests/property` vacías; descripción «H0» en `package.json`; portada con textos de etapas antiguas. **Cierre:** limpieza en una fase autorizada.

### R-19 · Ventaja de Blackjack (MEDIO, P1)
* **Evidencia:** solo estrategia de referencia; IC del neto de −1.36 % a +1.25 %. **Impacto:** no se puede afirmar la ventaja ni descartar que con juego óptimo sea distinta a la esperada. **Cierre:** cálculo exacto y verificación independiente.

### R-20 · Tiempos en Crash (MEDIO, P1)
* **Evidencia:** `cashout` lee la hora abriendo otra conexión; `settle_if_due` puede registrar tras 2 s de margen. No se reprodujo. **Impacto:** pérdida injusta de un cobro; no permite cobrar después de la caída. **Cierre:** prueba de carga y latencia sin cobros a tiempo perdidos.

### R-21 · Alcance de D-06 (INFORMATIVO, P3)
* Documentado en ADR-0004. Sin semilla del cliente, quien opere el servidor elige la semilla antes de publicar el compromiso. **Cierre:** explicarlo en la demostración o decidir otro esquema.

### R-22 · Estados deportivos (MEDIO, P2)
* **Evidencia:** la guía v4 solo ofrece `completed`; marcadores de hasta 3 días. **Impacto:** boletos sin resolver o liquidados mal; una caída de más de 3 días pierde resultados. **Cierre:** R8.

### R-23 · Atajos de pruebas (INFORMATIVO, P3)
* Aprobador automático en la base de pruebas, E2E con respuestas interceptadas e `ignoreHTTPSErrors`. **Cierre:** cada requisito crítico con al menos una prueba sin atajo.

### R-24 · Falso positivo en la prueba de administración (MEDIO, P0)
* **Evidencia:** `h1.spec.ts:226` acepta cualquier botón «Revocar sesiones de e2e_v…»; en la base de desarrollo hay 3 cuentas antiguas así en la primera página; en base limpia falla siempre (corrida completa y repetición).
* **Impacto:** la evidencia E2E de H1 no demostraba revocar a la persona elegida, y los pasos posteriores dependen de datos sobrantes. **Probabilidad:** segura en base limpia.
* **Recomendación:** buscar a la víctima y pulsar solo su botón. **Dependencias:** R2. **Cierre:** pasa en base limpia y falla si el botón pulsado no es el de la víctima.

