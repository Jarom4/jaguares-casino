"""D-06 · compromiso criptográfico: flujo determinista, reproducción y verificador independiente (sin base de datos)."""

import hashlib
import hmac
import importlib.util
import re
from collections import Counter
from pathlib import Path

import pytest

import app.modules.game_engine.fairness as fairness
from app.modules.game_engine.fairness import (
    SCHEME,
    SeededEntropy,
    TracedRng,
    commitment_of,
    new_seed,
    replay_trace,
    verify_proof,
)
from app.modules.game_engine.rng import OsEntropy, SecureRng, production_rng
from tests.stats import ALPHA, chi2_gof, chi2_independence

SEED = bytes(range(32))


def reference_block(seed: bytes, nonce: int, counter: int) -> bytes:
    """Cálculo INDEPENDIENTE de la especificación (sin usar el código de la aplicación)."""
    return hmac.new(
        seed, b"vogel-rng-v1" + nonce.to_bytes(8, "big") + counter.to_bytes(8, "big"), hashlib.sha256
    ).digest()


# ------------------------------------------------------------------------------------------------ especificación
def test_el_flujo_coincide_con_la_especificacion_publicada() -> None:
    s = SeededEntropy(SEED, 5)
    assert s.read(32) == reference_block(SEED, 5, 0)
    assert s.read(32) == reference_block(SEED, 5, 1)
    assert SCHEME == "vogel-rng-v1"


def test_leer_por_trozos_da_los_mismos_bytes() -> None:
    whole = SeededEntropy(SEED, 9).read(100)
    parts = SeededEntropy(SEED, 9)
    assert b"".join(parts.read(n) for n in (1, 7, 33, 2, 57)) == whole
    assert (
        whole
        == (
            reference_block(SEED, 9, 0)
            + reference_block(SEED, 9, 1)
            + reference_block(SEED, 9, 2)
            + reference_block(SEED, 9, 3)
        )[:100]
    )


def test_cada_ronda_y_cada_semilla_dan_flujos_distintos() -> None:
    a = SeededEntropy(SEED, 0).read(64)
    assert a != SeededEntropy(SEED, 1).read(64)
    assert a != SeededEntropy(bytes(32), 0).read(64)
    assert a == SeededEntropy(SEED, 0).read(64)  # determinista para la misma pareja


def test_compromiso_es_sha256_de_la_semilla() -> None:
    assert commitment_of(SEED) == hashlib.sha256(SEED).digest()
    assert commitment_of(SEED) != commitment_of(bytes(32))
    for bad in (b"", bytes(31), bytes(33)):
        with pytest.raises(ValueError):
            commitment_of(bad)


def test_la_semilla_sale_del_cspring_del_sistema_y_no_se_repite() -> None:
    seeds = {new_seed(OsEntropy()) for _ in range(200)}
    assert len(seeds) == 200 and all(len(s) == 32 for s in seeds)
    with pytest.raises(ValueError):
        new_seed(type("Short", (), {"read": lambda self, n: b"x"})())


@pytest.mark.parametrize("nonce", [-1, 2**63, True, 1.5, "1"])
def test_nonce_invalido(nonce: object) -> None:
    with pytest.raises(ValueError):
        SeededEntropy(SEED, nonce)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------------------------ reproducción
def draw_some(seed: bytes, nonce: int) -> TracedRng:
    rng = TracedRng(SeededEntropy(seed, nonce))
    rng.randbelow(6)
    rng.randint(1, 100)
    rng.weighted_index([55, 20, 20, 5])
    items = list(range(5))
    rng.shuffle(items)
    rng.randbelow(1)  # n=1 se anota y no consume bytes
    return rng


def test_el_rng_con_traza_se_comporta_como_el_rng_normal() -> None:
    traced = TracedRng(SeededEntropy(SEED, 3))
    plain = SecureRng(SeededEntropy(SEED, 3))
    assert [traced.randbelow(n) for n in (6, 100, 37, 2, 1000)] == [plain.randbelow(n) for n in (6, 100, 37, 2, 1000)]
    assert len(traced.trace) == 5


def test_la_traza_se_reproduce_con_semilla_y_nonce_correctos_y_falla_si_algo_cambia() -> None:
    rng = draw_some(SEED, 11)
    trace = [list(t) for t in rng.trace]
    assert replay_trace(SEED, 11, trace)
    assert not replay_trace(SEED, 12, trace)  # otra ronda
    assert not replay_trace(bytes(32), 11, trace)  # otra semilla
    tampered = [list(t) for t in trace]
    tampered[0][1] = (tampered[0][1] + 1) % tampered[0][0]
    assert not replay_trace(SEED, 11, tampered)
    assert not replay_trace(SEED, 11, [[6, 9]])  # valor fuera de rango
    assert not replay_trace(SEED, 11, [[0, 0]])


