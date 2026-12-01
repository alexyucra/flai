"""Model Registry e troca de modelo por papel (Fase 2)."""
import json

import pytest

from flai.core.models import DEFAULTS, ModelRegistry, info


def cfg(tmp_path, data):
    (tmp_path / ".flai").mkdir(exist_ok=True)
    (tmp_path / ".flai" / "config.json").write_text(json.dumps(data), encoding="utf-8")


def test_defaults_without_config(tmp_path):
    assert ModelRegistry(tmp_path).models() == DEFAULTS
    assert ModelRegistry(tmp_path).single_model


def test_legacy_model_key_applies_to_code_and_chat(tmp_path):
    cfg(tmp_path, {"model": "qwen2.5-coder:1.5b", "embedding_model": "x-embed"})
    m = ModelRegistry(tmp_path).models()
    assert m == {"code": "qwen2.5-coder:1.5b", "chat": "qwen2.5-coder:1.5b", "embed": "x-embed"}


def test_optimized_legacy_name_ignored(tmp_path):
    cfg(tmp_path, {"model": "flai-qwen2.5-coder-3b:ctx2048"})
    assert ModelRegistry(tmp_path).get("code") == DEFAULTS["code"]


def test_set_roles_persist_and_keep_compat(tmp_path):
    cfg(tmp_path, {"context_tokens": 4096})
    reg = ModelRegistry(tmp_path)
    reg.set("chat", "qwen2.5:3b")
    reg.set("code", "qwen2.5-coder:1.5b")
    reg.set("embed", "nomic-embed-text")
    data = json.loads((tmp_path / ".flai" / "config.json").read_text(encoding="utf-8"))
    assert data["context_tokens"] == 4096                 # não apaga o resto
    assert data["model"] == "qwen2.5-coder:1.5b"          # quem lê "model" continua ok
    assert data["embedding_model"] == "nomic-embed-text"  # RAG continua lendo esta chave
    assert not ModelRegistry(tmp_path).single_model
    with pytest.raises(ValueError):
        reg.set("foo", "x")


@pytest.mark.parametrize("text,role", [
    ("criar um método listar no controller", "code"),
    ("adicione o campo preco no model", "code"),
    ("corrija o erro na view", "code"),
    ("o que faz o produtos_controller?", "chat"),
    ("como funciona a rota de login?", "chat"),
    ("explique o model cliente", "chat"),
    ("qual a diferença entre view e page?", "chat"),
])
def test_role_for(text, role):
    assert ModelRegistry.role_for(text) == role


def test_catalog_and_tool_warning(tmp_path):
    assert info("nomic-embed-text:latest").roles == ("embed",)
    cfg(tmp_path, {"models": {"code": "deepseek-coder:1.3b"}})
    assert any("deepseek" in w for w in ModelRegistry(tmp_path).warnings())


# ---------------------------------------------------------------- router
class FakeOllama:
    def __init__(self):
        self.unloaded = []

    def base_model_of(self, m):
        return m

    def model_footprint(self, m):
        return m

    def ensure_optimized_model(self, base, ctx, pred, temp):
        return f"flai-{base}:ctx{ctx}"

    def unload(self, m):
        self.unloaded.append(m)
        return True


class FakePlan:
    fits, effective_ctx, num_predict, warnings = True, 2048, 512, []


def _router(tmp_path, models):
    from flai.core.agents.router_agent import RouterAgent
    cfg(tmp_path, {"models": models})
    r = RouterAgent(tmp_path, model=models.get("code", DEFAULTS["code"]))
    r.ollama = FakeOllama()
    r.guard.plan = lambda fp, c, m: FakePlan()
    r.prepare_model()
    return r


def test_router_switches_and_unloads(tmp_path):
    r = _router(tmp_path, {"code": "coder", "chat": "talker"})
    r.select_model("o que faz o controller?")
    assert r.base_model == "talker" and r.ollama.unloaded == ["flai-coder:ctx2048"]
    assert "editar_arquivo" not in r.assistant.permitted_tools      # chat: só leitura
    assert "CONVERSA" in r.assistant.base_system
    r.select_model("adicione o campo preco no model")
    assert r.base_model == "coder" and r.ollama.unloaded[-1] == "flai-talker:ctx2048"
    assert "editar_arquivo" in r.assistant.permitted_tools
    r.select_model("crie o método listar")                         # mesmo papel: sem troca
    assert len(r.ollama.unloaded) == 2


def test_router_single_model_never_switches(tmp_path):
    r = _router(tmp_path, {"code": "coder", "chat": "coder"})
    r.select_model("o que faz o controller?")
    assert r.ollama.unloaded == [] and r.base_model == "coder"  # papel muda, modelo não
