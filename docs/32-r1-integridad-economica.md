# R1 — Integridad económica

Fecha: 2026-11-30. Base: `76c4b4a`. Cubre R-01, R-02 y R-03 de la auditoría. Evidencia: `docs/evidencia/r1/`.
**No se inició R2. Aplicado al casino local el 2026-11-30, con tu autorización (sección 8). Antes, una orden mía alcanzó por
error el entorno de desarrollo (sección 7). Sin commit.**

## 1. Veredicto

**R1 cumple sus tres criterios en el entorno de pruebas:** los dos fallos están corregidos, los verificadores detectan las
alteraciones simuladas y las pruebas de R1 pasan (70 de 70). Dos salvedades:
* **R1 no demuestra que un backend totalmente comprometido no pueda crear créditos** (sección 4).
* Quedan **dos pruebas intermitentes** ajenas a lo que R1 comprueba (sección 3).

Después se aplicó a tu casino (sección 8). **Faltan tus dos administradores y sus claves** para poder aprobar ajustes y
anclar.

## 2. Cambios

### Créditos (R-01)
* La base rechaza un premio cuya reserva no sea de una ronda o de una apuesta adicional suya.
* Cada juego tiene tope de apuesta, de total apostado y de pago, tomado del máximo de sus propias tablas. Una prueba
  falla si el tope y la tabla dejan de coincidir. **No cambió ningún pago.**
* Póker contra bots: cada mano conserva las fichas, las pilas encadenan y solo se cobra la pila de la última mano.

### Aprobaciones (R-02)
* El rol de la aplicación (`vc_app`) ya no puede crear administradores ni modificar roles o permisos.
* **La web ya no aprueba.** Solicita, rechaza y cancela. La ruta de aprobar responde `signature_required` y la pantalla
  muestra quién firmó y el comando.
* Se ejecuta solo con **dos firmas Ed25519**: la del solicitante y la de otra persona. Cada firma cubre exactamente los
  datos de esa solicitud y su papel.
* Un rol nuevo, `vc_treasurer`, es el único que puede asentar ajustes y reversiones; su contraseña no llega al backend.
* Claves privadas cifradas en `secrets/admin-keys/`, que el backend no monta. Las públicas las registra el rol migrador.
* Crear administradores pasa al servicio `admin-cli`.

La regla económica no cambia: siguen siendo dos administradores. Cambia **cómo se demuestra** que son dos.

### Verificadores (R-03)
| Comprobación | Qué detecta |
|---|---|
| `verify-ledger` | Premios sin partida, pagos sobre el tope, ajustes sin dos firmas auténticas, solicitudes alteradas |
| `verify-guards` (nuevo) | Protecciones quitadas o apagadas, privilegios añadidos, topes cambiados |
| `treasury anchor` y `verify-anchors` (nuevos) | Historial reescrito o borrado, aunque se recalculen las huellas |
| `verify-audit` | Ya no dice «OK» cuando no hay ningún punto de control |
| `verify-rounds` | Sin cambios: ya detectaba un pago que no sale al repetir la partida |

Un ancla es una foto del ledger y la auditoría, firmada con una clave que no tienen ni la base ni el backend, y guardada
como archivo fuera de la base. No se crea si el estado ya está alterado.

## 3. Pruebas

| Prueba | Resultado | Evidencia |
|---|---|---|
| Reproducción contra el código sin corregir | **7 de 7 ataques tuvieron éxito** | `reproduccion-antes.txt` |
| Los mismos 7 ataques después | 7 de 7 bloqueados | incluidos en la batería |
| Batería completa, corrida 1 | 1 898 pasan, **89 fallan** | `pytest-corrida1-fallos.txt` |
| Batería completa, corrida 2 | **1 987 pasan, 0 fallan** (18 min) | `pytest-completo.txt` |
| Migración sobre copia de la base de desarrollo | Las 32 tablas previas idénticas (la 33.ª es el número de versión); 4 tablas nuevas | `migracion-sobre-copia.txt` |
| Flujo con comandos reales sobre esa copia | El saldo cambia solo con la segunda firma; las alteraciones se detectan | `flujo-real-comandos.txt`, `flujo-real-detalle.txt` |
| Navegador, versión corta (H5, H8, H10) | 29 pasan, **1 falla** (animación de Blackjack); sola pasa 2 de 3 | `e2e-corta.txt` |
| Repetición de 14 archivos afectados con el código final | 327 pasan, **1 falla** (privacidad de bots, intermitente) | `pytest-codigo-final.txt` |
| `anchor` y `verify-anchors` con la imagen final | OK | `anclas-codigo-final.txt` |
| Revisión de código y escaneos | ruff, mypy, import-linter, bandit y pip-audit pasan; Semgrep 0 en 229 archivos; Trivy 0 HIGH/CRITICAL en las imágenes nuevas; npm audit y gitleaks sin hallazgos | `calidad-backend.txt`, `scan-resumen.txt` |

