# L · Matriz de cumplimiento — auditoría 2026-11-30

Mismo contenido en CSV: `evidencia/auditoria-2026-11-30/matriz-cumplimiento.csv`.

**VALIDADO** significa: hay evidencia apropiada para ese requisito concreto, en el uso local actual. No significa que el módulo completo sea seguro ni que esté listo para producción. «pytest 2026-11-30» es la corrida aislada de 1 949/1 951; las dos pruebas fallidas pasaron al repetirse solas y no sustentan ningún VALIDADO. En navegador, las tres fallas de la corrida aislada (133/136) tampoco sustentan ningún VALIDADO.

| Estado | Requisitos |
|---|---:|
| VALIDADO | 31 |
| VALIDADO PARCIALMENTE | 14 |
| IMPLEMENTADO NO VALIDADO | 2 |
| NO IMPLEMENTADO | 24 |
| DEFECTO CONFIRMADO | 9 |
| RIESGO | 2 |
| NO COMPROBADO | 3 |
| BLOQUEADO | 2 |
| **Total** | **87** |

## Juegos

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| J-DAD-1 | Dados | Reglas, pagos y RTP correctos | VALIDADO | 36 combinaciones exactas; evidencia previa H12 (simulación) | 22 unitarias, pytest 2026-11-30 |
| J-DAD-2 | Dados | Reserva, liquidación, idempotencia y recuperación | VALIDADO | pytest 2026-11-30; verify-rounds sobre copia | integración + verify-rounds |
| J-DAD-3 | Dados | Interfaz funcional contra el servidor | VALIDADO PARCIALMENTE | E2E aislado 2026-11-30: 133/136 | h4, h6 |
| J-BJ-1 | Blackjack | Reglas declaradas (S17, 3:2, doblar, dividir por valor) | VALIDADO | 60 000 rondas contra verificador independiente; evidencia previa H12 (simulación) | unitarias e integración, pytest 2026-11-30 |
| J-BJ-2 | Blackjack | Ventaja de la casa y RTP | IMPLEMENTADO NO VALIDADO | Solo estrategia de referencia, IC amplio | simulación |
| J-BJ-3 | Blackjack | Estado, concurrencia, liquidación reanudable | VALIDADO | pytest 2026-11-30 | 58 de integración |
| J-BJ-4 | Blackjack | Interfaz | VALIDADO PARCIALMENTE | E2E aislado 2026-11-30: 133/136 | h5, h7 |
| J-RUL-1 | Ruleta | Europea: selecciones, pagos y RTP 36/37 | VALIDADO | 5 809 pares exactos; evidencia previa H12 (simulación) | 17 unitarias, 12 API, pytest 2026-11-30 |
| J-RUL-2 | Ruleta | Resultado CSPRNG, liquidación e idempotencia | VALIDADO | pytest 2026-11-30; traza verificable | integración |
| J-RUL-3 | Ruleta | Interfaz | VALIDADO PARCIALMENTE | E2E aislado 2026-11-30: 133/136 | h6 |
| J-BAC-1 | Baccarat | Tercera carta, comisión, probabilidades exactas | VALIDADO | árbol independiente; evidencia previa H12 (simulación) | 18 unitarias, pytest 2026-11-30 |
| J-BAC-2 | Baccarat | Liquidación, idempotencia, recuperación | VALIDADO | pytest 2026-11-30 | 10 API |
| J-BAC-3 | Baccarat | Interfaz | VALIDADO PARCIALMENTE | E2E aislado 2026-11-30: 133/136 | h7 |
| J-POK-1 | Póker | Evaluación de manos y botes | VALIDADO | 2 598 960 manos; botes contra verificador; evidencia previa H12 (simulación) | 27 de reglas y evaluador, pytest 2026-11-30 |
| J-POK-2 | Póker | Juego individual contra el sistema SIN bots ni multijugador | NO IMPLEMENTADO | servicio dependiente de bots | — |
| J-POK-3 | Póker | Ventaja y RTP definidos | NO IMPLEMENTADO | no existen en Hold'em contra bots | — |
| J-POK-4 | Póker | Modalidad actual estable con varias personas | RIESGO | 503 intermitente | test_h12_bots_api |
| J-CRA-1 | Crash | Distribución, curva y RTP 99 % | VALIDADO | exacto en 99 901 multiplicadores; evidencia previa H12 (simulación) | test_arcade_math, pytest 2026-11-30 |
| J-CRA-2 | Crash | Cobro único, sin cobro tras la caída, recuperación | VALIDADO | pytest 2026-11-30 | 16 API |
| J-CRA-3 | Crash | Ningún cobro a tiempo se pierde con carga o latencia | NO COMPROBADO | solo código | — |
| J-CRA-4 | Crash | Interfaz coherente con el servidor | VALIDADO PARCIALMENTE | E2E aislado 2026-11-30: 133/136 | h10, h10b (parte interceptada) |
| J-COM-1 | Motor | Resultado solo del CSPRNG del servidor y sin sesgo | VALIDADO | código y pytest 2026-11-30 | test_rng, fairness |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| J-DAD-1 | — | — | P3 | Conservar | — | Enumeración exacta sin diferencias |
| J-DAD-2 | Repetir tras R1 | R-01 | P1 | Conservar | R1 | Verde tras cambiar el ledger |
| J-DAD-3 | Revisión visual del dueño | — | P3 | Conservar | R11 | E2E verde y aprobación |
| J-BJ-1 | — | — | P2 | Conservar | — | 0 discrepancias |
| J-BJ-2 | Cálculo exacto | R-19 | P1 | Calcular | — | Cifra exacta verificada |
| J-BJ-3 | Repetir tras R1 | R-01 | P1 | Conservar | R1 | Verde |
| J-BJ-4 | Revisión visual | — | P3 | Conservar | R11 | E2E verde y aprobación |
| J-RUL-1 | — | — | P3 | Conservar | — | Exacto |
| J-RUL-2 | Repetir tras R1 | R-01 | P1 | Conservar | R1 | Verde |
| J-RUL-3 | Revisión visual | — | P3 | Conservar | R11 | E2E y aprobación |
| J-BAC-1 | — | — | P3 | Conservar | — | Exacto |
| J-BAC-2 | Repetir tras R1 | R-01 | P1 | Conservar | R1 | Verde |
| J-BAC-3 | Revisión visual | — | P3 | Conservar | R11 | E2E y aprobación |
| J-POK-1 | — | — | P2 | Reutilizar | — | 0 discrepancias |
| J-POK-2 | Suite del nuevo juego | R-04 | P1 | Reconstruir | R0 | Criterios de R4 |
| J-POK-3 | RTP exacto | R-04 | P1 | Elegir variante | R0 | RTP verificado |
| J-POK-4 | Carga | R-06 | P1 | Investigar o retirar | R4 | 10 corridas |
| J-CRA-1 | — | — | P2 | Conservar | — | Exacto |
| J-CRA-2 | — | — | P1 | Conservar | — | Verde |
| J-CRA-3 | Carga y latencia | R-20 | P1 | Probar | R2 | 0 cobros a tiempo perdidos |
| J-CRA-4 | Revisión visual | R-23 | P3 | Conservar | R11 | E2E y aprobación |
| J-COM-1 | — | R-21 | P3 | Conservar | — | Pruebas verdes |

