"""Testes do SkillManager (flai/core/skills)."""
from pathlib import Path

import pytest

from flai.core.security import UnsafePathError
from flai.core.skills import FALLBACK_SKILL, SkillDefinition, SkillManager


def _fleting_project(tmp: Path) -> Path:
    (tmp / "configs").mkdir()
    (tmp / "configs" / "routes.py").write_text("routes = []\n", encoding="utf-8")
    (tmp / "app" / "views" / "pages").mkdir(parents=True)
    return tmp


def _django_skill() -> SkillDefinition:
    return SkillDefinition(name="django", description="Django", instructions="Use o ORM do Django.",
                           contexts=["django_docs"], triggers=["django", "re:\\bmigrations?\\b"],
                           detect_files=["manage.py"], tools=["files", "rag"], priority=8)


def test_defaults_created_and_persisted(tmp_path):
    m = SkillManager(tmp_path)
    assert {"fleting", FALLBACK_SKILL} <= set(m.skills)
    assert (tmp_path / ".flai" / "skills" / "fleting.yaml").exists()
    assert set(SkillManager(tmp_path).skills) == set(m.skills)


def test_crud_and_builtin_protection(tmp_path):
    m = SkillManager(tmp_path)
    assert m.add_skill(_django_skill())
    assert not m.add_skill(_django_skill())          # sem sobrescrever
    assert m.update_skill("django", priority=3)
    assert SkillManager(tmp_path).get_skill("django").priority == 3
    assert not m.delete_skill("fleting")            # padrão: só desabilita
    assert m.delete_skill("django")
    assert "django" not in SkillManager(tmp_path).skills


def test_invalid_name_rejected(tmp_path):
    with pytest.raises(UnsafePathError):
        SkillManager(tmp_path).add_skill(SkillDefinition(name="../x"))


def test_detects_fleting_project(tmp_path):
    m = SkillManager(_fleting_project(tmp_path))
    assert m.detect_skills()[0] == "fleting"
    assert m.active_skill("o que faz esse controller?").name == "fleting"


def test_non_fleting_project_uses_fallback(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    m = SkillManager(tmp_path)
    skill = m.active_skill("explique o main.py")
    assert skill.name == FALLBACK_SKILL
    assert not skill.allows_tool("fleting_cli")


def test_detect_file_with_content(tmp_path):
    (tmp_path / "pyproject.toml").write_text("dependencies=['fastapi']\n", encoding="utf-8")
    m = SkillManager(tmp_path)
    m.add_skill(SkillDefinition(name="fastapi", detect_files=["pyproject.toml:fastapi"], priority=7))
    m.detect_skills(refresh=True)
    assert m.active_skill().name == "fastapi"


def test_triggers_and_regex(tmp_path):
    m = SkillManager(tmp_path)
    m.add_skill(_django_skill())
    assert m.active_skill("como faço isso no django?").name == "django"
    assert m.active_skill("rodar as migrations").name == "django"
    assert m.active_skill("djangoso").name != "django"   # palavra inteira


def test_pin_overrides_and_persists(tmp_path):
    m = SkillManager(_fleting_project(tmp_path))
    m.add_skill(_django_skill())
    assert m.pin("django")
    assert SkillManager(tmp_path).active_skill("criar crud de produtos").name == "django"
    m.unpin()
    assert m.active_skill("").name == "fleting"
    assert not m.pin("inexistente")


def test_disabled_skill_not_selected(tmp_path):
    m = SkillManager(_fleting_project(tmp_path))
    m.enable_skill("fleting", False)
    m.detect_skills(refresh=True)
    assert m.active_skill("criar crud fleting").name == FALLBACK_SKILL
    assert not m.pin("fleting")


def test_markdown_instructions_file(tmp_path):
    m = SkillManager(tmp_path)
    m.add_skill(_django_skill())
    (tmp_path / ".flai" / "skills" / "django.md").write_text("Instruções longas", encoding="utf-8")
    assert SkillManager(tmp_path).get_skill("django").instructions == "Instruções longas"


def test_build_prompt_respects_budget_and_values(tmp_path):
    m = SkillManager(tmp_path)
    text = m.build_prompt([m.get_skill("fleting")], flet_version="9.9")
    assert "9.9" in text and "{flet_version}" not in text
    assert len(m.build_prompt([m.get_skill("fleting")], max_chars=100)) <= 102


def test_export_import_roundtrip(tmp_path):
    src = SkillManager(tmp_path / "a")
    src.add_skill(_django_skill())
    dst = SkillManager(tmp_path / "b")
    assert dst.import_skills(src.export_skills()) == 1   # só a nova; padrões já existem
    assert dst.get_skill("django").contexts == ["django_docs"]


def test_assistant_tools_filtered_by_skill(tmp_path):
    from flai.core.assistant.tools import select_tools, tools_for_skill
    m = SkillManager(tmp_path)
    generic = tools_for_skill(m.get_skill(FALLBACK_SKILL).tools)
    fleting = tools_for_skill(m.get_skill("fleting").tools)
    assert "fleting" not in generic and "criar_crud" not in generic
    assert {"fleting", "criar_crud", "editar_arquivo"} <= fleting
    names = {t["function"]["name"] for t in select_tools("criar crud de produtos no fleting", generic)}
    assert not names & {"fleting", "criar_crud"}
    assert {"criar_crud", "fleting"} <= {t["function"]["name"]
                                         for t in select_tools("criar crud de produtos no fleting", fleting)}
