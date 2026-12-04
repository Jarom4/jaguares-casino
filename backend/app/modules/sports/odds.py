"""Lectura estricta de las respuestas de The Odds API y cálculo de la cuota que ofrece el casino. Módulo PURO.

Cuota del casino = para cada resultado (local, empate, visitante), la MEDIANA BAJA de los precios decimales de las casas
de apuestas que publican el mercado 1X2 completo, truncada a centésimas. La mediana baja es siempre un precio real de
una casa y nunca supera la mediana: el casino no ofrece una cuota mejor que la del mercado.
"""

import hashlib
import json
import math
from datetime import UTC, datetime
from functools import lru_cache
from statistics import median_low
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.modules.games.futbol.game import EVENT_ID_PATTERN, MAX_ODDS_X100, MIN_ODDS_X100

DRAW = "Draw"
MIN_BOOKMAKERS = 2


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class Outcome(_Loose):
    name: str = Field(min_length=1, max_length=120)
    price: float
    point: float | None = None


class Market(_Loose):
    key: str
    outcomes: list[Outcome] = Field(default_factory=list, max_length=10)


class Bookmaker(_Loose):
    key: str = Field(min_length=1, max_length=60)
    title: str = Field(default="", max_length=120)
    markets: list[Market] = Field(default_factory=list, max_length=20)


class OddsEvent(_Loose):
    id: str = Field(pattern=EVENT_ID_PATTERN)
    sport_key: str = Field(pattern=r"^soccer_[a-z0-9_]{2,60}$")
    commence_time: datetime
    home_team: str = Field(min_length=1, max_length=120)
    away_team: str = Field(min_length=1, max_length=120)
    bookmakers: list[Bookmaker] = Field(default_factory=list, max_length=200)


class ScoreEntry(_Loose):
    name: str
    score: str | int | None = None


class ScoreEvent(_Loose):
    id: str = Field(pattern=EVENT_ID_PATTERN)
    sport_key: str = Field(pattern=r"^soccer_[a-z0-9_]{2,60}$")
    commence_time: datetime
    completed: bool = False
    home_team: str = Field(min_length=1, max_length=120)
    away_team: str = Field(min_length=1, max_length=120)
    scores: list[ScoreEntry] | None = None


class Sport(_Loose):
    key: str
    group: str = ""
    title: str = Field(default="", max_length=120)
    active: bool = False
    has_outrights: bool = False


class Consensus(BaseModel):
    model_config = ConfigDict(frozen=True)

    home_x100: int
    draw_x100: int
    away_x100: int
    bookmakers: int
    source: list[dict[str, Any]]
    digest: bytes


def parse_list(model: type[_Loose], payload: Any) -> list[Any]:
    """Valida elemento por elemento; uno malformado se descarta (no tumba la sincronización entera)."""
    if not isinstance(payload, list):
        raise ValueError("la respuesta del proveedor no es una lista")
    out = []
    for item in payload:
        try:
            out.append(model.model_validate(item))
        except ValidationError:
            continue
    return out


def to_x100(price: float) -> int | None:
    if not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 1:
        return None
    return math.floor(price * 100 + 1e-9)


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def source_digest(event_id: str, source: list[dict[str, Any]]) -> bytes:
    return hashlib.sha256(canonical({"event_id": event_id, "source": source})).digest()


def consensus_from_source(event_id: str, source: list[dict[str, Any]]) -> Consensus | None:
    if len(source) < MIN_BOOKMAKERS:
        return None
    vals = {k: median_low([int(s[k]) for s in source]) for k in ("home", "draw", "away")}
    if not all(MIN_ODDS_X100 <= v <= MAX_ODDS_X100 for v in vals.values()):
        return None
    return Consensus(
        home_x100=vals["home"],
        draw_x100=vals["draw"],
        away_x100=vals["away"],
        bookmakers=len(source),
        source=source,
        digest=source_digest(event_id, source),
    )


def consensus(event: OddsEvent) -> Consensus | None:
    """Cuota del casino para un partido, o None si no hay al menos dos casas con el 1X2 completo y en rango."""
    if event.home_team == event.away_team:
        return None
    source: list[dict[str, Any]] = []
    for bm in event.bookmakers:
        market = next((m for m in bm.markets if m.key == "h2h"), None)
        if market is None:
            continue
        prices = {o.name: to_x100(o.price) for o in market.outcomes}
        trio = (prices.get(event.home_team), prices.get(DRAW), prices.get(event.away_team))
        if len(market.outcomes) != 3 or any(p is None for p in trio):
            continue
        source.append({"bookmaker": bm.key, "home": trio[0], "draw": trio[1], "away": trio[2]})
    source.sort(key=lambda s: s["bookmaker"])
    return consensus_from_source(event.id, source)


class TotalsConsensus(BaseModel):
    model_config = ConfigDict(frozen=True)

    point_x100: int
    over_x100: int
    under_x100: int
    bookmakers: int
    source: list[dict[str, Any]]
    digest: bytes
    modeled: bool = False


