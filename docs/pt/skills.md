# Skills: conhecimento por contexto

Uma **skill** diz ao FLAI como trabalhar num tipo de projeto: quais instruções dar ao modelo,
quais documentações consultar, quais ferramentas liberar e quais pastas mostrar no mapa do
código. Com isso o FLAI deixa de ser só para Fleting: dá para ter skills de Django, FastAPI,
SQL, regras da empresa etc.

Código: `flai/core/skills/skill_manager.py` (mesmo modelo do `IntentManager`).

## Skills que já vêm prontas

| Skill | Quando é usada | O que libera |
|---|---|---|
| `fleting` | Projeto com `configs/routes.py` ou `app/views/pages`, ou mensagem citando "fleting"/"flet" | Instruções do Fleting e do Flet instalado, documentações `fleting_docs`/`flet_docs`, CLI `fleting`, geradores (CRUD, listagem); mapa de `app/` e `configs/` |
| `python-geral` | Qualquer outro projeto Python (fallback) | Leitura e edição de arquivos e busca; **sem** comandos `fleting`; mapa do projeto inteiro |

As skills padrão podem ser desabilitadas, mas não removidas.

## Como a skill é escolhida

Na ordem:

1. **Fixada** por você: `/skill use <nome>` (ou `flai skill use <nome>`).
2. **Gatilho na mensagem**: palavras ou regex da skill (ex.: "django").
3. **Detecção por arquivos** do projeto (ex.: `manage.py` → Django; `pyproject.toml:fastapi`
   → arquivo que contém "fastapi").
4. **Fallback**: `python-geral`.

!!! example "Num projeto que não é Fleting"
    A skill ativa é `python-geral`: o prompt não fala de Fleting, `criar crud de produtos`
    não roda `fleting` (vai para o assistente) e as ferramentas `fleting`/`criar_crud` não
    ficam disponíveis para o modelo.

## Comandos

```bash
flai skill list                     # skills, a ativa (▶), detectadas e fixada
flai skill show fleting
flai skill test "como faço isso no django?"
flai skill use django               # fixa a skill do projeto
flai skill use auto                 # volta à seleção automática
flai skill enable|disable <nome>
flai skill export -o skills.yaml
flai skill import skills.yaml [--overwrite]
```

No shell:

| Comando | O que faz |
|---|---|
| `/skill` | Mostra a skill ativa e a lista |
| `/skill use <nome>` | Fixa a skill |
| `/skill auto` | Volta à seleção automática |

## Criar uma skill

```bash
flai skill add django \
  -d "Projetos Django" \
  -i @docs/skill-django.md \
  --context django_docs \
  --trigger django --trigger "re:\bmigrations?\b" \
  --detect manage.py \
  --tool files --tool rag \
  -p 8
```

| Opção | Significado |
|---|---|
| `-d` | Descrição |
| `-i` | Instruções para o modelo (texto ou `@arquivo.md`) |
| `--context` | Id de documentação do [`flai context`](cli.md#flai-context) usada no RAG |
| `--trigger` | Palavra (inteira) ou `re:<regex>` que ativa a skill na mensagem |
| `--detect` | Arquivo que identifica o projeto, ou `arquivo:texto` |
| `--tool` | Grupos de ferramentas: `files` (ler, buscar, editar), `rag`, `fleting_cli`, ou `*` |
| `-p` | Prioridade (maior vence empate) |

Cada skill fica em `.flai/skills/<nome>.yaml`. Instruções longas podem ir em
`.flai/skills/<nome>.md`, que tem prioridade sobre o campo `instructions`.

```yaml
# .flai/skills/django.yaml
name: django
description: Projetos Django
instructions: Use o ORM do Django; migrations com manage.py makemigrations.
contexts: [django_docs]
triggers: [django, "re:\\bmigrations?\\b"]
detect_files: [manage.py]
tools: [files, rag]
map_roots: []          # pastas do mapa do código ([] = projeto inteiro)
priority: 8
enabled: true
```
