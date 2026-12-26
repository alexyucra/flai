"""Action Policy: separa *reconhecer* uma intenção de *executar* uma ação.

O regex diz o que a frase menciona; a política decide se é um pedido de execução.
Regra de ouro: na dúvida, NÃO executar (pergunta ou vai para o assistente).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from flai.core.security.permissions import Level, fleting_level


class Decision(str, Enum):
    EXECUTE = "execute"      # pedido claro e imperativo
    CONFIRM = "confirm"      # parece pedido, mas ambíguo: perguntar antes
    ASSISTANT = "assistant"  # pergunta, negação ou conversa: não executar


# Um só catálogo de níveis: o mesmo das permissões configuráveis (.flai/permissions.yaml)
RiskLevel = Level

INTENT_RISK = {
    "exit": Level.READ, "help": Level.READ,
    "create_page": Level.WRITE, "create_model": Level.WRITE, "create_crud": Level.WRITE,
}

# Verbos imperativos que abrem um pedido de execução
_IMPERATIVE = r"(criar|crie|cria|fazer|faca|faz|gerar|gere|gera|adicionar|adicione|nova|novo|create|make)"
# Cortesias aceitas antes do verbo
_POLITE = r"(?:(?:flai|por favor|favor|pf|pfv|agora|entao|ok|beleza)[\s,:!]*)*"
_IMPERATIVE_START = re.compile(rf"^{_POLITE}{_IMPERATIVE}\b")
_POLITE_REQUEST = re.compile(rf"^{_POLITE}(?:pode|poderia|consegue|quero que|preciso que)\s+(voce\s+)?{_IMPERATIVE}\b")

_NEGATION = re.compile(r"\b(nao|nunca|jamais|nem|sem criar|evite|evitar|cancel\w*|pare|parar|desfaz\w*)\b")
_QUESTION_START = re.compile(
    r"^(como|o que|oque|qual|quais|quando|onde|por que|porque|pq|sera|devo|posso|preciso|"
    r"e se|existe|tem como|da para|da pra|quanto|quem|explique|explica|me explique|o comando)\b")
_TALK_ABOUT = re.compile(r"\b(o comando|esse comando|este comando|significa|funciona|diferenca)\b")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class PolicyResult:
    decision: Decision
    risk: RiskLevel
    reason: str

    @property
    def execute(self) -> bool:
        return self.decision is Decision.EXECUTE


class ActionPolicy:
    """Decide se uma intenção reconhecida pode virar execução."""

    def risk_of(self, intent: str, args: Optional[list] = None) -> Level:
        if intent == "fleting_command" and args:
            return fleting_level(args)
        return INTENT_RISK.get(intent, Level.WRITE)

    def decide(self, text: str, intent: str) -> PolicyResult:
        risk = self.risk_of(intent)
        t = _norm(text)
        if risk is RiskLevel.READ:
            return PolicyResult(Decision.EXECUTE, risk, "leitura")
        if _NEGATION.search(t):
            return PolicyResult(Decision.ASSISTANT, risk, "negação")
        if t.endswith("?") or _QUESTION_START.match(t) or _TALK_ABOUT.search(t):
            return PolicyResult(Decision.ASSISTANT, risk, "pergunta")
        if _IMPERATIVE_START.match(t):
            return PolicyResult(Decision.EXECUTE, risk, "pedido imperativo")
        if _POLITE_REQUEST.match(t):
            return PolicyResult(Decision.EXECUTE, risk, "pedido educado")
        return PolicyResult(Decision.CONFIRM, risk, "ambíguo")
