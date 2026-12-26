"""
RAG Manager — busca semântica local e leve.

- Embeddings: Ollama (`nomic-embed-text` por padrão). Usa `langchain_ollama.OllamaEmbeddings`
  quando instalado; senão chama a API `/api/embed` diretamente.
- Chunks: `langchain_text_splitters.RecursiveCharacterTextSplitter` quando instalado;
  senão um divisor interno por linhas.
- Índice: SQLite em `.flai/vectordb/index.db` (vetores float32 em BLOB, ~3 KB por trecho).
  Nada é carregado inteiro na memória; a busca lê os vetores em blocos. O antigo
  `index.json` é convertido automaticamente na primeira abertura (sem reembedar).

API pública mantida: is_available, index_project, search, get_context_for_prompt,
add_file, clear_index, get_index_stats.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import math
import shutil
import sqlite3
from array import array
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_EMBED_MODEL = "nomic-embed-text"
INDEX_EXTENSIONS = {".py", ".md", ".toml", ".yml", ".yaml", ".txt"}
SKIP_DIRS = {".flai", ".venv", "venv", "env", "__pycache__", "node_modules", ".git",
             "data", "build", "dist", "assets", "logs"}
MAX_FILE_BYTES = 200 * 1024
EMBED_BATCH = 16
SEARCH_BATCH = 512
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, digest TEXT);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, content TEXT NOT NULL, vector BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
"""


def _pack(v: List[float]) -> bytes:
    return array("f", v).tobytes()


def _unpack(blob: bytes) -> List[float]:
    a = array("f")
    a.frombytes(blob)
    return a.tolist()


def _dot_blob(q: List[float], blob: bytes) -> float:
    a = array("f")
    a.frombytes(blob)
    return sum(x * y for x, y in zip(q, a))


