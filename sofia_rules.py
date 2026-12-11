from typing import Literal, Tuple, List, Optional
import re
import notifications
from db import list_messages, obter_dados_parciais
import oficina as tenants

Contexto = Literal["FORA_DE_HORARIO", "DENTRO_DE_HORARIO"]

_AFIRMA_MARCACAO = re.compile(
    r"\b(agendei|marquei|vou (agendar|marcar)|(está|fica|ficou|foi) (agendad|marcad)[oa]|"
    r"(marcação|agendamento) (está |fica |ficou |foi )?(confirmad[oa]|feit[oa])|(confirmo|confirmada) a (sua )?marcação|"
    r"i(['’]ve| have)? (booked|scheduled)|(is|has been) (booked|scheduled)|(appointment|booking) is confirmed)\b"
)

_PEDE_RESPONSAVEL = re.compile(
    r"\b(marcar|marca[çc][aã]o|agendar|agendamento|ligu?e[m]?[- ]me|liguem|falar com (algu[eé]m|o respons[aá]vel|o patr[aã]o)|"
    r"book|booking|appointment|schedule|call me|speak to (someone|a person|the manager))\b"
)

_RECLAMA = re.compile(
    r"\b(reclama\w*|queixa|riscad[oa]|estragad[oa]|chatead[oa]|insatisfeit[oa]|complain\w*|scratched|damaged)\b"
)

# A resposta já está a pedir o nome e o telefone: não é preciso trocá-la
_PEDE_NOME = re.compile(r"\b(nome|name)\b")
_PEDE_TELEFONE = re.compile(r"\b(telefone|telem[óo]vel|n[úu]mero|contacto|phone|number)\b")
_PEDIDO = re.compile(r"\b(indi(que|car)\w*|forne[çc]\w*|preciso|diga|dizer|partilh\w*|dar-me|deix\w+|share|provide|tell)\b")

def _ja_pede_os_dados(reply: str) -> bool:
    return bool(_PEDE_NOME.search(reply) and _PEDE_TELEFONE.search(reply) and _PEDIDO.search(reply))

def _norm(t: str) -> str:
    return (t or "").replace("\r", " ").replace("\n", " ").strip().lower()

def _tem_dados_completos(user_id: str) -> Tuple[bool, List[str]]:
    """
    Verifica se há Nome e Telemóvel para a oficina poder contactar o cliente.
    Primeiro os dados guardados pelo fluxo fixo (base de dados); se faltarem, procura nas mensagens.
    Retorna (True, []) se tiver tudo, ou (False, [dados_em_falta]).
    """
    if not user_id:
        return (False, ["Nome", "Telemóvel"])

    dados = obter_dados_parciais(user_id) or {}
    tem_nome = bool(dados.get("nome"))
    tem_telemovel = bool(dados.get("telemovel"))

    if not (tem_nome and tem_telemovel):
        rows = list_messages(user_id, limit=20)
        texto_completo = " ".join([r['text'].lower() for r in rows])
        if not tem_nome:
            frases_nome = ["o meu nome é", "chamo-me", "sou o", "sou a", "nome:", "chamo", "meu nome", "nome completo",
                           "my name is", "i am ", "i'm "]
            tem_nome = any(x in texto_completo for x in frases_nome) or any(
                len([w for w in r['text'].split() if len(w) > 2 and w[0].isupper() and w[1:].islower()]) >= 2
                for r in rows)
        if not tem_telemovel:
            texto_sem_espacos = texto_completo.replace(" ", "").replace("-", "").replace(".", "")
            tem_telemovel = bool(re.search(r'(?:\+351)?9\d{8}|\d{9}', texto_sem_espacos))

    faltam = []
    if not tem_nome:
        faltam.append("Nome")
    if not tem_telemovel:
        faltam.append("Telemóvel")
    return (len(faltam) == 0, faltam)


_TEXTOS = {
    "pt": {
        "precos": "Os preços dependem do estado e tipo de veículo. Para obter um orçamento personalizado, o melhor será contactar-nos diretamente pelo telefone {telefone}.",
        "marcacao": "Não posso confirmar marcações. O responsável vai contactar para combinar o dia e a hora.",
        "falta_um": "Antes de podermos contactar, preciso do seu {dado}. Pode partilhar, por favor?",
        "faltam": "Antes de podermos contactar, preciso de: {dados}. Pode partilhar esses dados, por favor?",
        "morada": "Estamos em {morada}.",
        "dados": {"Nome": "Nome", "Telemóvel": "Telemóvel"},
        "sem_morada": "localização não disponível",
    },
    "en": {
        "precos": "Prices depend on the vehicle and its condition. For a personalised quote, please call us on {telefone}.",
        "marcacao": "I cannot confirm appointments. The team will contact you to agree the day and time.",
        "falta_um": "Before we can contact you, I need your {dado}. Could you share it, please?",
        "faltam": "Before we can contact you, I need: {dados}. Could you share them, please?",
        "morada": "We are at {morada}.",
        "dados": {"Nome": "Name", "Telemóvel": "Mobile number"},
        "sem_morada": "address not available",
    },
}


