# Contexto: mapa do projeto, foco e busca

Modelos locais pequenos têm pouco contexto (2048–8192 tokens). A qualidade da resposta
depende de mandar **o trecho certo, na medida certa**. Esta página explica como o FLAI
escolhe o que vai em cada pergunta.

## Mapa do projeto

Código: `flai/core/project_map.py`.

- Analisa cada `.py` com `ast`: classes (com classes base), métodos com assinatura e linhas de
  início e fim, funções, imports e rotas do Fleting.
- Cache em SQLite: `.flai/project_map.db`. Só arquivos alterados (data/tamanho) são relidos;
  apagados saem do mapa.
- Sabe **quem importa** um arquivo (análise de impacto) e os **métodos herdados** de uma classe.
- Marca arquivos com erro de sintaxe.

Medido no próprio FLAI (93 arquivos): 1ª indexação 0,26 s; sem mudanças 0,017 s; 1 arquivo
alterado 0,023 s.

O "Mapa do código" que vai no prompt fixo tem tamanho proporcional ao contexto (≈1.450
caracteres em 2048 tokens, até 3.000 em 4096+). As pastas mostradas vêm da
[skill](skills.md) ativa (Fleting: `app/` e `configs/`; genérica: projeto inteiro).

No shell:

| Comando | O que faz |
|---|---|
| `/mapa` | Mostra o mapa do código |
| `/mapa UsuariosController` | Onde está o símbolo (arquivo:linha, assinatura) e quem importa o arquivo |

O assistente também tem a ferramenta de leitura `buscar_simbolo`.

## Análise do projeto (sem modelo)

Pedidos gerais como *"analise o projeto"*, *"verifica os arquivos de nosso projeto"*,
*"visão geral do código"* ou *"o que tem no projeto?"* são respondidos na hora pelo mapa:

```text
## 📊 Visão geral do projeto (demo)
- 15 arquivos Python · 14 classes · 24 métodos · 3 funções
- Pastas: app/controllers (3), app/models (3), app/views/layouts (1), app/views/pages (5), configs (3)
- Models: help, settings, usuarios
- Controllers: help, settings, usuarios
- Views: dashboard, help, home, settings, usuarios
- Rotas: /, /help, /settings, /usuarios
- Bibliotecas usadas: flet
- ✅ Nenhum erro de sintaxe
```

*"Quais métodos ele tem?"* também é respondido pelo mapa, incluindo os herdados:

```text
UsuariosModel(BaseModel) (app/models/usuarios_model.py)
- (não define métodos próprios)
- herdados de BaseModel: all, first, find, where, count, create, save, update, delete, ...
```

Pedidos sobre um arquivo específico (*"analise o produtos_controller"*) vão para o assistente.

## Foco: qual arquivo ou método você quer?

Código: `flai/core/assistant/focus.py`.

Antes de montar o contexto, o FLAI descobre o alvo da mensagem, nesta ordem:

1. Nome de arquivo citado (`produtos_controller`, `routes.py`).
2. Classe, método ou função citada (`listar`, `ClientesController.listar`).
3. Tipo + entidade (`o model de produtos`; `o model dele` com produtos em foco).
4. Referência vaga (`corrija ele`) → último arquivo da conversa.

Se houver vários candidatos, tenta desempatar pela entidade citada e pelos arquivos já usados
na conversa. **Se continuar ambíguo, pergunta:**

```text
💬 Você: corrija o método listar
❓ A qual você se refere?
  1) ClientesController.listar (app/controllers/clientes_controller.py:5)
  2) ProdutosController.listar (app/controllers/produtos_controller.py:5)
  0) nenhum / outro [1]:
```

Responda com o número ou parte do nome. A escolha fica na conversa: a próxima pergunta sobre
`listar` não pergunta de novo.

## Orçamento do contexto por fonte

Código: `flai/core/assistant/context_builder.py`.

O espaço do contexto da pergunta é calculado do contexto real do modelo (metade do que sobra
depois do prompt fixo, das ferramentas e da resposta) e dividido por fonte:

| Prioridade | Fonte | Fatia |
|---|---|---|
| 1 | **Foco**: arquivo inteiro se couber; se não, só o método citado, com números de linha | 45% |
| 2 | Relacionados: quem importa o arquivo e assinaturas do que ele usa | 10% |
| 3 | Trechos da busca no código (RAG), sem repetir o arquivo em foco | 25% |
| 4 | Documentação (Fleting, Flet, as suas) da skill ativa | 20% |

O que uma fonte não usa passa para a próxima; o corte começa pela documentação, nunca pelo
foco. `/tokens` mostra quanto cada fonte ocupou e qual foi o foco escolhido.

Quando a pergunta é sobre um arquivo/método já resolvido e enviado no contexto, o modelo
responde **sem ferramentas**: mais rápido e sem se perder em consultas.

## Busca no código (RAG)

Código: `flai/core/rag/rag_manager.py`.

- Embeddings locais com `nomic-embed-text` (Ollama).
- Índice em SQLite: `.flai/vectordb/index.db`, vetores float32 (≈3 KB por trecho). Nada é
  carregado inteiro na memória; a busca lê em blocos e pode filtrar por pasta.
- Atualização incremental por hash do conteúdo; falha no meio da indexação é desfeita.
- Indexa `.py`, `.md`, `.toml`, `.yml`, `.yaml`, `.txt`.
- O antigo `index.json` é convertido automaticamente na primeira abertura, sem gerar os
  vetores de novo.

Medido no código do FLAI (94 arquivos, 804 trechos):

| | JSON (antes) | SQLite (agora) |
|---|---|---|
| Disco | 7,3 MB | 4,0 MB |
| Abrir o índice | 0,45 s e 22 MB | não carrega nada |
| Uma busca | + tempo de leitura | 0,13 s, pico de 2,6 MB |
