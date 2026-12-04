"""CSPRNG y muestreo sin sesgo: pruebas DETERMINISTAS con fuentes guionizadas (solo en tests) y comprobaciones de que la
producción usa el generador del sistema operativo sin búfer ni estado."""

import re
from collections import Counter
from pathlib import Path

import pytest

import app.modules.game_engine.rng as rng_module
from app.modules.game_engine.rng import EntropyExhaustedError, OsEntropy, SecureRng, production_rng
from tests.synthetic_games import ScriptedEntropy, scripted_rng


# ------------------------------------------------------------------------------------------------ sin sesgo (prueba exacta)
@pytest.mark.parametrize("n", [2, 3, 5, 6, 7, 10, 13, 37, 52, 100, 127, 128, 129, 255, 256, 257])
def test_muestreo_por_rechazo_es_exactamente_uniforme(n: int) -> None:
    """Se alimentan TODOS los valores posibles de `bits` bits una sola vez: cada resultado en [0,n) debe aceptarse
    exactamente una vez (misma probabilidad) y el resto, rechazarse. Es una demostración exhaustiva, no estadística."""
    bits = (n - 1).bit_length()
    nbytes = (bits + 7) // 8
    accepted: Counter[int] = Counter()
    rejected = 0
    for v in range(1 << bits):
        # primer intento = v (en nbytes bytes, con bits altos extra que la máscara descarta); segundo intento = 0
        data = v.to_bytes(nbytes, "big") + (0).to_bytes(nbytes, "big")
        src = ScriptedEntropy(data)
        out = SecureRng(src).randbelow(n)
        if len(src.calls) == 1:
            accepted[out] += 1
            assert out == v
        else:
            rejected += 1
            assert v >= n and out == 0
    assert set(accepted) == set(range(n)) and set(accepted.values()) == {1}
    assert rejected == (1 << bits) - n and rejected < n  # p(rechazo) < 1/2 por intento


def test_el_modulo_ingenuo_SI_tiene_sesgo_y_el_rechazo_no() -> None:
    """Contraste: `byte % 200` favorece a los valores 0..55 (aparecen el doble); el muestreo por rechazo, no."""
    naive = Counter(b % 200 for b in range(256))
    assert naive[0] == 2 and naive[55] == 2 and naive[56] == 1 and naive[199] == 1  # sesgo de módulo
    rejection: Counter[int] = Counter()
    for v in range(256):  # todos los bytes posibles
        src = ScriptedEntropy(bytes([v, 0]))
        rejection[SecureRng(src).randbelow(200)] += 1 if len(src.calls) == 1 else 0
    assert set(rejection.values()) == {1} and len(rejection) == 200


def test_bits_altos_se_enmascaran_y_no_sesgan() -> None:
    """Para n=6 (3 bits) el byte 0b11111110 (254) se enmascara a 6 -> rechazo; 0b11111001 (249) -> 1 aceptado."""
    assert scripted_rng(249).randbelow(6) == 1
    src = ScriptedEntropy(bytes([254, 3]))
    assert SecureRng(src).randbelow(6) == 3 and src.calls == [1, 1]


def test_n_igual_a_uno_no_consume_entropia() -> None:
    src = ScriptedEntropy(b"")
    assert SecureRng(src).randbelow(1) == 0 and src.calls == []


def test_fuente_rota_lanza_error_en_lugar_de_ciclar_para_siempre() -> None:
    always_high = ScriptedEntropy(bytes([255]), cycle=True)
    with pytest.raises(EntropyExhaustedError):
        SecureRng(always_high).randbelow(6)  # 255 & 7 = 7 >= 6 siempre
    assert len(always_high.calls) == rng_module.MAX_REJECTIONS


@pytest.mark.parametrize("bad", [0, -1, -100, 1.5, True, "5", None])
def test_argumentos_invalidos(bad: object) -> None:
    with pytest.raises(ValueError, match="entero positivo"):
        production_rng().randbelow(bad)  # type: ignore[arg-type]


def test_rangos_grandes_usan_los_bytes_necesarios() -> None:
    src = ScriptedEntropy(bytes(8))
    assert SecureRng(src).randbelow(2**63) == 0 and src.calls == [8]
    assert scripted_rng(0, 1, width=4).randint(10, 12) == 10  # randint inclusivo: low + randbelow(3)


