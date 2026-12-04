"""Análisis matemático EXACTO de una variante (aritmética racional con `Fraction`; sin punto flotante en lo económico).

Todas las magnitudes se definen sobre UNA apuesta de `bet` créditos con los parámetros dados:
  pago bruto  G : créditos devueltos al jugador (incluye la apuesta cuando se devuelve)
  ganancia neta N = G - bet
  RTP = E[G] / bet                      (retorno esperado al jugador por crédito apostado)
  ventaja de la casa = 1 - RTP
  varianza = Var[N] = E[N²] - E[N]²     (en créditos²; es la misma que Var[G])
  desviación estándar = sqrt(varianza)  (créditos; única magnitud irracional: se entrega como float de presentación)
  volatilidad = desviación estándar / bet (adimensional; comparable entre apuestas)
RTP y ventaja DEPENDEN de la apuesta cuando hay redondeos (p. ej. suelo de un pago): por eso se calculan con la apuesta
concreta y los redondeos incluidos. Para juegos con decisiones del jugador un «RTP universal» no existe: aquí solo se
analizan variantes de decisión única (condición documentada en docs/19).
"""

import math
from dataclasses import dataclass
from fractions import Fraction

from pydantic import BaseModel

from app.modules.game_engine.contract import Game


@dataclass(frozen=True)
class GameMath:
    bet: int
    total_probability: Fraction
    p_win: Fraction  # ganancia neta > 0
    p_lose: Fraction  # ganancia neta < 0
    p_push: Fraction  # ganancia neta = 0 (empate / devolución)
    expected_gross: Fraction
    expected_net: Fraction
    rtp: Fraction
    house_edge: Fraction
    variance: Fraction
    std_dev: float
    volatility: float
    min_gross: int
    max_gross: int


def analyze(game: Game, params: BaseModel, bet: int) -> GameMath:
    """Calcula las magnitudes exactas. Lanza ValueError si la distribución no es válida."""
    if bet <= 0:
        raise ValueError("la apuesta debe ser positiva")
    items = game.outcomes(params)
    total = sum((o.probability for o in items), Fraction(0))
    if total != 1:
        raise ValueError(f"las probabilidades suman {total}, no 1")
    if any(o.probability < 0 for o in items):
        raise ValueError("probabilidad negativa")
    e_gross = Fraction(0)
    e_gross_sq = Fraction(0)
    p_win = p_lose = p_push = Fraction(0)
    gross_values: list[int] = []
    for o in items:
        evaluation = game.evaluate(params, o.raw)
        gross = game.payout(bet, params, evaluation)
        if isinstance(gross, bool) or not isinstance(gross, int) or gross < 0:
            raise ValueError("el pago bruto debe ser un entero no negativo")
        gross_values.append(gross)
        e_gross += o.probability * gross
        e_gross_sq += o.probability * gross * gross
        net = gross - bet
        if net > 0:
            p_win += o.probability
        elif net < 0:
            p_lose += o.probability
        else:
            p_push += o.probability
    variance = e_gross_sq - e_gross * e_gross
    std = math.sqrt(variance.numerator / variance.denominator) if variance > 0 else 0.0
    rtp = e_gross / bet
    return GameMath(
        bet=bet,
        total_probability=total,
        p_win=p_win,
        p_lose=p_lose,
        p_push=p_push,
        expected_gross=e_gross,
        expected_net=e_gross - bet,
        rtp=rtp,
        house_edge=1 - rtp,
        variance=variance,
        std_dev=std,
        volatility=std / bet,
        min_gross=min(gross_values),
        max_gross=max(gross_values),
    )
