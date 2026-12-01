"""Permissões configuráveis (.flai/permissions.yaml)."""
import pytest

from flai.core.assistant.tools import ToolBox
from flai.core.security.permissions import (Level, Mode, PermissionDenied, Permissions,
                                            fleting_level)


class FakeExec:
    project_path = None


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "configs").mkdir()
    (tmp_path / "app" / "a.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def tb(proj, answer=True):
    asked = []
    box = ToolBox(proj, FakeExec(), confirm=lambda q: asked.append(q) or answer)
    return box, asked


def test_defaults_and_persistence(proj):
    p = Permissions.load(proj)
    assert p.mode(Level.READ) is Mode.ALLOW and p.mode(Level.WRITE) is Mode.ASK
    p.set_mode(Level.EXECUTE, Mode.DENY)
    p.write_paths = ["app"]
    p.save()
    again = Permissions.load(proj)
    assert again.mode(Level.EXECUTE) is Mode.DENY and again.write_paths == ["app"]


def test_destructive_never_allow(proj):
    p = Permissions.load(proj)
    assert p.set_mode(Level.DESTRUCTIVE, Mode.ALLOW) is Mode.ASK


def test_mode_aliases():
    assert Mode.parse("allow") is Mode.ALLOW and Mode.parse("deny") is Mode.DENY
    assert Mode.parse("perguntar") is Mode.ASK


@pytest.mark.parametrize("args,level", [
    (["list", "pages"], Level.READ), (["create", "page", "x"], Level.WRITE),
    (["list", "routes"], Level.EXECUTE), (["db", "migrate"], Level.DESTRUCTIVE),
    (["algo", "novo"], Level.EXECUTE),
])
def test_fleting_levels(args, level):
    assert fleting_level(args) is level


def test_write_confined_to_configured_folders(proj):
    p = Permissions.load(proj)
    p.write_paths = ["app"]
    p.save()
    box, _ = tb(proj)
    assert box.run("criar_arquivo", {"caminho": "app/b.py", "conteudo": "y = 2"}).startswith("OK")
    out = box.run("criar_arquivo", {"caminho": "configs/c.py", "conteudo": "z = 3"})
    assert out.startswith("BLOQUEADO") and not (proj / "configs" / "c.py").exists()
    assert box.run("ler_arquivo", {"caminho": "configs"}) is not None  # leitura segue liberada


def test_never_outside_project(proj):
    with pytest.raises(Exception):
        Permissions.load(proj).check_write("../fora.py")
    with pytest.raises(PermissionDenied):
        Permissions.load(proj).check_write(".git/config")


def test_write_deny_blocks_tools(proj):
    p = Permissions.load(proj)
    p.set_mode(Level.WRITE, Mode.DENY)
    p.save()
    box, _ = tb(proj)
    assert box.run("criar_arquivo", {"caminho": "app/b.py", "conteudo": "y"}).startswith("BLOQUEADO")
    assert box.run("ler_arquivo", {"caminho": "app/a.py"}).startswith("# app/a.py")


def test_write_allow_skips_confirmation(proj):
    p = Permissions.load(proj)
    p.set_mode(Level.WRITE, Mode.ALLOW)
    p.save()
    box, asked = tb(proj, answer=False)
    assert box.run("criar_arquivo", {"caminho": "app/b.py", "conteudo": "y = 2"}).startswith("OK")
    assert asked == []


def test_write_ask_respects_no(proj):
    box, asked = tb(proj, answer=False)
    assert box.run("criar_arquivo", {"caminho": "app/b.py", "conteudo": "y = 2"}).startswith("CANCELADO")
    assert asked


def test_read_deny(proj):
    p = Permissions.load(proj)
    p.set_mode(Level.READ, Mode.DENY)
    p.save()
    box, _ = tb(proj)
    assert box.run("ler_arquivo", {"caminho": "app/a.py"}).startswith("BLOQUEADO")


def test_executor_uses_levels(tmp_path, monkeypatch):
    from flai.core.executors import fleting_executor as fe

    class R:
        returncode, stdout, stderr = 0, "ok", ""

    monkeypatch.setattr(fe.subprocess, "run", lambda args, **k: R())
    ex = fe.FletingExecutor(tmp_path, confirm=lambda q: True)
    ex._binary = "fleting"
    assert ex.execute(["list", "pages"])[0] == 0
    p = Permissions.load(tmp_path)
    p.set_mode(Level.EXECUTE, Mode.DENY)
    p.set_mode(Level.WRITE, Mode.DENY)
    p.save()
    assert ex.execute(["list", "routes"])[0] == 3          # execução negada
    assert ex.execute(["create", "page", "x"])[0] == 3     # escrita negada
    assert ex.execute(["db", "migrate"])[0] == 0           # destrutivo: perguntou e aprovou