Las 89 fallas de la corrida 1 eran de preparación de las pruebas, salvo un ajuste en mi migración:
* faltaban topes para los juegos sintéticos que solo existen en las pruebas;
* las pruebas contables liquidaban reservas sin partida: ahora declaran un atajo explícito, por módulo, y cada asiento
  así queda anotado;
* dos ayudas antiguas reencendían **todos** los disparadores y descolocaban los atajos: ahora restauran el estado previo;
* el disparador de fichas del póker saltaba al cambiar solo la hora: ahora actúa cuando cambian pilas o resultado;
* la lista fija de protecciones se amplió y se comprueba como en producción.

**Cambios en pruebas existentes.** Las de doble aprobación ahora firman en vez de pulsar «Aprobar», con los mismos
escenarios. Las comprobaciones de CSRF y MFA reciente se hacen sobre «rechazar», la decisión que queda en la web. La
autoaprobación se prueba además con dos claves de la misma persona. La prueba de navegador H8 comprueba que la web no
puede aprobar. Ninguna se eliminó. Siguen existiendo atajos en la base **de pruebas** (como el aprobador automático
anterior); las 70 pruebas de R1 y doble aprobación usan las protecciones como en producción, salvo donde apagan una a
propósito para simular una alteración.

Después de la corrida 2 corregí detalles que señalaron las revisiones estáticas (formato, una variable con dos tipos y una
consulta escrita como dos literales). La batería completa **no** se repitió con ese último cambio; sí los 14 archivos de
la tabla.

### Pruebas intermitentes
| Prueba | Observado | ¿Es de R1? |
|---|---|---|
| `test_h12_bots_api.py` · privacidad de los bots | Falla cuando la mesa se cierra pronto y los bots deciden menos de 40 veces. Las comprobaciones de privacidad pasan; ningún rechazo de la base | **No.** Con el código anterior (`76c4b4a`) falló 5 de 12 veces con los mismos mensajes (`repeticiones-bots-antes-de-r1.txt`). Usa cartas al azar real |
| `h8.spec.ts` · animación del reparto de Blackjack | La pantalla ya decía «Tu turno» cuando la prueba buscó «Repartiendo»; 2 de 3 repeticiones pasan | R1 no tocó el código de Blackjack. Depende de tiempos. **No la comparé** ejecutando el código anterior |

Ninguna se modificó. La de bots se retirará con los bots; ambas encajan en R2.

Las dos pruebas intermitentes de la auditoría pasaron en la corrida 2. **Una corrida no demuestra que estén arregladas**; es parte de R2.

## 4. Lo que R1 no impide

| Riesgo que queda | Por qué | Qué lo mitiga |
|---|---|---|
| Un backend comprometido puede **inventar partidas** o declarar un pago falso dentro del tope | La aplicación sigue siendo quien juega y anota el resultado | Tope por ronda, reserva de saldo real y `verify-rounds`, que detecta un pago que no sale de la semilla. Hay una prueba que lo documenta |
| Variante no detectable: generar semillas hasta que una dé el resultado deseado | El backend tiene la clave de cifrado de las semillas | **Nada lo detecta hoy.** Exige separar quién custodia las semillas y decide el resultado; es un cambio de arquitectura |
| Esos topes son altos en Mines (12 523.5×) y Slots (38 800×, cota teórica) | Son el máximo legítimo o una cota sobre él | Slots y Mines se retiran |
| Crear cuentas falsas con su saldo inicial | Registrar cuentas es función de la aplicación | No se pueden transferir créditos entre cuentas; ensuciaría la clasificación |
| El backend puede marcar una solicitud como rechazada o fallida | Esas decisiones siguen en la web | No mueve créditos |
| El dueño del esquema o el superusuario pueden apagar protecciones | Es quien administra la base | Se detecta con los verificadores y las anclas, **cuando se ejecutan** |
| Lo posterior a la última ancla, o borrar las anclas recientes | El ancla protege lo que existía al crearla | Anclar a menudo y copiar anclas y `anchor.pub` fuera del equipo |
| Las dos claves en la misma computadora | Aquí hay un solo equipo | Cada persona con su frase de paso; la independencia depende de que no se compartan |
| Los 90 ajustes y reversiones anteriores no tienen firma | No se alteran datos históricos | Lista cerrada, incluida en las anclas. **No se puede probar que fueran auténticos** |
| Ejecutar verificadores y anclas es manual | Programarlo es parte de administración (R7) | Pendiente |

**Por tanto, R1 no demuestra que un backend totalmente comprometido no pueda crear créditos.** Cierra los dos caminos
que la auditoría demostró, limita el que queda y hace detectable su forma simple.

## 5. Otros pendientes
* Navegador: se ejecutó la **versión corta** que pediste. No hay una corrida completa de navegador después de R1.
* `h1.spec.ts` (R-24), el arranque en volumen nuevo (R-07) y las pruebas intermitentes (R-06) son de R2. En el entorno
  de pruebas esperé a PostgreSQL antes de lanzar el script.
