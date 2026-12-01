# Status e roadmap

Situação em **01/12/2026** (versão 0.1.x). Veja também [Novidades](novidades.md).

## Implementado

### Assistente

| Recurso | Status |
|---|---|
| Conversa com memória (últimas 6 trocas) | ✅ |
| Foco da sessão e arquivos recentes | ✅ |
| `sim`/`não` executa ou recusa a sugestão pendente | ✅ |
| Tool calling (11 ferramentas) com loop de até 5 passos | ✅ |
| Resposta final com o que encontrou ao atingir o limite de passos | ✅ |
| Foco: pergunta quando o arquivo/método é ambíguo | ✅ |
| Contexto do turno com orçamento por fonte | ✅ |
| Modo compacto para contexto de 2048 | ✅ |
| Diff + confirmação + backup + `/desfazer` em toda escrita | ✅ |
| Validação de sintaxe antes do diff, com correção pelo modelo | ✅ |
| Aviso quando uma alteração não foi aplicada | ✅ |
| Streaming token a token, Ctrl+C mantém o parcial | ✅ |
| Cache de prefixo + aquecimento (1ª resposta rápida) | ✅ |
| prompt_toolkit: histórico (↑) e autocompletar (Tab) | ✅ |
| `/contexto`, `/desfazer`, `/tokens`, `/export` | ✅ |

### Geradores e Fleting

| Recurso | Status |
|---|---|
| CRUD: diagnóstico, plano, confirmação única, `CREATE TABLE`, verificação | ✅ |
| CRUD idempotente (não duplica migrations) | ✅ |
| Listagem com `ft.DataTable` a partir da migration | ✅ |
| CLI Fleting por allowlist com níveis de permissão | ✅ |
| Action Policy: perguntas e negações não executam | ✅ |
| Formulários (`criar form de X`) | ⚠️ gerador antigo, sem diff/confirmação |

### Modelo e recursos

| Recurso | Status |
|---|---|
| Plano de RAM/contexto (`ResourceGuard`) com KV cache real | ✅ |
| Modelo derivado `flai-<base>:ctx<N>` | ✅ |
| Folga mínima com aviso (não bloqueia) | ✅ |
| Respostas curtas; longas só para documentação | ✅ |
| `keep_alive` configurável | ✅ |
| Modelos por papel (code/chat/embed), um por vez na RAM | ✅ |
| `flai models list/set/pull/test` | ✅ |

### Contexto

| Recurso | Status |
|---|---|
| Mapa do projeto em SQLite (símbolos, linhas, imports, herança) | ✅ |
| Visão geral do projeto e lista de métodos sem LLM | ✅ |
| RAG do código em SQLite (`flai rag`) | ✅ |
| Skills por contexto (`flai skill`) | ✅ |
| Documentações gerenciadas (`flai context`, painel web) | ✅ |

### Qualidade

| Recurso | Status |
|---|---|
| Testes sem LLM (~230: assistente, segurança, permissões, intenções, skills, modelos, mapa, foco, RAG) | ✅ |
| Testes de segurança | ✅ |
| Testes e2e com Fleting + Ollama | ✅ |
| Documentação MkDocs + deploy automático | ✅ |

## Problemas conhecidos

- Edições livres grandes (reescrever telas inteiras) ainda falham às vezes com modelos de
  3B. Nesses casos o FLAI recusa a alteração e avisa, sem quebrar nada.
- O cache do prompt é refeito depois de mudanças no código (~10 s, uma vez).
- `flai --help` em consoles cp1252 do Windows falha com emojis (use UTF-8; veja
  [Solução de problemas](solucao-de-problemas.md#windows)).

## Roadmap

- [ ] Plano e execução em vários arquivos, com desfazer em lote (Fase 4)
- [ ] Validação após alterações: `pytest` e `fleting doctor`, com correção iterativa (Fase 5)
- [ ] Reconhecer pedidos fora do regex por similaridade (embeddings), sempre com confirmação
- [ ] Página "Skills" no painel web
- [ ] Formulário de cadastro com diff/confirmação (`criar_formulario`), sugerido após a listagem
- [ ] Ações de editar/excluir na listagem
- [ ] Sessões persistentes: retomar a memória da conversa entre execuções
- [ ] `verificar_projeto` também com `fleting doctor` e import das views
- [ ] Testes gerados para controllers/models
- [ ] Documentação em inglês e espanhol (como no Fleting)
