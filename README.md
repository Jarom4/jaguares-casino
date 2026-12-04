# VOGEL CASINO

Plataforma de casino digital con **créditos exclusivamente virtuales** (sin depósitos ni retiros de dinero real).

Estado: **Fase 3** (nube): despliegue en AWS Lightsail preparado y ensayado, pendiente de la autorización del costo y de `aws login`; detalle en [docs/35](docs/35-fase3-nube.md). Antes, **Fase 2** (administración, apuestas deportivas y diseño): panel administrativo por secciones (usuarios, suspensión, juegos, reportes, monitoreo, deportes), apuestas de fútbol 1X2 con partidos y cuotas reales de The Odds API (falta que el responsable registre la clave del proveedor; sin ella no se muestran partidos) y rediseño visual completo. Detalle: [docs/34](docs/34-fase2-admin-deportes-diseno.md). Antes, **Fase 1** (reconstrucción y limpieza). Seis juegos: Dados, Blackjack, Ruleta, Baccarat, Póker contra la casa (Casino Hold'em) y Crash. Slots, Plinko, Mines, bots y multijugador están retirados y su historial sigue verificable. Detalle, pruebas y pendientes: [docs/33](docs/33-fase1-reconstruccion-limpieza.md).

Historial de hitos (H0 a H12; describe también juegos que ya se retiraron): H12 mejora los **bots de póker** (cinco perfiles en la modalidad «Contra bots»; las mesas entre personas siguen sin bots) y añade **simulaciones locales reproducibles** de todos los juegos (`docs/30-h12-resultados.md`). H13 no se ha iniciado. Antes, H11 añade **póker multijugador real** (Texas Hold'em entre personas en mesas compartidas, en tiempo real, sin salas privadas ni bots; `docs/29-h11-resultados.md`; 1908 pruebas de backend; 131 de 132 E2E en la corrida completa y H1+H11 repetidas con 23 de 23). Antes, H10. Corrección visual de H10 en Mines, Crash y Plinko (`docs/28-h10-correccion-visual.md`; 1873 pruebas de backend y 127 E2E pasan). H10 añade **Plinko, Mines y Crash** (RTP 99 %, `docs/27-h10-resultados.md`; 1873 pruebas de backend y 89 E2E pasan). Antes, H9 añade **VOGEL SLOTS**, tragamonedas de 5 rodillos y 20 líneas con RTP exacto de 96.0004 % (`docs/26-h9-resultados.md`; 1694 pruebas de backend y 78 E2E pasan). Antes, H8 añade **Póker Texas Hold'em No-Limit contra bots del sistema** y la **doble aprobación** de ajustes administrativos (`docs/25-h8-resultados.md`; 1618 pruebas de backend y 66 E2E pasan). Antes, H7 añade **Baccarat Punto Banco**, cambia **Blackjack** para dividir cartas del mismo valor (variante versionada `bj6_s17_value_split`; `bj6_s17` queda inmutable) y rediseña su mesa y cartas (`docs/24-h7-resultados.md`; 1482 pruebas de backend y 55 E2E pasan). Antes, H6: H6 añade **Ruleta europea** (`docs/22-h6-resultados.md`), rediseña los **Dados** en 3D, elimina del binario la vulnerabilidad HIGH de Caddy y agrega un **acceso opcional desde el teléfono por la Wi-Fi de casa**, apagado por defecto (`docs/23-acceso-desde-el-telefono.md`); pendiente de confirmar con un teléfono físico. 1187 pruebas de backend y 42 E2E pasan. Antes, H5 entregó **Blackjack** (6 barajas, S17, 3:2, doblar/dividir, partidas recuperables, verificación D-06 independiente; 937 pruebas de backend y 33 E2E pasan; informe `docs/21-h5-blackjack-resultados.md`). Antes, H4 entregó H4 entrega **Dados**, el primer juego real: dos dados de seis caras con apuestas a la suma (exacta, rango, mayor o menor que), dados 3D animados, pagos enteros con RTP real documentado (95,899 %–97 %), resultados del CSPRNG del servidor verificables con el compromiso D-06, billetera y ledger de H2, historial y estadísticas; 783 pruebas de backend y 25 E2E pasan. **Existen Dados, Blackjack, Ruleta, Baccarat, Póker, VOGEL SLOTS, Plinko, Mines y Crash** (otros juegos solo con autorización explícita). Resultados: `docs/20-h4-dados-resultados.md`. Proyecto **exclusivamente local**; repositorio Git local, sin remoto.

Inicio rápido: `docs/10-operacion-local.md`.

## Documentos
1. [Diagnóstico del entorno y verificación de referencias](docs/00-diagnostico-entorno.md)
2. [Arquitectura, carpetas, datos, dependencias y costos](docs/01-arquitectura-y-datos.md)
3. [Modelado de amenazas STRIDE](docs/02-modelado-amenazas-stride.md)
4. [Arquitectura de seguridad](docs/03-arquitectura-seguridad.md)
5. [Riesgos, contradicciones y decisiones D-01 a D-20](docs/04-riesgos-decisiones.md)
6. [Plan de implementación por hitos](docs/05-plan-implementacion.md)
7. [Juegos y economía virtual](docs/06-juegos-y-economia.md)
8. [Arquitectura final y criterios de seguridad H0–H4](docs/07-arquitectura-final-y-criterios-h0-h4.md)
9. [Análisis del saldo máximo y la cuenta de excedentes](docs/08-analisis-saldo-maximo.md)
10. [Resultados de H0 y estado de criterios](docs/09-h0-resultados.md)
11. [Operación local: iniciar, detener, verificar, recuperar](docs/10-operacion-local.md)
12. [Análisis de vulnerabilidades](docs/11-analisis-vulnerabilidades.md)
13. [Análisis de CI y GitHub](docs/12-analisis-ci-github.md) (referencia; el proyecto no usará GitHub)
14. [Resultados de H1: usuarios, autenticación y seguridad](docs/13-h1-resultados.md)
15. [Mapeo OWASP ASVS 5.0 requisito por requisito](docs/14-asvs-5-mapeo.md)
16. [H2-A · Arquitectura de la billetera y el ledger (diseño)](docs/15-h2a-arquitectura-billetera.md)
17. [H2-A · Estrategia de pruebas y criterios de aceptación de H2-B/C/D](docs/16-h2a-plan-pruebas-y-criterios.md)
18. [ADR-0001 · C-3: cómo se actualiza `wallets` (aprobada e implementada: B′)](docs/adr/ADR-0001-c3-wallets-derivadas.md)
19. [Resultados de H2-B: ledger, saldos derivados y verificación](docs/17-h2b-resultados.md)
20. [Resultados de H2: economía virtual, billetera y respaldo](docs/18-h2-resultados.md)
21. [Resultados de H3: motor central de juegos](docs/19-h3-resultados.md)
22. [Plantilla de especificación matemática de un juego](docs/20-plantilla-especificacion-matematica.md)
23. [Resultados de H4: el juego de Dados](docs/20-h4-dados-resultados.md)
24. ADR: [0002 CSPRNG y muestreo sin sesgo](docs/adr/ADR-0002-csprng-y-muestreo-sin-sesgo.md) · [0003 máquina de estados y liquidación en una transacción](docs/adr/ADR-0003-maquina-de-estados-y-liquidacion-en-una-transaccion.md) · [0004 compromiso de semilla del servidor (D-06)](docs/adr/ADR-0004-compromiso-de-semilla-del-servidor-d06.md)
25. [H8: Póker y doble aprobación — resultados](docs/25-h8-resultados.md)
26. [H9: VOGEL SLOTS — matemática y resultados](docs/26-h9-resultados.md)
27. [H10: Plinko, Crash y Mines — matemática y resultados](docs/27-h10-resultados.md)
28. [H10: corrección visual de Mines, Crash y Plinko](docs/28-h10-correccion-visual.md)
29. [H11: multijugador real](docs/29-h11-resultados.md)
30. [H12: bots y simulaciones](docs/30-h12-resultados.md) · [ADR-0011](docs/adr/ADR-0011-bots-y-simulaciones.md)
31. [Fase 2: administración, apuestas deportivas y diseño](docs/34-fase2-admin-deportes-diseno.md)
32. [Fase 3: nube y lanzamiento](docs/35-fase3-nube.md)

Versiones anteriores en `docs/_historial/`.
