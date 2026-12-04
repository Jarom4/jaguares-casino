# 04 · Riesgos, contradicciones y decisiones pendientes

## A. Contradicciones y tensiones en la especificación

| ID | Observación | Propuesta |
|---|---|---|
| T-1 | “Bots maliciosos simulados” conviven con una plataforma que debe ser segura. Un bot de ataque en producción es un riesgo en sí mismo | Existen solo en el perfil `security-lab`, con guardas de entorno (ver 03 §3) |
| T-2 | “Prioridad absoluta: seguridad” vs. “prioriza herramientas gratuitas”. Algunas herramientas fuertes (GHAS, Sentry, WAF gestionado) son de pago | Cubrir con alternativas gratis (Semgrep, Trivy, ZAP, Caddy) y aceptar menos automatización |
| T-3 | “Windows, macOS, Linux, Android, iPhone y tablets” no dice si son apps nativas o web | Propongo **web responsive + PWA**. Apps nativas multiplicarían el trabajo y los vectores de ataque |
| T-4 | “Sin dinero real” pero se piden estándares de casinos con dinero real | Usarlos como referencia, no como certificación (ver 03) |
| T-5 | “Cada juego usa el mismo sistema” vs. juegos con necesidades muy distintas (póker multijugador por turnos frente a Plinko instantáneo) | Dos tipos de ronda en el motor: **instantánea** (una petición) y **de mesa** (estado y turnos). Ambos usan el mismo wallet, RNG y auditoría |
| T-6 | Multijugador “en tiempo real” con un monolito: escalar varias instancias exige coordinar el estado de mesa | Una mesa pertenece a un solo proceso a la vez; Redis solo para pub/sub y presencia. Se aplaza escalar horizontalmente |

## B. Riesgos

| ID | Riesgo | Prob. | Impacto | Respuesta |
|---|---|---|---|---|
| K-1 | Doble gasto o corrupción del ledger por concurrencia | Media | Crítico | Diseñar y probar el ledger **antes** de cualquier juego; pruebas de concurrencia y de propiedades |
| K-2 | Alcance enorme: 9 juegos más multijugador, bots, admin y seguridad | Alta | Alto | Fases con puertas de seguridad; un juego piloto (Dados) valida el motor antes de los demás |
| K-3 | Póker multijugador es el juego más complejo (turnos, bote lateral, desconexiones, colusión) | Alta | Alto | Dejarlo al final de la fase multijugador; empezar por Blackjack/Baccarat |
| K-4 | Python 3.14 en el host sin wheels para alguna librería | Media | Medio | Fijar 3.13 en Docker; no depender del Python del host |
| K-5 | 13.3 GB de RAM: stack completo + Playwright + escáneres | Media | Medio | Ejecutar suites por separado; limitar memoria de contenedores |
| K-6 | Docker Desktop/WSL2 apagados o inestables en Windows Home | Media | Medio | Verificar en Fase 0; documentar arranque |
| K-7 | Abuso de créditos gratuitos (multicuenta) distorsiona la economía | Alta | Medio | Diseñar economía y límites antes de los bonos (D-08) |
| K-8 | Aspectos legales y de tiendas de apps aunque no haya dinero real (edad, “casino social”, reglas de Apple/Google, protección de datos) | Media | Alto | Verificar antes de cualquier publicación; no vender créditos ni permitir retiros |
| K-9 | Fatiga de seguridad: demasiadas herramientas sin que alguien revise los hallazgos | Media | Medio | Pocas herramientas bien configuradas; fallar el CI solo por severidad alta |
| K-10 | Pérdida del ledger sin respaldo probado | Baja | Crítico | Respaldos y restauración probados desde la Fase 2 |

## C. Decisiones técnicas pendientes (necesito tu respuesta)

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-01 | Ubicación del proyecto | a) `scratch\vogel-casino`  b) otra carpeta | a), como tus otros proyectos |
| D-02 | Sesiones: servidor opaco vs. JWT | Cookie de sesión con token opaco / JWT | **Sesión de servidor**: se revoca al instante y no hay que firmar nada en el navegador |
| D-03 | Python en contenedores | 3.12 / 3.13 / 3.14 | 3.13 (verificar wheels en Fase 0) |
| D-04 | Driver de BD | asyncpg / psycopg 3 | psycopg 3 si hay dudas de compatibilidad, asyncpg si prima el rendimiento |
| D-05 | Rate limiting | slowapi / propio en Redis | Propio con Lua (atómico y reutilizable para WS) |
| D-06 | Equidad en juegos de mesa | Provably fair completo / CSPRNG de servidor con registro y revelación posterior | Lo segundo; el compromiso por jugador es complejo en mesas multijugador |
| D-07 | Registro de usuarios | Correo obligatorio y verificado / solo usuario y contraseña | Correo verificado (necesario para recuperación) |
| D-08 | Economía de créditos | Crédito inicial, bono diario, recarga al quedar en cero, topes | Definir antes de la Fase 2 |
| D-09 | Edad mínima | Declaración de 18+ / sin control | Declaración de 18+ y aviso de “solo créditos virtuales” |
| D-10 | Repositorio | Privado / público | Privado mientras se diseña; público habilita CodeQL gratis |
| D-11 | MFA de administradores | Solo TOTP / WebAuthn + TOTP de respaldo | WebAuthn + TOTP |
| D-12 | Alcance del primer hito | Todo el plan / hasta juego piloto de punta a punta | Hasta el juego piloto (Dados) funcionando y seguro |
| D-13 | Idioma de la interfaz | Español / español + inglés | Español, con textos externalizados para añadir inglés |
| D-14 | Producción | Solo local / desplegar | Solo local hasta pasar la fase de endurecimiento |

## D. Qué NO se asume
- No asumo que haya código, base de datos ni repositorio previos de este proyecto: no existen.
- No asumo versiones exactas de librerías ni de estándares sin verificarlas.
- No asumo requisitos legales: no soy asesor jurídico y esto necesita validación aparte si se publica.
