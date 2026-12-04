# 05 · Plan de implementación por hitos

Versión 2 · 2026-11-23. Alineado con tu Prompt Maestro (§18). **Nada se inicia sin tu autorización explícita de H0.** El primer tramo termina en el piloto de Dados y **me detengo para tu revisión** (decisión tuya).

Cada hito entrega: código funcional, pruebas ejecutadas de verdad, documentación, riesgos pendientes y criterios de aceptación. No paso al siguiente si queda un fallo crítico. No se declara “pasó” una prueba que no se ejecutó.

| Hito | Contenido | Criterios de aceptación (puerta) |
|---|---|---|
| **H0 · Estructura e infraestructura** | Iniciar Docker/WSL2; `git init`; fijar y probar el conjunto de versiones (D-03, D-16, D-17); esqueleto de carpetas; Compose con Postgres, Redis, Caddy, Mailpit; `.env.example`; pre-commit (ruff, gitleaks); CI base; import-linter; scripts de arranque y parada; health checks | El stack arranca limpio; el CI pasa; ningún secreto en el repositorio; los servicios internos no se publican fuera de localhost |
| **H1 · Usuarios y seguridad base** | Migraciones iniciales; registro, login, logout, sesiones y su administración, cambio de contraseña, recuperación, perfiles; Argon2id; límites de intentos; RBAC; MFA de administradores; auditoría encadenada; cabeceras, CSP, errores uniformes | Pruebas de registro, autenticación, permisos, IDOR, CSRF y fuerza bruta ejecutadas y en verde; ASVS aplicable con evidencia |
| **H2 · Ledger y billetera** *(COMPLETADO 2026-11-24: `17` y `18`)* | Doble entrada, créditos disponibles y reservados, permisos de BD sin `UPDATE/DELETE`, idempotencia, conciliación, verificación de la cadena, saldo inicial, bono diario, recarga, tope; respaldo y restauración | Pruebas de doble gasto y concurrencia (cientos de peticiones paralelas), propiedades con Hypothesis, intento de alterar el ledger directamente rechazado, restauración probada |
| **H3 · Motor central, RNG y Dados** *(H3 se ejecutó el 2026-11-24 SOLO como motor y RNG con juegos sintéticos de prueba; **Dados y cualquier juego real pasan a H4** por instrucción del propietario; ver `19-h3-resultados.md`)* | Ciclo de ronda, estados, RNG CSPRNG, equidad comprobable, apuestas, premios, reembolsos, historial; **Dados** (mayor/menor) de punta a punta en el backend | Pruebas estadísticas del RNG, simulación del RTP, el cliente no puede influir en el resultado |
| **H4 · Frontend base y piloto visible** *(H4 se ejecutó el 2026-11-24 como el juego de **Dados** completo y jugable —API, interfaz 3D, pagos, historial, verificación—; ver `20-h4-dados-resultados.md`. El resto de pantallas del roadmap original se construyen con cada juego)* | Next.js: identidad visual (grafito, cian, cobre), inicio, registro, login, lobby, billetera, historial, perfil, Dados jugable; PWA; estados de carga y error | E2E con Playwright de registro, login, billetera y Dados; CSP sin `unsafe-inline`; sin fugas de datos |
| **PARADA** | Reviso contigo el piloto y seguimos solo con tu OK | Tu aprobación |
| H5 · Resto de juegos instantáneos | Ruleta, Tragamonedas, Plinko, Crash, Mines | Por juego: probabilidades documentadas, RTP simulado, pruebas de manipulación |
| H6 · Multijugador | Gateway WebSocket con tickets, salas públicas y privadas, invitaciones, matchmaking, reconexión; Blackjack y Baccarat; luego Póker | Pruebas de abuso de WS, mensajes fuera de turno, repetidos, desconexiones |
| H7 · Bots | Bots jugadores y laboratorio adversario aislado; ejecución solo por línea de comandos | Cada escenario con resultado esperado; se niega a correr en producción |
| H8 · Administración | Panel con usuarios, roles, sesiones, partidas, créditos con doble aprobación, incidentes, alertas, auditoría y resultados del laboratorio (solo consulta); dashboard y gráficas | Admin solo con MFA; permisos probados por rol |
| H9 · Notificaciones, estadísticas y clasificaciones | Avisos en app y por correo; estadísticas y rankings sin bots | Pruebas de exclusión de bots y de privacidad |
| H10 · Auditoría y optimización | Rendimiento, consultas, carga diferida, memoria, métricas | Pruebas de carga con bots jugadores |
| H11 · Preparación para despliegue | Endurecimiento, revisión ASVS L2/L3, ZAP/Schemathesis, respaldo/recuperación documentados, guía de instalación | Cero hallazgos altos abiertos |

Los criterios de seguridad detallados de H0 a H4 están en `07`. La economía (reservas, excedentes, bonos) que H2 debe implementar está en `06` y `08`.

## Qué necesito para iniciar H0
1. ~~Respuesta a D-20~~ Hecha: D-01 a D-20 aprobadas.
2. Tu autorización explícita de H0, incluyendo iniciar Docker Desktop y ejecutar `git init`. **Todavía no concedida.**
3. En H2: decidir en un ADR la propuesta C-3 (`wallets` derivada por disparador), con tu OK. *(H2-A: ADR-0001 redactado; H2-B: B′ aprobada, implementada y demostrada; arquitectura en `15`, pruebas en `16`, resultados en `17`.)*