## Economía

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| E-01 | General | Sin depósitos, retiros ni conversión a dinero | VALIDADO | inspección de rutas, tablas y dependencias | contratos de import |
| E-02 | Ledger | Doble entrada, suma cero y saldos derivados | VALIDADO | disparadores; pytest 2026-11-30; verify-ledger en copia | ledger_db_guards, service |
| E-03 | Ledger | Inmutabilidad frente al rol de la app | VALIDADO | privilegios y disparadores leídos en la base; pytest 2026-11-30 | ledger_roles |
| E-04 | Ledger | La base impide crear créditos sin juego | DEFECTO CONFIRMADO | PoC 1 | ninguna |
| E-05 | Ledger | Detección de manipulación | DEFECTO CONFIRMADO | verificadores OK tras PoC; 0 puntos de control | ledger_verify, audit |
| E-06 | Billetera | El cliente no modifica saldos (API, parámetros, IDOR) | VALIDADO | código; pytest 2026-11-30 | wallet_api, authorization |
| E-07 | Billetera | Bono 24 h y recarga 12 h / 3 por semana | VALIDADO | también en la base; pytest 2026-11-30 | wallet_operations, economy |
| E-08 | Billetera | Tope, excedente y liberación | VALIDADO | base y pytest 2026-11-30 | economy, wallet |
| E-09 | Ledger | Una reserva se liquida o reembolsa una sola vez | VALIDADO | índices únicos; pytest 2026-11-30 | ledger_concurrency |
| E-10 | Ledger | Concurrencia sin duplicar créditos | VALIDADO PARCIALMENTE | pytest 2026-11-30; una prueba de 40 monederos intermitente | wallet/ledger concurrency |
| E-11 | Reversiones | Inversa exacta, una vez, sin saldo negativo | VALIDADO | pytest 2026-11-30 | ledger_service |
| E-12 | Doble aprobación | Dos personas, por la API | VALIDADO | pytest 2026-11-30; E2E | admin_adjustments |
| E-13 | Doble aprobación | Independiente del rol de la aplicación | DEFECTO CONFIRMADO | PoC 2 | ninguna |
| E-14 | Clasificación | Excluye bots, cuentas inactivas y perfiles privados | VALIDADO | código; pytest 2026-11-30 | wallet_api |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| E-01 | Repetir con deportes | — | P0 | Mantener | R9 | Ninguna ruta de pago |
| E-02 | — | — | P0 | Conservar | — | Verde |
| E-03 | — | R-03 | P0 | Conservar | — | UPDATE/DELETE rechazados |
| E-04 | PoC como prueba | R-01 | P0 | Corregir | R1 | PoC 1 falla |
| E-05 | Alteración con anclaje | R-03 | P0 | Corregir | R1 | Se detecta |
| E-06 | Fuzzing | — | P1 | Conservar | — | Rechazos |
| E-07 | — | — | P1 | Conservar | — | Verde |
| E-08 | — | — | P1 | Conservar | — | Verde |
| E-09 | — | — | P0 | Conservar | — | Verde |
| E-10 | Carga estable | R-06 | P0 | Estabilizar | R2 | 10 corridas |
| E-11 | — | — | P1 | Conservar | — | Verde |
| E-12 | — | R-23 | P0 | Conservar | — | Verde |
| E-13 | PoC como prueba | R-02 | P0 | Corregir | R1 | PoC 2 falla |
| E-14 | — | — | P3 | Conservar | — | Verde |

