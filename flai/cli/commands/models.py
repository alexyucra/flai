# flai/cli/commands/models.py
"""Modelos locais por papel: code (programação), chat (conversa), embed (RAG)."""
import time
from pathlib import Path

import typer
from rich.table import Table

from flai.cli.console.console import console
from flai.core.models import CATALOG, ROLES, ModelRegistry, info

app = typer.Typer(help="Modelos: list | set | pull | test")

# Perguntas curtas para comparar modelos (português + código Fleting/Python)
BENCH = [
    ("chat", "Explique em 2 frases o que é o padrão MVC."),
    ("code", "Escreva uma função Python `soma_precos(itens)` que soma o campo 'preco' de "
             "uma lista de dicionários. Só o código."),
    ("code", "Num controller Python, crie o método `listar(self)` que retorna "
             "self.model.all(). Só o código."),
]


def _ollama():
    from flai.cli.utils.ollama_manager import get_ollama_manager
    return get_ollama_manager()


def render(registry: ModelRegistry, local: dict) -> None:
    current = registry.models()
    table = Table(title="🧠 Modelos do FLAI")
    for col in ("Modelo", "Papéis", "Disco", "RAM livre", "Ferramentas", "Instalado", "Em uso", "Obs."):
        table.add_column(col, overflow="fold")
    names = [m.name for m in CATALOG]
    extras = [n for n in local if n.split(":latest")[0] not in names and not n.startswith("flai-")]
    for name in names + extras:
        m = info(name)
        installed = name in local or f"{name}:latest" in local
        using = ", ".join(r for r in ROLES if current[r].split(":latest")[0] == name)
        table.add_row(name, ", ".join(m.roles) if m else "?",
                      f"{m.disk_gb:.1f} GB" if m else f"{local.get(name, 0) / 1e9:.1f} GB",
                      f"~{m.ram_gb:.1f} GB" if m else "?",
                      ("✅" if m.tools else "❌") if m else "?",
                      "✅" if installed else "-", using or "", m.note if m else "fora do catálogo")
    console.print(table)
    console.print("Em uso: " + " · ".join(f"[bold]{r}[/bold]={current[r]}" for r in ROLES))
    for w in registry.warnings():
        console.print(f"[yellow]⚠️ {w}[/yellow]")
    if registry.single_model:
        console.print("[dim]code e chat usam o mesmo modelo (sem troca). Para separar: "
                      "flai models set chat qwen2.5:3b[/dim]")


@app.command("list")
def list_():
    """Catálogo, modelos instalados e o papel de cada um."""
    render(ModelRegistry(Path.cwd()), _ollama().list_local_models())


@app.command("set")
def set_(papel: str = typer.Argument(..., help="code | chat | embed"),
         modelo: str = typer.Argument(..., help="ex.: qwen2.5:3b")):
    """Define o modelo de um papel (grava em .flai/config.json)."""
    reg = ModelRegistry(Path.cwd())
    try:
        reg.set(papel, modelo)
    except ValueError as e:
        console.print(f"[red]❌ {e}[/red]")
        raise typer.Exit(1)
    local = _ollama().list_local_models()
    console.print(f"[green]✅ {papel} = {modelo}[/green]")
    if modelo not in local and f"{modelo}:latest" not in local:
        console.print(f"[yellow]⚠️ Não instalado. Baixe com: flai models pull {modelo}[/yellow]")


@app.command("pull")
def pull(modelo: str):
    """Baixa um modelo do Ollama."""
    last = {"status": ""}

    def progress(ev):
        total, done = ev.get("total"), ev.get("completed")
        status = ev.get("status", "")
        if total and done:
            console.print(f"\r  {status} {done / total:5.1%}", end="")
        elif status != last["status"]:
            console.print(f"\n  {status}", end="")
        last["status"] = status

    console.print(f"📥 Baixando {modelo}...")
    ok = _ollama().pull(modelo, progress)
    console.print()
    console.print(f"[green]✅ {modelo} instalado[/green]" if ok else f"[red]❌ Falha ao baixar {modelo}[/red]")


@app.command("test")
def test(modelos: list[str] = typer.Argument(None, help="Modelos (padrão: os em uso)")):
    """Mede velocidade e mostra respostas de um mini-teste (um modelo por vez na RAM)."""
    ollama = _ollama()
    reg = ModelRegistry(Path.cwd())
    targets = modelos or sorted({reg.get("code"), reg.get("chat")})
    local = ollama.list_local_models()
    table = Table(title="⏱️ Mini-teste")
    for col in ("Modelo", "Pergunta", "Tempo", "tokens/s", "Resposta"):
        table.add_column(col, overflow="fold")
    for model in targets:
        if model not in local and f"{model}:latest" not in local:
            console.print(f"[yellow]⚠️ {model} não instalado (flai models pull {model})[/yellow]")
            continue
        for role, prompt in BENCH:
            t0 = time.time()
            res = ollama.generate(model, prompt, options={"num_ctx": 2048, "num_predict": 200,
                                                          "temperature": 0.2})
            dt = time.time() - t0
            out = res.get("output_tokens") or 0
            tps = out / dt if dt else 0
            table.add_row(model, f"[{role}] {prompt[:40]}…", f"{dt:.1f}s", f"{tps:.1f}",
                          (res.get("text") or "").strip()[:220])
        ollama.unload(model)  # libera RAM antes do próximo
    console.print(table)