* `verify-h0` no se actualizó ni ejecutó (nombres de red fijos y no conoce el rol nuevo).
* Verificar con `verify-rounds` el código de juegos retirados es R3.
* No se actualizaron los anexos de la auditoría: son la foto de antes de R1.

## 6. Cómo se aplica y cómo se usa

Requiere tu autorización. Pasos: respaldo y restauración comprobada → `provision-treasurer-role.ps1` → recrear
PostgreSQL (nuevo control de acceso y secreto) → migración 0012 → reconstruir backend y frontend → verificadores.
Después, **tú** creas las claves y eliges las frases de paso, en una terminal:

```powershell
docker compose --profile tools run --rm treasury keygen --name tu-alias
```

```powershell
docker compose --profile tools run --rm admin-cli enroll-key --email CORREO_DEL_ADMIN --public-key CLAVE_PUBLICA
```

Aprobar (cada una de las dos personas):

```powershell
docker compose --profile tools run --rm treasury sign --request ID_DE_LA_SOLICITUD --key tu-alias
```

Anclar y comprobar (crea antes la clave con `keygen --name anchor`):

```powershell
docker compose --profile tools run --rm treasury anchor
```

```powershell
docker compose --profile tools run --rm treasury verify-anchors
```

Si pierdes una clave o su frase, se revoca (`revoke-key`) y se registra otra; hacen falta siempre dos administradores con
clave. Las imágenes anteriores quedan con la etiqueta `pre-r1`. **Volver atrás no es solo cambiar de imagen:** hay que
restaurar el respaldo previo, y se perdería lo ocurrido después.

## 7. Incidente: una corrida de pruebas alcanzó el entorno de desarrollo

**Qué pasó.** A las 21:00 UTC encadené en un solo comando mi script de corrección y la selección del proyecto aislado.
El script falló y eso **se saltó la selección**; las pruebas siguientes corrieron contra el proyecto del casino
(14 archivos, con el arreglo a medias). Lo detecté al final, al ver que su PostgreSQL se había reiniciado.

**Efectos** (`incidente-entorno-de-desarrollo.txt`):
| Cambió | Detalle |
|---|---|
| El contenedor de PostgreSQL se recreó | Tomó la configuración nueva: control de acceso y secreto de tesorería |
| Se creó el rol `vc_treasurer` | Puede conectarse; **0 privilegios sobre tablas** de tu base |
| La base de **pruebas** `vogel_casino_test` | Quedó en la versión 0012 con datos de prueba; cada corrida la recrea |
| El buzón de correo de pruebas (Mailpit) | Las pruebas lo vacían: se borraron los correos de prueba que hubiera |
| Contraseña del rol de mantenimiento | Se volvió a fijar con el mismo secreto |

**No cambió:** tu base `vogel_casino` sigue en la versión 0011, sin tablas ni disparadores de R1 y sin cuentas de las
pruebas; `verify-ledger` y `verify-rounds` dan OK. Frente a la huella de la auditoría hay actividad posterior: un inicio
de sesión desde un navegador de escritorio con una cuenta de prueba y dos rondas de Crash (21:05–21:06). Las pruebas de
esa corrida usan otra base y no abren navegador. La comparación por tabla muestra además cambios propios de usar el
casino con él encendido; no los atribuí fila por fila.

**No lo revertí** sin preguntarte. El rol y la configuración son los mismos que necesita aplicar R1.
**Corrección de método:** la selección del entorno aislado debe ir en una línea propia, antes de cualquier otra orden, y
los pasos que escriben deben comprobar en qué proyecto están antes de actuar.

## 8. Aplicación al casino local (2026-11-30)

| Paso | Resultado (`aplicacion/`) |
|---|---|
| Estado previo | Sin partidas abiertas, reservas ni asientos; 0 administradores activos |
| Respaldo con el backend detenido | `backups/vogel-casino-20261130-161658.dump` (`respaldo.txt`) |
| Restauración en base aparte | 17 de 17 comprobaciones; la original no cambió (`restauracion.txt`) |
| Migración 0012 | Las 32 tablas de datos previas idénticas; 4 tablas nuevas; 90 asientos anotados como anteriores (`huella-diferencias.txt`) |
| `verify-guards`, `verify-ledger`, `verify-rounds` | OK |
| Primer punto de control | Creado con 6 340 flujos; `verify-audit` OK |
| Funcionamiento | Página y entrada 200, `ready` 200, 0 errores de arranque, solo `127.0.0.1` |
| Backend | Sin secreto de tesorería ni claves montadas; su intento de crear un administrador fue rechazado y no guardó nada |

No se jugó ninguna partida de comprobación en tu base; las partidas con los candados activos se probaron en el entorno
aislado. **Pendiente de ti:** dos administradores, sus claves, la clave del ancla y la primera ancla.