## Seguridad

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| S-01 | Autenticación | Registro, acceso y recuperación sin enumeración | VALIDADO | código; pytest 2026-11-30 | registration_login, recovery |
| S-02 | Sesiones | Opacas, rotación, caducidad y revocación | VALIDADO | código; pytest 2026-11-30 | sessions_csrf |
| S-03 | MFA | TOTP, recuperación y WebAuthn | VALIDADO PARCIALMENTE | pytest 2026-11-30 | mfa, webauthn (virtual) |
| S-04 | RBAC | Denegar por defecto en la API | VALIDADO | pytest 2026-11-30 | authorization |
| S-05 | RBAC | La base impide escalar privilegios desde la app | DEFECTO CONFIRMADO | privilegios y PoC 2 | — |
| S-06 | CSRF/CORS | Origin y token; sin CORS | VALIDADO | código; pytest 2026-11-30 | sessions_csrf |
| S-07 | CSP/HTTPS | CSP con nonce y HTTPS | VALIDADO PARCIALMENTE | código; E2E aislado 2026-11-30: 133/136 | E2E con certificado ignorado |
| S-08 | Límites | Límite de intentos que falla cerrado | VALIDADO PARCIALMENTE | pytest 2026-11-30 | ratelimit |
| S-09 | Código | Sin inyección, XSS ni SSRF conocidos | VALIDADO PARCIALMENTE | Semgrep y bandit 0; revisión parcial | — |
| S-10 | Dependencias | Sin HIGH/CRITICAL conocidos | VALIDADO | Trivy, pip-audit, npm audit 2026-11-30 | scan-security |
| S-11 | Contenedores | Endurecimiento y puertos solo locales | VALIDADO PARCIALMENTE | inspección del entorno aislado | verify-h0 (no ejecutado hoy) |
| S-12 | Secretos | Fuera de Git; sin secretos en historial | VALIDADO | gitleaks 2026-11-30 | scan-security |
| S-13 | Secretos | Rotación de claves | NO IMPLEMENTADO | código | — |
| S-14 | Logs | Sin datos sensibles | DEFECTO CONFIRMADO | registros de Caddy | — |
| S-15 | Privacidad | Borrado, exportación y retención | NO IMPLEMENTADO | inspección | purge |
| S-16 | Proxy | Denegar por defecto fuera del canal local | RIESGO | código | lan_channel |
| S-17 | General | Prueba de penetración y carga | NO COMPROBADO | — | — |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| S-01 | Dinámica | — | P1 | Conservar | — | Verde |
| S-02 | — | — | P1 | Conservar | — | Verde |
| S-03 | Llave física | — | P2 | Conservar | R15 | Prueba física |
| S-04 | — | — | P1 | Conservar | — | Verde |
| S-05 | Escalada | R-02 | P0 | Corregir | R1 | Rechazado por la base |
| S-06 | — | — | P2 | Conservar | — | Verde |
| S-07 | TLS público | R-13 | P2 | Revisar en nube | R10 | Validado con certificado real |
| S-08 | Expulsión y reinicio de Redis | R-15 | P2 | Endurecer | R10 | Bloqueos persisten según política |
| S-09 | Dinámica y fuzzing | — | P2 | Probar | R12 | Sin hallazgos |
| S-10 | Repetir periódicamente | — | P1 | Mantener | — | 0 en la fecha |
| S-11 | verify-h0 aislable | — | P2 | Parametrizar verify-h0 | R2 | 105/105 sobre el entorno auditado |
| S-12 | — | — | P1 | Mantener | — | Sin hallazgos |
| S-13 | Ensayo | R-11 | P2 | Diseñar | R10 | Rotación sin pérdidas |
| S-14 | Revisión automática | R-14 | P2 | Redactar | R7 | 0 coincidencias |
| S-15 | Pruebas | R-16 | P2 | Diseñar | R10 | Función probada |
| S-16 | Sin cabecera | R-10 | P2 | Corregir | R10 | Rechazado |
| S-17 | Ambas | — | P2 | Planificar | R12 | Informe sin altos |

