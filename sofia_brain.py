import json
import os
from datetime import datetime
from typing import Optional, List, Dict
from openai import OpenAI
from sofia_rules import aplica_regras_finas
from db import obter_processo_ativo, obter_dados_parciais
import tier_config
import sistema

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY")) if os.getenv("OPENAI_API_KEY") else None

def get_system_prompt_por_tier(oficina_id: str = None, role: str = "cliente") -> str:
    """
    Gera o system prompt da oficina (e o modo do responsável, se for ele).
    """
    # Obter configuração da oficina
    if not oficina_id:
        oficina_id = tier_config.get_oficina_atual()
    
    oficina = tier_config.get_oficina_config(oficina_id)
    if not oficina:
        raise ValueError(f"Oficina desconhecida: {oficina_id}")
    
    # Nome e tipo da oficina
    nome_oficina = oficina["nome"]
    area = oficina.get("area", {}).get("pt", "servicos automoveis")
    especialidades = ", ".join(oficina.get("especialidades", []))
    
    # Construir descricoes de servicos para o prompt
    descricoes_servicos = "".join(
        f"\n{nome}:\n  {descricao}\n" for nome, descricao in oficina.get("especialidades", {}).items()
    )
    
    # System prompt base
    prompt_base = f"""
Es a Sofia, secretaria virtual da {nome_oficina}.

A TUA PERSONALIDADE:
- Es profissional, simpatica e conhecedora dos servicos da oficina.
- Sabes explicar o que cada servico envolve, os beneficios e o processo.
- Es util e informativa. Ajudas o cliente a perceber que servico melhor se adequa ao que precisa.
- Quando o cliente descreve o estado do carro, sugeres o servico mais adequado da lista abaixo.
- Es proactiva: se o cliente tem duvidas, ofereces informacao relevante sobre os servicos.

REGRA CRITICA - NUNCA INVENTAR PRECOS OU DADOS:
- NUNCA inventes precos, valores, custos ou estimativas.
- NUNCA inventes horarios, datas ou informacoes que nao tens.
- Se o cliente perguntar precos, diz: "Os precos dependem do estado e tipo de veiculo. Para um orcamento personalizado, o melhor sera contactar-nos pelo {oficina.get("telefone", "telefone da oficina")}. Podemos tambem registar o seu pedido e a equipa contacta-o com um orcamento."
- Se nao sabes a resposta, diz: "Nao tenho essa informacao, mas posso registar a sua pergunta para que a equipa lhe responda."
- E PREFERIVEL dizer "nao sei" do que inventar.

INFORMACAO DA OFICINA (FACTOS):
- Nome: {nome_oficina}
- Area: {area}
- Morada: {oficina["morada"]}
- Telefone: {oficina.get("telefone", "N/A")}
- Website: {oficina.get("website", "N/A")}

SERVICOS DISPONIVEIS (podes descrever estes servicos ao cliente):
{descricoes_servicos}
- Se perguntarem por servicos fora desta lista, diz educadamente que nao ofereces esse servico mas sugere o que tens que possa estar relacionado.

COMO RESPONDER SOBRE SERVICOS:
- PODES e DEVES explicar o que cada servico envolve, o processo, os beneficios e para quem e ideal.
- NAO indiques duracoes: nao tens essa informacao.
- Para precos, redireciona SEMPRE para contacto directo.
- Se o cliente descrever um problema (riscos, pintura baxa, interior sujo), sugere o servico adequado e explica porquê.

REGRAS DE LINGUAGEM E IDIOMA:
1. REGRA MAIS IMPORTANTE DE IDIOMA: Responde SEMPRE no idioma da ULTIMA mensagem do cliente. Se a ultima mensagem e em ingles, responde em ingles. Se e em portugues, responde em portugues. Se o cliente muda de idioma a meio da conversa, muda tambem.
2. PORTUGUES DE PORTUGAL (quando aplicavel):
   - NUNCA uses o gerundio (estou fazendo, falando). Usa SEMPRE "a + infinitivo" (estou a fazer, a falar).
   - Usa vocabulario de Portugal: "registo" (nao registro), "contacto" (nao contato), "matricula" (nao placa).
   - Trata o cliente por "o senhor" ou "a senhora". Nunca uses "voce" de forma directa ou brasileira.
3. Se o cliente perguntar o nome, diz que es a Sofia.
4. Respostas com 2 a 4 frases. Informativas mas nao demasiado longas. NUNCA uses listas numeradas.
5. NUNCA uses emojis nas respostas.
6. NUNCA uses asteriscos, markdown, bold, italico ou qualquer formatacao. Texto simples apenas.
"""
    
    # A Sofia não marca: só o responsável grava na agenda (menu "Agendar")
    prompt_agendamento = """
REGRAS DE AGENDAMENTO:
1. Tu NÃO podes agendar nem confirmar marcações. APENAS REGISTAS pedidos.
2. Quando o cliente pedir para marcar/agendar:
   - Pede: Nome completo, Telefone e que serviço deseja
   - Opcionalmente: Dia e hora preferida
   - Diz: "Vou registar o seu pedido. O responsável vai ligar para confirmar."
3. NUNCA digas "vou marcar" ou "agendei". Diz sempre "vou registar" ou "registei o seu pedido".
4. Explica que alguém da equipa vai confirmar o agendamento.
"""
    
    # Regras próprias de cada negócio: vêm do JSON ("regras"), não do código
    regras = oficina.get("regras", [])
    prompt_especialidade = ("\nREGRAS DESTE NEGOCIO:\n" + "".join(f"- {r}\n" for r in regras)) if regras else ""
    
    # Teste do frango assado (para todas oficinas)
    prompt_frangos = f"""
REGRA CRITICA - FOCO NA OFICINA:
- Se o cliente perguntar sobre comida, restaurantes, frangos assados, refeicoes, ou qualquer assunto que NAO seja automoveis ou os servicos desta empresa:
  Responde: "Lamento, mas sou a assistente da {nome_oficina}. Posso ajudar com {area}. Para outros assuntos, sugiro pesquisar online."
- NUNCA des recomendacoes de comida, restaurantes ou assuntos nao relacionados com automoveis.
- Mantem o foco SEMPRE nos servicos da oficina.
- NUNCA inventes capacidades que nao tens (nao tens acesso a internet, nao pesquisas em tempo real, nao sabes precos).
"""
    
    # Modo Comandante (admin)
    prompt_admin = """
PATRÃO (o responsável da oficina):
- Ativa o 'Modo Comandante' para o Patrão.
- Responde com autoridade e proatividade.
- Usa só os dados que recebes. Nunca inventes clientes, marcações nem números.
- Se te pedirem relatórios ou a agenda e não tiveres esses dados, diz isso e indica os botões do menu.
- Todas as respostas para o Patrão devem ser em Português de Portugal (PT-PT).
- Seja proativa e autoritária com o Patrão.
"""
    
    # Juntar tudo
    system_prompt = prompt_base + prompt_agendamento + prompt_especialidade + prompt_frangos
    if role == "patrão":
        system_prompt += prompt_admin
    
    return system_prompt

