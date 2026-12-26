# Permissões

Você decide o que a IA pode fazer no projeto, por **nível** de ação, e em quais **pastas**
ela pode escrever. A configuração fica em `.flai/permissions.yaml` e vale na hora, sem
reiniciar o shell.

Código: `flai/core/security/permissions.py`.

## Níveis

| Nível | Exemplos | Padrão |
|---|---|---|
| `leitura` | ler, listar e buscar arquivos; `buscar_simbolo`; `fleting list pages`, `db status`, `doctor`, `info` | ✅ permitir |
| `escrita` | criar e editar arquivos, CRUD, listagem; `fleting create`, `db init`, `db make` | ❓ perguntar |
| `execucao` | rodar código do projeto: `fleting list routes`, `db seed` (e comandos desconhecidos) | ❓ perguntar |
| `destrutivo` | `fleting delete ...`, `db migrate`, `db rollback` | ❓ perguntar |

Cada nível tem um **modo**: `permitir`, `perguntar` ou `negar` (também aceita `allow`, `ask`,
`deny`).

- **`destrutivo` nunca fica em `permitir`**: no máximo `perguntar`.
- Com `escrita: perguntar`, edições mostram o diff e pedem confirmação. Os geradores do
  Fleting (`create`, `db make`) rodam direto porque só criam arquivos novos; para bloqueá-los,
  use `escrita: negar`.
- Com `escrita: permitir`, as edições são aplicadas sem perguntar (o diff continua visível e o
  `/desfazer` continua funcionando).

## Pastas

- Leitura e escrita acontecem **sempre dentro do projeto** (`../` e caminhos absolutos são
  recusados).
- Pastas protegidas nunca são acessadas: `.flai`, `.git`, `.venv`, `venv`, `__pycache__`,
  `node_modules`, `data`.
- `escrita_pastas` restringe ainda mais. Ex.: só `app` → a IA lê o projeto todo, mas só
  escreve em `app/`.

## Comandos

```bash
flai permissions list                       # tabela: nível, modo e ações de cada nível
flai permissions set escrita permitir
flai permissions set execucao negar
flai permissions paths add app              # escreve só em app/
flai permissions paths add configs
flai permissions paths remove configs
flai permissions paths add docs --leitura   # restringe a leitura (raro)
flai permissions reset                      # volta ao padrão
```

No shell: `/permissoes` mostra a mesma tabela.

```text
                🔐 Permissões do FLAI (.flai/permissions.yaml)
┌────────────┬──────────────┬──────────────────────────────────────────────┐
│ Nível      │ Modo         │ Ações                                        │
├────────────┼──────────────┼──────────────────────────────────────────────┤
│ leitura    │ ✅ permitir  │ buscar_no_codigo, ler_arquivo, ...           │
│ escrita    │ ❓ perguntar │ criar_arquivo, criar_crud, editar_arquivo, … │
│ execucao   │ ❓ perguntar │ fleting db seed, fleting list routes         │
│ destrutivo │ ❓ perguntar │ fleting db migrate, fleting delete page, …   │
└────────────┴──────────────┴──────────────────────────────────────────────┘
📂 Escrita em: app · Leitura em: .  (sempre dentro do projeto)
```

## O arquivo

```yaml
# .flai/permissions.yaml
niveis:
  leitura: permitir
  escrita: perguntar
  execucao: perguntar
  destrutivo: perguntar
escrita_pastas:
- app
leitura_pastas:
- .
```

## Onde as regras valem

Em todos os caminhos que leem, gravam ou executam:

- ferramentas do assistente (`ler_arquivo`, `editar_arquivo`, `criar_arquivo`, ...);
- geradores (CRUD, listagem, formulário), que antes gravavam direto no disco;
- executor da CLI `fleting` (substituiu a antiga lista fixa de comandos sensíveis);
- [Action Policy](seguranca.md#action-policy-pedido-ou-pergunta) do roteador, que usa os
  mesmos níveis.

Quando algo é bloqueado, a ferramenta responde `BLOQUEADO: ...` e o modelo é instruído a
avisar você em vez de tentar outro caminho.
