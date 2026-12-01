"""Project Map (Fase 3): símbolos, imports, cache incremental e outline."""
import os
import time

import pytest

from flai.core.project_map import ProjectMap


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "app" / "models").mkdir(parents=True)
    (tmp_path / "app" / "controllers").mkdir(parents=True)
    (tmp_path / "configs").mkdir()
    (tmp_path / ".venv").mkdir()
    (tmp_path / "app" / "models" / "produtos_model.py").write_text(
        "class ProdutosModel:\n    def all(self):\n        return []\n", encoding="utf-8")
    (tmp_path / "app" / "controllers" / "produtos_controller.py").write_text(
        "from app.models.produtos_model import ProdutosModel\n\n"
        "class ProdutosController:\n    def __init__(self, model=None):\n        self.model = model\n"
        "    def listar(self, *args, **kw):\n        return self.model.all()\n", encoding="utf-8")
    (tmp_path / "configs" / "routes.py").write_text(
        'routes = [{"path": "/"}, {"path": "/produtos"}]\n', encoding="utf-8")
    (tmp_path / "util.py").write_text("def helper(x):\n    return x\n", encoding="utf-8")
    (tmp_path / ".venv" / "lib.py").write_text("def ignorar(): pass\n", encoding="utf-8")
    return tmp_path


def test_symbols_and_signatures(proj):
    pm = ProjectMap(proj)
    stats = pm.refresh()
    assert stats["total"] == 4 and stats["updated"] == 4          # .venv ignorada
    hit = pm.find("listar")[0]
    assert (hit.path, hit.kind, hit.parent, hit.line) == (
        "app/controllers/produtos_controller.py", "method", "ProdutosController", 6)
    assert hit.signature == "listar(self, *args, **kw)"
    assert pm.find("produtoscontroller")[0].kind == "class"       # sem diferenciar maiúsculas
    assert not pm.find("ignorar")


def test_imports_and_dependents(proj):
    pm = ProjectMap(proj)
    pm.refresh()
    assert pm.imports("app/controllers/produtos_controller.py") == ["app.models.produtos_model"]
    assert pm.dependents("app/models/produtos_model.py") == ["app/controllers/produtos_controller.py"]


def test_incremental_refresh(proj):
    pm = ProjectMap(proj)
    pm.refresh()
    assert pm.refresh()["updated"] == 0                           # nada mudou
    f = proj / "util.py"
    f.write_text("def helper(x):\n    return x\n\ndef novo():\n    pass\n", encoding="utf-8")
    os.utime(f, (time.time() + 5, time.time() + 5))
    assert pm.refresh()["updated"] == 1
    assert pm.find("novo")
    f.unlink()
    assert pm.refresh()["removed"] == 1 and not pm.find("helper")


def test_cache_survives_new_instance(proj):
    ProjectMap(proj).refresh()
    assert ProjectMap(proj).refresh()["updated"] == 0


def test_syntax_error_reported(proj):
    (proj / "quebrado.py").write_text("def x(:\n", encoding="utf-8")
    pm = ProjectMap(proj)
    pm.refresh()
    assert "quebrado.py" in pm.errors()
    assert "erro de sintaxe" in pm.outline()


def test_outline_roots_budget_and_routes(proj):
    pm = ProjectMap(proj)
    full = pm.outline()
    assert "util.py: def helper" in full
    assert "class ProdutosController(__init__, listar)" in full
    assert "Rotas: /, /produtos" in full
    only_app = pm.outline(roots=["app", "configs"])
    assert "util.py" not in only_app and "produtos_model.py" in only_app
    tiny = pm.outline(max_chars=60)
    assert "+" in tiny and len(tiny) < 300


def test_tool_buscar_simbolo(proj):
    from flai.core.assistant.tools import ToolBox

    class Exec:
        project_path = proj

    out = ToolBox(proj, Exec()).run("buscar_simbolo", {"nome": "ProdutosModel.all"})
    assert "app/models/produtos_model.py:2" in out
    assert "Importado por: app/controllers/produtos_controller.py" in out
