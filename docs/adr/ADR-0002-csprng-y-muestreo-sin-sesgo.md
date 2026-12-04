# ADR-0002 · CSPRNG del motor y conversión de entropía a enteros sin sesgo

- **Estado:** **IMPLEMENTADA y PROBADA en H3** (`backend/app/modules/game_engine/rng.py`; pruebas en `tests/unit/test_rng.py` y `test_game_statistics.py`).
- **Relación con las decisiones del propietario:** no modifica D-01 a D-20. Cumple la regla de H3 «CSPRNG solo en el servidor, sin semillas del cliente».
- **Documentos relacionados:** `19-h3-resultados.md` (§10 y §11), `06-juegos-y-economia.md`.

## 1. Contexto
Todo resultado de juego con créditos debe salir de una fuente criptográficamente segura y convertirse a un entero en un rango arbitrario **sin sesgo**. Errores típicos: usar `random` (Mersenne Twister, predecible tras ~624 salidas), sembrar con la hora o el id de usuario, reducir con `% n` (sesgo de módulo), o guardar el estado interno del generador (permite reproducir y predecir el futuro).

## 2. Decisión
1. **Fuente única:** `os.urandom` (getrandom / BCryptGenRandom del sistema operativo) detrás de la interfaz mínima `EntropySource.read(n)`. **Sin búfer, sin caché, sin semilla, sin estado propio**: cada intento pide al sistema operativo exactamente los bytes que necesita.
2. **Conversión por rechazo con máscara** (`SecureRng.randbelow(n)`): se calculan los bits `k = bit_length(n-1)`; se leen `ceil(k/8)` bytes; se aplica la máscara `2^k - 1` y, si el valor es `>= n`, **se descarta y se repite**. Cada valor de `[0, n)` aparece con **exactamente** la misma probabilidad; la probabilidad de rechazo por intento es `< 1/2`. Tope de seguridad de 1000 rechazos → `EntropyExhaustedError` (una fuente rota falla de forma visible, no cicla).
3. **Operaciones derivadas** (todas sobre `randbelow`): `randint` inclusivo, `choice`, `shuffle` (Fisher–Yates desde el final, **uniforme sobre todas las permutaciones**), `weighted_index` con **pesos enteros** (se sortea un «boleto» en `[0, suma)`; sin flotantes).
4. **Aislamiento:** `production_rng()` es la única construcción de producción; una prueba estática verifica que `SecureRng(` no se instancia en otro módulo de `app/`, que no existe `ScriptedEntropy` en `app/` y que ni el motor ni `modules/games` usan `random`, `getrandbits`, `time.time`, `datetime.now`, `hash()` ni `uuid1`. Import-linter mantiene `rng`, `contract`, `analysis` y `registry` **puros** (sin base de datos, billetera ni API).
5. **Pruebas deterministas sin debilitar producción:** las fuentes guionizadas (`ScriptedEntropy`) viven **solo en `tests/`**; el motor las acepta únicamente porque `Engine(rng=...)` recibe el generador por inyección, y `get_engine()` (producción) construye siempre `production_rng()`.
6. **Nada del generador se persiste ni se expone:** la ronda guarda el **resultado** (público tras liquidar) y una huella de integridad, nunca bytes de entropía, semillas ni estados (hay una prueba que lo comprueba en el esquema y en los datos).

## 3. Alternativas descartadas
| Alternativa | Motivo |
|---|---|
| `random.SystemRandom` | Equivalente a `os.urandom`, pero su `randrange` no deja documentar ni probar la conversión; se prefiere código propio **mínimo y exhaustivamente probado**. |
| `secrets.randbelow` | Correcto, pero no permite inyectar una fuente guionizada para pruebas deterministas sin parchear módulos globales. |
| `% n` o `float * n` | Sesgo de módulo / de precisión. Prohibido; hay una prueba que lo demuestra y otra estadística que lo detecta. |
| DRBG propio con semilla del SO | Introduce estado interno que habría que proteger; el volumen de H3 no lo necesita. |
| Semilla del cliente / commit-reveal (D-06) | El prompt de H3 **prohíbe** semillas del cliente. D-06 queda **diferida** (ver §5). |

## 4. Demostración y evidencia
- **Exhaustiva (no estadística):** para 16 valores de `n` (2…257) se alimentan **todos** los valores posibles de `k` bits: cada resultado de `[0, n)` se acepta exactamente una vez y se rechazan exactamente `2^k - n` (`test_muestreo_por_rechazo_es_exactamente_uniforme`).
- **Contraste:** `byte % 200` favorece a 0..55 (doble frecuencia), el rechazo no (`test_el_modulo_ingenuo_SI_tiene_sesgo_y_el_rechazo_no`); además una prueba estadística de **potencia** exige que el sesgo de módulo sea detectado (p < 1e-9).
- **Estadística:** chi-cuadrado de uniformidad (7 rangos), independencia serial 6×6, 24 permutaciones, bits individuales, pesos, RTP empírico con prueba z; alfa = 1e-9, muestras de 2·10⁵ a 4·10⁵.

## 5. Consecuencias y límites
- La aleatoriedad depende del sistema operativo del contenedor (el kernel del host); si el SO no tuviera entropía, `os.urandom` bloquearía o fallaría y la ronda se rechazaría (nunca se degrada a algo predecible).
- **Verificabilidad para el jugador (D-06, commit-reveal)** queda **diferida**: exige una semilla aportada por el cliente, prohibida en H3. Mitigación actual: cada ronda queda **reconstruible por el operador** (huella + versión exacta de reglas), no por el jugador. Decisión pendiente para el propietario antes de H4.
- Una prueba estadística **no prueba** corrección; solo no encuentra desviaciones detectables. La corrección de la conversión se apoya en la demostración exhaustiva.
