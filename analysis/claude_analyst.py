import logging
import time

import anthropic

from config import ANTHROPIC_API_KEY
from models.value_detector import ValueBet

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
Eres un analista experto de NBA player props con foco en apuestas de valor. \
Tu tarea es generar un análisis narrativo breve (2-3 líneas) en español para cada prop. \
Sé directo, usa datos concretos, y menciona el factor más relevante que justifica o cuestiona la apuesta. \
No repitas los números exactos del prompt — interprétalos. \
No uses emojis ni formato especial en tu respuesta.\
"""

STAT_LABELS = {
    "pts": "puntos",
    "reb": "rebotes",
    "ast": "asistencias",
}

_RETRY_DELAYS = [2, 5, 10]   # segundos entre reintentos (backoff escalonado)
_RETRIABLE = (
    anthropic.APIConnectionError,
    anthropic.APITimeoutError,
    anthropic.InternalServerError,
)


class ClaudeAnalyst:
    def __init__(self):
        # max_retries=0: manejamos reintentos nosotros mismos para tener control
        # de logging y delays. El SDK igual reintenta en conexión por defecto.
        self.client = anthropic.Anthropic(
            api_key=ANTHROPIC_API_KEY,
            max_retries=2,          # reintentos automáticos del SDK para 429/5xx
            timeout=30.0,           # timeout por request en segundos
        )

    def analyze(self, bet: ValueBet, recent_logs: list[dict]) -> str:
        if not ANTHROPIC_API_KEY:
            return "Análisis no disponible (ANTHROPIC_API_KEY no configurada)."

        prompt = self._build_prompt(bet, recent_logs)

        for attempt, delay in enumerate([0] + _RETRY_DELAYS, start=1):
            if delay:
                logger.debug("Claude retry %d/%d for %s — waiting %ds",
                             attempt, len(_RETRY_DELAYS) + 1, bet.player_name, delay)
                time.sleep(delay)
            try:
                response = self.client.messages.create(
                    model="claude-sonnet-4-6",
                    max_tokens=150,
                    system=[{
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},  # prompt caching
                    }],
                    messages=[{"role": "user", "content": prompt}],
                )
                return response.content[0].text.strip()
            except _RETRIABLE as exc:
                logger.warning("Claude connection error (attempt %d/%d) for %s: %s",
                               attempt, len(_RETRY_DELAYS) + 1, bet.player_name, exc)
                if attempt > len(_RETRY_DELAYS):
                    break   # último intento fallido
            except anthropic.RateLimitError as exc:
                logger.warning("Claude rate limit for %s — waiting 30s: %s", bet.player_name, exc)
                time.sleep(30)
            except Exception as exc:
                logger.warning("Claude analysis failed (non-retriable) for %s: %s",
                               bet.player_name, exc)
                break   # errores de auth/validación no se reintentan

        return "Análisis no disponible."

    def analyze_batch(self, bets: list[ValueBet], logs_by_player: dict[int, list[dict]]) -> dict[str, str]:
        """Returns {player_name|stat: narrative} for all value bets."""
        results = {}
        for bet in bets:
            key = f"{bet.player_name}|{bet.stat}"
            recent = logs_by_player.get(bet.player_id, [])[:5]
            results[key] = self.analyze(bet, recent)
        return results

    def _build_prompt(self, bet: ValueBet, recent_logs: list[dict]) -> str:
        stat_label = STAT_LABELS.get(bet.stat, bet.stat)
        side_label = "Over" if bet.side == "Over" else "Under"
        recent_values = [l.get(bet.stat, 0) for l in recent_logs if l.get("min", 0) > 0]
        recent_str = ", ".join(str(v) for v in recent_values) if recent_values else "sin datos recientes"

        b2b_note = " El equipo juega back-to-back hoy." if bet.b2b else ""
        injury_note = f" Estado físico del jugador: {bet.injury_status}." if bet.injury_status not in ("Active", "") else ""

        return (
            f"Jugador: {bet.player_name} ({bet.opponent_abbr} como rival)\n"
            f"Prop: {side_label} {bet.line} {stat_label}\n"
            f"Nuestra proyección: {bet.projection} {stat_label} (±{bet.std})\n"
            f"Edge detectado: {bet.edge * 100:.1f}% | Confianza: {bet.confidence}/10\n"
            f"Últimos 5 partidos ({stat_label}): {recent_str}\n"
            f"Rival: {bet.opponent_abbr}.{b2b_note}{injury_note}\n\n"
            f"Escribe el análisis narrativo en 2-3 líneas:"
        )
