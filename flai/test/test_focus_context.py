"""Focus Resolver (perguntar quando ambíguo) e Context Builder (orçamento por fonte)."""
import pytest

from flai.core.assistant.context_builder import ContextBuilder
from flai.core.assistant.focus import FocusResolver, ask_choice
from flai.core.project_map import ProjectMap

CTRL = "class {C}Controller:\n    def __init__(self):\n        pass\n\n    def listar(self):\n        return []\n"


@pytest.fixture
def proj(tmp_path):
    for e, C in (("produtos", "Produtos"), ("clientes", "Clientes")):
        (tmp_path / "app" / "controllers").mkdir(parents=True, exist_ok=True)
        (tmp_path / "app" / "models").mkdir(parents=True, exist_ok=True)
        (tmp_path / "app" / "controllers" / f"{e}_controller.py").write_text(
            CTRL.format(C=C), encoding="utf-8")
        (tmp_path / "app" / "models" / f"{e}_model.py").write_text(
            f"class {C}Model:\n    def all(self):\n        return []\n", encoding="utf-8")
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "routes.py").write_text("routes = []\n", encoding="utf-8")
    return tmp_path


def resolver(proj):
    return FocusResolver(ProjectMap(proj))


def test_symbol_in_many_files_is_ambiguous(proj):
    r = resolver(proj).resolve("corrija o método listar")
    assert r.status == "ambiguous" and len(r.candidates) == 2


def test_entity_disambiguates_without_asking(proj):
    r = resolver(proj).resolve("corrija o listar de produtos")
    assert r.status == "resolved"
    assert r.target.path == "app/controllers/produtos_controller.py"
    assert r.target.symbol.name == "listar" and r.target.symbol.end_line == 6


def test_class_dot_method(proj):
    r = resolver(proj).resolve("o que faz ClientesController.listar?")
    assert r.status == "resolved" and r.target.symbol.parent == "ClientesController"


def test_recent_file_disambiguates(proj):
    r = resolver(proj).resolve("ajuste o listar", recent_files=["app/controllers/clientes_controller.py"])
    assert r.status == "resolved" and "clientes" in r.target.path


def test_kind_plus_entity_and_focus(proj):
    r = resolver(proj).resolve("mostre o model dele", focus_entity="clientes")
    assert r.status == "resolved" and r.target.path == "app/models/clientes_model.py"


def test_file_name_and_vague_reference(proj):
    assert resolver(proj).resolve("abra o produtos_controller").target.path.endswith(
        "produtos_controller.py")
    assert resolver(proj).resolve("corrija ele").status == "none"           # nada recente
    r = resolver(proj).resolve("corrija ele", recent_files=["configs/routes.py"])
    assert r.target.path == "configs/routes.py"


def test_general_question_has_no_target(proj):
    assert resolver(proj).resolve("como funciona o padrão mvc?").status == "none"


@pytest.mark.parametrize("answer,expected", [("1", "clientes"), ("2", "produtos"), ("produtos", "produtos"),
                                             ("0", None), ("xyz", None)])
def test_ask_choice(proj, answer, expected):
    r = resolver(proj).resolve("corrija o método listar")
    asked = []
    out = ask_choice(r, lambda q, d: asked.append(q) or answer)
    assert asked and "1)" in asked[0] and "2)" in asked[0]
    if expected:
        assert out.status == "resolved" and expected in out.target.path
    else:
        assert out.status == "none"


def test_ask_choice_without_callback_keeps_ambiguous(proj):
    r = resolver(proj).resolve("corrija o método listar")
    assert ask_choice(r, None).status == "ambiguous"


# ---------------------------------------------------------------- Context Builder
def test_builder_shares_and_carry():
    cb = ContextBuilder(1000)
    cb.add("foco", "A" * 200, 0.5)          # usa 200 de 500 → sobra 300 para a próxima
    cb.add("codigo", "B" * 600, 0.3)        # 300 + 300 = 600 → cabe inteiro
    cb.add("docs", "C" * 500, 0.2)          # 200 → cortado
    out = cb.build()
    assert "A" * 200 in out and "B" * 600 in out
    assert cb.usage["docs"] <= 200 + 20 and cb.usage["codigo"] == 600


def test_builder_drops_tiny_remainders():
    cb = ContextBuilder(1000)
    cb.add("foco", "x" * 990, 0.99)
    cb.add("docs", "doc importante", 0.01)
    cb.build()
    assert cb.usage["docs"] == 0          # < 120 caracteres: não manda trecho mutilado


# ---------------------------------------------------------------- router
def _router(proj, answer=None):
    from flai.core.agents.router_agent import RouterAgent
    asked = []
    r = RouterAgent(proj, model="x", ask=(lambda q, d="": asked.append(q) or answer)
                    if answer is not None else None)
    r.rag = None
    r.context_manager = None
    return r, asked


def test_router_asks_and_sends_only_chosen_method(proj):
    big = proj / "app" / "controllers" / "produtos_controller.py"
    big.write_text(CTRL.format(C="Produtos") + "".join(
        f"\n    def extra_{i}(self):\n        return {i}\n" for i in range(80)), encoding="utf-8")
    r, asked = _router(proj, answer="2")                                  # 2 = produtos
    ctx = r._turn_context("corrija o método listar", budget_tokens=200)   # arquivo não cabe
    assert asked
    assert "ProdutosController.listar" in ctx and "5:     def listar(self):" in ctx
    assert "extra_40" not in ctx and "ClientesController" not in ctx
    assert r.session.recent_files[0] == "app/controllers/produtos_controller.py"
    # próxima mensagem sobre "listar" usa o arquivo recente: não pergunta de novo
    asked.clear()
    r._turn_context("e o listar, retorna o quê?")
    assert not asked


def test_router_without_ask_tells_model_to_ask(proj):
    r, _ = _router(proj)
    ctx = r._turn_context("corrija o método listar")
    assert "ambíguo" in ctx and "pergunte ao usuário" in ctx