def test_randint_choice_y_shuffle() -> None:
    assert scripted_rng(2).randint(5, 7) == 7
    with pytest.raises(ValueError, match="vacío"):
        production_rng().randint(3, 2)
    assert scripted_rng(1).choice(["a", "b", "c"]) == "b"
    with pytest.raises(ValueError):
        production_rng().choice([])
    items = [1, 2, 3, 4]
    production_rng().shuffle(items)
    assert sorted(items) == [1, 2, 3, 4]


def test_fisher_yates_con_guion_es_la_permutacion_esperada() -> None:
    # i=3 -> j=randbelow(4); i=2 -> randbelow(3); i=1 -> randbelow(2). Guion: j=0, j=0, j=1
    items = ["a", "b", "c", "d"]
    SecureRng(ScriptedEntropy(bytes([0, 0, 1]))).shuffle(items)
    # i=3,j=0: swap(d,a) -> d b c a ; i=2,j=0: swap(c,d) -> c b d a ; i=1,j=1: sin cambio
    assert items == ["c", "b", "d", "a"]


def test_indice_ponderado_exacto_con_pesos_enteros() -> None:
    weights = [1, 2, 3]  # total 6: tickets 0 -> 0 ; 1,2 -> 1 ; 3,4,5 -> 2
    got = [SecureRng(ScriptedEntropy(bytes([t]))).weighted_index(weights) for t in range(6)]
    assert got == [0, 1, 1, 2, 2, 2]
    assert production_rng().weighted_index([0, 0, 7]) == 2  # un peso 0 nunca sale


@pytest.mark.parametrize("bad", [[], [0, 0], [-1, 2], [1.5, 1], [True, 1]])
def test_pesos_invalidos(bad: list) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValueError):
        production_rng().weighted_index(bad)


# ------------------------------------------------------------------------------------------------ producción
def test_el_generador_de_produccion_usa_el_sistema_operativo_sin_bufer(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = production_rng()
    assert isinstance(rng.source, OsEntropy) and rng.source.name == "os.urandom"
    calls: list[int] = []
    real = rng_module.os.urandom

    def spy(n: int) -> bytes:
        calls.append(n)
        return real(n)

    monkeypatch.setattr(rng_module.os, "urandom", spy)
    for _ in range(50):
        rng.randbelow(1000)
    assert len(calls) >= 50 and set(calls) == {2}  # una petición al SO por intento; nunca se piden bytes por adelantado


def test_dos_generadores_de_produccion_no_comparten_estado() -> None:
    a = [production_rng().randbelow(2**32) for _ in range(20)]
    b = [production_rng().randbelow(2**32) for _ in range(20)]
    assert a != b and len(set(a)) == 20  # (colisión de 20 valores de 32 bits: probabilidad ~ 5e-8)


def test_os_entropy_valida_el_tamano() -> None:
    with pytest.raises(ValueError):
        OsEntropy().read(0)
    assert len(OsEntropy().read(16)) == 16


# ------------------------------------------------------------------------------------------------ estático: sin random / sin semillas
ENGINE = Path(rng_module.__file__).resolve().parent
APP = ENGINE.parents[1]


def _sources(root: Path) -> dict[str, str]:
    return {str(p.relative_to(APP)): p.read_text(encoding="utf-8") for p in root.rglob("*.py")}


def test_el_motor_y_los_juegos_no_usan_random_ni_semillas_predecibles() -> None:
    forbidden = [
        r"^\s*import random\b", r"^\s*from random\b", r"\brandom\.seed\b", r"\bgetrandbits\b", r"Math\.random",
        r"\btime\.time\(", r"\btime\.monotonic\(", r"\bdatetime\.now\(", r"\bhash\(", r"\buuid\.uuid1\(",
    ]  # fmt: skip
    offenders = []
    for root in (ENGINE, APP / "modules" / "games"):
        for name, src in _sources(root).items():
            code = "\n".join(line for line in src.splitlines() if not line.strip().startswith(("#", '"""')))
            for pat in forbidden:
                if re.search(pat, code, re.M):
                    offenders.append((name, pat))
    assert offenders == [], offenders


def test_ninguna_fuente_guionizada_existe_en_la_aplicacion() -> None:
    for name, src in _sources(APP).items():
        assert "ScriptedEntropy" not in src and "Scripted" not in src, name
    assert not hasattr(rng_module, "ScriptedEntropy")


def test_el_codigo_de_produccion_solo_construye_rng_con_production_rng() -> None:
    """`SecureRng(` solo se instancia dentro de rng.py (production_rng) y de las pruebas."""
    offenders = [
        n for n, s in _sources(APP).items() if re.search(r"\bSecureRng\(", s) and not n.endswith("game_engine/rng.py")
    ]
    assert offenders == []