def _norm(v: List[float]) -> List[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _dot(a: List[float], b: List[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def simple_split(text: str, chunk_size: int, overlap: int) -> List[str]:
    """Divide por linhas respeitando chunk_size (caracteres) com sobreposição."""
    lines = text.splitlines(keepends=True)
    chunks, cur = [], ""
    for line in lines:
        while len(line) > chunk_size:  # linha gigante
            chunks.append(line[:chunk_size])
            line = line[chunk_size - overlap:]
        if len(cur) + len(line) > chunk_size and cur:
            chunks.append(cur)
            cur = cur[-overlap:] if overlap else ""
        cur += line
    if cur.strip():
        chunks.append(cur)
    return [c for c in chunks if c.strip()]


class RAGManager:
    """Indexa e busca o código do projeto com embeddings locais."""

    def __init__(self, project_path: Path, embed_model: Optional[str] = None,
                 chunk_size: Optional[int] = None, chunk_overlap: Optional[int] = None,
                 embed_fn: Optional[Callable[[List[str]], List[List[float]]]] = None,
                 root: Optional[Path] = None, index_path: Optional[Path] = None,
                 extensions: Optional[set] = None, skip_dirs: Optional[set] = None):
        """
        project_path: projeto Fleting (lê .flai/config.json)
        root:         pasta a indexar (padrão: o projeto; para documentações, a pasta baixada)
        index_path:   onde salvar o índice (padrão: .flai/vectordb)
        """
        self.project_path = Path(project_path)
        self.root = Path(root) if root else self.project_path
        self.extensions = extensions or INDEX_EXTENSIONS
        self.skip_dirs = SKIP_DIRS if skip_dirs is None else skip_dirs
        self.index_path = Path(index_path) if index_path else self.project_path / ".flai" / "vectordb"
        self.index_db = self.index_path / "index.db"
        self.legacy_json = self.index_path / "index.json"
        self.index_file = self.index_db  # compatibilidade
        self._db: Optional[sqlite3.Connection] = None
        cfg = self._load_rag_config()
        self.embed_model = embed_model or cfg.get("embedding_model", DEFAULT_EMBED_MODEL)
        self.chunk_size = int(chunk_size or cfg.get("chunk_size", 1000))
        self.chunk_overlap = int(chunk_overlap if chunk_overlap is not None else cfg.get("chunk_overlap", 200))
        self._embed_fn = embed_fn
        self.backend = "custom" if embed_fn else None
        self.last_error: Optional[str] = None

    # --------------------------------------------------------------- config
    def _load_rag_config(self) -> Dict[str, Any]:
        cfg_file = self.project_path / ".flai" / "config.json"
        try:
            return json.loads(cfg_file.read_text(encoding="utf-8")).get("rag", {}) or {}
        except Exception:
            return {}

    # ----------------------------------------------------------- embeddings
    def _embedder(self) -> Callable[[List[str]], List[List[float]]]:
        if self._embed_fn:
            return self._embed_fn
        try:
            from langchain_ollama import OllamaEmbeddings
            lc = OllamaEmbeddings(model=self.embed_model, base_url=OLLAMA_URL)
            self.backend = "langchain-ollama"
            self._embed_fn = lc.embed_documents
        except ImportError:
            self.backend = "ollama-http"
            self._embed_fn = self._embed_http
        return self._embed_fn

    def _embed_http(self, texts: List[str]) -> List[List[float]]:
        import requests
        r = requests.post(f"{OLLAMA_URL}/api/embed",
                          json={"model": self.embed_model, "input": texts}, timeout=300)
        if r.status_code != 200:
            raise RuntimeError(f"Ollama /api/embed {r.status_code}: {r.text[:200]}")
        return r.json()["embeddings"]

    @property
    def _prefixes(self) -> tuple:
        """nomic-embed-text foi treinado com prefixos de tarefa; melhora bastante a busca."""
        if "nomic" in self.embed_model and self.backend != "custom":
            return ("search_document: ", "search_query: ")
        return ("", "")

    @property
    def index_key(self) -> str:
        """Identifica modelo + formato; se mudar, o índice é refeito."""
        return self.embed_model + ("+prefix" if self._prefixes[0] else "")

    def _embed(self, texts: List[str], kind: str = "document") -> List[List[float]]:
        fn = self._embedder()
        prefix = self._prefixes[0 if kind == "document" else 1]
        texts = [prefix + t for t in texts]
        out: List[List[float]] = []
        for i in range(0, len(texts), EMBED_BATCH):
            out.extend(_norm(v) for v in fn(texts[i:i + EMBED_BATCH]))
        return out

    def _split(self, text: str) -> List[str]:
        try:
            from langchain_text_splitters import RecursiveCharacterTextSplitter
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size, chunk_overlap=self.chunk_overlap,
                separators=["\nclass ", "\ndef ", "\n\n", "\n", " ", ""])
            return [c for c in splitter.split_text(text) if c.strip()]
        except ImportError:
            return simple_split(text, self.chunk_size, self.chunk_overlap)

    # ---------------------------------------------------------------- índice
    def is_available(self) -> bool:
        """Disponível se o Ollama responde e o modelo de embedding existe."""
        if self._embed_fn and self.backend == "custom":
            return True
        try:
            import requests
            r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
            names = {m["name"] for m in r.json().get("models", [])}
            ok = self.embed_model in names or f"{self.embed_model}:latest" in names
            if not ok:
                self.last_error = (f"Modelo de embedding '{self.embed_model}' não instalado. "
                                   f"Execute: ollama pull {self.embed_model}")
            return ok
        except Exception as e:
            self.last_error = f"Ollama indisponível: {e}"
            return False

    # ------------------------------------------------------------- SQLite
    @property
    def db(self) -> sqlite3.Connection:
        if self._db is None:
            self.index_path.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(self.index_db, check_same_thread=False)
            self._db.executescript(SCHEMA)
            self._migrate_json()
        return self._db

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def _meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def _set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def _migrate_json(self) -> None:
        """Converte o índice antigo (index.json) uma única vez, sem reembedar."""
        if not self.legacy_json.exists() or self._db.execute("SELECT 1 FROM files LIMIT 1").fetchone():
            return
        try:
            old = json.loads(self.legacy_json.read_text(encoding="utf-8"))
            with self._db:
                self._db.execute("INSERT OR REPLACE INTO meta VALUES ('model', ?)",
                                 (old.get("model", ""),))
                self._db.executemany("INSERT OR REPLACE INTO files VALUES (?, ?)",
                                     list(old.get("files", {}).items()))
                self._db.executemany(
                    "INSERT INTO chunks (source, content, vector) VALUES (?, ?, ?)",
                    [(c["source"], c["content"], _pack(c["vector"])) for c in old.get("chunks", [])])
            self.legacy_json.unlink()
            meta = self.index_path / "metadata.json"
            if meta.exists():
                meta.unlink()
        except Exception as e:  # JSON corrompido: ignora e reindexa normalmente
            self.last_error = f"migração do index.json falhou: {e}"

    def save(self) -> None:
        """Grava as alterações pendentes (use após add_file em lote)."""
        self._set_meta("model", self.index_key)
        self._set_meta("updated_at", datetime.now().isoformat())
        self._set_meta("backend", self.backend or "")
        self.db.commit()

    def chunk_count(self, source: Optional[str] = None) -> int:
        if source:
            return self.db.execute("SELECT COUNT(*) FROM chunks WHERE source = ?", (source,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

    def sources(self) -> List[str]:
        return [r[0] for r in self.db.execute("SELECT path FROM files ORDER BY path")]

    def vectors(self, limit: int = 1) -> List[List[float]]:
        return [_unpack(r[0]) for r in self.db.execute("SELECT vector FROM chunks LIMIT ?", (limit,))]

    def _project_files(self) -> List[Path]:
        files = []
        if not self.root.exists():
            return files
        for f in self.root.rglob("*"):
            rel = f.relative_to(self.root)
            if any(part in self.skip_dirs for part in rel.parts[:-1]):
                continue
            if f.is_file() and f.suffix in self.extensions and f.stat().st_size <= MAX_FILE_BYTES:
                files.append(f)
        return sorted(files)

    def _rel(self, file_path: Path) -> str:
        try:
            return Path(file_path).resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return Path(file_path).resolve().as_posix()

    def add_file(self, file_path: Path, verbose: bool = False, commit: bool = True) -> bool:
        """(Re)indexa um arquivo; ignora se o conteúdo não mudou."""
        file_path = Path(file_path)
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            self.last_error = str(e)
            return False
        key = self._rel(file_path)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        row = self.db.execute("SELECT digest FROM files WHERE path = ?", (key,)).fetchone()
        if row and row[0] == digest and self._meta("model") == self.index_key:
            return True
        chunks = self._split(text)
        vectors = self._embed(chunks) if chunks else []
        self.db.execute("DELETE FROM chunks WHERE source = ?", (key,))
        self.db.executemany("INSERT INTO chunks (source, content, vector) VALUES (?, ?, ?)",
                            [(key, c, _pack(v)) for c, v in zip(chunks, vectors)])
        self.db.execute("INSERT OR REPLACE INTO files VALUES (?, ?)", (key, digest))
        if commit:
            self.save()
        if verbose:
            print(f"  📄 {key}: {len(chunks)} chunks")
        return True

    def index_project(self, verbose: bool = True) -> bool:
        if not self.is_available():
            if verbose:
                print(f"⚠️ {self.last_error}")
            return False
        try:
            self._embedder()  # define o backend antes de comparar o formato
            if self._meta("model") not in (None, self.index_key):  # modelo/formato trocou
                self.db.execute("DELETE FROM chunks")
                self.db.execute("DELETE FROM files")
            self._set_meta("model", self.index_key)
            files = self._project_files()
            current = {self._rel(f) for f in files}
            for gone in set(self.sources()) - current:  # arquivos removidos
                self.db.execute("DELETE FROM files WHERE path = ?", (gone,))
                self.db.execute("DELETE FROM chunks WHERE source = ?", (gone,))
            if verbose:
                print(f"📚 Indexando {len(files)} arquivos com '{self.embed_model}'...")
            for f in files:
                self.add_file(f, verbose=verbose, commit=False)
            self.save()
            if verbose:
                print(f"✅ {self.chunk_count()} chunks indexados ({self.backend})")
            return True
        except Exception as e:
            self.db.rollback()
            self.last_error = str(e)
            if verbose:
                print(f"❌ Erro na indexação: {e}")
            return False

    def search(self, query: str, k: int = 5, verbose: bool = False,
               prefix: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retorna [{source, content, score, similarity}] — score = distância (0 = idêntico).

        prefix: restringe a arquivos que começam com o caminho (ex.: "app/").
        Lê os vetores em blocos (não carrega o índice inteiro na memória)."""
        if not query.strip() or not self.index_db.exists() or not self.chunk_count():
            return []
        try:
            q = self._embed([query], kind="query")[0]
        except Exception as e:
            self.last_error = str(e)
            if verbose:
                print(f"❌ Erro na busca: {e}")
            return []
        sql, args = "SELECT id, vector FROM chunks", ()
        if prefix:
            sql, args = sql + " WHERE source LIKE ?", (prefix.rstrip("/") + "/%",)
        best: List[tuple] = []  # heap (similaridade, id) com os k melhores
        cur = self.db.execute(sql, args)
        while True:
            rows = cur.fetchmany(SEARCH_BATCH)
            if not rows:
                break
            for cid, blob in rows:
                s = _dot_blob(q, blob)
                if len(best) < k:
                    heapq.heappush(best, (s, cid))
                elif s > best[0][0]:
                    heapq.heapreplace(best, (s, cid))
        best.sort(reverse=True)
        out = []
        for s, cid in best:
            source, content = self.db.execute(
                "SELECT source, content FROM chunks WHERE id = ?", (cid,)).fetchone()
            out.append({"source": source, "content": content, "score": round(1 - s, 4),
                        "similarity": round(s, 4)})
        return out

    def get_context_for_prompt(self, query: str, max_tokens: int = 1500, k: int = 3) -> str:
        parts, total = [], 0
        for r in self.search(query, k=k):
            part = f"### {r['source']}\n```python\n{r['content']}\n```"
            if total + len(part) > max_tokens * 3:  # ~3 caracteres por token
                break
            parts.append(part)
            total += len(part)
        return ("## 📚 Contexto do código\n" + "\n".join(parts)) if parts else ""

    def clear_index(self, verbose: bool = False) -> bool:
        try:
            self.close()
            if self.index_path.exists():
                shutil.rmtree(self.index_path)
            return True
        except Exception as e:
            if verbose:
                print(f"❌ Erro ao limpar índice: {e}")
            return False

    def get_index_stats(self) -> Dict[str, Any]:
        stats = {"exists": False, "is_available": None, "path": str(self.index_path),
                 "embedding_model": self.embed_model}
        if not self.index_db.exists() and not self.legacy_json.exists():
            return stats
        try:
            files = self.db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            chunks = self.chunk_count()
            stats.update({"exists": chunks > 0, "total_documents": files, "total_chunks": chunks,
                          "backend": self._meta("backend") or self.backend,
                          "updated_at": self._meta("updated_at"),
                          "size_bytes": self.index_db.stat().st_size})
        except sqlite3.Error as e:
            stats["error"] = str(e)
        return stats
