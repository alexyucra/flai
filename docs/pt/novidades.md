# Novidades

## Dezembro de 2026

Atualização focada em fazer o FLAI **entender o que você pediu** e funcionar bem com modelos
pequenos e contexto curto.

### Executa só o que foi pedido

- **Action Policy:** reconhecer um comando não basta para executar. Perguntas, negações e
  conversa sobre um comando não executam nada; pedidos ambíguos pedem confirmação.
  Antes, *"não quero criar crud de produtos"* e *"como criar página contato?"* executavam.
  Veja [Segurança](seguranca.md#action-policy-pedido-ou-pergunta).
- **Perguntas só leem:** perguntas e análises recebem apenas ferramentas de leitura, mesmo
  com um modelo só.

### Configurável

- **[Permissões](permissoes.md)** por nível (leitura, escrita, execução, destrutivo) com modo
  permitir/perguntar/negar e pastas onde a IA pode escrever: `flai permissions`, `/permissoes`.
- **[Skills](skills.md)** por contexto (Fleting, Python genérico e as suas):
  `flai skill`, `/skill`. Fora de projeto Fleting, nada de Fleting no prompt nem comandos `fleting`.
- **[Modelos por papel](modelos.md#modelos-por-papel)**: um para código, outro para conversa,
  um carregado por vez: `flai models`, `/modelos`.

### Entende o projeto

- **[Mapa do projeto](contexto.md#mapa-do-projeto)** em SQLite, incremental, com métodos,
  assinaturas, imports, herança e quem importa cada arquivo. Funciona em qualquer projeto Python.
- **Análise instantânea:** *"analise o projeto"* e *"quais métodos ele tem?"* respondidos pelo
  mapa, sem modelo e sem inventar.
- **[Foco](contexto.md#foco-qual-arquivo-ou-metodo-voce-quer):** se não estiver claro qual
  arquivo ou método você quer, o FLAI **pergunta** em vez de adivinhar.
- **[Contexto por fonte](contexto.md#orcamento-do-contexto-por-fonte):** arquivo em foco,
  relacionados, busca e documentação, cada um com sua fatia; arquivo grande → só o método citado.
- **[Busca (RAG) em SQLite](contexto.md#busca-no-codigo-rag):** 45% menor em disco, não
  carrega o índice inteiro na memória.

### Contexto pequeno (2048 tokens)

- **Corrigido:** quando o prompt não cabia, a pergunta atual era cortada e o modelo respondia
  sem saber o que foi perguntado (ex.: "arquivo não encontrado" sobre um arquivo que acabou de ler).
- Prompt fixo menor (regras compactas, mapa proporcional) e só as ferramentas necessárias.
- Pergunta sobre arquivo já no contexto → resposta sem ferramentas: 5–11 s em vez de 14–22 s.
- No limite de passos, o modelo responde com o que já encontrou + lista do que consultou
  (antes: *"Limite de passos atingido. Diga como quer continuar."*).
- Chamadas recusadas aparecem como 🚫; mensagens internas de erro nunca vão para a tela.
- Aviso de contexto pequeno uma vez por sessão; logs de diagnóstico só no arquivo de log.

### Outras correções

- `/desfazer` podia perder um passo no Windows (dois backups com o mesmo nome).
- Removido código sem uso (RAG antigo com Chroma, lista de modelos antiga); scripts de
  otimização com o mesmo modelo padrão.

### Novos comandos

| Terminal | Shell |
|---|---|
| `flai skill ...` | `/skill`, `/skill use <nome>`, `/skill auto` |
| `flai permissions ...` | `/permissoes` |
| `flai models ...` | `/modelos` |
| — | `/mapa [nome]` |