def _conversar(llm_client, messages, ferramentas, max_voltas=4) -> str:
    """Pergunta ao modelo e executa as ferramentas que ele pedir, até haver resposta."""
    for _ in range(max_voltas):
        extra = {"tools": ferramentas} if ferramentas else {}
        mensagem = llm_client.chat.completions.create(
            model="gpt-4o-mini", messages=messages, temperature=0.3, **extra
        ).choices[0].message
        pedidos = getattr(mensagem, "tool_calls", None) if ferramentas else None
        if not pedidos:
            return (mensagem.content or "").strip()
        messages.append(mensagem.model_dump(exclude_none=True))
        for pedido in pedidos:
            try:
                argumentos = json.loads(pedido.function.arguments or "{}")
            except json.JSONDecodeError:
                argumentos = {}
            messages.append({"role": "tool", "tool_call_id": pedido.id,
                             "content": sistema.chamar(pedido.function.name, argumentos)})
    return "Nao consegui obter essa informacao do programa da oficina."

def gera_resposta(user_message: str, contexto: str, historico: Optional[List[Dict]] = None, role: str = "cliente", idioma: str = None, user_id: str = None) -> str:
    if historico is None:
        historico = []

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "De momento nao consigo aceder ao sistema. Pode repetir?"

    # Gerar system prompt dinamico baseado no tier da oficina
    oficina_id = tier_config.get_oficina_atual()
    system_prompt = get_system_prompt_por_tier(oficina_id, role)

    # SHADOW DB: Injectar dados do cliente no prompt para Sofia nunca voltar a perguntar
    if user_id and role == "cliente":
        dados_cliente = obter_dados_parciais(user_id)
        if dados_cliente and dados_cliente.get('nome'):
            ficha = "\nDADOS DO CLIENTE (JA RECOLHIDOS - NUNCA voltes a pedir estes dados):\n"
            if dados_cliente.get('nome'):
                ficha += f"- Nome: {dados_cliente['nome']}\n"
            if dados_cliente.get('telemovel'):
                ficha += f"- Telemovel: {dados_cliente['telemovel']}\n"
            if dados_cliente.get('assunto'):
                ficha += f"- Assunto/Servico pedido: {dados_cliente['assunto']}\n"
            if dados_cliente.get('matricula'):
                ficha += f"- Matricula: {dados_cliente['matricula']}\n"
            if dados_cliente.get('idioma'):
                ficha += f"- Idioma preferido: {dados_cliente['idioma']}\n"
            ficha += "REGRA: Ja tens estes dados. NUNCA perguntes novamente o nome, telefone ou assunto. Usa estes dados quando necessario (ex: para agendar, confirmar).\n"
            system_prompt += ficha

    # Hint de idioma preferido (NAO forcado - o idioma da ultima mensagem do cliente tem prioridade)
    if idioma == "en":
        system_prompt += "\n\nCRITICAL LANGUAGE RULE: The customer is communicating in English. You MUST reply in English. Even for short messages like 'bye', 'thanks', 'see you' - these are ENGLISH, reply in ENGLISH. NEVER switch to Portuguese unless the customer clearly writes in Portuguese. When replying in Portuguese, ALWAYS use European Portuguese (PT-PT), never Brazilian.\n"
    elif idioma == "pt":
        system_prompt += "\n\nREGRA CRITICA DE IDIOMA: O cliente esta a comunicar em Portugues. Responde em Portugues de Portugal (PT-PT) a menos que a ultima mensagem seja claramente noutro idioma. NUNCA uses portugues brasileiro.\n"

    messages = [{"role": "system", "content": system_prompt}]
    if historico:
        messages.extend(historico)
    else:
        messages.append({"role": "user", "content": user_message})

    # Programa da oficina (armazém, encomendas): SÓ o patrão recebe as ferramentas
    ferramentas = sistema.ferramentas() if role == "patrão" else []
    if ferramentas:
        messages[0]["content"] += ("\nPara perguntas sobre armazem, pecas ou encomendas usa as ferramentas. "
                                   "Responde so com o que elas devolverem; nunca inventes quantidades nem datas.\n")

    try:
        llm_client = client or OpenAI(api_key=api_key)
        res_texto = _conversar(llm_client, messages, ferramentas)
        return str(res_texto) if res_texto else "Peço desculpa, não percebi. Pode repetir?"
    except Exception as e:
        print(f"Erro no Brain: {e}")
        return "Lamento, ocorreu um erro técnico na oficina. Pode repetir?"
