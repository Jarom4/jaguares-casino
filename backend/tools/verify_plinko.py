"""Verificador INDEPENDIENTE de una bola de Plinko de VOGEL CASINO (D-06). Solo biblioteca estándar: no importa nada de la
aplicación; tiene su propia copia de las tablas publicadas (versión 1.0.0).

Uso:  python backend/tools/verify_plinko.py prueba.json
donde `prueba.json` es GET /api/v1/games/fairness/rounds/{id} de un lanzamiento, después de revelar la semilla.

Comprueba: SHA-256(semilla) == compromiso, cada decisión izquierda/derecha sale de la semilla y el número de ronda, la
casilla es la suma de las derechas y el pago es el de la tabla. Un compromiso demuestra que la semilla no cambió después
de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys

# Mitad izquierda + centro de cada tabla (en décimas); la tabla completa es simétrica.
HALF = {
    "8:bajo": [56, 28, 13, 8, 5],
    "8:medio": [130, 38, 14, 6, 3],
    "8:alto": [289, 47, 11, 4, 2],
    "12:bajo": [102, 54, 31, 19, 11, 7, 5],
    "12:medio": [359, 127, 49, 20, 10, 5, 4],
    "12:alto": [1596, 276, 67, 19, 7, 3, 2],
    "16:bajo": [168, 103, 59, 36, 23, 14, 10, 7, 5],
    "16:medio": [1118, 431, 162, 68, 29, 15, 8, 5, 3],
    "16:alto": [8949, 1701, 381, 94, 30, 11, 5, 3, 2],
}


def table(rows: int, risk: str) -> list[int]:
    half = HALF[f"{rows}:{risk}"]
    return half + half[-2::-1]


def bits(seed: bytes, nonce: int, count: int) -> list[int]:
    """Cada decisión toma 1 byte del flujo y usa su bit menos significativo (2 valores: nunca hay rechazo)."""
    out: list[int] = []
    block = 0
    buf = b""
    while len(out) < count:
        if not buf:
            msg = b"vogel-rng-v1" + nonce.to_bytes(8, "big") + block.to_bytes(8, "big")
            buf = hmac.new(seed, msg, hashlib.sha256).digest()
            block += 1
        out.append(buf[0] % 2)
        buf = buf[1:]
    return out


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "plinko" or proof.get("paytable_version") != "1.0.0":
        return ["la prueba no es de Plinko 1.0.0"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        rows, risk = int(proof["params"]["rows"]), str(proof["params"]["risk"])
        path = [int(x) for x in proof["result"]["path"]]
        bet, payout = int(proof["bet"]), int(proof["payout"])
        pays = table(rows, risk)
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    mine = bits(seed, nonce, rows)
    problems: list[str] = []
    if trace != [[2, b] for b in mine]:
        problems.append("FALLO: las extracciones registradas no se reproducen con la semilla y el numero de ronda")
    if path != mine:
        problems.append("FALLO: el recorrido de la bola no coincide con la reconstruccion independiente")
    if bet % 10 or bet * pays[sum(mine)] != payout * 10:
        problems.append("FALLO: el pago no coincide con la reconstruccion independiente")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        proof = json.load(fh)
    problems = verify(proof)
    if problems:
        for p in problems:
            print(p)
        return 1
    print(f"VERIFICADO: casilla {sum(proof['result']['path'])}, pago {proof['payout']} sobre {proof['bet']} apostados.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
