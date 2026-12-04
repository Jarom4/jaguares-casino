"""TEXAS HOLD'EM NO-LIMIT: una mano completa. Módulo PURO (sin base de datos, billetera ni azar propio).

Una mano queda totalmente determinada por: la baraja (ya barajada), los asientos con sus fichas, la posición del botón,
las ciegas y la lista ordenada de acciones. `Hand` la reconstruye aplicando esas acciones; no existe estado oculto.

Reglas
------
* Ciegas: pequeña y grande a la izquierda del botón. Con DOS jugadores, el botón pone la ciega pequeña y habla primero
  antes del flop (y último después).
* Reparto: una carta cada vez empezando a la izquierda del botón, dos vueltas. Antes del flop, del turn y del river se
  quema una carta.
* Antes del flop habla el jugador a la izquierda de la ciega grande; después, el primero activo a la izquierda del botón.
* Acciones: `fold`, `check`, `call`, `bet`, `raise` (el importe es el total que el jugador tendrá puesto EN ESA CALLE) y
  `allin`. La apuesta mínima es la ciega grande; la subida mínima es la última apuesta o subida COMPLETA. Un all-in menor
  que una subida completa NO reabre la apuesta a quien ya habló (solo puede igualar o retirarse).
* La calle termina cuando todos los que pueden hablar han hablado y han igualado. Si solo queda un jugador sin retirarse,
  gana sin mostrar. Si nadie más puede apostar, se reparten las cartas que falten.
* La parte de una apuesta que nadie igualó se devuelve. Los botes (principal y secundarios) salen de lo aportado por cada
  uno; cada bote lo ganan las mejores manos ENTRE QUIENES PUEDEN OPTAR a él. En empate se divide en partes iguales y las
  fichas sueltas se dan de una en una empezando por el primer ganador a la izquierda del botón.
* No hay comisión de la casa («rake»).
"""

from dataclasses import dataclass, field
from typing import Any

from app.modules.games.poker.evaluator import best, card_code, hand_name

MAX_SEATS = 6
STREETS = ("preflop", "flop", "turn", "river")
ACTIONS = ("fold", "check", "call", "bet", "raise", "allin")


class IllegalMove(ValueError):
    pass


@dataclass
class Seat:
    index: int
    stack: int  # fichas que aún tiene delante (sin contar lo ya puesto en esta mano)
    hole: list[int] = field(default_factory=list)
    folded: bool = False
    all_in: bool = False
    bet: int = 0  # puesto en la calle actual
    total: int = 0  # puesto en toda la mano
    acted: bool = False  # ya habló desde la última apuesta o subida completa
    won: int = 0
    in_hand: bool = True


@dataclass
class Pot:
    amount: int
    eligible: list[int]
    winners: list[int] = field(default_factory=list)


