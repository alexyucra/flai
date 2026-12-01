"""Correções da conversa "consegues analisar nosso projeto?" (análise virou ação, aviso
repetido, limite de passos sem resposta)."""
import asyncio

import pytest

from flai.core.assistant import Assistant, Session, ToolBox


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "routes.py").write_text('routes = [{"path": "/produtos"}]\n',
                                                    encoding="utf-8")
    (tmp_path / "app" / "controllers").mkdir(parents=True)
    (tmp_path / "app" / "models").mkdir(parents=True)
    (tmp_path / "app" / "controllers" / "produtos_controller.py").write_text(
        "import flet as ft\nfrom app.models.produtos_model import ProdutosModel\n\n"
        "class ProdutosController:\n    def listar(self):\n        return []\n", encoding="utf-8")
    (tmp_path / "app" / "models" / "produtos_model.py").write_text(
        "class ProdutosModel:\n    pass\n", encoding="utf-8")
    return tmp_path


def router(proj):
    from flai.core.agents.router_agent import RouterAgent
    r = RouterAgent(proj, model="x")
    r._handle_assistant = lambda t, hint="": {"content": "assistente"}
    return r


@pytest.mark.parametrize("text", ["consegues analizar nosso projeto?", "analise o projeto",
                                  "me dá uma visão geral do código",
                                  "o que tem no projeto?"])
def test_project_analysis_is_deterministic_report(proj, text):
    res = asyncio.run(router(proj).route(text))
    out = res["content"]
    assert "Visão geral do projeto" in out
    assert "Controllers: produtos" in out and "Models: produtos" in out
    assert "Rotas: /produtos" in out and "flet" in out
    assert "Nenhum erro de sintaxe" in out


def test_analysis_of_specific_file_goes_to_assistant(proj):
    res = asyncio.run(router(proj).route("analise o produtos_controller"))
    assert res["content"] == "assistente"


def test_questions_get_read_only_tools_even_with_single_model(proj):
    r = router(proj)
    assert r.models.single_model
    r.select_model("consegues analizar nosso projeto?")
    assert r.role == "chat"
    assert not r.assistant.permitted_tools & {"criar_crud", "fleting", "editar_arquivo"}
    r.select_model("adicione o campo preco no model produtos")
    assert {"editar_arquivo", "criar_crud"} <= r.assistant.permitted_tools
    assert "Papel atual" not in r.assistant.base_system   # system fixo com um modelo só


# ---------------------------------------------------------------- limite de passos
class LoopingOllama:
    """Simula modelo pequeno que só pede ferramentas (inclusive proibidas)."""

    def __init__(self):
        self.calls = 0
        self.last_tools = "unset"

    def chat(self, model, messages, tools=None, options=None, on_token=None):
        self.calls += 1
        self.last_tools = tools
        if tools is None:  # chamada final sem ferramentas
            return {"ok": True, "text": "O projeto tem 1 controller e 1 model.", "tool_calls": []}
        n = self.calls
        name = ["listar_arquivos", "criar_crud", "buscar_no_codigo", "fleting",
                "ler_arquivo"][(n - 1) % 5]
        return {"ok": True, "text": "", "tool_calls": [
            {"function": {"name": name, "arguments": {"pasta": "app", "texto": f"x{n}",
                                                      "caminho": "configs/routes.py",
                                                      "entidade": "produtos", "comando": "list pages"}}}]}


class Plan:
    effective_ctx, num_predict = 4096, 256


def test_step_limit_answers_with_what_it_found(proj):
    class Exec:
        project_path = proj
    session = Session()
    tb = ToolBox(proj, Exec(), session=session)
    ollama = LoopingOllama()
    a = Assistant(ollama, tb, session, "system", lambda: "")
    a.permitted_tools = {"listar_arquivos", "ler_arquivo", "buscar_no_codigo"}
    res = a.run("consegues analizar nosso projeto?", "", Plan())
    text = res["text"]
    assert ollama.last_tools is None                          # última chamada sem ferramentas
    assert text.startswith("O projeto tem 1 controller")      # resposta real, não "continuar?"
    assert "📋 O que consultei:" in text and "listar_arquivos" in text
    assert "Não executei" in text and "criar_crud" in text and "fleting" in text
    assert "Limite de passos" not in text


# ---------------------------------------------------------------- 2ª conversa
def test_verifica_arquivos_do_projeto_is_overview(proj):
    res = asyncio.run(router(proj).route("verifica os arquivos de nosso projeto fleting"))
    assert "Visão geral do projeto" in res["content"]


