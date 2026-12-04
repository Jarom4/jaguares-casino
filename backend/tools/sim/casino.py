"""Simulación y verificación de los juegos contra la casa. Usa el CÓDIGO REAL de cada juego (las mismas funciones que el
motor llama al jugar) y lo contrasta con los verificadores independientes de `tools/verify_*.py`."""

from collections import Counter
from fractions import Fraction
from itertools import product
from math import sqrt
from typing import Any

from app.modules.game_engine.analysis import analyze
from app.modules.games.baccarat import game as bac
from app.modules.games.blackjack import game as bjg
from app.modules.games.blackjack import rules as bjr
from app.modules.games.casino_holdem import game as chg
from app.modules.games.crash import game as cr
from app.modules.games.dice import game as dg
from app.modules.games.poker.evaluator import best, card_from_code
from app.modules.games.roulette import game as rg
from tools import (
    baccarat_math,
    blackjack_math,
    verify_baccarat,
    verify_blackjack,
    verify_casino_holdem,
    verify_crash,
    verify_roulette,
)
from tools.sim.core import Budget, Report, Running, sim_rng

CHECK_EVERY = 256  # cada cuántas rondas se mira el tope de tiempo


def _loop(report: Report, rounds: int, budget: Budget):  # type: ignore[no-untyped-def]
    for i in range(rounds):
        if i % CHECK_EVERY == 0 and budget.spent():
            report.truncated = True
            return
        report.rounds += 1
        yield i


# ================================================================================================ DADOS
def dice_selections() -> list[dict[str, Any]]:
    out = []
    candidates = [{"mode": m, "value": v} for m in ("exact", "over", "under") for v in range(2, 13)]
    candidates += [{"mode": "range", "low": a, "high": b} for a in range(2, 13) for b in range(a + 1, 13)]
    for raw in candidates:
        try:
            dg.DiceParams(**raw)
        except ValueError:
            continue
        out.append(raw)
    return out


def _dice_wins(raw: dict[str, Any], total: int) -> bool:
    """Regla reescrita aquí (independiente de `DiceParams.sums`)."""
    if raw["mode"] == "exact":
        return total == raw["value"]
    if raw["mode"] == "over":
        return total > raw["value"]
    if raw["mode"] == "under":
        return total < raw["value"]
    return raw["low"] <= total <= raw["high"]


