"""Permissões configuráveis do FLAI (.flai/permissions.yaml).

Níveis de ação e o modo de cada um:

    leitura     ler/listar/buscar arquivos, fleting list/status/doctor      padrão: permitir
    escrita     criar/editar arquivos, fleting create, db make             padrão: perguntar
    execucao    rodar código do projeto (fleting list routes, db seed)     padrão: perguntar
    destrutivo  apagar arquivos, db migrate/rollback                        padrão: perguntar

Modos: permitir | perguntar | negar  (aceita também allow | ask | deny).
"destrutivo" nunca fica em "permitir": no máximo "perguntar".

Escopo de arquivos: leitura e escrita SEMPRE dentro da pasta do projeto (safe_join);
`escrita_pastas` restringe ainda mais (ex.: ["app", "configs"]). Pastas protegidas
(.flai, .git, .venv...) nunca são acessíveis.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import yaml

from flai.core.security.paths import UnsafePathError, safe_join

PERMISSIONS_FILE = "permissions.yaml"
PROTECTED_DIRS = {".flai", ".git", ".venv", "venv", "__pycache__", "node_modules", "data"}


class Level(str, Enum):
    READ = "leitura"
    WRITE = "escrita"
    EXECUTE = "execucao"
    DESTRUCTIVE = "destrutivo"


class Mode(str, Enum):
    ALLOW = "permitir"
    ASK = "perguntar"
    DENY = "negar"

    @classmethod
    def parse(cls, value: str) -> "Mode":
        v = (value or "").strip().lower()
        aliases = {"allow": cls.ALLOW, "sim": cls.ALLOW, "ask": cls.ASK, "confirmar": cls.ASK,
                   "deny": cls.DENY, "nao": cls.DENY, "não": cls.DENY, "bloquear": cls.DENY}
        if v in aliases:
            return aliases[v]
        return cls(v)


DEFAULT_MODES: Dict[Level, Mode] = {
    Level.READ: Mode.ALLOW, Level.WRITE: Mode.ASK,
    Level.EXECUTE: Mode.ASK, Level.DESTRUCTIVE: Mode.ASK,
}

# ------------------------------------------------------------------ catálogo de ações
# Ferramentas do assistente
TOOL_LEVELS: Dict[str, Level] = {
    "listar_arquivos": Level.READ, "ler_arquivo": Level.READ, "buscar_no_codigo": Level.READ,
    "buscar_simbolo": Level.READ,
    "verificar_projeto": Level.READ,
    "editar_arquivo": Level.WRITE, "escrever_metodo": Level.WRITE, "criar_arquivo": Level.WRITE,
    "criar_listagem": Level.WRITE, "criar_crud": Level.WRITE,
    "fleting": Level.READ,  # o nível real é o do comando (FLETING_LEVELS)
}

# Comandos Fleting: (comando, subcomando)
FLETING_LEVELS: Dict[Tuple[str, ...], Level] = {
    ("info",): Level.READ, ("doctor",): Level.READ,
    ("list", "pages"): Level.READ, ("list", "views"): Level.READ,
    ("list", "models"): Level.READ, ("list", "controllers"): Level.READ,
    ("db", "status"): Level.READ,
    ("create", "page"): Level.WRITE, ("create", "view"): Level.WRITE,
    ("create", "model"): Level.WRITE, ("create", "controller"): Level.WRITE,
    ("db", "init"): Level.WRITE, ("db", "make"): Level.WRITE,
    ("list", "routes"): Level.EXECUTE,  # importa o código do projeto
    ("db", "seed"): Level.EXECUTE,
    ("delete", "page"): Level.DESTRUCTIVE, ("delete", "view"): Level.DESTRUCTIVE,
    ("delete", "model"): Level.DESTRUCTIVE, ("delete", "controller"): Level.DESTRUCTIVE,
    ("db", "migrate"): Level.DESTRUCTIVE, ("db", "rollback"): Level.DESTRUCTIVE,
}


def fleting_level(args: Sequence[str]) -> Level:
    args = [a.lower() for a in args if a]
    for key in (tuple(args[:2]), tuple(args[:1])):
        if key in FLETING_LEVELS:
            return FLETING_LEVELS[key]
    return Level.EXECUTE  # desconhecido: trata como execução


class PermissionDenied(PermissionError):
    """Ação bloqueada pela configuração de permissões."""


@dataclass
class Permissions:
    project_path: Path
    modes: Dict[Level, Mode] = field(default_factory=lambda: dict(DEFAULT_MODES))
    write_paths: List[str] = field(default_factory=lambda: ["."])
    read_paths: List[str] = field(default_factory=lambda: ["."])

    # -------------------------------------------------------------- persistência
    @property
    def file(self) -> Path:
        return Path(self.project_path) / ".flai" / PERMISSIONS_FILE

    @classmethod
    def load(cls, project_path: Path) -> "Permissions":
        perms = cls(Path(project_path).resolve())
        if perms.file.exists():
            try:
                data = yaml.safe_load(perms.file.read_text(encoding="utf-8")) or {}
                for name, mode in (data.get("niveis") or {}).items():
                    perms.set_mode(Level(name), Mode.parse(mode))
                perms.write_paths = list(data.get("escrita_pastas") or ["."])
                perms.read_paths = list(data.get("leitura_pastas") or ["."])
            except Exception as e:  # arquivo inválido: mantém padrões seguros
                print(f"⚠️ {perms.file} inválido ({e}); usando permissões padrão.")
        return perms

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "niveis": {lvl.value: self.modes[lvl].value for lvl in Level},
            "escrita_pastas": self.write_paths,
            "leitura_pastas": self.read_paths,
        }
        header = ("# Permissões do FLAI. Modos: permitir | perguntar | negar\n"
                  "# Pastas são relativas ao projeto ('.' = projeto inteiro).\n")
        self.file.write_text(header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                             encoding="utf-8")

    # -------------------------------------------------------------- modos
    def set_mode(self, level: Level, mode: Mode) -> Mode:
        if level is Level.DESTRUCTIVE and mode is Mode.ALLOW:
            mode = Mode.ASK  # ações destrutivas sempre confirmam
        self.modes[level] = mode
        return mode

    def mode(self, level: Level) -> Mode:
        return self.modes.get(level, DEFAULT_MODES[level])

    def mode_for_tool(self, tool: str) -> Mode:
        return self.mode(TOOL_LEVELS.get(tool, Level.WRITE))

    def mode_for_fleting(self, args: Sequence[str]) -> Mode:
        return self.mode(fleting_level(args))

    # -------------------------------------------------------------- caminhos
    def _check_scope(self, rel: str, scopes: List[str], what: str) -> Path:
        target = safe_join(self.project_path, rel)  # nunca fora do projeto
        parts = set(target.relative_to(self.project_path).parts)
        if parts & PROTECTED_DIRS:
            raise PermissionDenied(f"pasta protegida: {rel}")
        for scope in scopes:
            try:
                base = safe_join(self.project_path, scope)
            except UnsafePathError:
                continue
            if target == base or target.is_relative_to(base):
                return target
        raise PermissionDenied(f"{what} fora das pastas permitidas ({', '.join(scopes)}): {rel}")

    def check_read(self, rel: str) -> Path:
        if self.mode(Level.READ) is Mode.DENY:
            raise PermissionDenied("leitura de arquivos desabilitada")
        return self._check_scope(rel, self.read_paths, "leitura")

    def check_write(self, rel: str) -> Path:
        if self.mode(Level.WRITE) is Mode.DENY:
            raise PermissionDenied("escrita de arquivos desabilitada")
        return self._check_scope(rel, self.write_paths, "escrita")

    # -------------------------------------------------------------- listagem
    def describe(self) -> List[Dict[str, str]]:
        """Linhas para `flai permissions list` / `/permissoes`."""
        rows = []
        for lvl in Level:
            tools = sorted(t for t, l in TOOL_LEVELS.items() if l is lvl and t != "fleting")
            cmds = sorted("fleting " + " ".join(k) for k, l in FLETING_LEVELS.items() if l is lvl)
            rows.append({"nivel": lvl.value, "modo": self.mode(lvl).value,
                         "acoes": ", ".join(tools + cmds)})
        return rows


def decide(mode: Mode, confirm, question: str, preconfirmed: bool = False) -> Optional[str]:
    """None = pode executar; texto = motivo do bloqueio."""
    if mode is Mode.DENY:
        return "bloqueado pelas permissões (.flai/permissions.yaml)"
    if mode is Mode.ASK and not preconfirmed:
        if not (confirm and confirm(question)):
            return "cancelado"
    return None