@dataclass
class Hand:
    deck: list[int]
    stacks: list[int]  # por asiento; 0 = asiento vacío o sin fichas (no juega esta mano)
    button: int
    small_blind: int
    big_blind: int
    seats: list[Seat] = field(default_factory=list)
    board: list[int] = field(default_factory=list)
    street: int = 0
    pos: int = 0
    to_act: int | None = None
    current_bet: int = 0
    last_raise: int = 0
    log: list[dict[str, Any]] = field(default_factory=list)
    over: bool = False
    showdown: bool = False
    pots: list[Pot] = field(default_factory=list)
    returned: dict[int, int] = field(default_factory=dict)
    sb_seat: int = -1
    bb_seat: int = -1

    def __post_init__(self) -> None:
        if not 2 <= len(self.stacks) <= MAX_SEATS or any(s < 0 for s in self.stacks):
            raise ValueError("asientos no validos")
        if not 0 < self.small_blind < self.big_blind:
            raise ValueError("ciegas no validas")
        if sorted(self.deck) != list(range(52)):
            raise ValueError("la baraja debe tener las 52 cartas")
        self.seats = [Seat(i, s, in_hand=s > 0, folded=s == 0) for i, s in enumerate(self.stacks)]
        players = [s.index for s in self.seats if s.in_hand]
        if len(players) < 2 or not self.seats[self.button].in_hand:
            raise ValueError("se necesitan dos jugadores con fichas y un boton valido")
        heads_up = len(players) == 2
        self.sb_seat = self.button if heads_up else self._next(self.button)
        self.bb_seat = self._next(self.sb_seat)
        self.last_raise = self.big_blind
        self._post(self.sb_seat, self.small_blind, "small_blind")
        self._post(self.bb_seat, self.big_blind, "big_blind")
        self.current_bet = self.big_blind
        order, seat = [], self.button
        for _ in players:
            seat = self._next(seat)
            order.append(seat)
        for _ in range(2):
            for i in order:
                self.seats[i].hole.append(self._draw())
        self._set_turn(self._next(self.bb_seat), inclusive=True)

    # ------------------------------------------------------------------------------------------ utilidades
    def _next(self, index: int) -> int:
        n = len(self.seats)
        for step in range(1, n + 1):
            j = (index + step) % n
            if self.seats[j].in_hand:
                return j
        raise AssertionError("sin jugadores")  # pragma: no cover

    def _draw(self) -> int:
        card = self.deck[self.pos]
        self.pos += 1
        return card

    def _put(self, seat: Seat, amount: int) -> int:
        amount = min(amount, seat.stack)
        seat.stack -= amount
        seat.bet += amount
        seat.total += amount
        if seat.stack == 0:
            seat.all_in = True
        return amount

    def _post(self, index: int, amount: int, kind: str) -> None:
        paid = self._put(self.seats[index], amount)
        self.log.append(
            {"seat": index, "action": kind, "amount": paid, "to": self.seats[index].bet, "street": "preflop"}
        )

    def _alive(self) -> list[Seat]:
        return [s for s in self.seats if s.in_hand and not s.folded]

    def _can_act(self, seat: Seat) -> bool:
        return seat.in_hand and not seat.folded and not seat.all_in

    def _needs_action(self, seat: Seat) -> bool:
        if not self._can_act(seat):
            return False
        if seat.bet < self.current_bet:
            return True
        # nadie más puede responder: no hay nada que decidir
        others = [s for s in self._alive() if s is not seat and not s.all_in]
        return not seat.acted and bool(others)

    def _set_turn(self, start: int, *, inclusive: bool) -> None:
        if len(self._alive()) == 1:
            self._finish()
            return
        n = len(self.seats)
        first = start if inclusive else (start + 1) % n
        for step in range(n):
            j = (first + step) % n
            if self._needs_action(self.seats[j]):
                self.to_act = j
                return
        self._next_street()

    def _next_street(self) -> None:
        self._return_uncalled()
        if self.street == 3:
            self._finish()
            return
        self.street += 1
        for s in self.seats:
            s.bet, s.acted = 0, False
        self.current_bet, self.last_raise = 0, self.big_blind
        self._draw()  # carta quemada
        for _ in range(3 if self.street == 1 else 1):
            self.board.append(self._draw())
        able = [s for s in self._alive() if not s.all_in]
        if len(able) < 2:
            self._next_street()
            return
        self._set_turn(self.button, inclusive=False)

    def _return_uncalled(self) -> None:
        """La parte de la apuesta más alta que nadie igualó vuelve a su dueño."""
        bets = sorted((s.bet for s in self.seats), reverse=True)
        if bets[0] > bets[1]:
            seat = max(self.seats, key=lambda s: s.bet)
            extra = bets[0] - bets[1]
            seat.stack += extra
            seat.bet -= extra
            seat.total -= extra
            seat.all_in = seat.stack == 0
            self.returned[seat.index] = self.returned.get(seat.index, 0) + extra

    # ------------------------------------------------------------------------------------------ decisiones
    def legal(self) -> dict[str, Any]:
        """Lo que puede hacer quien tiene el turno (vacío si la mano terminó)."""
        if self.over or self.to_act is None:
            return {"actions": []}
        s = self.seats[self.to_act]
        to_call = min(self.current_bet - s.bet, s.stack)
        max_to = s.bet + s.stack
        actions = ["fold"]
        actions.append("check" if to_call == 0 else "call")
        out: dict[str, Any] = {"to_call": to_call, "max_to": max_to, "min_to": None}
        others_can_call = any(o is not s and not o.all_in for o in self._alive())
        # quien ya habló solo puede volver a subir si hubo una subida COMPLETA desde entonces
        if max_to > self.current_bet and not s.acted and others_can_call:
            minimum = self.big_blind if self.current_bet == 0 else self.current_bet + self.last_raise
            out["min_to"] = min(minimum, max_to)
            actions.append("bet" if self.current_bet == 0 else "raise")
        if s.stack > 0 and (("bet" in actions or "raise" in actions) or s.stack <= to_call):
            actions.append("allin")
        out["actions"] = actions
        return out

    def act(self, seat_index: int, action: str, to: int | None = None) -> None:
        if self.over or seat_index != self.to_act:
            raise IllegalMove("no es el turno de ese asiento")
        legal = self.legal()
        if action not in legal["actions"]:
            raise IllegalMove(f"accion no permitida: {action}")
        s = self.seats[seat_index]
        paid = 0
        if action not in ("bet", "raise") and to is not None:
            raise IllegalMove("esa accion no lleva importe")
        if action == "fold":
            s.folded = True
        elif action == "check":
            pass
        elif action == "call":
            paid = self._put(s, legal["to_call"])
        else:
            if action == "allin":
                target = s.bet + s.stack
            else:
                if isinstance(to, bool) or not isinstance(to, int):
                    raise IllegalMove("falta el importe")
                if not legal["min_to"] <= to <= legal["max_to"]:
                    raise IllegalMove("importe fuera de los limites")
                target = to
            paid = self._put(s, target - s.bet)
            if s.bet > self.current_bet:
                raise_size = s.bet - self.current_bet
                full = raise_size >= (self.last_raise if self.current_bet else self.big_blind)
                self.current_bet = s.bet
                if full:
                    self.last_raise = raise_size
                    for other in self.seats:
                        other.acted = False
        s.acted = True
        self.log.append(
            {"seat": seat_index, "action": action, "amount": paid, "to": s.bet, "street": STREETS[self.street]}
        )
        self._set_turn(seat_index, inclusive=False)

    # ------------------------------------------------------------------------------------------ final
    def compute_pots(self) -> list[Pot]:
        """Botes a partir de lo aportado: un nivel por cada cantidad distinta puesta por quien sigue en la mano."""
        levels = sorted({s.total for s in self._alive() if s.total > 0})
        pots: list[Pot] = []
        previous = 0
        for level in levels:
            amount = sum(min(s.total, level) - min(s.total, previous) for s in self.seats)
            eligible = [s.index for s in self._alive() if s.total >= level]
            if amount:
                if pots and pots[-1].eligible == eligible:
                    pots[-1].amount += amount
                else:
                    pots.append(Pot(amount, eligible))
            previous = level
        # fichas de quienes se retiraron por encima del último nivel vivo (se suman al último bote)
        leftover = sum(max(0, s.total - previous) for s in self.seats)
        if leftover and pots:
            pots[-1].amount += leftover
        return pots

    def _finish(self) -> None:
        self._return_uncalled()
        alive = self._alive()
        self.pots = self.compute_pots()
        if len(alive) == 1:
            for pot in self.pots:
                pot.winners = [alive[0].index]
                alive[0].won += pot.amount
        else:
            self.showdown = True
            while len(self.board) < 5:
                self._draw()
                for _ in range(3 if not self.board else 1):
                    self.board.append(self._draw())
            scores = {s.index: best(s.hole + self.board)[0] for s in alive}
            n = len(self.seats)
            for pot in self.pots:
                top = max(scores[i] for i in pot.eligible)
                winners = sorted((i for i in pot.eligible if scores[i] == top), key=lambda i: (i - self.button - 1) % n)
                share, odd = divmod(pot.amount, len(winners))
                for k, i in enumerate(winners):
                    self.seats[i].won += share + (1 if k < odd else 0)
                pot.winners = winners
        for s in self.seats:
            s.stack += s.won
        self.over = True
        self.to_act = None
        if sum(s.stack for s in self.seats) != sum(self.stacks):
            raise AssertionError("no se conservan las fichas")

    # ------------------------------------------------------------------------------------------ lectura
    @property
    def final_stacks(self) -> list[int]:
        if not self.over:
            raise ValueError("la mano no ha terminado")
        return [s.stack for s in self.seats]

    @property
    def pot_total(self) -> int:
        return sum(s.total for s in self.seats)

    def view(self, viewer: int) -> dict[str, Any]:
        """Lo que puede ver el asiento `viewer`: SUS cartas, las comunitarias ya abiertas y la información pública. Las
        cartas de los demás solo aparecen en el showdown y solo las de quienes no se retiraron."""
        seats = []
        for s in self.seats:
            visible = s.index == viewer or (self.over and self.showdown and not s.folded)
            entry: dict[str, Any] = {
                "seat": s.index,
                "stack": s.stack,
                "bet": 0 if self.over else s.bet,
                "total": s.total,
                "in_hand": s.in_hand,
                "folded": s.folded and s.in_hand,
                "all_in": s.all_in,
                "cards": [card_code(c) for c in s.hole] if visible and s.hole else None,
                "has_cards": bool(s.hole) and not s.folded,
            }
            if self.over:
                entry["won"] = s.won
                if self.showdown and not s.folded and s.hole:
                    score, five = best(s.hole + self.board)
                    entry["hand_name"] = hand_name(score)
                    entry["best"] = [card_code(c) for c in five]
            seats.append(entry)
        pots = self.pots if self.over else self._live_pots()
        return {
            "street": "showdown" if self.over and self.showdown else "finished" if self.over else STREETS[self.street],
            "board": [card_code(c) for c in self.board],
            "button": self.button,
            "small_blind_seat": self.sb_seat,
            "big_blind_seat": self.bb_seat,
            "blinds": [self.small_blind, self.big_blind],
            "to_act": self.to_act,
            "current_bet": self.current_bet,
            "pot_total": self.pot_total,
            "pots": [{"amount": p.amount, "eligible": p.eligible, "winners": p.winners} for p in pots],
            "returned": {str(k): v for k, v in self.returned.items()},
            "seats": seats,
            "log": list(self.log),
            "over": self.over,
            "showdown": self.showdown,
        }

    def _live_pots(self) -> list[Pot]:
        """Botes con la mano en curso: solo se separan cuando alguien está all-in (si no, es un único bote)."""
        if not any(s.all_in and not s.folded for s in self.seats):
            return [Pot(self.pot_total, [s.index for s in self._alive()])]
        caps = sorted({s.total for s in self._alive() if s.all_in})
        pots: list[Pot] = []
        previous = 0
        for cap in [*caps, max(s.total for s in self.seats)]:
            if cap <= previous:
                continue
            amount = sum(min(s.total, cap) - min(s.total, previous) for s in self.seats)
            eligible = [s.index for s in self._alive() if s.total >= cap or (not s.all_in and s.total > previous)]
            if amount:
                pots.append(Pot(amount, eligible or [s.index for s in self._alive() if not s.all_in]))
            previous = cap
        return pots