def dice(report: Report, rounds: int, budget: Budget) -> None:
    game = dg.DiceGame()
    pairs = list(product(range(1, 7), repeat=2))
    selections = dice_selections()
    wrong, rtps = 0, []
    for raw in selections:
        params = game.parse_params(raw)
        wins = sum(_dice_wins(raw, a + b) for a, b in pairs)
        pay = 100 * (3492 // wins) // 100
        independent = Fraction(wins * pay, 36 * 100)
        exact = analyze(game, params, 100)
        wrong += exact.rtp != independent or exact.p_win != Fraction(wins, 36)
        rtps.append(exact.rtp)
    report.check(
        "exacta",
        "las 36 combinaciones reproducen probabilidad y RTP de TODAS las selecciones",
        wrong == 0,
        f"{len(selections)} selecciones, {wrong} diferencias",
    )
    report.metrics["exact"] = {
        "selections": len(selections),
        "rtp_min_percent_bet_100": float(min(rtps)) * 100,
        "rtp_max_percent_bet_100": float(max(rtps)) * 100,
    }
    rng, pick = sim_rng(report.seed, "dice"), sim_rng(report.seed, "dice", "bets")
    sums: Counter[int] = Counter()
    observed = Running()
    expected = variance = 0.0
    mismatches = 0
    for _ in _loop(report, rounds, budget):
        raw = selections[pick.randbelow(len(selections))]
        bet = 100 + pick.randbelow(4901)
        params = game.parse_params(raw)
        result = game.draw(params, rng)
        paid = game.payout(bet, params, game.evaluate(params, result))
        a, b = result["dice"]
        wins = sum(_dice_wins(raw, x + y) for x, y in pairs)
        mine = bet * (3492 // wins) // 100 if _dice_wins(raw, a + b) else 0
        mismatches += paid != mine
        sums[a + b] += 1
        observed.add(paid / bet)
        win_pay = (bet * (3492 // wins) // 100) / bet
        expected += wins / 36 * win_pay
        variance += wins / 36 * win_pay**2 - (wins / 36 * win_pay) ** 2
    n = max(1, observed.n)
    report.integrity("pago de cada ronda = regla independiente", observed.n, mismatches)
    report.distribution("suma de los dos dados", sums, {s: (6 - abs(s - 7)) / 36 for s in range(2, 13)})
    report.rtp("selecciones y apuestas al azar", observed, expected / n, sqrt(variance / n))


# ================================================================================================ RULETA
def roulette(report: Report, rounds: int, budget: Budget) -> None:
    game = rg.RouletteGame()
    independent = verify_roulette.table()
    mine = {k: set(v[1]) for k, v in rg.SELECTIONS.items()}
    report.check(
        "exacta",
        "las selecciones y sus números coinciden con la mesa independiente",
        mine == independent,
        f"{len(mine)} selecciones",
    )
    bad = 0
    for key in rg.SELECTIONS:
        total = sum(rg.selection_return(key, 100, n) for n in range(37))
        bad += Fraction(total, 37 * 100) != Fraction(36, 37)
        bad += any(
            rg.selection_return(key, 100, n) != verify_roulette.gross({key: 100}, n, independent) for n in range(37)
        )
    report.check(
        "exacta",
        "cada selección: RTP = 36/37 y pago correcto en los 37 números",
        bad == 0,
        f"{len(rg.SELECTIONS) * 37} pares selección×número",
    )
    report.metrics["exact"] = {"pockets": 37, "selections": len(rg.SELECTIONS), "rtp": "36/37", "house_edge": "1/37"}
    rng, pick = sim_rng(report.seed, "roulette"), sim_rng(report.seed, "roulette", "bets")
    keys = sorted(rg.SELECTIONS)
    numbers: Counter[int] = Counter()
    observed = Running()
    mismatches = 0
    for _ in _loop(report, rounds, budget):
        bets = {keys[pick.randbelow(len(keys))]: 100 * (1 + pick.randbelow(10)) for _ in range(1 + pick.randbelow(6))}
        total = sum(bets.values())
        params = game.parse_params({"bets": bets})
        result = game.draw(params, rng)
        paid = game.payout(total, params, game.evaluate(params, result))
        mismatches += paid != verify_roulette.gross(bets, result["number"], independent)
        numbers[result["number"]] += 1
        observed.add(paid / total)
    report.integrity("pago de cada giro (apuestas múltiples) = verificador independiente", observed.n, mismatches)
    report.distribution("número ganador", numbers, {n: 1 / 37 for n in range(37)})
    report.rtp("carteras de apuestas al azar", observed, Fraction(36, 37))


# ================================================================================================ BACCARAT
def _baccarat_independent(player: list[int], banker: list[int]) -> bool:
    """El verificador independiente, recibiendo las cartas en orden de salida, debe repartir las mismas dos manos."""
    order = iter([player[0], banker[0], player[1], banker[1], *player[2:], *banker[2:]])
    try:
        return verify_baccarat.deal(lambda: next(order)) == (player, banker)
    except StopIteration:
        return False


def baccarat(report: Report, rounds: int, budget: Budget) -> None:
    game = bac.BaccaratGame()
    tree = baccarat_math.exact()
    total = bac.total_weight()
    wins = {"player": Fraction(0), "banker": Fraction(0), "tie": Fraction(0)}
    for (p, b, _natural, _pc, _bc), (weight, _values) in bac.value_distribution().items():
        wins["player" if p > b else "banker" if b > p else "tie"] += Fraction(weight, total)
    report.check(
        "exacta",
        "probabilidades del juego = árbol independiente (8 barajas, fracciones)",
        wins == tree["win"],
        " · ".join(f"{k}={float(v) * 100:.5f} %" for k, v in wins.items()),
    )
    rtp = {}
    for selection in ("player", "banker", "tie"):
        exact = analyze(game, game.parse_params({"bets": {selection: 100}}), 100).rtp
        report.check(
            "exacta",
            f"RTP exacto de {selection} = árbol independiente",
            exact == tree["rtp"][selection],
            f"{float(exact) * 100:.5f} %",
        )
        rtp[selection] = exact
    report.metrics["exact"] = {
        "win_probability": {k: str(v) for k, v in wins.items()},
        "rtp_percent": {k: round(float(v) * 100, 6) for k, v in rtp.items()},
    }
    rng = sim_rng(report.seed, "baccarat")
    winners: Counter[str] = Counter()
    observed = {s: Running() for s in rtp}
    mismatches = 0
    bets = {"player": 100, "banker": 100, "tie": 100}
    params = game.parse_params({"bets": bets})
    for _ in _loop(report, rounds, budget):
        result = game.draw(params, rng)
        evaluation = game.evaluate(params, result)
        winner = evaluation.details["winner"]
        paid = game.payout(300, params, evaluation)
        ok = _baccarat_independent(result["player"], result["banker"])
        ok = (
            ok
            and verify_baccarat.winner_of(result["player"], result["banker"]) == winner
            and paid == verify_baccarat.gross(bets, winner)
        )
        mismatches += not ok
        winners[winner] += 1
        for selection in observed:
            observed[selection].add(bac.selection_return(selection, 100, winner) / 100)
    report.integrity("tercera carta, ganador y pago = verificador independiente", report.rounds, mismatches)
    report.distribution("ganador", winners, {k: float(v) for k, v in wins.items()})
    for selection, running in observed.items():
        report.rtp(selection, running, rtp[selection])


# ================================================================================================ CRASH
def crash(report: Report, rounds: int, budget: Budget) -> None:
    n = cr.N
    bad = 0
    for c in range(100, cr.MAX_X100 + 1):
        first = n - cr.EDGE_NUMERATOR * n // c  # menor sorteo que alcanza c
        bad += cr.crash_point(first) < c or (first > 0 and cr.crash_point(first - 1) >= c)
        bad += cr.p_reach(c) != Fraction(n - first, n)
    report.check(
        "exacta",
        "para CADA multiplicador de 1.00× a 1 000×: número exacto de sorteos que lo alcanzan",
        bad == 0,
        f"{cr.MAX_X100 - 99} multiplicadores, {bad} diferencias",
    )
    edges = [n - cr.EDGE_NUMERATOR * n // c for c in range(100, cr.MAX_X100 + 1, 97)]
    probe = {u for e in edges for u in (e, max(0, e - 1))} | {0, 1, n - 2, n - 1}
    differ = sum(cr.crash_point(u) != verify_crash.point(u) for u in probe)
    report.check(
        "integridad",
        "punto de caída = verificador independiente en los bordes",
        differ == 0,
        f"{len(probe)} sorteos límite",
    )
    values = cr.curve()
    curve_ok = (
        all(a <= b for a, b in zip(values, values[1:], strict=False))
        and {v for v in values if v <= cr.MAX_X100} == verify_crash.curve_values()
    )
    curve_ok = curve_ok and all(
        cr.multiplier_at(cr.crash_ms(x)) > x >= cr.multiplier_at(cr.crash_ms(x) - 50) for x in range(101, 100_000, 211)
    )
    report.check(
        "exacta",
        "la curva es creciente, coincide con la independiente y la caída llega en el primer paso que supera X",
        curve_ok,
        f"{len(values)} pasos",
    )
    reachable = sorted(v for v in verify_crash.curve_values() if v >= 101)
    cases = disagreements = 0
    xs = [99, 100, 101, 102, 149, 150, 151, 200, 235, 1000, 99_999, 100_000]
    cashes = [101, 150, 200, 235, reachable[-1], 100_000, 103]
    for x, auto in product(xs, [None, 101, 150, 200, 100_000]):
        actions = ["CRASH", "MAX", *(f"CASHOUT:{c}" for c in cashes), *([f"AUTO:{auto}"] if auto else []), "AUTO:777"]
        for action in actions:
            cases += 1
            state = cr.CrashState(100, auto, x)
            try:
                mine: int | None = state.cashed_at(action)
            except ValueError:
                mine = None
            try:
                other: int | None = verify_crash.paid_at(x, auto, action)
            except ValueError:
                other = None
            # el verificador exige además que un cobro manual sea un valor real de la curva (lo garantiza el reloj del servidor)
            off_curve = action.startswith("CASHOUT:") and int(action[8:]) not in verify_crash.curve_values()
            disagreements += mine != other and not off_curve
    report.check(
        "exacta",
        "casos límite de cierre (manual, auto, tope, caída): aceptación y pago iguales a la independiente",
        disagreements == 0,
        f"{cases} casos",
    )
    report.metrics["exact"] = {
        "rtp_percent_any_target": 99.0,
        "instant_crash_percent": round(100 - float(cr.p_reach(101)) * 100, 4),
    }
    game = cr.CrashGame()
    params = game.parse_params({"auto_cashout_x100": None})
    rng = sim_rng(report.seed, "crash")
    targets = [101, 150, 200, 500, 1_000, 10_000]
    reached: Counter[int] = Counter()
    total = 0
    for _ in _loop(report, rounds, budget):
        x = game.new_shoe(params, rng)[0]
        total += 1
        for c in targets:
            reached[c] += x >= c
    for c in targets:
        report.proportion(f"P(llegar a {c / 100:.2f}×)", reached[c], max(1, total), cr.p_reach(c))
        observed_rtp = reached[c] * c / 100 / max(1, total)
        report.metrics.setdefault("rtp_by_target", {})[f"{c / 100:.2f}x"] = {
            "observed": round(observed_rtp, 5),
            "theoretical": 0.99,
        }


# ================================================================================================ BLACKJACK
def blackjack(report: Report, rounds: int, budget: Budget) -> None:
    """`rounds` es POR VARIANTE. Cada ronda se juega a la vez con las reglas reales y con la implementación independiente:
    la mitad con la estrategia de referencia y la otra mitad con decisiones al azar (para recorrer divisiones y dobles)."""
    natural = blackjack_math.p_natural()
    dealer = {u: blackjack_math.dealer_distribution_finite(u) for u in range(1, 11)}
    report.check(
        "exacta",
        "distribución final del crupier (6 barajas, S17) suma 1 para cada carta visible",
        all(sum(d.values()) == 1 for d in dealer.values()),
    )
    report.metrics["exact"] = {
        "p_player_natural": str(natural),
        "dealer_final_by_upcard": {
            str(u): {k: round(float(v), 6) for k, v in sorted(d.items())} for u, d in dealer.items()
        },
        "note": "En Blackjack el RTP depende de las decisiones: no existe un RTP único.",
    }
    for game in (bjg.BlackjackGame(), bjg.ValueSplitBlackjackGame()):
        variant = game.variant
        params = game.parse_params({})
        rng, pick = sim_rng(report.seed, "blackjack", variant), sim_rng(report.seed, "blackjack", variant, "choices")
        coverage: Counter[str] = Counter()
        outcomes: Counter[str] = Counter()
        reference = Running()
        wagered = paid_total = mismatches = played = naturals = illegal = 0
        for i in _loop(report, rounds, budget):
            shoe = game.new_shoe(params, rng)
            use_strategy = i % 2 == 0
            cards = iter(shoe)
            other = verify_blackjack.Round(lambda cards=cards: next(cards), 100, variant)
            state = game.replay(params, shoe, 100, [])
            while not state.finished:
                legal = state.legal_actions
                if set(legal) != set(other.legal()):
                    illegal += 1
                    break
                table = state.table  # type: ignore[attr-defined]
                hand = table.hands[table.active]
                if "SPLIT" in legal:
                    first, second = hand.cards
                    coverage["oportunidad de dividir"] += 1
                    coverage["pareja de distinto rango y mismo valor"] += bjr.rank_of(first) != bjr.rank_of(second)
                if use_strategy:
                    action = blackjack_math.strategy(other, legal)
                else:
                    action = (
                        "SPLIT" if "SPLIT" in legal and pick.randbelow(10) < 8 else legal[pick.randbelow(len(legal))]
                    )
                if action == "SPLIT":
                    coverage["divisiones"] += 1
                    coverage["divisiones de ases"] += bjr.rank_of(hand.cards[0]) == 1
                    coverage["divisiones de cartas de valor 10"] += bjr.card_points(hand.cards[0]) == 10
                coverage["dobles"] += action == "DOUBLE"
                state.apply(action)
                other.apply(action)
            if not state.finished or not other.over:
                mismatches += 1
                continue
            mine, theirs = state.transcript(), other.result()
            same = all(mine[k] == theirs[k] for k in ("hands", "dealer", "wagered", "payout", "cards_dealt"))
            mismatches += not same
            played += 1
            naturals += mine["hands"][0]["natural"] and not mine["hands"][0]["from_split"]
            coverage["blackjack natural"] += mine["hands"][0]["natural"] and not mine["hands"][0]["from_split"]
            coverage["crupier con blackjack"] += mine["dealer"]["blackjack"]
            coverage["cuatro manos"] += len(mine["hands"]) == 4
            outcomes.update(h["outcome"] for h in mine["hands"])
            if use_strategy:
                wagered += mine["wagered"]
                paid_total += mine["payout"]
                reference.add((mine["payout"] - mine["wagered"]) / 100)
        if not played:
            continue
        report.integrity(
            f"{variant}: manos, crupier, apuestas y pago = implementación independiente", played, mismatches
        )
        report.check(
            "integridad",
            f"{variant}: las jugadas permitidas coinciden en cada decisión",
            illegal == 0,
            f"{illegal} diferencias",
        )
        report.proportion(f"{variant}: blackjack natural", naturals, played, natural)
        low, high = reference.interval()
        report.metrics.setdefault("variants", {})[variant] = {
            "rounds": played, "coverage": dict(sorted(coverage.items())), "outcomes": dict(sorted(outcomes.items())),
            "reference_strategy": {
                "rounds": reference.n, "rtp_per_wagered": round(paid_total / wagered, 6) if wagered else None,
                "edge_per_initial_bet": round(-reference.mean, 6), "ci95_net_per_initial_bet": [round(low, 6), round(high, 6)],
            },
        }  # fmt: skip
        report.frequencies.extend(
            {"table": f"resultados {variant}", "category": k, "observed": v, "expected": "", "probability": ""}
            for k, v in sorted(outcomes.items())
        )


# ================================================================================================ PÓKER CONTRA LA CASA
# Cifras EXACTAS del enumerador independiente `tools/casino_holdem_ev` (recorre los 27 813 810 024 000 casos).
HOLDEM_OPTIMAL_EDGE_PERCENT = 2.157646  # sobre el ante, con la estrategia óptima
HOLDEM_OPTIMAL_CALL_PERCENT = 81.990581
HOLDEM_ALWAYS_CALL_EV = Fraction(-2_197_191_760_240, 27_813_810_024_000)  # en antes, igualando siempre
# (categoría del evaluador, desempate principal) -> nombre en la tabla de pagos
HOLDEM_SAMPLES = {
    "escalera real": "AS KS QS JS TS", "escalera de color": "9S 8S 7S 6S 5S", "póker": "7C 7D 7H 7S 2C",
    "full house": "7C 7D 7H 2S 2C", "color": "2H 9H 4H 7H JH", "escalera o menos": "8C 9D TH JS QC",
}  # fmt: skip


def casino_holdem(report: Report, rounds: int, budget: Budget) -> None:
    """Cada partida se juega IGUALANDO SIEMPRE (no depende de ninguna estrategia) y se recalcula con el verificador
    independiente; el resultado observado se contrasta con el valor exacto de esa forma de jugar."""
    odds_ok = all(
        verify_casino_holdem.multiplier(verify_casino_holdem.best(cards.split())) == chg.ANTE_ODDS[name]
        for name, cards in HOLDEM_SAMPLES.items()
    )
    report.check("exacta", "la tabla del ante coincide con la independiente en cada categoría", odds_ok)
    edge_pairs = 0
    for rank in verify_casino_holdem.RANKS:
        others = [r for r in "23456789TJQKA" if r != rank and r not in "56"][:3]
        hand = [f"{rank}C", f"{rank}D", f"{others[0]}H", f"{others[1]}S", f"{others[2]}C"]
        mine = verify_casino_holdem.best(hand)
        theirs = best([card_from_code(c) for c in hand])[0]
        edge_pairs += chg.dealer_qualifies(theirs) != (mine[0] > 1 or (mine[0] == 1 and mine[1][0] >= 4))
    report.check("exacta", "el crupier califica a partir de pareja de 4, en cada rango de pareja", edge_pairs == 0)
    game = chg.CasinoHoldemGame()
    top = 100 * (1 + max(chg.ANTE_ODDS.values())) + 400
    report.check("exacta", "el pago máximo posible es 35 veces lo apostado", top == 35 * 300)
    report.metrics["exact"] = {
        "optimal_house_edge_percent_of_ante": HOLDEM_OPTIMAL_EDGE_PERCENT,
        "optimal_call_percent": HOLDEM_OPTIMAL_CALL_PERCENT,
        "always_call_ev_in_antes": round(float(HOLDEM_ALWAYS_CALL_EV), 9),
        "note": "El RTP depende de la decisión; la simulación usa «igualar siempre», cuyo valor es exacto.",
    }
    params = game.parse_params({})
    rng = sim_rng(report.seed, "casino_holdem")
    net, outcomes = Running(), Counter()
    mismatches = 0
    for _ in _loop(report, rounds, budget):
        shoe = game.new_shoe(params, rng)
        state = game.replay(params, shoe, 100, ["CALL"])
        codes = [verify_casino_holdem.RANKS[c % 13] + verify_casino_holdem.SUITS[c // 13] for c in shoe]
        mine = verify_casino_holdem.replay(codes, 100, "CALL")
        theirs = state.transcript()
        mismatches += (state.gross_payout(), state.total_wagered(), theirs["result"]) != (
            mine["payout"], mine["wagered"], mine["result"])  # fmt: skip
        outcomes[theirs["result"]] += 1
        net.add((state.gross_payout() - state.total_wagered()) / 100)
    report.integrity("cartas, desenlace y pago = verificador independiente", net.n, mismatches)
    report.rtp("ganancia neta por ante igualando siempre", net, HOLDEM_ALWAYS_CALL_EV)
    report.metrics["simulated"] = {"outcomes": dict(sorted(outcomes.items()))}
