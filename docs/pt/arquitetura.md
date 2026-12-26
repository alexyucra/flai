# Arquitetura

## Visão geral

```mermaid
flowchart TB
    subgraph CLI["flai/cli"]
        C[cli.py<br/>init · shell · rag · context · history · config]
        R[repl_unified.py<br/>prompt_toolkit · streaming · /comandos]
    end
    subgraph CORE["flai/core"]
        RT[agents/router_agent.py<br/>RouterAgent]
        IN[intent/<br/>regex + keywords]
        AS[assistant/<br/>Session · Assistant · ToolBox]
        CR[agents/crud_agent.py]
        EX[executors/fleting_executor.py<br/>allowlist]
        RS[resources/memory.py<br/>ResourceGuard]
        RG[rag/ · context/<br/>índices e documentações]
        SC[security/<br/>safe_join · permissions · action_policy]
        SK[skills/<br/>SkillManager]
        PM[project_map.py<br/>SQLite]
        MD[models/<br/>ModelRegistry]
    end
    OM[cli/utils/ollama_manager.py<br/>/api/chat · /api/generate · /api/create]
    OL[(Ollama)]
    PJ[(Projeto Fleting)]

    C --> R --> RT
    RT --> IN
    RT --> CR --> EX --> PJ
    RT --> AS
    AS --> OM --> OL
    AS --> RG
    AS -->|ferramentas| PJ
    RT --> RS
    AS --> SC
    RT --> SK
    RT --> PM
    RT --> MD
```

| Módulo | Responsabilidade |
|---|---|
| `flai/cli/cli.py` | Comandos Click (`init`, `shell`, `rag`, `context`, `history`, `config`) |
| `flai/cli/repl_unified.py` | Loop do shell: entrada (prompt_toolkit), spinner, streaming, comandos `/`, histórico |
| `flai/core/agents/router_agent.py` | Decide atalho ou assistente; monta contexto do turno; prepara o modelo (RAM/tokens) |
| `flai/core/intent/` | `IntentPatterns` (regex ancorados), `IntentClassifier` (keywords), `IntentParser` |
| `flai/core/assistant/session.py` | Histórico, foco, arquivos recentes, pergunta pendente |
| `flai/core/assistant/assistant.py` | Loop de ferramentas com `/api/chat`, prompt com prefixo estável, `StreamGate`, orçamento |
| `flai/core/assistant/tools.py` | Ferramentas, diff/confirmação, validação de sintaxe, `BackupStore` (/desfazer), geradores |
| `flai/core/agents/crud_agent.py` | CRUD determinístico (diagnóstico, plano, execução, verificação) |
| `flai/core/executors/fleting_executor.py` | CLI `fleting` por allowlist; normalização de nomes |
| `flai/core/resources/memory.py` | `ResourceGuard`: RAM, KV cache por token, contexto seguro, `TokenPlan` |
| `flai/cli/utils/ollama_manager.py` | Descoberta/início do Ollama, modelos, `chat()` com tools e streaming, modelo derivado |
| `flai/core/rag/`, `flai/core/context/` | Índice do código e das documentações (Flet, Fleting, suas) |
| `flai/core/security/` | `safe_join` (confinamento de caminhos), `safe_name`, validação de URLs |
| `flai/core/security/permissions.py` | Níveis (leitura/escrita/execução/destrutivo), modos e pastas: `.flai/permissions.yaml` |
| `flai/core/security/action_policy.py` | Decide se uma intenção reconhecida é pedido (executa), pergunta/negação (conversa) ou ambígua (confirma) |
| `flai/core/skills/skill_manager.py` | Skills por contexto: instruções, documentações, ferramentas, pastas do mapa, seleção automática |
| `flai/core/models/registry.py` | Modelo por papel (code/chat/embed), catálogo, escolha do papel pela mensagem |
| `flai/core/project_map.py` | Mapa do projeto em SQLite (símbolos, linhas, imports, herança), visão geral |
| `flai/core/assistant/focus.py` | Qual arquivo/método a mensagem cita; ambíguo → pergunta |
| `flai/core/assistant/context_builder.py` | Orçamento do contexto do turno por fonte |

## Fluxo de uma mensagem

```mermaid
sequenceDiagram
    participant U as Você
    participant R as RouterAgent
    participant A as Assistant
    participant O as Ollama
    participant T as ToolBox
    U->>R: "adicione no controller um método contar"
    R->>R: foco? atalho? (regex ancorado)
    R->>A: pergunta + contexto do turno
    A->>O: /api/chat (system + histórico + pergunta, tools)
    O-->>A: tool_call escrever_metodo(...)
    A->>T: executa
    T->>T: compila → diff → confirma → backup → grava
    T-->>A: "OK: salvo e sintaxe válida"
    A->>O: resultado da ferramenta
    O-->>U: resposta curta + sugestão (streaming)
```

### 1. Roteamento

