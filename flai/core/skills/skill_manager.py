# flai/core/skills/skill_manager.py
"""
Gerenciador de Skills do FLAI (mesmo modelo do IntentManager).

Uma skill reúne, para um contexto (Fleting, Django, FastAPI, SQL, documentação...):
- instruções de sistema para o modelo;
- ids de documentações do ContextManager usadas no RAG;
- gatilhos (palavras/regex) e arquivos que identificam o projeto;
- ferramentas permitidas (ex.: "fleting_cli") e intenções habilitadas.

Persistência: .flai/skills/<nome>.yaml (+ <nome>.md opcional com instruções longas).
Seleção: skill fixada pelo usuário > gatilho na mensagem > detecção por arquivos > fallback.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from flai.core.security import safe_join, safe_name

FALLBACK_SKILL = "python-geral"
PINNED_FILE = "active.yaml"


@dataclass
class SkillDefinition:
    """Definição de uma skill."""
    name: str
    description: str = ""
    instructions: str = ""
    contexts: List[str] = field(default_factory=list)      # ids do ContextManager
    triggers: List[str] = field(default_factory=list)      # palavras ou regex (prefixo "re:")
    detect_files: List[str] = field(default_factory=list)  # "manage.py" ou "pyproject.toml:fastapi"
    tools: List[str] = field(default_factory=list)         # ferramentas permitidas
    intents: List[str] = field(default_factory=list)       # intenções habilitadas
    model: Optional[str] = None                            # modelo preferido (opcional)
    map_roots: List[str] = field(default_factory=list)     # pastas do mapa do código ([] = todas)
    priority: int = 0                                      # maior vence empate
    enabled: bool = True
    builtin: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name, "description": self.description,
            "instructions": self.instructions, "contexts": self.contexts,
            "triggers": self.triggers, "detect_files": self.detect_files,
            "tools": self.tools, "intents": self.intents, "model": self.model,
            "map_roots": self.map_roots,
            "priority": self.priority, "enabled": self.enabled, "builtin": self.builtin,
            "metadata": self.metadata, "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SkillDefinition":
        return cls(
            name=data["name"], description=data.get("description", ""),
            instructions=data.get("instructions", ""),
            contexts=list(data.get("contexts") or []),
            triggers=list(data.get("triggers") or []),
            detect_files=list(data.get("detect_files") or []),
            tools=list(data.get("tools") or []),
            intents=list(data.get("intents") or []),
            model=data.get("model"), map_roots=list(data.get("map_roots") or []),
            priority=int(data.get("priority", 0)),
            enabled=bool(data.get("enabled", True)), builtin=bool(data.get("builtin", False)),
            metadata=dict(data.get("metadata") or {}),
            created_at=data.get("created_at", ""), updated_at=data.get("updated_at", ""),
        )

    def allows_tool(self, tool: str) -> bool:
        return "*" in self.tools or tool in self.tools


FLETING_INSTRUCTIONS = """Projeto Fleting (Python + Flet, MVC).
Estrutura Fleting: app/models/<nome>_model.py, app/controllers/<nome>_controller.py,
app/views/pages/<nome>_view.py, rotas em configs/routes.py, migrations/ e seeds/.
Comandos da CLI: fleting create page|view|model|controller <nome>, fleting delete ...,
fleting list pages|models|controllers|routes, fleting db init|make <nome>|migrate|rollback|status|seed,
fleting doctor, fleting run.
O projeto usa Flet {flet_version}: siga a API desta versão (ex.: ft.run, ft.Button, page.show_dialog).
Não invente comandos ou APIs que não estejam listados acima."""

PYTHON_INSTRUCTIONS = """Projeto Python genérico.
Siga as convenções já usadas no projeto (estrutura, nomes, dependências do pyproject/requirements).
Não sugira comandos de frameworks que o projeto não usa."""

DEFAULT_SKILLS = [
    SkillDefinition(
        name="fleting", description="Projetos Fleting (Flet + MVC + CLI fleting)",
        instructions=FLETING_INSTRUCTIONS,
        contexts=["fleting_docs", "flet_docs"],
        # Só nomes explícitos: "criar crud" sozinho não deve ativar Fleting fora de projeto Fleting
        triggers=["fleting", "flet"],
        detect_files=["configs/routes.py", "app/views/pages", "pyproject.toml:fleting",
                      "requirements.txt:fleting"],
        tools=["fleting_cli", "files", "rag"],
        intents=["create_crud", "create_page", "create_model", "fleting_command"],
        map_roots=["app", "configs"],
        priority=10, builtin=True,
    ),
    SkillDefinition(
        name=FALLBACK_SKILL, description="Qualquer projeto Python (fallback)",
        instructions=PYTHON_INSTRUCTIONS, contexts=[],
        triggers=[], detect_files=["pyproject.toml", "requirements.txt", "setup.py"],
        tools=["files", "rag"], intents=[], priority=0, builtin=True,
    ),
]


class SkillManager:
    """Gerencia as skills do FLAI para um projeto."""

    def __init__(self, project_path: Optional[Path] = None):
        self.project_path = Path(project_path or Path.cwd())
        self.skills_dir = self.project_path / ".flai" / "skills"
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self.skills: Dict[str, SkillDefinition] = {}
        self.pinned: Optional[str] = None
        self._detected_cache: Optional[List[str]] = None
        self._load()
        self._ensure_defaults()

    # ---------------------------------------------------------------- persistência
    def _file(self, name: str) -> Path:
        return safe_join(self.skills_dir, f"{safe_name(name)}.yaml")

    def _load(self) -> None:
        for f in sorted(self.skills_dir.glob("*.yaml")):
            if f.name == PINNED_FILE:
                continue
            try:
                skill = SkillDefinition.from_dict(yaml.safe_load(f.read_text(encoding="utf-8")))
                md = f.with_suffix(".md")
                if md.exists():  # instruções longas em arquivo separado
                    skill.instructions = md.read_text(encoding="utf-8")
                self.skills[skill.name] = skill
            except Exception as e:  # arquivo inválido não derruba o FLAI
                print(f"Erro ao carregar skill {f.name}: {e}")
        pf = self.skills_dir / PINNED_FILE
        if pf.exists():
            try:
                self.pinned = (yaml.safe_load(pf.read_text(encoding="utf-8")) or {}).get("pinned")
            except Exception:
                self.pinned = None

    def _save(self, skill: SkillDefinition) -> None:
        data = skill.to_dict()
        if self._file(skill.name).with_suffix(".md").exists():
            data.pop("instructions")  # mantém o .md como fonte das instruções
        self._file(skill.name).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                                          encoding="utf-8")
        self.skills[skill.name] = skill

    def _save_pinned(self) -> None:
        (self.skills_dir / PINNED_FILE).write_text(yaml.safe_dump({"pinned": self.pinned}),
                                                   encoding="utf-8")

    def _ensure_defaults(self) -> None:
        now = datetime.now().isoformat()
        for d in DEFAULT_SKILLS:
            if d.name not in self.skills:
                skill = SkillDefinition.from_dict(d.to_dict())
                skill.created_at = skill.updated_at = now
                self._save(skill)

    # ---------------------------------------------------------------- CRUD
    def add_skill(self, skill: SkillDefinition, overwrite: bool = False) -> bool:
        safe_name(skill.name)  # valida
        if skill.name in self.skills and not overwrite:
            return False
        now = datetime.now().isoformat()
        skill.created_at = skill.created_at or now
        skill.updated_at = now
        self._save(skill)
        return True

    def update_skill(self, name: str, **changes) -> bool:
        skill = self.skills.get(name)
        if not skill:
            return False
        for k, v in changes.items():
            if hasattr(skill, k) and k not in ("name", "created_at"):
                setattr(skill, k, v)
        skill.updated_at = datetime.now().isoformat()
        self._save(skill)
        return True

    def delete_skill(self, name: str) -> bool:
        skill = self.skills.get(name)
        if not skill or skill.builtin:
            return False  # skills padrão só podem ser desabilitadas
        f = self._file(name)
        if f.exists():
            f.unlink()
        md = f.with_suffix(".md")
        if md.exists():
            md.unlink()
        del self.skills[name]
        if self.pinned == name:
            self.unpin()
        return True

    def enable_skill(self, name: str, enabled: bool = True) -> bool:
        return self.update_skill(name, enabled=enabled)

    def get_skill(self, name: str) -> Optional[SkillDefinition]:
        return self.skills.get(name)

    def list_skills(self, enabled_only: bool = False) -> List[SkillDefinition]:
        items = [s for s in self.skills.values() if s.enabled or not enabled_only]
        return sorted(items, key=lambda s: (-s.priority, s.name))

    # ---------------------------------------------------------------- seleção
    def pin(self, name: str) -> bool:
        skill = self.skills.get(name)
        if not skill or not skill.enabled:
            return False
        self.pinned = name
        self._save_pinned()
        return True

    def unpin(self) -> None:
        self.pinned = None
        self._save_pinned()

    def _file_matches(self, rule: str) -> bool:
        path, _, needle = rule.partition(":")
        try:
            target = safe_join(self.project_path, path)
        except Exception:
            return False
        if not target.exists():
            return False
        if not needle:
            return True
        if target.is_dir():
            return False
        try:
            return needle.lower() in target.read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            return False

    def detect_skills(self, refresh: bool = False) -> List[str]:
        """Skills cujos arquivos de detecção existem no projeto (maior prioridade primeiro)."""
        if self._detected_cache is None or refresh:
            found = [s for s in self.list_skills(enabled_only=True)
                     if s.detect_files and any(self._file_matches(r) for r in s.detect_files)]
            self._detected_cache = [s.name for s in found]
        return list(self._detected_cache)

    @staticmethod
    def _trigger_hits(skill: SkillDefinition, text: str) -> int:
        low = text.lower()
        hits = 0
        for t in skill.triggers:
            if t.startswith("re:"):
                try:
                    hits += bool(re.search(t[3:], low))
                except re.error:
                    continue
            elif re.search(rf"\b{re.escape(t.lower())}\b", low):
                hits += 1
        return hits

    def select_skills(self, text: str = "", limit: int = 1) -> List[SkillDefinition]:
        """Escolhe a(s) skill(s) para a mensagem.

        Ordem: fixada (/skill use) > gatilhos na mensagem > detecção no projeto > fallback.
        """
        enabled = {s.name: s for s in self.list_skills(enabled_only=True)}
        chosen: List[SkillDefinition] = []

        def add(name: Optional[str]) -> None:
            if name in enabled and enabled[name] not in chosen:
                chosen.append(enabled[name])

        add(self.pinned)
        if text:
            scored = [(self._trigger_hits(s, text), s.priority, s.name) for s in enabled.values()]
            for hits, _, name in sorted(scored, reverse=True):
                if hits:
                    add(name)
        for name in self.detect_skills():
            add(name)
        add(FALLBACK_SKILL)
        if not chosen and enabled:
            chosen.append(next(iter(enabled.values())))
        return chosen[:max(1, limit)]

    def active_skill(self, text: str = "") -> Optional[SkillDefinition]:
        found = self.select_skills(text, limit=1)
        return found[0] if found else None

    # ---------------------------------------------------------------- prompt
    @staticmethod
    def render_instructions(skill: SkillDefinition, **values: str) -> str:
        text = skill.instructions
        for k, v in values.items():
            text = text.replace("{" + k + "}", v)
        return text

    def build_prompt(self, skills: List[SkillDefinition], max_chars: int = 2500,
                     **values: str) -> str:
        """Instruções das skills, cortadas para caber no orçamento de tokens."""
        parts = [f"## Skill: {s.name}\n{self.render_instructions(s, **values)}" for s in skills]
        text = "\n\n".join(parts)
        return text if len(text) <= max_chars else text[:max_chars].rstrip() + "\n…"

    # ---------------------------------------------------------------- import/export
    def export_skills(self, format: str = "yaml") -> str:
        data = {"version": "1.0.0", "exported_at": datetime.now().isoformat(),
                "skills": {n: s.to_dict() for n, s in self.skills.items()}}
        if format == "yaml":
            return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        return json.dumps(data, indent=2, ensure_ascii=False)

    def import_skills(self, data: str, format: str = "yaml", overwrite: bool = False) -> int:
        loaded = yaml.safe_load(data) if format == "yaml" else json.loads(data)
        count = 0
        for item in (loaded or {}).get("skills", {}).values():
            skill = SkillDefinition.from_dict(item)
            skill.builtin = False if skill.name not in self.skills else self.skills[skill.name].builtin
            if self.add_skill(skill, overwrite=overwrite):
                count += 1
        return count