class RepeatThenEchoOllama:
    """Chama a mesma ferramenta 2x e depois copia a mensagem interna de erro."""

    def __init__(self):
        self.calls, self.tools_sent = 0, []

    def chat(self, model, messages, tools=None, options=None, on_token=None):
        self.calls += 1
        self.tools_sent.append(None if tools is None else [t["function"]["name"] for t in tools])
        if tools is None:
            if on_token:
                on_token("Encontrei 5 páginas em app/views/pages.")
            return {"ok": True, "text": "Encontrei 5 páginas em app/views/pages.", "tool_calls": []}
        return {"ok": True, "text": "", "tool_calls": [
            {"function": {"name": "listar_arquivos", "arguments": {"pasta": "app"}}}]}


class SmallPlan:
    effective_ctx, num_predict = 2048, 256


def test_repeated_call_stops_and_answers(proj):
    class Exec:
        project_path = proj
    session, shown = Session(), []
    ollama = RepeatThenEchoOllama()
    a = Assistant(ollama, ToolBox(proj, Exec(), session=session), session, "s", lambda: "")
    a.permitted_tools = {"listar_arquivos", "ler_arquivo", "buscar_no_codigo", "buscar_simbolo"}
    res = a.run("verifica os arquivos", "", SmallPlan(), on_token=shown.append)
    assert ollama.calls == 3                                   # 2 com ferramenta + final
    assert res["text"].startswith("Encontrei 5 páginas")
    assert "ERRO" not in res["text"] and not any("ERRO" in s for s in shown)
    # contexto pequeno: só as ferramentas indicadas vão para o modelo (não as 12)
    assert ollama.tools_sent[0] and len(ollama.tools_sent[0]) <= 5
    assert "criar_crud" not in ollama.tools_sent[0]


def test_stream_gate_holds_internal_error_text():
    from flai.core.assistant.assistant import StreamGate
    shown = []
    g = StreamGate(shown.append)
    for chunk in ("ER", "RO: chamada repetida"):
        g(chunk)
    assert shown == [] and g.held.startswith("ERRO:")


def test_console_log_hides_info(tmp_path, capsys):
    import logging
    from flai.core.logging.logger import setup_logging
    setup_logging("INFO", tmp_path / "x.log")
    logging.getLogger("flai.router").info("focus status=none")
    logging.getLogger("flai.router").warning("algo importante")
    out = capsys.readouterr().out
    assert "focus status" not in out and "algo importante" in out
    assert "focus status" in (tmp_path / "x.log").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 3ª rodada (uso real)
@pytest.fixture
def inherit_proj(proj):
    (proj / "core").mkdir()
    (proj / "core" / "base_model.py").write_text(
        "class BaseModel:\n    def all(self):\n        pass\n    def create(self, **data):\n"
        "        pass\n", encoding="utf-8")
    (proj / "app" / "models" / "usuarios_model.py").write_text(
        "from core.base_model import BaseModel\n\nclass UsuariosModel(BaseModel):\n"
        "    table_name = 'usuarios'\n", encoding="utf-8")
    return proj


def test_methods_question_answered_from_map_with_inherited(inherit_proj):
    r = router(inherit_proj)
    r.session.touch_file("app/models/usuarios_model.py")       # "ele" = model da conversa
    out = asyncio.run(r.route("quais métodos ele tem?"))["content"]
    assert "UsuariosModel(BaseModel)" in out
    assert "não define métodos próprios" in out
    assert "herdados de **BaseModel**" in out and "`all`" in out and "`create`" in out


def test_fit_keeps_current_question_across_steps():
    """2º passo com histórico: o índice protegido acompanha a remoção do histórico."""
    from flai.core.assistant import Assistant as A
    a = A.__new__(A)
    a._history_end = 3
    msgs = [{"role": "system", "content": "s" * 3000},
            {"role": "user", "content": "antiga" * 300}, {"role": "assistant", "content": "r" * 1500},
            {"role": "user", "content": "e o model dele?"}]
    msgs = a._fit_turn(msgs, 900)
    assert a._history_end == 1 and msgs[1]["content"] == "e o model dele?"
    msgs += [{"role": "assistant", "content": "", "tool_calls": [{}]}, {"role": "tool", "content": "x"}]
    msgs = a._fit_turn(msgs, 900)
    assert msgs[1]["content"] == "e o model dele?"            # não foi apagada no 2º passo