# Líneas de goles que se ofrecen (0,5 a 6,5). Las casas del plan gratis publican UNA línea por partido; las demás se
# calculan a partir de ella con un modelo de Poisson y el MISMO margen que tiene la línea real.
TOTALS_LINES_X100 = (50, 150, 250, 350, 450, 550, 650)
MODEL_MIN_ODDS_X100 = 105  # una línea con un lado por debajo de 1,05 no tiene interés: no se ofrece
MODEL_MARGIN_RANGE = (0.02, 0.12)


def _poisson_over(lam: float, point_x100: int) -> float:
    """P(goles > línea) con goles ~ Poisson(lam); la línea termina en ,5."""
    k = point_x100 // 100
    term = math.exp(-lam)
    cdf = term
    for i in range(1, k + 1):
        term *= lam / i
        cdf += term
    return max(0.0, min(1.0, 1.0 - cdf))


def _fit_lambda(point_x100: int, p_over: float) -> float | None:
    """Media de goles que reproduce exactamente la probabilidad (sin margen) de «más» en la línea real."""
    lo, hi = 0.01, 12.0
    if not _poisson_over(lo, point_x100) < p_over < _poisson_over(hi, point_x100):
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        if _poisson_over(mid, point_x100) < p_over:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def totals_lines(event: OddsEvent) -> list[TotalsConsensus]:
    """Todas las líneas de goles de un partido. La línea que publican las casas conserva su cuota real (consenso); las
    demás se calculan: se quita el margen de la línea real, se ajusta la media de goles (Poisson) y se vuelve a aplicar
    el MISMO margen. Las cuotas calculadas se redondean hacia abajo a centésimas. [] si no hay línea real."""
    main = totals_consensus(event)
    if main is None:
        return []
    inv_o, inv_u = 100 / main.over_x100, 100 / main.under_x100
    margin = min(max(inv_o + inv_u - 1, MODEL_MARGIN_RANGE[0]), MODEL_MARGIN_RANGE[1])
    lam = _fit_lambda(main.point_x100, inv_o / (inv_o + inv_u))
    if lam is None:
        return [main]
    base = {"point_x100": main.point_x100, "over_x100": main.over_x100, "under_x100": main.under_x100,
            "bookmakers": main.bookmakers}  # fmt: skip
    out = [main]
    for point in TOTALS_LINES_X100:
        if point == main.point_x100:
            continue
        p = _poisson_over(lam, point)
        if not 0.0 < p < 1.0:
            continue
        over = math.floor(100 / (p * (1 + margin)) + 1e-9)
        under = math.floor(100 / ((1 - p) * (1 + margin)) + 1e-9)
        if not (MODEL_MIN_ODDS_X100 <= over <= MAX_ODDS_X100 and MODEL_MIN_ODDS_X100 <= under <= MAX_ODDS_X100):
            continue
        source = [{"model": "poisson", "lambda_x1000": round(lam * 1000), "margin_x10000": round(margin * 10000),
                   "from": base}]  # fmt: skip
        digest = hashlib.sha256(
            canonical({"event_id": event.id, "market": "totals", "point_x100": point, "source": source})
        ).digest()
        out.append(
            TotalsConsensus(
                point_x100=point,
                over_x100=over,
                under_x100=under,
                bookmakers=main.bookmakers,
                source=source,
                digest=digest,
                modeled=True,
            )  # fmt: skip
        )
    return sorted(out, key=lambda c: c.point_x100)


def _point_x100(point: float | None) -> int | None:
    if point is None or not isinstance(point, (int, float)) or not math.isfinite(point):
        return None
    value = round(point * 100)
    return value if abs(point * 100 - value) < 1e-6 and 50 <= value <= 1050 and value % 100 == 50 else None


def totals_consensus(event: OddsEvent) -> TotalsConsensus | None:
    """Cuota de más/menos goles: la línea terminada en ,5 que publican MÁS casas (empate: la más cercana a 2,5) y, para
    ella, la mediana baja de cada lado entre las casas que publican ambos lados. None si no hay al menos dos casas."""
    lines: dict[int, list[dict[str, Any]]] = {}
    for bm in event.bookmakers:
        market = next((m for m in bm.markets if m.key == "totals"), None)
        if market is None:
            continue
        sides: dict[int, dict[str, int]] = {}
        for o in market.outcomes:
            pt, price = _point_x100(o.point), to_x100(o.price)
            if pt is None or price is None or o.name not in ("Over", "Under"):
                continue
            sides.setdefault(pt, {})[o.name] = price
        for pt, both in sides.items():
            if set(both) == {"Over", "Under"}:
                lines.setdefault(pt, []).append({"bookmaker": bm.key, "over": both["Over"], "under": both["Under"]})
    if not lines:
        return None
    point = max(lines, key=lambda p: (len(lines[p]), -abs(p - 250), -p))
    source = sorted(lines[point], key=lambda s: s["bookmaker"])
    if len(source) < MIN_BOOKMAKERS:
        return None
    over = median_low([s["over"] for s in source])
    under = median_low([s["under"] for s in source])
    if not (MIN_ODDS_X100 <= over <= MAX_ODDS_X100 and MIN_ODDS_X100 <= under <= MAX_ODDS_X100):
        return None
    digest = hashlib.sha256(
        canonical({"event_id": event.id, "market": "totals", "point_x100": point, "source": source})
    ).digest()
    return TotalsConsensus(
        point_x100=point, over_x100=over, under_x100=under, bookmakers=len(source), source=source, digest=digest
    )


