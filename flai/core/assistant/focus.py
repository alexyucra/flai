# flai/core/assistant/focus.py
"""
Focus Resolver: descobre QUAL arquivo/método o usuário quer antes de montar o contexto.

Resultado:
    resolved   um alvo claro (arquivo e, se houver, símbolo com linhas)
    ambiguous  vários candidatos plausíveis → o FLAI PERGUNTA em vez de adivinhar
    none       a mensagem não aponta para código específico (pergunta geral)

Ordem de evidências:
    1. nome de arquivo citado ("produtos_controller", "routes.py")
    2. símbolo citado ("listar", "ProdutosController.listar", "get_title")
    3. tipo + entidade ("o model de produtos", "a view dele")
    4. referência vaga ("ele", "esse arquivo", "corrija") → arquivo recente
Desempate automático (sem perguntar): entidade citada/em foco e arquivos recentes da conversa.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

from flai.core.project_map import ProjectMap, Symbol

KIND_WORDS = {
    "model": "_model", "models": "_model", "modelo": "_model",
    "controller": "_controller", "controllers": "_controller", "controlador": "_controller",
    "view": "_view", "views": "_view", "pagina": "_view", "página": "_view", "page": "_view",
    "tela": "_view",
}
VAGUE = {"ele", "ela", "dele", "dela", "nele", "nela", "esse", "este", "essa", "esta", "isso",
         "arquivo", "corrija", "corrige", "ajuste", "ajusta", "mude", "muda", "altere"}
# Palavras comuns que também são nomes de métodos: não contam como citação de símbolo
COMMON = {"init", "main", "run", "get", "set", "all", "build", "self", "page", "view", "model",
          "controller", "test", "item", "data", "nome", "lista", "listagem", "como", "para",
          "onde", "qual", "quais", "esse", "este", "isso", "arquivo", "codigo", "código"}
MAX_OPTIONS = 5


@dataclass
class Target:
    path: str
    symbol: Optional[Symbol] = None

    @property
    def label(self) -> str:
        if not self.symbol:
            return self.path
        owner = f"{self.symbol.parent}." if self.symbol.parent else ""
        return f"{owner}{self.symbol.name} ({self.path}:{self.symbol.line})"


@dataclass
class FocusResult:
    status: str                                   # resolved | ambiguous | none
    target: Optional[Target] = None
    candidates: List[Target] = field(default_factory=list)
    reason: str = ""


def _words(text: str) -> List[str]:
    return [w for w in re.split(r"[^\w]+", text.lower()) if w]


class FocusResolver:
    def __init__(self, project_map: ProjectMap):
        self.map = project_map

    # ------------------------------------------------------------ resolução
    def resolve(self, text: str, focus_entity: Optional[str] = None,
                recent_files: Sequence[str] = ()) -> FocusResult:
        self.map.refresh()
        words = _words(text)
        files = self.map.files()
        entity = self._entity(words, files) or focus_entity

        # 1. arquivo citado
        named = self._files_named(words, files)
        # 2. símbolo citado (pode restringir ao arquivo citado)
        symbols = self._symbols_named(words, restrict=[t.path for t in named])
        if symbols:
            return self._pick([Target(s.path, s) for s in symbols], entity, recent_files, "símbolo")
        if named:
            return self._pick(named, entity, recent_files, "arquivo")
        # 3. tipo + entidade
        if entity:
            kinds = {KIND_WORDS[w] for w in words if w in KIND_WORDS}
            hits = [Target(f) for f in files for k in kinds
                    if f.endswith(f"/{entity}{k}.py") or f.endswith(f"/{entity.rstrip('s')}{k}.py")]
            if hits:
                return self._pick(hits, entity, recent_files, "tipo + entidade")
        # 4. referência vaga
        if VAGUE & set(words):
            if recent_files:
                return FocusResult("resolved", Target(recent_files[0]), reason="arquivo recente")
            return FocusResult("none", reason="referência vaga sem arquivo recente")
        return FocusResult("none", reason="sem alvo específico")

    def _entity(self, words: List[str], files: List[str]) -> Optional[str]:
        stems = {re.sub(r"_(model|controller|view)\.py$", "", f.rsplit("/", 1)[-1])
                 for f in files if re.search(r"_(model|controller|view)\.py$", f)}
        for w in words:
            for e in stems:
                if w in (e, e.rstrip("s")) or e in (w, w.rstrip("s")):
                    return e
        return None

    @staticmethod
    def _files_named(words: List[str], files: List[str]) -> List[Target]:
        out = []
        for w in words:
            if len(w) < 4 or w in COMMON:
                continue
            if "_" in w or w in {"routes", "settings", "config", "main", "app"}:
                hits = [f for f in files if f.rsplit("/", 1)[-1] in (f"{w}.py", w)
                        or f.rsplit("/", 1)[-1].startswith(w + "_")
                        or ("_" in w and f.rsplit("/", 1)[-1].startswith(w))]
                out.extend(Target(f) for f in hits if all(t.path != f for t in out))
        return out

    def _symbols_named(self, words: List[str], restrict: List[str]) -> List[Symbol]:
        found: List[Symbol] = []
        for w in words:
            if len(w) < 4 or w in COMMON or w in KIND_WORDS or w in VAGUE:
                continue
            for s in self.map.find(w, limit=50):
                if s.name.lower() != w:
                    continue  # só nome exato (sem diferenciar maiúsculas)
                if restrict and s.path not in restrict:
                    continue
                if all((x.path, x.line) != (s.path, s.line) for x in found):
                    found.append(s)
        # Método citado junto com sua classe: "ProdutosController.listar" → fica só o método
        methods = [s for s in found if s.kind == "method"]
        classes = {s.name for s in found if s.kind == "class"}
        if methods and classes:
            narrowed = [m for m in methods if m.parent in classes]
            if narrowed:
                return narrowed
        return found

    @staticmethod
    def _pick(cands: List[Target], entity: Optional[str], recent: Sequence[str],
              why: str) -> FocusResult:
        if len(cands) == 1:
            return FocusResult("resolved", cands[0], reason=why)
        if entity:
            by_entity = [c for c in cands if entity in c.path.rsplit("/", 1)[-1]
                         or (c.symbol and entity in (c.symbol.parent or "").lower())]
            if len(by_entity) == 1:
                return FocusResult("resolved", by_entity[0], reason=f"{why} + entidade")
            if by_entity:
                cands = by_entity
        for r in recent:  # o que já está na conversa desempata
            hits = [c for c in cands if c.path == r]
            if len(hits) == 1:
                return FocusResult("resolved", hits[0], reason=f"{why} + recente")
        return FocusResult("ambiguous", candidates=cands[:MAX_OPTIONS],
                           reason=f"{len(cands)} candidatos ({why})")


def ask_choice(result: FocusResult, ask: Optional[Callable[[str, str], str]]) -> FocusResult:
    """Pergunta ao usuário qual candidato; sem callback, devolve o resultado ambíguo."""
    if result.status != "ambiguous" or not ask:
        return result
    options = "\n".join(f"  {i}) {c.label}" for i, c in enumerate(result.candidates, 1))
    answer = (ask(f"A qual você se refere?\n{options}\n  0) nenhum / outro", "1") or "").strip()
    if answer.isdigit() and 1 <= int(answer) <= len(result.candidates):
        return FocusResult("resolved", result.candidates[int(answer) - 1], reason="escolha do usuário")
    low = answer.lower()
    match = [c for c in result.candidates if low and low in c.label.lower()]
    if len(match) == 1:
        return FocusResult("resolved", match[0], reason="escolha do usuário")
    return FocusResult("none", reason="usuário não escolheu")