## Administración

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| A-01 | Admin | Usuarios: listar y buscar | VALIDADO | paginación: pytest 2026-11-30; búsqueda: h8 en E2E aislado 2026-11-30: 133/136 | admin_adjustments, authorization, h8 |
| A-02 | Admin | Revocar sesiones | VALIDADO | pytest 2026-11-30 | admin_adjustments, authorization, h8 |
| A-03 | Admin | Solicitudes con doble aprobación en la interfaz | VALIDADO PARCIALMENTE | pytest 2026-11-30; E2E aislado 2026-11-30: 133/136 | admin_adjustments, authorization, h8 |
| A-04 | Admin | Panel e indicadores | NO IMPLEMENTADO | inspección | — |
| A-05 | Admin | Suspender y bloquear cuentas | NO IMPLEMENTADO | no hay ruta | — |
| A-06 | Admin | Gestión de roles | NO IMPLEMENTADO | solo CLI | — |
| A-07 | Admin | Activar y desactivar juegos | NO IMPLEMENTADO | sin API | — |
| A-08 | Admin | Reportes, estadísticas y exportación | NO IMPLEMENTADO | inspección | — |
| A-09 | Admin | Incidencias y rondas atascadas | NO IMPLEMENTADO | solo CLI | — |
| A-10 | Admin | Explorar y verificar auditoría | VALIDADO PARCIALMENTE | solo verificar | admin_adjustments, authorization, h8 |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| A-01 | Pruebas por función | R-14 | P2 | Conservar | R7 | Criterios de R7 |
| A-02 | Pruebas por función | — | P2 | Conservar | R7 | Criterios de R7 |
| A-03 | Pruebas por función | R-02 | P2 | Construir | R7 | Criterios de R7 |
| A-04 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |
| A-05 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |
| A-06 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |
| A-07 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |
| A-08 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |
| A-09 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |
| A-10 | Pruebas por función | R-08 | P2 | Construir | R7 | Criterios de R7 |