def aplica_regras_finas(user_text: str, raw_reply: str, contexto: Contexto, user_id: Optional[str] = None,
                        idioma: str = "pt") -> str:
    t = _TEXTOS.get(idioma, _TEXTOS["pt"])
    # LIMPEZA DE FORMATACAO - GPT insiste em usar markdown apesar da instrucao
    # Remover asteriscos (bold/italic)
    raw_reply = raw_reply.replace('**', '').replace('__', '').replace('*', '').replace('`', '')
    # Remover listas numeradas (1. 2. 3.) - converter para texto corrido
    raw_reply = re.sub(r'^\d+\.\s+', '- ', raw_reply, flags=re.MULTILINE)
    # Remover headers markdown (### etc)
    raw_reply = re.sub(r'^#{1,6}\s+', '', raw_reply, flags=re.MULTILINE)
    
    user_txt = _norm(user_text)
    reply_lower = raw_reply.lower()
    
    # REGRA ANTI-INVENCAO: Filtrar precos/valores inventados
    padroes_preco = [
        r'\d+\s*(?:eur|euros|\u20ac)',  # "100 EUR", "100 euros", "100€"
        r'(?:eur|euros|\u20ac)\s*\d+',  # "EUR 100", "€100"
        r'a partir de \d+',             # "a partir de 100"
        r'desde \d+',                   # "desde 100"
        r'entre \d+ e \d+',             # "entre 100 e 200"
        r'cerca de \d+',               # "cerca de 100"
        r'aproximadamente \d+',        # "aproximadamente 100"
        r'custa\w* \d+',              # "custa 100", "custam 200"
        r'pre[cç]o\w* (?:de |)\d+',   # "preco de 100", "precos 100"
        r'\bcosts? \d+',               # "costs 100"
        r'\bprices? (?:of |is |)\d+',  # "price of 100"
        r'\b(?:around|about|approximately) \d+ ?(?:eur|euros|\u20ac)',
        r'\bbetween \d+ and \d+',      # "between 80 and 120"
        r'\bstarting (?:at|from) \d+', # "starting at 50"
    ]
    for padrao in padroes_preco:
        if re.search(padrao, reply_lower):
            telefone = tenants.atual().dados.get("telefone", "da oficina")
            return t["precos"].format(telefone=telefone)
    
    # A Sofia não marca nada: uma resposta que afirme uma marcação é substituída
    if _AFIRMA_MARCACAO.search(reply_lower):
        notifications.avisar_conversa(user_id, "PEDIDO DE MARCAÇÃO: falta combinar o dia e a hora.", user_text)
        if re.search(r"\b(booked|booking|scheduled|appointment)\b", reply_lower):
            return _TEXTOS["en"]["marcacao"]
        return t["marcacao"]
    
    # Reclamação, marcação ou falar com alguém: aviso ao responsável (no máximo 1 por cliente a cada 12 h)
    if _RECLAMA.search(user_txt):
        notifications.avisar_conversa(user_id, "RECLAMAÇÃO DE UM CLIENTE.", user_text)
    elif _PEDE_RESPONSAVEL.search(user_txt):
        notifications.avisar_conversa(user_id, "O CLIENTE PEDE MARCAÇÃO OU CONTACTO.", user_text)

    # Só promete contacto quando há dados para contactar
    vai_ligar_triggers = ["vou ligar", "vamos ligar", "ligo", "contacto", "vou contactar", "contactamos",
                          "will call", "call you", "contact you", "get in touch"]
    if any(trigger in reply_lower for trigger in vai_ligar_triggers) and not _ja_pede_os_dados(reply_lower):
        tem_todos, faltam = _tem_dados_completos(user_id)
        if not tem_todos:
            # Remove a parte sobre ligar e pede os dados em falta
            nomes = [t["dados"][f] for f in faltam]
            if len(nomes) == 1:
                return t["falta_um"].format(dado=nomes[0].lower())
            return t["faltam"].format(dados=", ".join(nomes))
    
    # Regras de resposta automática (Morada/Horário)
    if any(x in user_txt for x in ["morada", "onde fica", "address", "where are you"]):
        morada = tenants.atual().dados.get("morada") or t["sem_morada"]
        return t["morada"].format(morada=morada)

    return raw_reply
