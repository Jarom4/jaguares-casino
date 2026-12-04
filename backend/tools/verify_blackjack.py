"""Verificador INDEPENDIENTE de una partida de Blackjack de VOGEL CASINO (D-06). Solo biblioteca estándar: no importa nada
de la aplicación. Reimplementa por su cuenta (1) el flujo aleatorio de la semilla comprometida, (2) el barajado
Fisher–Yates con muestreo por rechazo, y (3) las reglas de la variante de la prueba — `bj6_s17`
(se divide el mismo rango) o `bj6_s17_value_split` (se divide el mismo valor) — y compara con lo que el servidor guardó.

Uso:
    python backend/tools/verify_blackjack.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/games/fairness/rounds/{id}  de una partida TERMINADA, después de revelar
la semilla (POST /api/v1/games/fairness/rotate). Comprueba, en este orden:
  1. SHA-256(semilla) == compromiso publicado antes de la partida.
  2. Que las 311 extracciones del barajado registradas se reproducen con la semilla y el número de ronda.
  3. Que la baraja resultante, con las decisiones del jugador, reparte exactamente las cartas que el servidor mostró y que
     las manos, el crupier, el total apostado y los pagos (3:2, 1:1, empate, dobles, divisiones) son los calculados.

Un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys

LABEL = b"vogel-rng-v1"
SHOE = 312
RANKS = "A23456789TJQK"
SUITS = "CDHS"
VARIANTS = ("bj6_s17", "bj6_s17_value_split")


# ---------------------------------------------------------------------------------------------- flujo y barajado
class Stream:
    def __init__(self, seed: bytes, nonce: int) -> None:
        self.seed, self.prefix, self.counter, self.buf = seed, LABEL + nonce.to_bytes(8, "big"), 0, b""

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            self.buf += hmac.new(self.seed, self.prefix + self.counter.to_bytes(8, "big"), hashlib.sha256).digest()
            self.counter += 1
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def randbelow(stream: Stream, n: int) -> int:
    if n == 1:
        return 0
    bits = (n - 1).bit_length()
    nbytes, mask = (bits + 7) // 8, (1 << bits) - 1
    for _ in range(1000):
        value = int.from_bytes(stream.read(nbytes), "big") & mask
        if value < n:
            return value
    raise RuntimeError("flujo sin valor valido")


def shuffled_shoe(seed: bytes, nonce: int) -> tuple[list[int], list[list[int]]]:
    """Baraja de 312 cartas (6 x 0..51) con Fisher–Yates desde el final; devuelve también la traza (n, valor)."""
    stream = Stream(seed, nonce)
    shoe = [c % 52 for c in range(SHOE)]
    trace: list[list[int]] = []
    for i in range(len(shoe) - 1, 0, -1):
        j = randbelow(stream, i + 1)
        trace.append([i + 1, j])
        shoe[i], shoe[j] = shoe[j], shoe[i]
    return shoe, trace


# ---------------------------------------------------------------------------------------------- reglas (reimplementación)
def code(card: int) -> str:
    return RANKS[card % 13] + SUITS[card // 13]


def pts(card: int) -> int:
    return min(card % 13 + 1, 10)


def value(cards: list[int]) -> tuple[int, bool]:
    total = sum(pts(c) for c in cards)
    has_ace = any(c % 13 == 0 for c in cards)
    return (total + 10, True) if has_ace and total + 10 <= 21 else (total, False)


class Round:
    """Una mano de Blackjack bj6_s17 reimplementada desde cero (independiente de la aplicación). `draw` entrega la
    siguiente carta (de una baraja barajada o de un muestreo sin reemplazo en las simulaciones)."""

    def __init__(self, draw, bet: int, variant: str = "bj6_s17") -> None:  # type: ignore[no-untyped-def]
        if bet <= 0 or bet % 2:
            raise ValueError("apuesta invalida")
        if variant not in VARIANTS:
            raise ValueError("variante desconocida")
        self.variant = variant
        self._draw, self.bet, self.dealt, self.acts, self.extra = draw, bet, 0, [], 0
        first, self.up, second, hole = self.draw(), self.draw(), self.draw(), self.draw()
        self.hands = [{"c": [first, second], "dbl": False, "spl": False, "ace": False, "done": False, "nat": False}]
        self.dealer = [self.up, hole]
        peek = pts(self.up) == 10 or self.up % 13 == 0
        self.dealer_bj = peek and value(self.dealer)[0] == 21
        self.hands[0]["nat"] = value(self.hands[0]["c"])[0] == 21
        self.live = 0
        self.over = self.dealer_bj or self.hands[0]["nat"]
        if self.over:
            self.hands[0]["done"] = True

    def draw(self) -> int:
        self.dealt += 1
        return self._draw()

    def legal(self) -> list[str]:
        if self.over:
            return []
        h = self.hands[self.live]
        out = ["HIT", "STAND"]
        if len(h["c"]) == 2 and not h["ace"]:
            out.append("DOUBLE")
            first, second = h["c"]
            pair = pts(first) == pts(second) if self.variant.endswith("value_split") else first % 13 == second % 13
            if pair and len(self.hands) < 4:
                out.append("SPLIT")
        return out

    def apply(self, act: str) -> None:
        if act not in self.legal():
            raise ValueError("accion no permitida")
        h = self.hands[self.live]
        if act == "HIT":
            h["c"].append(self.draw())
            if value(h["c"])[0] >= 21:
                h["done"] = True
        elif act == "STAND":
            h["done"] = True
        elif act == "DOUBLE":
            self.extra += self.bet
            h["dbl"] = True
            h["c"].append(self.draw())
            h["done"] = True
        else:
            self.extra += self.bet
            aces = h["c"][0] % 13 == 0
            a = {"c": [h["c"][0], self.draw()], "dbl": False, "spl": True, "ace": aces, "done": False, "nat": False}
            b = {"c": [h["c"][1], self.draw()], "dbl": False, "spl": True, "ace": aces, "done": False, "nat": False}
            for x in (a, b):
                if aces or value(x["c"])[0] >= 21:
                    x["done"] = True
            self.hands[self.live : self.live + 1] = [a, b]
        self.acts.append(act)
        self.live = 0
        while self.live < len(self.hands) and self.hands[self.live]["done"]:
            self.live += 1
        if self.live >= len(self.hands):
            self.over = True

    def result(self) -> dict:
        if not self.over:
            raise ValueError("la partida no ha terminado")
        hands, dealer, bet = self.hands, self.dealer, self.bet
        some_alive = any(value(h["c"])[0] <= 21 for h in hands)
        if some_alive and not self.dealer_bj and not (len(hands) == 1 and hands[0]["nat"]):
            while value(dealer)[0] < 17:
                dealer.append(self.draw())
        d_total = value(dealer)[0]
        out_hands, total_payout, wagered = [], 0, 0
        for h in hands:
            stake = bet * (2 if h["dbl"] else 1)
            wagered += stake
            total, soft = value(h["c"])
            if h["nat"]:
                outcome, pay = ("push", stake) if self.dealer_bj else ("blackjack", stake * 5 // 2)
            elif self.dealer_bj:
                outcome, pay = "lose", 0
            elif total > 21:
                outcome, pay = "bust", 0
            elif d_total > 21 or total > d_total:
                outcome, pay = "win", 2 * stake
            elif total == d_total:
                outcome, pay = "push", stake
            else:
                outcome, pay = "lose", 0
            total_payout += pay
            out_hands.append(
                {"cards": [code(c) for c in h["c"]], "total": total, "soft": soft, "stake": stake, "doubled": h["dbl"],
                 "from_split": h["spl"], "outcome": outcome, "payout": pay, "natural": h["nat"]}
            )  # fmt: skip
        dt, ds = value(dealer)
        return {
            "variant": self.variant, "bet": bet, "actions": list(self.acts), "hands": out_hands,
            "dealer": {"cards": [code(c) for c in dealer], "total": dt, "soft": ds, "blackjack": self.dealer_bj},
            "wagered": wagered, "payout": total_payout, "cards_dealt": self.dealt,
        }  # fmt: skip


def play(shoe: list[int], bet: int, actions: list[str], variant: str = "bj6_s17") -> dict:
    """Reparte de `shoe` en orden y aplica las acciones con las reglas de `variant`; devuelve la transcripción."""
    it = iter(shoe)
    rnd = Round(lambda: next(it), bet, variant)
    for act in actions:
        rnd.apply(act)
    return rnd.result()


# ---------------------------------------------------------------------------------------------- verificación
def verify(proof: dict) -> list[str]:
    problems: list[str] = []
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "blackjack":
        return ["la prueba no es de una partida de Blackjack"]
    variant = proof.get("variant_id")
    if variant not in VARIANTS:
        return ["variante de Blackjack desconocida en la prueba"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        actions = list(proof["actions"] or [])
        result = proof["result"]
        bet = int(proof["bet"])
    except (KeyError, ValueError, TypeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    shoe, mine = shuffled_shoe(seed, nonce)
    if mine != trace:
        problems.append("FALLO: el barajado registrado NO se reproduce con la semilla y el numero de ronda")
    try:
        again = play(shoe, bet, actions, variant)
    except ValueError as exc:
        return [*problems, f"FALLO: las decisiones guardadas no son una partida valida ({exc})"]
    for key in ("variant", "bet", "actions", "hands", "dealer", "wagered", "payout", "cards_dealt"):
        if again.get(key) != result.get(key):
            problems.append(f"FALLO: '{key}' no coincide con la reconstruccion independiente")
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
    r = proof["result"]
    print(f"VERIFICADA ({proof['variant_id']}): barajado reproducido ({len(proof['rng_trace'])} extracciones), {len(r['actions'])} decisiones, "
          f"{len(r['hands'])} mano(s), pago {r['payout']} sobre {r['wagered']} apostados.")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
