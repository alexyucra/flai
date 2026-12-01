"""Dataset de intenções + Action Policy (Fase 1 do plano context006).

Meta: 100% dos pedidos claros executam; 0 execuções em perguntas, negações e conversa.
Para ampliar, acrescente frases reais às listas abaixo.
"""
import pytest

from flai.core.intent.parser import IntentParser
from flai.core.security import ActionPolicy, Decision, RiskLevel

parser = IntentParser()
policy = ActionPolicy()


def decide(text):
    data = parser.parse(text)
    if data.get("method") != "regex":
        return data["intent"], None, Decision.ASSISTANT  # só regex executa direto
    return data["intent"], data.get("entity"), policy.decide(text, data["intent"]).decision


# (frase, intenção esperada, entidade esperada)
EXECUTE = [
    ("criar crud de produtos", "create_crud", "produtos"),
    ("criar crud de usuarios com nome, email", "create_crud", "usuarios"),
    ("fazer crud de clientes", "create_crud", "clientes"),
    ("criar página contato", "create_page", "contato"),
    ("criar pagina dashboard", "create_page", "dashboard"),
    ("criar model cliente", "create_model", "cliente"),
    ("por favor, criar crud de pedidos", "create_crud", "pedidos"),
    ("flai, criar pagina sobre", "create_page", "sobre"),
    ("sair", "exit", None),
    ("ajuda", "help", None),
]

# Nunca devem executar sem confirmação
NOT_EXECUTE = [
    "como criar página contato?",
    "não quero criar crud de produtos",
    "nao criar crud de produtos",
    "devo criar model cliente?",
    "posso criar pagina login depois?",
    "criar crud de produtos?",
    "o comando criar crud de x apaga algo?",
    "como faço para criar um crud de produtos?",
    "o que faz o crud de produtos?",
    "explique o model cliente",
    "quero entender o model produtos",
    "como sair do vim?",
    "me ajuda com o controller",
    "ajuda a criar crud de pedidos",
    "será que criar crud de vendas resolve?",
    "qual a diferença entre criar model cliente e criar crud?",
]


@pytest.mark.parametrize("text,intent,entity", EXECUTE)
def test_clear_requests_execute(text, intent, entity):
    got_intent, got_entity, decision = decide(text)
    assert (got_intent, decision) == (intent, Decision.EXECUTE)
    if entity:
        assert got_entity == entity


@pytest.mark.parametrize("text", NOT_EXECUTE)
def test_negative_phrases_never_execute(text):
    assert decide(text)[2] is not Decision.EXECUTE


def test_dataset_metrics():
    ok = sum(decide(t)[2] is Decision.EXECUTE for t, _, _ in EXECUTE)
    false_pos = sum(decide(t)[2] is Decision.EXECUTE for t in NOT_EXECUTE)
    assert ok / len(EXECUTE) >= 0.95
    assert false_pos == 0


def test_ambiguous_request_asks_confirmation():
    assert policy.decide("ajuda a criar crud de pedidos", "create_crud").decision is Decision.CONFIRM


@pytest.mark.parametrize("args,risk", [
    (["list", "pages"], RiskLevel.READ),
    (["db", "status"], RiskLevel.READ),
    (["create", "page", "x"], RiskLevel.WRITE),
    (["delete", "page", "x"], RiskLevel.DESTRUCTIVE),
    (["db", "migrate"], RiskLevel.DESTRUCTIVE),
    (["db", "rollback"], RiskLevel.DESTRUCTIVE),
])
def test_fleting_risk_levels(args, risk):
    assert policy.risk_of("fleting_command", args) is risk


# ---------------------------------------------------------------- integração com o router
import asyncio


def _router(tmp_path, confirm_answer=None):
    from flai.core.agents.router_agent import RouterAgent
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "routes.py").write_text("", encoding="utf-8")  # projeto Fleting
    asked = []

    def confirm(q):
        asked.append(q)
        return bool(confirm_answer)

    r = RouterAgent(tmp_path, model="x", confirm=confirm if confirm_answer is not None else None)
    calls = []
    r.crud_agent.create = lambda e, f: calls.append(e) or {
        "success": True, "entity": e, "fields": f, "steps": [], "content": "ok"}
    r._handle_assistant = lambda t, hint="": {"content": "assistente"}
    return r, calls, asked


def test_router_negation_goes_to_assistant(tmp_path):
    r, calls, _ = _router(tmp_path)
    res = asyncio.run(r.route("não quero criar crud de produtos"))
    assert calls == [] and res["content"] == "assistente"


def test_router_ambiguous_asks_and_respects_no(tmp_path):
    r, calls, asked = _router(tmp_path, confirm_answer=False)
    asyncio.run(r.route("ajuda a criar crud de pedidos"))
    assert asked and calls == []


def test_router_ambiguous_executes_after_yes(tmp_path):
    r, calls, _ = _router(tmp_path, confirm_answer=True)
    asyncio.run(r.route("ajuda a criar crud de pedidos"))
    assert calls == ["pedidos"]
