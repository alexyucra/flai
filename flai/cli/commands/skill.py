# flai/cli/commands/skill.py
"""Comandos para gerenciar skills do FLAI (mesmo modelo de `flai intent`)."""
from pathlib import Path
from typing import List, Optional

import typer
from rich.panel import Panel
from rich.table import Table

from flai.cli.console.console import console
from flai.core.skills import SkillDefinition, SkillManager

app = typer.Typer(help="Gerenciar skills do FLAI")


def _manager() -> SkillManager:
    return SkillManager(Path.cwd())


@app.command("list")
def list_skills(all_: bool = typer.Option(True, "--all/--enabled", help="Incluir desabilitadas")):
    """Lista as skills e indica a ativa."""
    m = _manager()
    active = m.active_skill()
    detected = set(m.detect_skills())
    table = Table(title="🧩 Skills")
    for col in ("", "Nome", "Descrição", "Contextos", "Ferramentas", "Prior.", "Status"):
        table.add_column(col)
    for s in m.list_skills(enabled_only=not all_):
        mark = "▶" if active and s.name == active.name else ""
        status = ("📌 fixada" if m.pinned == s.name else
                  "🔎 detectada" if s.name in detected else
                  "✅" if s.enabled else "⛔")
        table.add_row(mark, s.name, s.description, ", ".join(s.contexts) or "-",
                      ", ".join(s.tools) or "-", str(s.priority), status)
    console.print(table)


@app.command("show")
def show(name: str):
    """Mostra os detalhes de uma skill."""
    s = _manager().get_skill(name)
    if not s:
        console.print(f"[red]❌ Skill '{name}' não encontrada[/red]")
        raise typer.Exit(1)
    body = (f"[bold]Descrição:[/bold] {s.description}\n"
            f"[bold]Contextos:[/bold] {', '.join(s.contexts) or '-'}\n"
            f"[bold]Gatilhos:[/bold] {', '.join(s.triggers) or '-'}\n"
            f"[bold]Detecção:[/bold] {', '.join(s.detect_files) or '-'}\n"
            f"[bold]Ferramentas:[/bold] {', '.join(s.tools) or '-'}\n"
            f"[bold]Intenções:[/bold] {', '.join(s.intents) or '-'}\n"
            f"[bold]Modelo:[/bold] {s.model or '(padrão)'} · [bold]Prioridade:[/bold] {s.priority}"
            f" · {'✅ habilitada' if s.enabled else '⛔ desabilitada'}\n\n"
            f"[bold]Instruções:[/bold]\n{s.instructions}")
    console.print(Panel(body, title=f"🧩 {s.name}", border_style="cyan"))


@app.command("add")
def add(name: str,
        description: str = typer.Option("", "--description", "-d"),
        instructions: str = typer.Option("", "--instructions", "-i", help="Texto ou @arquivo.md"),
        context: List[str] = typer.Option([], "--context", "-c", help="Id de documentação (flai context list)"),
        trigger: List[str] = typer.Option([], "--trigger", "-t", help="Palavra ou re:<regex>"),
        detect: List[str] = typer.Option([], "--detect", help="Arquivo ou arquivo:texto (ex.: manage.py)"),
        tool: List[str] = typer.Option([], "--tool", help="Ferramenta permitida (files, rag, fleting_cli)"),
        priority: int = typer.Option(5, "--priority", "-p")):
    """Cria uma skill nova."""
    if instructions.startswith("@"):
        instructions = Path(instructions[1:]).read_text(encoding="utf-8")
    skill = SkillDefinition(name=name, description=description, instructions=instructions,
                            contexts=context, triggers=trigger, detect_files=detect,
                            tools=tool or ["files", "rag"], priority=priority)
    try:
        ok = _manager().add_skill(skill)
    except ValueError as e:
        console.print(f"[red]❌ {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]✅ Skill '{name}' criada[/green]" if ok else
                  f"[yellow]⚠️ Skill '{name}' já existe[/yellow]")


@app.command("remove")
def remove(name: str):
    """Remove uma skill (as padrão só podem ser desabilitadas)."""
    ok = _manager().delete_skill(name)
    console.print(f"[green]✅ Skill '{name}' removida[/green]" if ok else
                  f"[yellow]⚠️ Não removida (inexistente ou padrão: use disable)[/yellow]")


@app.command("enable")
def enable(name: str):
    ok = _manager().enable_skill(name, True)
    console.print("[green]✅ Habilitada[/green]" if ok else "[red]❌ Skill não encontrada[/red]")


@app.command("disable")
def disable(name: str):
    ok = _manager().enable_skill(name, False)
    console.print("[green]✅ Desabilitada[/green]" if ok else "[red]❌ Skill não encontrada[/red]")


@app.command("use")
def use(name: str):
    """Fixa a skill do projeto (use 'auto' para voltar à seleção automática)."""
    m = _manager()
    if name == "auto":
        m.unpin()
        console.print("[green]✅ Seleção automática de skill[/green]")
    elif m.pin(name):
        console.print(f"[green]📌 Skill '{name}' fixada[/green]")
    else:
        console.print(f"[red]❌ Skill '{name}' não encontrada ou desabilitada[/red]")


@app.command("test")
def test(text: str):
    """Mostra qual skill seria usada para uma frase."""
    m = _manager()
    picked = m.select_skills(text, limit=3)
    console.print(f"Detectadas no projeto: {', '.join(m.detect_skills()) or '-'}")
    for i, s in enumerate(picked):
        console.print(f"{'▶' if i == 0 else ' '} {s.name} (gatilhos: {m._trigger_hits(s, text)})")


@app.command("export")
def export(output: Optional[Path] = typer.Option(None, "--output", "-o"),
           format: str = typer.Option("yaml", "--format", "-f")):
    data = _manager().export_skills(format)
    if output:
        output.write_text(data, encoding="utf-8")
        console.print(f"[green]✅ Exportado para {output}[/green]")
    else:
        console.print(data)


@app.command("import")
def import_(file: Path, overwrite: bool = typer.Option(False, "--overwrite")):
    fmt = "json" if file.suffix == ".json" else "yaml"
    n = _manager().import_skills(file.read_text(encoding="utf-8"), fmt, overwrite=overwrite)
    console.print(f"[green]✅ {n} skill(s) importada(s)[/green]")
