# flai/core/assistant/context_builder.py
"""
Context Builder: monta o contexto do turno dentro de um orçamento, dividido por fonte.

Cada fonte recebe uma fatia (share) do orçamento total, na ordem de prioridade.
O que uma fonte não usa passa para as seguintes; o corte começa sempre pelas de
menor prioridade (documentação antes do arquivo em foco).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

CHARS_PER_TOKEN = 3  # estimativa conservadora para código/português


@dataclass
class Part:
    name: str
    texts: List[str]
    share: float


@dataclass
class ContextBuilder:
    total_chars: int
    parts: List[Part] = field(default_factory=list)
    usage: Dict[str, int] = field(default_factory=dict)

    @classmethod
    def for_tokens(cls, tokens: int) -> "ContextBuilder":
        return cls(max(600, tokens * CHARS_PER_TOKEN))

    def add(self, name: str, texts, share: float) -> None:
        """Fontes devem ser adicionadas em ordem de prioridade (mais importante primeiro)."""
        texts = [t for t in ([texts] if isinstance(texts, str) else texts) if t and t.strip()]
        if texts:
            self.parts.append(Part(name, texts, share))

    def build(self) -> str:
        out: List[str] = []
        carry = 0
        self.usage = {}
        for part in self.parts:
            budget = int(self.total_chars * part.share) + carry
            used = 0
            for text in part.texts:
                room = budget - used
                if room < 120:  # pouco espaço: melhor não mandar um trecho mutilado
                    break
                piece = text if len(text) <= room else text[:room].rsplit("\n", 1)[0] + "\n…(cortado)"
                out.append(piece)
                used += len(piece)
            self.usage[part.name] = used
            carry = max(0, budget - used)
        return "\n\n".join(out)

    def report(self) -> str:
        return " · ".join(f"{k} {v // CHARS_PER_TOKEN}t" for k, v in self.usage.items())