## Observabilidad

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| I-01 | Salud | Comprobaciones de salud | VALIDADO | healthchecks en el entorno aislado | test_health |
| I-02 | Monitoreo | Métricas, alertas y retención de logs | NO IMPLEMENTADO | inspección | — |
| I-03 | Tareas | Puntos de control, purga y respaldo programados | NO IMPLEMENTADO | manuales | — |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| I-01 | — | — | P3 | Conservar | — | Sanos |
| I-02 | Alerta de prueba | R-09 | P2 | Construir | R7 | Alerta recibida |
| I-03 | Ejecución programada | R-03 | P1 | Construir | R1 | Ejecución registrada |

## Infraestructura

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| I-04 | Respaldo | Respaldo y restauración verificables | VALIDADO PARCIALMENTE | copia restaurada idéntica hoy; scripts probados en H12 | restore-verify |
| I-05 | Pruebas | Arranque reproducible desde cero | DEFECTO CONFIRMADO | intento 1 falló | — |
| I-06 | Pruebas | Baterías estables | DEFECTO CONFIRMADO | backend 1 949/1 951; navegador 133/136 | pytest, Playwright |
| I-11 | Pruebas | La prueba de navegador de administración actúa sobre el usuario elegido | DEFECTO CONFIRMADO | falla en base limpia; en desarrollo pulsaba un usuario sobrante | h1.spec |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| I-04 | Cifrado y externo | R-12 | P1 | Ampliar | R10 | Restauración externa |
| I-05 | Volumen vacío | R-07 | P0 | Corregir | R2 | Un comando en verde |
| I-06 | 10 corridas | R-06 | P0 | Corregir | R2 | Sin fallos |
| I-11 | Base limpia | R-24 | P0 | Corregir | R2 | Pasa en base limpia sobre la víctima |

## Nube

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| I-07 | PostgreSQL | TLS, PITR, roles gestionados, migraciones seguras | NO IMPLEMENTADO | ssl off, archive off | — |
| I-08 | Redis | Seguridad y política para producción | IMPLEMENTADO NO VALIDADO | configuración local | ratelimit |
| I-09 | Despliegue | Perfil de producción, dominio, TLS, correo, reversa | NO IMPLEMENTADO | inspección | — |
| I-10 | Capacidad | Carga y escalado | NO COMPROBADO | — | — |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| I-07 | Ensayo | R-12 | P2 | Diseñar | R10 | Criterios de R10 |
| I-08 | Reinicio | R-15 | P2 | Diseñar | R10 | Política probada |
| I-09 | Ensayo local | R-13 | P2 | Construir | R10 | Despliegue y reversa |
| I-10 | Carga | R-06 | P2 | Probar | R10 | Objetivo definido cumplido |

