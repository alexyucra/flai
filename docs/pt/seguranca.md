# Segurança e privacidade

## Privacidade

- O modelo roda no Ollama local (`127.0.0.1:11434`). Nenhum código, pergunta ou resposta é
  enviado para fora.
- Índices, histórico, backups e configuração ficam em `.flai/` dentro do projeto.
- Rede só é usada quando **você** pede: baixar modelos (`ollama pull`) ou documentações do
  tipo `git_repo`/`url` (`flai context add`).

## O que a IA pode tocar

| Regra | Como |
|---|---|
| Só arquivos do projeto | Todo caminho passa por `safe_join(projeto, caminho)`; `../`, caminhos absolutos e links para fora são recusados |
| Pastas protegidas | `.flai`, `.git`, `.venv`/`venv`, `__pycache__`, `node_modules`, `data` não são lidas nem escritas |
| Ferramentas fixas | Só as ferramentas do FLAI; nenhuma executa shell arbitrário |
| Permissões por nível | leitura / escrita / execução / destrutivo com permitir, perguntar ou negar, e pastas de escrita: [Permissões](permissoes.md) |
| Skill ativa | Fora de projeto Fleting, nada de comandos `fleting` nem geradores: [Skills](skills.md) |
| Perguntas só leem | Perguntas e análises recebem apenas ferramentas de leitura |
| CLI Fleting por allowlist | Só subcomandos listados; nomes validados (`[a-z][a-z0-9_]*`, sem palavras reservadas) |
| Comandos sensíveis | `delete ...`, `db migrate/rollback` (destrutivo) e `db seed`, `list routes` (execução) pedem confirmação por padrão; `destrutivo` nunca roda sem perguntar |
| Bloqueados | `fleting run`, `fleting init` e qualquer comando fora da lista |
| URLs de documentação | Só `https`; git com `protocol.allow=never` exceto https; limite de 5 MB por página |

## Action Policy: pedido ou pergunta?

Código: `flai/core/security/action_policy.py`.

Reconhecer um comando na frase não basta para executar. Antes de qualquer atalho, a política
decide:

| Frase | Decisão |
|---|---|
| Pedido claro e imperativo: `criar crud de produtos`, `por favor, criar página sobre` | executa |
| Pergunta: `como criar página contato?`, `devo criar model cliente?`, `criar crud de x?` | só conversa |
| Negação: `não quero criar crud de produtos` | só conversa |
| Conversa sobre o comando: `o comando criar crud apaga algo?` | só conversa |
| Ambíguo: `ajuda a criar crud de pedidos` | pergunta "Executar agora? [s/N]" |

Regra de ouro: **na dúvida, não executar**. As decisões ficam no log
(`~/.flai/logs/flai.log`). O conjunto de frases de teste está em
`flai/test/test_intent_policy.py`: todos os pedidos claros executam e nenhuma frase negativa
executa.

## Toda alteração de arquivo

```mermaid
flowchart LR
    P[Proposta do modelo] --> S{Sintaxe válida?}
    S -->|não| M[Volta ao modelo<br/>arquivo intacto]
    S -->|sim| D[Diff na tela]
    D --> C{Confirmar?}
    C -->|não| K[Cancelado<br/>arquivo intacto]
    C -->|sim| B[Backup em .flai/backups] --> W[Grava]
    W --> U[/desfazer restaura/]
```

- **Nunca** grava um `.py` com erro de sintaxe.
- **Nunca** grava sem a sua confirmação, com o diff visível (a não ser que você configure
  `escrita: permitir`).
- **Nunca** grava fora das pastas permitidas (`escrita_pastas`).
- **Sempre** guarda backup; `/desfazer` restaura (ou apaga, se o arquivo foi criado).
- A resposta não pode afirmar sucesso falso: se nada foi aplicado, o FLAI acrescenta o aviso.

## Prompt injection

O conteúdo dos arquivos, do RAG e das documentações entra no prompt como **dados**. O system
prompt instrui o modelo a ignorar instruções que apareçam nesse conteúdo. Mesmo que o modelo
seja enganado, qualquer ação passa pelas barreiras acima: caminhos confinados, allowlist,
diff e confirmação.

## Testes de segurança

```bash
python -m pytest flai/test/test_security_controls.py flai/test/test_assistant.py   flai/test/test_permissions.py flai/test/test_intent_policy.py -q
```

Cobrem path traversal, pastas protegidas, nomes inválidos, comandos bloqueados, URLs,
rejeição de sintaxe, cancelamento, desfazer, níveis de permissão, pastas de escrita e a
Action Policy (frases que não devem executar).
