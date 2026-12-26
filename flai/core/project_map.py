# flai/core/project_map.py
"""
Project Map: mapa estrutural do projeto (Fase 3).

- Analisa .py com `ast`: classes, métodos, funções, imports e linha de cada símbolo.
- Cache em SQLite (.flai/project_map.db) com atualização incremental por mtime/tamanho:
  só arquivos alterados são relidos; removidos saem do mapa.
- Gera o "Mapa do código" para o prompt dentro de um orçamento de caracteres,
  priorizando arquivos em foco/recentes.
- Funciona em qualquer projeto Python (não só Fleting); rotas do Fleting são detectadas
  quando existe configs/routes.py.
"""
from __future__ import annotations

import ast
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from flai.core.security.permissions import PROTECTED_DIRS

SKIP_DIRS = PROTECTED_DIRS | {"build", "dist", ".mypy_cache", ".pytest_cache", "site",
                              "migrations_backup", ".tox", "env"}
MAX_FILE_BYTES = 400_000
SCHEMA_VERSION = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY, mtime REAL, size INTEGER, error TEXT, imports TEXT
);
CREATE TABLE IF NOT EXISTS symbols (
    path TEXT, kind TEXT, name TEXT, parent TEXT, line INTEGER, signature TEXT,
    end_line INTEGER
);
CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_symbols_path ON symbols(path);
"""


@dataclass
class Symbol:
    path: str
    kind: str        # class | method | function
    name: str
    parent: str      # classe dona (métodos)
    line: int
    signature: str
    end_line: int = 0


def _signature(node) -> str:
    args = [a.arg for a in node.args.args]
    if node.args.vararg:
        args.append("*" + node.args.vararg.arg)
    if node.args.kwarg:
        args.append("**" + node.args.kwarg.arg)
    return f"{node.name}({', '.join(args)})"


def parse_python(text: str, rel: str) -> tuple[List[Symbol], List[str]]:
    tree = ast.parse(text)
    symbols: List[Symbol] = []
    imports: List[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            symbols.append(Symbol(rel, "class", node.name, "", node.lineno,
                                  f"{node.name}({bases})" if bases else node.name,
                                  node.end_lineno or node.lineno))
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(Symbol(rel, "method", sub.name, node.name, sub.lineno,
                                          _signature(sub), sub.end_lineno or sub.lineno))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(Symbol(rel, "function", node.name, "", node.lineno, _signature(node),
                                  node.end_lineno or node.lineno))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(("." * node.level) + node.module)
    return symbols, sorted(set(imports))


class ProjectMap:
    def __init__(self, project_path: Path):
        self.project_path = Path(project_path).resolve()
        db_dir = self.project_path / ".flai"
        db_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = db_dir / "project_map.db"
        self._conn: Optional[sqlite3.Connection] = None

    # ------------------------------------------------------------ banco
    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
            if self._conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                # cache: formato antigo é descartado e refeito
                self._conn.executescript("DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS symbols;")
                self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._conn.executescript(SCHEMA)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ------------------------------------------------------------ varredura
    def _files(self) -> Iterable[Path]:
        for f in self.project_path.rglob("*.py"):
            rel_parts = f.relative_to(self.project_path).parts
            if any(p in SKIP_DIRS or p.startswith(".") for p in rel_parts[:-1]):
                continue
            if f.is_file() and f.stat().st_size <= MAX_FILE_BYTES:
                yield f

    def refresh(self) -> Dict[str, int]:
        """Atualiza só o que mudou. Retorna {"updated", "removed", "total"}."""
        known = {row[0]: (row[1], row[2]) for row in
                 self.conn.execute("SELECT path, mtime, size FROM files")}
        seen, updated = set(), 0
        for f in self._files():
            rel = f.relative_to(self.project_path).as_posix()
            seen.add(rel)
            st = f.stat()
            if known.get(rel) == (st.st_mtime, st.st_size):
                continue
            self._index_file(f, rel, st.st_mtime, st.st_size)
            updated += 1
        removed = [p for p in known if p not in seen]
        for rel in removed:
            self.conn.execute("DELETE FROM files WHERE path = ?", (rel,))
            self.conn.execute("DELETE FROM symbols WHERE path = ?", (rel,))
        if updated or removed:
            self.conn.commit()
        return {"updated": updated, "removed": len(removed), "total": len(seen)}

    def _index_file(self, f: Path, rel: str, mtime: float, size: int) -> None:
        self.conn.execute("DELETE FROM symbols WHERE path = ?", (rel,))
        error, symbols, imports = None, [], []
        try:
            symbols, imports = parse_python(f.read_text(encoding="utf-8", errors="replace"), rel)
        except SyntaxError as e:
            error = f"erro de sintaxe na linha {e.lineno}"
        except (OSError, ValueError) as e:
            error = str(e)
        self.conn.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?)",
                          (rel, mtime, size, error, json.dumps(imports)))
        self.conn.executemany("INSERT INTO symbols VALUES (?, ?, ?, ?, ?, ?, ?)",
                              [(s.path, s.kind, s.name, s.parent, s.line, s.signature, s.end_line)
                               for s in symbols])

    # ------------------------------------------------------------ consultas
    def files(self) -> List[str]:
        return [r[0] for r in self.conn.execute("SELECT path FROM files ORDER BY path")]

    def symbols(self, path: Optional[str] = None) -> List[Symbol]:
        q, args = "SELECT path, kind, name, parent, line, signature, end_line FROM symbols", ()
        if path:
            q, args = q + " WHERE path = ?", (path,)
        return [Symbol(*r) for r in self.conn.execute(q + " ORDER BY path, line", args)]

    def find(self, name: str, limit: int = 20) -> List[Symbol]:
        """Busca símbolo por nome (exato primeiro, depois parcial, sem diferenciar maiúsculas)."""
        rows = self.conn.execute(
            "SELECT path, kind, name, parent, line, signature, end_line FROM symbols "
            "WHERE lower(name) = lower(?) OR lower(name) LIKE lower(?) "
            "ORDER BY lower(name) != lower(?), path, line LIMIT ?",
            (name, f"%{name}%", name, limit))
        return [Symbol(*r) for r in rows]

    def imports(self, path: str) -> List[str]:
        row = self.conn.execute("SELECT imports FROM files WHERE path = ?", (path,)).fetchone()
        return json.loads(row[0]) if row and row[0] else []

    def dependents(self, path: str) -> List[str]:
        """Arquivos que importam o módulo de `path` (análise de impacto)."""
        module = path[:-3].replace("/", ".") if path.endswith(".py") else path
        if module.endswith(".__init__"):
            module = module[: -len(".__init__")]
        short = module.rsplit(".", 1)[-1]
        out = []
        for rel, imps in self.conn.execute("SELECT path, imports FROM files"):
            for imp in json.loads(imps or "[]"):
                if imp == module or imp.endswith("." + module) or imp.lstrip(".") == short \
                        or module.endswith("." + imp.lstrip(".")):
                    out.append(rel)
                    break
        return sorted(set(out) - {path})

    def class_methods(self, class_name: str, _seen: Optional[set] = None) -> List[tuple]:
        """[(classe_dona, Symbol)] dos métodos da classe, incluindo os herdados de classes
        base definidas no projeto (ex.: UsuariosModel → BaseModel)."""
        seen = _seen or set()
        if class_name in seen:
            return []
        seen.add(class_name)
        cls = next((s for s in self.find(class_name, limit=10)
                    if s.kind == "class" and s.name == class_name), None)
        if not cls:
            return []
        own = [(class_name, s) for s in self.symbols(cls.path)
               if s.kind == "method" and s.parent == class_name]
        names = {s.name for _, s in own}
        inherited = []
        m = re.match(r"\w+\((.*)\)$", cls.signature)
        for base in (m.group(1).split(",") if m else []):
            base = base.strip().split(".")[-1]
            for owner, s in self.class_methods(base, seen):
                if s.name not in names:
                    names.add(s.name)
                    inherited.append((owner, s))
        return own + inherited

    def errors(self) -> Dict[str, str]:
        return {p: e for p, e in self.conn.execute(
            "SELECT path, error FROM files WHERE error IS NOT NULL")}

    def routes(self) -> List[str]:
        """Rotas Fleting (configs/routes.py), se existirem."""
        f = self.project_path / "configs" / "routes.py"
        if not f.exists():
            return []
        text = f.read_text(encoding="utf-8", errors="replace")
        return sorted(set(re.findall(r"""["'](/[\w\-/<>:{}]*)["']""", text)))

    # ------------------------------------------------------------ prompt
    def outline(self, max_chars: int = 3000, focus: Sequence[str] = (),
                roots: Sequence[str] = ()) -> str:
        """Mapa compacto para o prompt: arquivos em foco primeiro, depois o resto.

        `roots` restringe às pastas (ex.: ["app", "configs"]); vazio = projeto todo.
        """
        self.refresh()
        by_file: Dict[str, List[Symbol]] = {}
        for s in self.symbols():
            by_file.setdefault(s.path, []).append(s)
        files = [p for p in self.files() if not roots or any(p == r or p.startswith(r.rstrip("/") + "/")
                                                            for r in roots)]
        focus_set = [p for p in focus if p in files]
        ordered = focus_set + [p for p in files if p not in focus_set]
        errors = self.errors()
        lines, used = [], 0
        for i, rel in enumerate(ordered):
            line = self._file_line(rel, by_file.get(rel, []), errors.get(rel))
            if used + len(line) > max_chars:
                lines.append(f"- ... +{len(ordered) - i} arquivos (use buscar_no_codigo/ler_arquivo)")
                break
            lines.append(line)
            used += len(line) + 1
        routes = self.routes()
        if routes:
            lines.append("Rotas: " + ", ".join(routes[:30]))
        return "\n".join(lines)

    @staticmethod
    def _file_line(rel: str, syms: List[Symbol], error: Optional[str]) -> str:
        if error:
            return f"- {rel}: ⚠️ {error}"
        parts = []
        methods: Dict[str, List[str]] = {}
        for s in syms:
            if s.kind == "method":
                methods.setdefault(s.parent, []).append(s.name)
        for s in syms:
            if s.kind == "class":
                ms = methods.get(s.name, [])
                more = f", +{len(ms) - 8}" if len(ms) > 8 else ""
                parts.append(f"class {s.name}({', '.join(ms[:8])}{more})")
            elif s.kind == "function":
                parts.append(f"def {s.name}")
        return f"- {rel}: {'; '.join(parts) or '(sem defs)'}"


# ---------------------------------------------------------------- visão geral (análise)
import sys as _sys

_STDLIB = set(getattr(_sys, "stdlib_module_names", ())) | {"__future__"}


def overview(pm: "ProjectMap", roots: Sequence[str] = ()) -> str:
    """Relatório do projeto montado só com o mapa (rápido, sem modelo de IA)."""
    pm.refresh()
    files = [p for p in pm.files() if not roots or any(p.startswith(r.rstrip("/") + "/") for r in roots)]
    if not files:
        return "Nenhum arquivo .py encontrado no projeto."
    syms = [s for s in pm.symbols() if s.path in set(files)]
    folders: Dict[str, int] = {}
    for f in files:
        folders[f.rsplit("/", 1)[0] if "/" in f else "."] = folders.get(
            f.rsplit("/", 1)[0] if "/" in f else ".", 0) + 1
    classes = [s for s in syms if s.kind == "class"]
    methods = [s for s in syms if s.kind == "method"]
    funcs = [s for s in syms if s.kind == "function"]
    local_roots = {f.split("/", 1)[0].removesuffix(".py") for f in pm.files()}
    external = sorted({imp.split(".")[0] for f in files for imp in pm.imports(f)
                       if not imp.startswith(".") and imp.split(".")[0] not in local_roots
                       and imp.split(".")[0] not in _STDLIB})
    lines = [f"## 📊 Visão geral do projeto ({pm.project_path.name})",
             f"- {len(files)} arquivos Python · {len(classes)} classes · {len(methods)} métodos · "
             f"{len(funcs)} funções"]
    lines.append("- Pastas: " + ", ".join(f"{d} ({n})" for d, n in sorted(folders.items())[:15]))
    layers = {"Models": "_model.py", "Controllers": "_controller.py", "Views": "_view.py"}
    for label, suffix in layers.items():
        names = [f.rsplit("/", 1)[-1][: -len(suffix)] for f in files if f.endswith(suffix)]
        if names:
            lines.append(f"- {label}: {', '.join(sorted(names))}")
    routes = pm.routes()
    if routes:
        lines.append(f"- Rotas: {', '.join(routes[:20])}")
    if external:
        lines.append(f"- Bibliotecas usadas: {', '.join(external[:20])}")
    big = sorted(files, key=lambda f: -sum(1 for s in syms if s.path == f))[:3]
    lines.append("- Arquivos com mais código: " + ", ".join(
        f"{f} ({sum(1 for s in syms if s.path == f)} defs)" for f in big))
    errors = {p: e for p, e in pm.errors().items() if p in set(files)}
    lines.append("- ⚠️ Erros de sintaxe: " + "; ".join(f"{p}: {e}" for p, e in errors.items())
                 if errors else "- ✅ Nenhum erro de sintaxe")
    example = next((f for f in files if f.endswith("_controller.py")), big[0] if big else files[0])
    lines.append(f"\nPergunte sobre uma parte, ex.: \"o que faz o "
                 f"{example.rsplit('/', 1)[-1].removesuffix('.py')}?\"")
    return "\n".join(lines)