def proof_for(seed: bytes, nonce: int) -> dict:  # type: ignore[type-arg]
    rng = draw_some(seed, nonce)
    return {
        "scheme": SCHEME, "status": "revealed", "seed": seed.hex(), "commitment": commitment_of(seed).hex(),
        "nonce": nonce, "rng_trace": [list(t) for t in rng.trace],
    }  # fmt: skip


def test_verificador_de_la_aplicacion() -> None:
    p = proof_for(SEED, 4)
    assert verify_proof(p) == []
    assert verify_proof({**p, "seed": bytes(32).hex()})  # semilla distinta del compromiso
    assert verify_proof({**p, "commitment": bytes(32).hex()})
    assert verify_proof({**p, "nonce": 5})
    assert verify_proof({**p, "scheme": "otro"})
    bad = [list(t) for t in p["rng_trace"]]
    bad[1][1] = (bad[1][1] + 1) % bad[1][0]
    assert verify_proof({**p, "rng_trace": bad})
    assert verify_proof({"seed": "zz"})


def load_standalone():  # type: ignore[no-untyped-def]
    path = Path(__file__).resolve().parents[2] / "tools" / "verify_fairness.py"
    spec = importlib.util.spec_from_file_location("verify_fairness", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_el_verificador_independiente_coincide_con_la_aplicacion() -> None:
    tool = load_standalone()
    text = Path(tool.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+app\b", text, re.M)  # no importa nada del proyecto
    for nonce in (0, 1, 7, 12345):
        p = proof_for(SEED, nonce)
        assert tool.verify(p) == []
        assert verify_proof(p) == []
    p = proof_for(SEED, 2)
    assert tool.verify({**p, "seed": bytes(32).hex()})
    bad = [list(t) for t in p["rng_trace"]]
    bad[0][1] = (bad[0][1] + 1) % bad[0][0]
    assert tool.verify({**p, "rng_trace": bad})
    assert tool.verify({**p, "status": "committed", "seed": None})  # sin revelar: no verifica


def test_script_de_linea_de_comandos(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    path = Path(__file__).resolve().parents[2] / "tools" / "verify_fairness.py"
    good = tmp_path / "ok.json"
    good.write_text(json.dumps(proof_for(SEED, 3)), encoding="utf-8")
    run = subprocess.run([sys.executable, str(path), str(good)], capture_output=True, text=True, check=False)  # noqa: S603
    assert run.returncode == 0 and "VERIFICADA" in run.stdout
    broken = tmp_path / "bad.json"
    broken.write_text(json.dumps({**proof_for(SEED, 3), "nonce": 4}), encoding="utf-8")
    run = subprocess.run([sys.executable, str(path), str(broken)], capture_output=True, text=True, check=False)  # noqa: S603
    assert run.returncode == 1 and "FALLO" in run.stdout


# ------------------------------------------------------------------------------------------------ estadística del flujo
def test_el_flujo_con_semilla_es_uniforme_e_independiente_entre_rondas() -> None:
    """H0: los valores sorteados con (semilla, nonce = 0..N-1) son uniformes e independientes entre rondas consecutivas.
    Alfa = 1e-9, N = 1.2e5 sorteos; potencia comprobada en test_game_statistics.py con mutaciones."""
    seed = new_seed(OsEntropy())
    n_rounds = 120_000
    xs = [SecureRng(SeededEntropy(seed, i)).randbelow(6) for i in range(n_rounds)]
    _s, _d, p = chi2_gof(Counter(xs), {k: 1 / 6 for k in range(6)}, n_rounds)  # type: ignore[arg-type]
    assert p > ALPHA, p
    table = [[0] * 6 for _ in range(6)]
    for a, b in zip(xs, xs[1:], strict=False):
        table[a][b] += 1
    assert chi2_independence(table)[2] > ALPHA


# ------------------------------------------------------------------------------------------------ aislamiento
def test_el_csprng_original_no_depende_del_modulo_de_equidad_y_este_no_usa_random() -> None:
    import app.modules.game_engine.rng as rng_module

    rng_src = Path(rng_module.__file__).read_text(encoding="utf-8")
    fair_src = Path(fairness.__file__).read_text(encoding="utf-8")
    assert "fairness" not in rng_src  # el CSPRNG de H3 no se modificó para esto
    assert not re.search(
        r"^\s*(import random|from random)\b|Math\.random|getrandbits|time\.time\(|datetime\.now\(", fair_src, re.M
    )
    assert isinstance(production_rng().source, OsEntropy)
