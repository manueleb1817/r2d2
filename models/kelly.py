from config import KELLY_FRACTION, MAX_BET_PCT


def kelly_size(prob: float, decimal_odds: float) -> float:
    """
    Fractional Kelly Criterion.
    Returns recommended bet size as fraction of bankroll (capped at MAX_BET_PCT).
    """
    b = decimal_odds - 1
    q = 1 - prob
    full_kelly = (b * prob - q) / b
    fractional = full_kelly * KELLY_FRACTION
    return round(max(0.0, min(fractional, MAX_BET_PCT)), 4)


def bet_amount(prob: float, decimal_odds: float, bankroll: float) -> float:
    """Dollar amount to bet given current bankroll."""
    return round(kelly_size(prob, decimal_odds) * bankroll, 2)
