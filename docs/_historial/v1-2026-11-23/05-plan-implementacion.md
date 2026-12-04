# 05 · Plan de implementación por fases

Principio: **seguridad antes que juegos**. Cada fase termina con una puerta (gate) de seguridad que se debe cumplir para pasar a la siguiente. Nada de esto se inicia sin tu autorización.

| Fase | Contenido | Puerta de seguridad |
|---|---|---|
| **0 · Fundamentos** | Iniciar Docker/WSL2; `git init`; fijar versiones (Python, Node, Postgres, Redis); ADRs de las decisiones D-xx; esqueleto de carpetas; Docker Compose (Postgres, Redis, Caddy); `.env.example`; pre-commit (ruff, gitleaks); CI base; import-linter; verificar textos oficiales de los estándares | Stack arranca limpio; ningún secreto en el repo; CI en verde |
| **1 · Identidad y seguridad base** | Esquema y migraciones iniciales (Alembic); registro, login, sesiones, cierre de sesión; Argon2id; rate limit; RBAC; MFA de administrador; auditoría con cadena de hashes; cabeceras y CSP; manejo uniforme de errores | Pruebas de autenticación, sesión, IDOR y CSRF; ASVS (V de autenticación, sesión, acceso) con evidencias |
| **2 · Billetera y ledger** | Cuentas de ledger, doble entrada, permisos de BD sin `UPDATE/DELETE`, idempotencia, conciliación, verificación de cadena, crédito inicial; respaldo y restauración | Pruebas de concurrencia (cientos de peticiones paralelas), pruebas de propiedades con Hypothesis, intento de manipulación directa en BD rechazado |
| **3 · Motor de juegos y RNG** | Ciclo de ronda instantánea, CSPRNG, provably fair, registro de rondas, límites de apuesta; **juego piloto: Dados** de punta a punta (API + prueba) | Pruebas estadísticas del RNG, simulación de RTP, resultados no reproducibles por el cliente |
| **4 · Frontend base** | Next.js: autenticación, billetera, historial, lobby, layout responsive/PWA, cliente de API con validación (zod) | CSP sin `unsafe-inline`, pruebas E2E de login/billetera, sin fugas de datos en el cliente |
| **5 · Juegos instantáneos** | Plinko, Crash (tiempo real), Mines, Tragamonedas, Ruleta | Cada juego: RTP simulado, pruebas de manipulación, sin información oculta hacia el cliente |
| **6 · Multijugador** | Gateway WebSocket con tickets, mesas y asientos, matchmaking; Blackjack y Baccarat; luego Póker | Pruebas de abuso de WS, mensajes fuera de turno, desconexiones, colusión simulada |
| **7 · Bots y laboratorio** | Bots jugadores (carga, economía); bots adversarios del catálogo; guardas de entorno; informe por ejecución | Cada escenario con resultado esperado cumplido; el laboratorio se niega a correr en producción |
| **8 · Administración y monitoreo** | Panel admin (usuarios, créditos con doble aprobación, juegos, auditoría), métricas, alertas, vista de salud del ledger y del RTP | Admin solo con MFA; acciones auditadas; permisos probados por rol |
| **9 · Endurecimiento y cierre** | Revisión completa ASVS L2/L3, ZAP/Schemathesis, revisión de dependencias, ensayo de restauración, documentación final | Cero hallazgos altos abiertos; checklist firmado |

## Primer hito sugerido (D-12)
Fases 0 a 3 más un mínimo de la Fase 4: un jugador se registra, recibe créditos virtuales, juega **Dados** y ve su historial, con un ledger a prueba de concurrencia y toda la auditoría activa. Con eso queda validada la arquitectura antes de multiplicar juegos.

## Qué necesito para empezar la Fase 0
1. Tu autorización explícita.
2. Respuestas a D-01 a D-14 (o que acepte mis recomendaciones).
3. Que inicies Docker Desktop, o que me autorices a iniciarlo.