def final_score(event: ScoreEvent) -> tuple[int, int] | None:
    """Marcador final (local, visitante) solo si el proveedor marca el partido como terminado y ambos son enteros."""
    if not event.completed or not event.scores:
        return None
    by_name: dict[str, int] = {}
    for s in event.scores:
        try:
            value = int(str(s.score).strip())
        except (TypeError, ValueError):
            return None
        if not 0 <= value <= 99 or s.name in by_name:
            return None
        by_name[s.name] = value
    if set(by_name) != {event.home_team, event.away_team}:
        return None
    return by_name[event.home_team], by_name[event.away_team]


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


# ------------------------------------------------------------------------------------------ mismo partido: ganador + goles
# «Gana el local» y «más de 0,5 goles» NO son independientes (si gana el local hubo al menos un gol): multiplicar sus
# cuotas pagaría de más. La combinación se cotiza como UNA sola selección con su probabilidad conjunta: goles de cada
# equipo ~ Poisson independientes, con la media total de la línea de goles y el reparto local/visitante que reproduce
# el 1X2 del mercado. Margen = el mayor de los dos mercados (mínimo 4 %) + 3 % por usar un modelo. Nunca paga más que
# las dos cuotas multiplicadas ni más de 50,00; si la combinación es imposible o paga menos de 1,01, no se ofrece.
COMBO_RESULTS = ("home", "draw", "away")
COMBO_SIDES = ("over", "under")
COMBO_SELECTIONS = tuple(f"{r}_{s}" for r in COMBO_RESULTS for s in COMBO_SIDES)
COMBO_MIN_MARGIN = 0.04
COMBO_MODEL_MARGIN = 0.03
COMBO_MAX_MARGIN = 0.20
_MAX_GOALS = 20


def _pmf(lam: float) -> list[float]:
    out = [math.exp(-lam)]
    for k in range(1, _MAX_GOALS + 1):
        out.append(out[-1] * lam / k)
    return out


def _home_minus_away(lam: float, share: float) -> float:
    ph, pa = _pmf(lam * share), _pmf(lam * (1 - share))
    win = sum(ph[h] * pa[a] for h in range(_MAX_GOALS + 1) for a in range(h))
    loss = sum(ph[h] * pa[a] for a in range(_MAX_GOALS + 1) for h in range(a))
    return win - loss


@lru_cache(maxsize=4096)
def combo_prices(
    home_x100: int, draw_x100: int, away_x100: int, point_x100: int, over_x100: int, under_x100: int
) -> dict[str, int]:
    """Cuota ×100 de cada combinación «resultado_lado» (p. ej. `home_over`) para UNA línea de goles."""
    ih, id_, ia = 100 / home_x100, 100 / draw_x100, 100 / away_x100
    io, iu = 100 / over_x100, 100 / under_x100
    s1, s2 = ih + id_ + ia, io + iu
    lam = _fit_lambda(point_x100, io / s2)
    if lam is None:
        return {}
    target = (ih - ia) / s1
    lo, hi = 0.01, 0.99
    for _ in range(50):
        mid = (lo + hi) / 2
        if _home_minus_away(lam, mid) < target:
            lo = mid
        else:
            hi = mid
    share = (lo + hi) / 2
    ph, pa = _pmf(lam * share), _pmf(lam * (1 - share))
    line = point_x100 // 100  # «más» = goles > line
    prob = dict.fromkeys(COMBO_SELECTIONS, 0.0)
    for h in range(_MAX_GOALS + 1):
        for a in range(_MAX_GOALS + 1):
            result = "home" if h > a else "away" if h < a else "draw"
            side = "over" if h + a > line else "under"
            prob[f"{result}_{side}"] += ph[h] * pa[a]
    margin = min(max(s1 - 1, s2 - 1, COMBO_MIN_MARGIN) + COMBO_MODEL_MARGIN, COMBO_MAX_MARGIN)
    single = {"home": home_x100, "draw": draw_x100, "away": away_x100, "over": over_x100, "under": under_x100}
    out: dict[str, int] = {}
    for sel, p in prob.items():
        if p <= 1e-9:
            continue
        result, side = sel.split("_")
        price = math.floor(100 / (p * (1 + margin)) + 1e-9)
        price = min(price, single[result] * single[side] // 100, MAX_ODDS_X100)
        if price >= MIN_ODDS_X100:
            out[sel] = price
    return out