0. Seleciona a [skill](skills.md) da mensagem/projeto.
1. `fleting ...` → executor direto (se a skill permitir a CLI Fleting).
2. `sim`/`não` com sugestão pendente → a sugestão vira um comando ("Quer que eu crie X?" →
   "crie X") e vai para o assistente.
3. Regex **ancorados** (frase inteira ou padrões explícitos): `criar crud de X`,
   `criar página X`, `criar model X`, `ajuda`, `sair` → atalhos.
4. Antes de executar um atalho, a [Action Policy](seguranca.md#action-policy-pedido-ou-pergunta)
   confere se é um pedido (e não pergunta ou negação).
5. Análise geral do projeto e "quais métodos ele tem?" → resposta pelo mapa (sem LLM).
6. Todo o resto → assistente (papel code ou chat, foco, contexto com orçamento).

!!! note "Por que regex ancorados"
    Antes, `r"q"` (sair) casava com "verifi**q**ue" e `r"\?"` (ajuda) com qualquer
    pergunta. Comandos de controle agora só valem como frase inteira. Palavras-chave soltas
    nunca disparam `help`/`exit`.

### 2. Montagem do prompt (cache de prefixo)

O Ollama reaproveita o KV cache quando o **início** do prompt é idêntico ao da chamada
anterior. A ordem é escolhida para isso:

```text
[tools: definição das 10 ferramentas]          ← fixo
[system: regras + resumo do projeto + mapa]    ← muda só quando o código muda
[histórico: últimas 6 trocas]                  ← só cresce no fim
[pergunta + contexto do turno + dica]          ← novo a cada mensagem
```

- **Mapa do código:** do [Project Map](contexto.md#mapa-do-projeto) (cache SQLite), nas pastas
  da skill ativa, com tamanho proporcional ao contexto.
- **Contexto do turno:** montado pelo [Focus Resolver e Context Builder](contexto.md): arquivo
  ou método em foco (pergunta se ambíguo), relacionados, RAG e documentações, cada um com sua
  fatia do orçamento.
- **Dica de ferramentas:** `(Ferramentas indicadas: ...)` no fim. A lista de tools fica fixa
  para não quebrar o cache, e chamadas fora da dica são recusadas com orientação.
- **Aquecimento:** ao abrir o shell, uma chamada com `num_predict: 1` carrega o modelo e
  processa o system prompt enquanto você digita.

### 3. Loop de ferramentas

Até 5 passos. Em cada um: `/api/chat` em streaming. Se vierem `tool_calls`, cada ferramenta é
executada e o resultado volta como mensagem `tool`. Proteções:

- **StreamGate:** segura o início da resposta se parecer JSON de ferramenta escrito como
  texto (comum em modelos pequenos), interpreta e executa. Texto normal passa direto.
- **Chamada repetida idêntica:** encerra o loop e vai para a resposta final.
- **Limite de passos:** uma última chamada sem ferramentas obriga o modelo a responder com o que
  já encontrou; em seguida vem a lista do que foi consultado e do que não foi executado.
- **Orçamento:** `num_ctx − resposta − ferramentas − margem`. Primeiro remove trocas de turnos
  anteriores, depois encurta o maior contexto. O system, a pergunta atual e as chamadas de
  ferramenta do turno nunca são removidos.
- **Contexto pequeno (< 4096):** regras compactas, só as ferramentas indicadas e, para
  perguntas com o arquivo já no contexto, resposta sem ferramentas.
- **Honestidade:** se alguma escrita foi rejeitada ou cancelada, a resposta termina com
  `⚠️ Alteração NÃO aplicada`.

### 4. Recursos (RAM e tokens)

`ResourceGuard.plan()` calcula:

```text
KV por token = 2 × camadas × cabeças_kv × dim_cabeça × 2 bytes   (lido de /api/show)
contexto seguro = (RAM livre + RAM do modelo já carregado − folga − pesos − buffers) / KV por token
```

- A memória do modelo já carregado (base ou derivado `flai-*`) é somada de volta.
- A folga do sistema (1,5 GB) é preferência: se não couber, roda com folga mínima (0,25 GB)
  e avisa, em vez de bloquear.
- O modelo derivado `flai-<base>:ctx<N>` é criado uma vez via `/api/create`.

## Decisões de design

| Decisão | Motivo |
|---|---|
| Geradores determinísticos para CRUD e listagem | Modelos de 3B falham em tarefas de várias etapas; código fixo é confiável e instantâneo |
| `escrever_metodo` (método inteiro, indentação via `ast`) | Modelos pequenos erram indentação em edições de trecho |
| Validar a sintaxe **antes** do diff | O usuário só vê propostas válidas; o erro volta ao modelo para corrigir |
| Uma confirmação por plano | Menos interrupções sem perder controle |
| Temperatura 0.1 no loop de ferramentas | Escolha de ferramenta e argumentos precisam ser estáveis |
| Respostas curtas por padrão (≤ 768 tokens) | Na CPU (~15 tok/s), cada 100 tokens custam ~7 s |
