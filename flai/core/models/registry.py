# flai/core/models/registry.py
"""
Model Registry: qual modelo local cumpre cada papel.

    code   gera/edita código (ferramentas de escrita)       ex.: qwen2.5-coder:3b
    chat   explica, planeja, revisa (só leitura)            ex.: qwen2.5:3b
    embed  busca semântica (RAG)                            ex.: nomic-embed-text

Configuração em .flai/config.json:
    "models": {"code": "...", "chat": "...", "embed": "..."}
Compatível com o formato antigo: "model" vale para code e chat; "embedding_model" para embed.
Se chat == code, o FLAI nunca troca de modelo (comportamento anterior).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

ROLES = ("code", "chat", "embed")
DEFAULTS = {"code": "qwen2.5-coder:3b", "chat": "qwen2.5-coder:3b", "embed": "nomic-embed-text"}

ROLE_HINTS = {
    "code": "Papel atual: PROGRAMAÇÃO. Faça a alteração pedida usando as ferramentas; código "
            "completo e correto, sem explicações longas.",
    "chat": "Papel atual: CONVERSA. Explique, planeje ou revise; mostre trechos curtos de código "
            "quando ajudar. Não altere arquivos: se for preciso, proponha a mudança.",
}


@dataclass(frozen=True)
class ModelInfo:
    name: str
    roles: tuple          # papéis em que funciona bem
    disk_gb: float
    ram_gb: float         # RAM livre aproximada para rodar com contexto 2048
    tools: bool           # suporta tool calling no Ollama
    note: str


# Modelos testados/recomendados para o FLAI (pequenos, rodam em CPU)
CATALOG: List[ModelInfo] = [
    ModelInfo("qwen2.5-coder:1.5b", ("code", "chat"), 1.0, 3.0, True,
              "Mais leve; bom para PCs modestos"),
    ModelInfo("qwen2.5-coder:3b", ("code", "chat"), 1.9, 4.0, True,
              "Recomendado para código (padrão)"),
    ModelInfo("qwen2.5-coder:7b", ("code", "chat"), 4.7, 6.5, True,
              "Melhor código; precisa de mais RAM"),
    ModelInfo("qwen2.5:3b", ("chat",), 1.9, 4.0, True,
              "Recomendado para conversa em português"),
    ModelInfo("qwen2.5:1.5b", ("chat",), 1.0, 3.0, True, "Conversa leve"),
    ModelInfo("llama3.2:3b", ("chat",), 2.0, 4.0, True, "Conversa geral (alternativa)"),
    ModelInfo("deepseek-coder:1.3b", ("code",), 0.8, 2.5, False,
              "Sem tool calling: não edita arquivos pelo FLAI"),
    ModelInfo("nomic-embed-text", ("embed",), 0.3, 0.6, False, "Embeddings do RAG (padrão)"),
]
CATALOG_BY_NAME = {m.name: m for m in CATALOG}

# Pedido de alteração → papel code; o resto (perguntas, explicações, planos) → chat
_CODE_WORDS = re.compile(
    r"\b(cri[ae]r?|crie|gere|gerar|adicion\w*|acrescent\w*|inclu\w*|alter\w*|mud[ea]\w*|troc\w*|"
    r"substitu\w*|corrij\w*|corrig\w*|edit\w*|ajust\w*|remov\w*|apag\w*|renome\w*|implement\w*|"
    r"refator\w*|escrev\w*|coloq\w*|insir\w*|conserte|arrume)\b", re.I)
_QUESTION = re.compile(r"^\s*(como|o que|oque|qual|quais|por que|porque|explique|explica|onde|"
                       r"quando|me explique|resuma|analise|revise)\b", re.I)


def info(name: str) -> Optional[ModelInfo]:
    base = name.split(":latest")[0]
    return CATALOG_BY_NAME.get(name) or CATALOG_BY_NAME.get(base)


class ModelRegistry:
    def __init__(self, project_path: Path):
        self.config_file = Path(project_path) / ".flai" / "config.json"

    def _read(self) -> Dict:
        try:
            return json.loads(self.config_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def models(self) -> Dict[str, str]:
        cfg = self._read()
        legacy = cfg.get("model")
        if legacy and legacy.startswith("flai-") and ":ctx" in legacy:
            legacy = None  # derivado otimizado: a base vem do registro, não do nome
        out = dict(DEFAULTS)
        if legacy:
            out["code"] = out["chat"] = legacy
        if cfg.get("embedding_model"):
            out["embed"] = cfg["embedding_model"]
        out.update({k: v for k, v in (cfg.get("models") or {}).items() if k in ROLES and v})
        return out

    def get(self, role: str) -> str:
        return self.models()[role]

    def set(self, role: str, model: str) -> None:
        if role not in ROLES:
            raise ValueError(f"Papel inválido: {role}. Use: {', '.join(ROLES)}")
        cfg = self._read()
        cfg.setdefault("models", {})[role] = model
        if role == "code":
            cfg["model"] = model  # mantém compatibilidade com quem lê "model"
        if role == "embed":
            cfg["embedding_model"] = model
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    @property
    def single_model(self) -> bool:
        m = self.models()
        return m["code"] == m["chat"]

    @staticmethod
    def role_for(text: str) -> str:
        """'code' para pedidos de alteração; 'chat' para perguntas e conversa."""
        if _QUESTION.match(text or ""):
            return "chat"
        return "code" if _CODE_WORDS.search(text or "") else "chat"

    def warnings(self) -> List[str]:
        out = []
        for role in ("code", "chat"):
            m = info(self.get(role))
            if m and not m.tools:
                out.append(f"{m.name} ({role}) não suporta ferramentas: não lê nem edita arquivos.")
        return out
