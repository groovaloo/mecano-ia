# Mecano IA (Sofia)

**Uma secretária virtual para oficinas automóveis, no Telegram, no WhatsApp e ao telefone.**

A Sofia atende os clientes da oficina a qualquer hora, por texto ou por voz, e avisa o patrão do que importa.

## O que faz
- **Cliente:** primeiro um fluxo fixo e seguro (nome, telemóvel, assunto), depois conversa livre com IA, em português ou inglês.
- **Patrão:** menu de botões para consultar e gerir pedidos e agenda; pode também falar diretamente com a IA.
- **Segurança:** filtros que travam preços inventados e marcações que não existem (a Sofia só regista o pedido; quem grava na agenda é o responsável); dados pessoais dos clientes cifrados.
- **Várias oficinas no mesmo sistema** (multi-tenant), cada uma com o seu bot, plano e dados.

## Várias oficinas
Um processo serve várias oficinas; cada uma tem:
- configuração em `oficinas/<id>.json` (nome, área, plano, morada, horário, serviços e regras próprias);
- bot do Telegram e responsável próprios (`TELEGRAM_TOKEN_<ID>`, `ADMIN_ID_<ID>` no `.env`);
- bases de dados próprias em `dados/<id>/` e, se quiser, chave de cifra própria;
- estado em memória separado.

Sem oficina ativa o código falha, em vez de escolher uma por omissão. Há testes a confirmar que os dados não se misturam.

**Juntar um negócio** (oficina, detailing, concessionário): criar o `.json`, pôr o token e o ID no `.env`, reiniciar. Não é preciso mexer no código. Há três exemplos em `oficinas/`.
Ainda automóvel: os pedidos guardam matrícula e as frases fixas falam de oficina e veículo.

**Limites:** arranca e para todas em conjunto; o nome da assistente é sempre "Sofia"; testado com bots simulados, ainda não com dois bots reais no Telegram.

