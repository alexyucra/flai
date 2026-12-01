# flai/cli/commands/permissions.py
"""Permissões do FLAI por nível: leitura, escrita, execucao, destrutivo."""
from pathlib import Path

import typer
from rich.table import Table

from flai.cli.console.console import console
from flai.core.security.paths import UnsafePathError, safe_join
from flai.core.security.permissions import Level, Mode, Permissions

app = typer.Typer(help="Permissões: list | set | paths | reset")

ICON = {Mode.ALLOW: "✅", Mode.ASK: "❓", Mode.DENY: "⛔"}


def render(perms: Permissions) -> None:
    table = Table(title="🔐 Permissões do FLAI (.flai/permissions.yaml)")
    for col in ("Nível", "Modo", "Ações"):
        table.add_column(col, overflow="fold")
    for row in perms.describe():
        mode = Mode(row["modo"])
        table.add_row(row["nivel"], f"{ICON[mode]} {mode.value}", row["acoes"])
    console.print(table)
    console.print(f"📂 Escrita em: {', '.join(perms.write_paths)} · "
                  f"Leitura em: {', '.join(perms.read_paths)}  (sempre dentro do projeto)")
    console.print("[dim]Pastas protegidas: .flai, .git, .venv, data… · "
                  "destrutivo nunca fica em 'permitir'[/dim]")


@app.command("list")
def list_():
    """Mostra níveis, modos e as ações de cada nível."""
    render(Permissions.load(Path.cwd()))


@app.command("set")
def set_(nivel: str = typer.Argument(..., help="leitura | escrita | execucao | destrutivo"),
         modo: str = typer.Argument(..., help="permitir | perguntar | negar")):
    """Define o modo de um nível."""
    try:
        level, mode = Level(nivel.lower()), Mode.parse(modo)
    except ValueError:
        console.print("[red]❌ Use: flai permissions set <leitura|escrita|execucao|destrutivo> "
                      "<permitir|perguntar|negar>[/red]")
        raise typer.Exit(1)
    perms = Permissions.load(Path.cwd())
    applied = perms.set_mode(level, mode)
    perms.save()
    if applied is not mode:
        console.print(f"[yellow]⚠️ '{level.value}' não pode ser '{mode.value}'; "
                      f"ficou '{applied.value}'.[/yellow]")
    console.print(f"[green]✅ {level.value}: {applied.value}[/green]")


@app.command("paths")
def paths(acao: str = typer.Argument(..., help="add | remove | list"),
          pasta: str = typer.Argument("", help="pasta relativa ao projeto (ex.: app)"),
          leitura: bool = typer.Option(False, "--leitura", help="Alterar pastas de leitura")):
    """Restringe as pastas onde a IA pode escrever (ou ler, com --leitura)."""
    perms = Permissions.load(Path.cwd())
    target = perms.read_paths if leitura else perms.write_paths
    if acao == "add":
        try:
            safe_join(perms.project_path, pasta)
        except UnsafePathError:
            console.print(f"[red]❌ '{pasta}' está fora do projeto[/red]")
            raise typer.Exit(1)
        if "." in target:  # sai do "projeto inteiro" e passa a usar só as pastas listadas
            target.remove(".")
        if pasta not in target:
            target.append(pasta)
    elif acao == "remove":
        if pasta in target:
            target.remove(pasta)
        if not target:
            target.append(".")
    perms.save()
    console.print(f"📂 {'Leitura' if leitura else 'Escrita'} em: {', '.join(target)}")


@app.command("reset")
def reset():
    """Volta às permissões padrão."""
    perms = Permissions(Path.cwd().resolve())
    perms.save()
    render(perms)