## Deportes

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| D-01s | Proveedor | Proveedor con eventos reales, cuotas, resultados y términos aceptables | BLOQUEADO | investigación documental | — |
| D-02s | Estados | Aplazados, cancelados y suspendidos | BLOQUEADO | guía v4 no los documenta | — |
| D-03s | Módulo | Adaptador sin acceso a billetera y clave solo en servidor | NO IMPLEMENTADO | no implementado | — |
| D-04s | Módulo | Eventos, mercados y capturas de cuotas inmutables | NO IMPLEMENTADO | no implementado | — |
| D-05s | Módulo | Boletos: cierre por reloj del servidor y cuota vigente | NO IMPLEMENTADO | no implementado | — |
| D-06s | Módulo | Liquidación y anulación idempotentes, ligadas en la base | NO IMPLEMENTADO | no implementado | — |
| D-07s | Módulo | Sin eventos inventados; aviso cuando no hay | NO IMPLEMENTADO | no implementado | — |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| D-01s | Semana de datos reales | R-22 | P2 | Elegir y validar | decisión y cuenta del dueño | Criterios de R8 |
| D-02s | Casos reales | R-22 | P2 | Resolver | R8 | Anulación correcta |
| D-03s | Lista de la sección J | R-22 | P2 | Construir | R1, R8 | Criterios de R9 |
| D-04s | Lista de la sección J | R-22 | P2 | Construir | R1, R8 | Criterios de R9 |
| D-05s | Lista de la sección J | R-22 | P2 | Construir | R1, R8 | Criterios de R9 |
| D-06s | Lista de la sección J | R-01 | P2 | Construir | R1, R8 | Criterios de R9 |
| D-07s | Lista de la sección J | R-22 | P2 | Construir | R1, R8 | Criterios de R9 |

## Retirada

### Estado y evidencia

| ID | Módulo | Requisito | Estado | Evidencia | Prueba existente |
|---|---|---|---|---|---|
| X-01 | Slots | Sin rutas, procesos ni apuestas activas, con historial verificable | NO IMPLEMENTADO | sigue activo; 113 rondas históricas | pruebas actuales del módulo |
| X-02 | Plinko | Sin rutas, procesos ni apuestas activas, con historial verificable | NO IMPLEMENTADO | sigue activo; 232 rondas históricas | pruebas actuales del módulo |
| X-03 | Mines | Sin rutas, procesos ni apuestas activas, con historial verificable | NO IMPLEMENTADO | sigue activo; 255 rondas históricas | pruebas actuales del módulo |
| X-04 | Multijugador | Sin rutas, procesos ni apuestas activas, con historial verificable | NO IMPLEMENTADO | sigue activo; 135 asientos; 3 mesas abiertas vacías de reservas | pruebas actuales del módulo |
| X-05 | Bots | Sin rutas, procesos ni apuestas activas, con historial verificable | NO IMPLEMENTADO | sigue activo; 83 sesiones | pruebas actuales del módulo |
| X-06 | Verificador | Avisar cuando una ronda no se pueda recalcular | DEFECTO CONFIRMADO | PoC 3 | — |

### Cierre

| ID | Prueba necesaria | Riesgo | Prioridad | Acción | Dependencias | Criterio de aceptación |
|---|---|---|---|---|---|---|
| X-01 | 404, sin apuestas, huella igual | R-05 | P1 | Retirar por plan | R3 | Criterios de R5 |
| X-02 | 404, sin apuestas, huella igual | R-05 | P1 | Retirar por plan | R3 | Criterios de R5 |
| X-03 | 404, sin apuestas, huella igual | R-05 | P1 | Retirar por plan | R3 | Criterios de R5 |
| X-04 | 404, sin apuestas, huella igual | R-05 | P1 | Retirar por plan | R3 | Criterios de R5 |
| X-05 | 404, sin apuestas, huella igual | R-05 | P1 | Retirar por plan | R3, R4 | Criterios de R5 |
| X-06 | Registro recortado | R-05 | P1 | Corregir | R2 | 600 rondas informadas o recalculadas |