## Ligação ao programa da oficina (MCP)
A Sofia consulta o armazém e as encomendas através de um servidor [MCP](https://modelcontextprotocol.io), configurado por oficina em `sistema`.
- `programa_demo.py` é um programa de oficina **de demonstração** (dados inventados), só de leitura.
- Só o patrão recebe as ferramentas, por conversa ou pelos botões "Armazem" e "Encomendas"; só as ferramentas listadas na configuração.
- Outra oficina com outro programa: um servidor MCP para esse programa e a entrada `sistema` correspondente.
- **Limites:** ainda sem nenhum programa real ligado, sem Google Calendar e sem teste com o modelo verdadeiro (os testes usam um modelo simulado).

## Automação com n8n (opcional)
Quando um cliente pede uma marcação ou deixa dados, a Sofia avisa o responsável e, se `N8N_URL` e `N8N_TOKEN` existirem, envia o pedido a um fluxo [n8n](https://n8n.io).
- Fluxo em `n8n/pedidos.json`: recebe por *webhook* com senha no cabeçalho `X-Sofia-Token`, recusa pedidos incompletos e confirma a receção.
- Para usar: importar o fluxo no n8n, criar a credencial *Header Auth* com a mesma senha e publicar.
- O n8n não guarda os dados quando corre bem; só quando falha.
- **Registo (15/12/2026):** cada pedido, aceite ou recusado, fica registado (data, oficina, resultado e nº de caracteres; nunca o texto, por privacidade). Ler com `GET /webhook/sofia-registo` e o mesmo cabeçalho `X-Sofia-Token` (últimos 50; guarda 200).
- Se o n8n estiver em baixo, a Sofia tenta duas vezes e continua.
- **Limite:** o fluxo ainda não faz nada com o pedido além de o confirmar (próximo passo: calendário).

## Dados pessoais
- Cifrados na base de dados (Fernet): nome, telemóvel, matrícula, assunto e o nome do cliente na agenda.
- **Ainda em texto simples:** o histórico de mensagens e a última mensagem da sessão, que podem conter dados pessoais.
- A chave vem de `MECANOIA_SECRET_KEY` (no `.env`, nunca no git). Sem ela a Sofia não arranca.

### Trocar a chave (ou cifrar dados antigos)
1. Copiar as bases `sofia_*.sqlite3`.
2. `MECANOIA_SECRET_KEY=chave_nova,chave_antiga`
3. `python rodar_chave.py`
4. Retirar a chave antiga.

## Arquitetura
Cada ficheiro tem uma só função:

| Camada | Ficheiros |
|---|---|
| Canais | `main.py` (Telegram: cliente e menu do responsável, `admin_menu.py`), `whatsapp.py` (WhatsApp: clientes), `telefone.py` (chamadas: clientes) |
| Atendimento | `atendimento.py` (idioma, fluxo fixo nome → telefone → assunto, `deterministic_flow.py`) |
| Conversa | `conversa.py` (histórico, aberto/fechado, modelo, guardas, voz) |
| Modelo | `sofia_brain.py` (instruções), `modelo.py` (OpenAI ou modelo local com `LLM_URL`, com tempo limite) |
| Voz e idioma | `voz.py` (Whisper e TTS), `idioma.py` |
| Guardas | `sofia_rules.py` (preços, marcações, morada, dados já dados; no idioma do cliente) |
| Dados | `db.py` (SQLite por oficina, campos pessoais cifrados com `cifra.py`; pedidos novo/contactado) |
| Configuração | `oficina.py` (oficinas/*.json validados ao arrancar), `horario.py` (feriados, aberto agora) |
| CRM (premium) | `crm.py`: pedidos novos e avisos vão para o CRM da oficina (HubSpot ou webhook) |
| Avisos ao responsável | `notifications.py`: um aviso por pedido novo (nome, telefone, assunto); na conversa, só quando o cliente pede marcação ou contacto, no máximo 1 por cliente a cada 12 h |
| Programa da oficina | `sistema.py` (MCP, só o responsável) |

Os dados do cliente chegam ao modelo como dados (JSON) e não como instruções. Se o modelo falhar, o cliente recebe o telefone da oficina.

## WhatsApp
`whatsapp.py` liga a Sofia à API oficial da Meta (WhatsApp Cloud API). A conversa é a mesma do Telegram (`atendimento.py`); o patrão continua no Telegram.
- Cada número de WhatsApp pertence a uma oficina (`WHATSAPP_PHONE_ID_<ID>`, `WHATSAPP_TOKEN_<ID>`): os dados não se misturam.
- Só aceita pedidos assinados pela Meta (`WHATSAPP_APP_SECRET`); a mesma mensagem reenviada só é respondida uma vez.
- Texto, voz (descarrega o áudio e responde em áudio) e botões de idioma; imagens recebem um aviso educado.
- Correr: `python whatsapp.py` (precisa de um endereço https público: túnel ou servidor).
- **Estado:** testado com mensagens imitadas (22 testes); ainda não ligado a um número verdadeiro.

## CRM (plano premium)
`crm.py` põe os clientes no CRM da oficina. Configura-se em `oficinas/<id>.json` com `"crm": {"tipo": "hubspot"}` ou `{"tipo": "webhook"}`; os segredos ficam no `.env` (`CRM_TOKEN_<ID>`, `CRM_URL_<ID>`).
- **Pedido novo:** cria o contacto (nome, telefone, idioma) e junta uma nota com o assunto e o canal (Telegram, WhatsApp ou telefone).
- **Durante a conversa:** quando a Sofia avisa o responsável (marcação, reclamação, contacto), junta uma nota ao mesmo contacto.
- **HubSpot** (CRM gratuito): procura o contacto pelo telefone antes de criar, para não duplicar.
- **Webhook:** JSON assinado (HMAC-SHA256, cabeçalho `X-Sofia-Assinatura`) para n8n, Make, Zapier ou o programa da oficina: serve para qualquer CRM.
- Só acrescenta, nunca lê nem apaga. Corre à parte: um CRM lento ou em baixo não atrasa o cliente (tenta duas vezes e desiste, sem dados do cliente nos registos). Só o plano premium envia.
- **Estado:** testado com respostas imitadas (13 testes); ainda não ligado a um CRM verdadeiro.

## Telefone
`telefone.py` atende chamadas pela Twilio: a Twilio passa a fala do cliente a texto e a Sofia responde com voz portuguesa (`<Gather>` e `<Say>`). A conversa é a mesma dos outros canais.
- Cada número pertence a uma oficina (`TELEFONE_NUMERO_<ID>`); só aceita pedidos assinados pela Twilio (`TWILIO_AUTH_TOKEN`, confirmado com o exemplo oficial da Twilio).
- Começa em português; percebe números ditos por extenso ("nove um dois..."); quem volta a ligar não repete os dados.
- Silêncio: pede para repetir e, à segunda, desliga com educação; "adeus" ou "era só isso" também desligam.
- Correr: `python telefone.py` (precisa de `TELEFONE_URL_PUBLICO`, um endereço https público).
- **Estado:** testado com chamadas imitadas (15 testes); ainda não ligado a um número verdadeiro (a Twilio cobra o número e os minutos).

## Testes
`python -m unittest discover -s tests`

147 testes. Cobrem o CRM (só premium, sem duplicar contactos, webhook assinado, falhas), o telefone (assinatura da Twilio, números por extenso, silêncio e despedidas), o canal WhatsApp (assinatura da Meta, uma oficina por número, mensagens repetidas, voz), as guardas (preços, marcações, avisos, morada, sempre no idioma do cliente), a conversa com o cliente em `atendimento.py`, a deteção de idioma, a agenda do responsável (sem marcações duplas), a validação do horário de cada oficina e os pedidos pendentes (relatório diário e botão "Contactado"). Uma auditoria ao código (10/12/2026) encontrou 7 erros; cada um tem um teste e está corrigido.

`python armadilhas.py` faz perguntas armadilha ao modelo verdadeiro, incluindo o **teste das batatas fritas** (pedir comida a uma oficina): as respostas são para ler.

## Estado
Protótipo, desenvolvido a partir do caso de uma oficina de detailing automóvel.

## Tecnologias
Python · python-telegram-bot · WhatsApp Cloud API · Twilio Voice · HubSpot · SQLite · OpenAI (texto, Whisper, TTS) · MCP · n8n · GitHub Actions

## Como correr
Copiar `.env.example` para `.env`, preencher as chaves (um bot por oficina), `pip install -r requirements.txt` e `python main.py`.

## Licença
MIT. Ver [LICENSE](LICENSE).
