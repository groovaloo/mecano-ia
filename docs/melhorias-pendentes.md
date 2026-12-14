# Melhorias pendentes (medidas em 14/12/2026)

Resultado de uma medição com 149 mensagens e conversas, no fluxo real (`atendimento.atender`), modelo gpt-4o-mini.
Resumo: zero brasileirismos, nenhum preço inventado, nenhuma marcação confirmada, cliente novo sempre no fluxo fixo.
Nada abaixo foi alterado no código. É a lista do que fazer se se retomar o trabalho, por ordem de importância.

## 1. Mudança de língua a meio da conversa (falha real)
- **O que falhou:** um cliente registado em português escreve em inglês ("Hi, my husband here. Do you open on Saturdays?", "Great, and do you clean interiors?") e a Sofia responde em português.
- **Porquê:** `idioma.detectar` devolve `None` ("não sei") nestas frases, porque a lista de palavras inglesas é curta. Com `None`, `atendimento.atender` usa o idioma escolhido nos botões (`idioma_db`), e o prompt não chega para corrigir.
- **Também:** uma mensagem ambígua ("ok", "yes") depois de uma conversa em inglês volta ao idioma dos botões, em vez de manter o da última mensagem clara.
- **Fazer:** (a) detetor melhor (mais palavras, ou a biblioteca `langdetect`/`lingua` restrita a pt e en); (b) guardar o último idioma detetado por cliente e usá-lo quando a mensagem é ambígua; (c) testes com conversas de várias mensagens que mudam de língua.

## 2. "Quero falar com uma pessoa" (resposta fria)
- **O que falhou:** a um cliente que pede "passa-me ao responsável" (ou a um nome), a Sofia responde "Lamento, mas sou a assistente... sugiro pesquisar online", sem oferecer ajuda. Nas mensagens seguintes melhora, mas promete "no próximo dia útil", um prazo que não conhece.
- **Fazer:** uma guarda no código (como a dos preços): se o cliente pede uma pessoa ou um nome, resposta fixa e simpática que diz que não transfere chamadas, regista o pedido e pede nome e telefone, sem prazos. Já havia casos parecidos em `avaliacao.md` (n.º 8 e 22).

## 3. Verificação da língua na saída
- Hoje o filtro de português do Brasil só corre em `avaliar.py`. Nas conversas reais ninguém verifica.
- **Fazer:** um travão em `conversa.py`, depois de `gera_resposta` e antes de enviar: procurar gerúndio, "você" e palavras brasileiras; se houver, pedir ao modelo para reescrever; em último caso, usar frase fixa. Registar cada deteção para saber quantas vezes acontece. A lista do `BRASIL` em `avaliar.py` só tem 6 padrões e deve crescer.

## 4. Telefone do cliente novo
- `deterministic_flow.py` aceita qualquer número com 9 dígitos (`123456789` passa) e não conhece números estrangeiros.
- **Fazer:** validar com a biblioteca `phonenumbers` (formatos de todos os países; sem "+" assume Portugal), guardar em formato internacional (`+351912345678`). Testado com 20 números: 20 em 20.

## 5. Pormenores
- "Óptimo!" no fluxo fixo: hoje escreve-se "Ótimo".
- Resposta ao teste 24 ("peço desculpa pelo atraso" quando o atraso é do cliente).
- Comparar com mais perguntas reais (conversas de clientes) quando houver registo.
