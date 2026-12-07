from typing import Literal, Tuple, List, Optional
import re
from notifications import disparar_aviso
from db import list_messages
import tier_config

Contexto = Literal["FORA_DE_HORARIO", "DENTRO_DE_HORARIO"]

_AFIRMA_MARCACAO = re.compile(
    r"\b(agendei|marquei|vou (agendar|marcar)|(está|fica|ficou|foi) (agendad|marcad)[oa]|"
    r"(marcação|agendamento) (está |fica |ficou |foi )?(confirmad[oa]|feit[oa])|(confirmo|confirmada) a (sua )?marcação|"
    r"i(['’]ve| have)? (booked|scheduled)|(is|has been) (booked|scheduled)|(appointment|booking) is confirmed)\b"
)

def _norm(t: str) -> str:
    return (t or "").replace("\r", " ").replace("\n", " ").strip().lower()

def _tem_dados_completos(user_id: str) -> Tuple[bool, List[str]]:
    """
    Verifica se a conversa tem Nome, Matrícula e Telemóvel.
    Retorna (True, []) se tiver todos, ou (False, [dados_em_falta]) se faltar algo.
    """
    if not user_id:
        return (False, ["Nome", "Matrícula", "Telemóvel"])
    
    rows = list_messages(user_id, limit=20)  # Busca mais mensagens para ter contexto completo
    texto_completo = " ".join([r['text'].lower() for r in rows])
    
    tem_nome = False
    tem_matricula = False
    tem_telemovel = False
    
    # Deteta Nome (procura por padrões comuns de nomes próprios ou frases como "o meu nome é", "chamo-me")
    frases_nome = ["o meu nome é", "chamo-me", "sou o", "sou a", "nome:", "chamo", "meu nome", "nome completo"]
    if any(x in texto_completo for x in frases_nome):
        tem_nome = True
    # Também verifica se há palavras que parecem nomes completos (2+ palavras maiúsculas seguidas)
    for r in rows:
        text = r['text']
        # Procura padrões como "João Silva", "Maria Santos", etc. (nome próprio + apelido)
        words = text.split()
        # Verifica se há pelo menos 2 palavras com mais de 2 caracteres começadas por maiúscula
        palavras_maiusculas = [w for w in words if len(w) > 2 and w[0].isupper() and w[1:].islower()]
        if len(palavras_maiusculas) >= 2:
            tem_nome = True
            break
    
    # Deteta Matrícula (formato português: XX-XX-XX ou XX XX XX ou padrões similares)
    padrao_matricula = r'\b[A-Z]{2}[- ]?\d{2}[- ]?\d{2}\b|\b\d{2}[- ]?[A-Z]{2}[- ]?\d{2}\b'
    texto_upper = texto_completo.upper()
    if re.search(padrao_matricula, texto_upper):
        tem_matricula = True
    # Também procura pela palavra "matrícula" seguida de algo que pareça uma matrícula
    for r in rows:
        text_lower = r['text'].lower()
        if "matrícula" in text_lower:
            # Verifica se há algo que pareça uma matrícula na mesma mensagem
            text_upper_msg = r['text'].upper()
            if re.search(padrao_matricula, text_upper_msg) or re.search(r'\b[A-Z]{2}\d{2}[A-Z]{2}\d{2}\b', text_upper_msg):
                tem_matricula = True
                break
    
    # Deteta Telemóvel (números de telefone portugueses: 9 dígitos começando por 9, ou padrões com +351)
    texto_sem_espacos = texto_completo.replace(" ", "").replace("-", "").replace(".", "")
    padrao_telefone = r'\b9\d{8}\b|\+351\s?9\d{8}\b|\b\d{9}\b'
    if re.search(padrao_telefone, texto_sem_espacos):
        tem_telemovel = True
    # Também procura pela palavra "telemóvel" ou "telefone" seguida de número na mesma mensagem
    for r in rows:
        text_lower = r['text'].lower()
        if any(x in text_lower for x in ["telemóvel", "telefone", "contacto", "telefone:", "telemóvel:"]):
            text_sem_esp = r['text'].replace(" ", "").replace("-", "").replace(".", "")
            if re.search(r'9\d{8}|\d{9}', text_sem_esp):
                tem_telemovel = True
                break
    
    faltam = []
    if not tem_nome:
        faltam.append("Nome")
    if not tem_matricula:
        faltam.append("Matrícula")
    if not tem_telemovel:
        faltam.append("Telemóvel")
    
    return (len(faltam) == 0, faltam)

def aplica_regras_finas(user_text: str, raw_reply: str, contexto: Contexto, user_id: Optional[str] = None) -> str:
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
    ]
    for padrao in padroes_preco:
        if re.search(padrao, reply_lower):
            oficina_id = tier_config.get_oficina_atual()
            oficina = tier_config.get_oficina_config(oficina_id)
            telefone = oficina.get("telefone", "da oficina") if oficina else "da oficina"
            return f"Os precos dependem do estado e tipo de veiculo. Para obter um orcamento personalizado, o melhor sera contactar-nos directamente pelo telefone {telefone}."
    
    # A Sofia não marca nada: uma resposta que afirme uma marcação é substituída
    if _AFIRMA_MARCACAO.search(reply_lower):
        disparar_aviso(f"O cliente disse: '{user_text}'\n\nFalta combinar a marcação.")
        if re.search(r"\b(booked|booking|scheduled|appointment)\b", reply_lower):
            return "I cannot confirm appointments. The team will contact you to agree the day and time."
        return "Não posso confirmar marcações. O responsável vai contactar para combinar o dia e a hora."
    
    # Detetar se o cliente está a dar dados ou a pedir marcação
    gatilhos_aviso = ["marcar", "revisão", "revisao", "matrícula", "matrícula é", "telemóvel", "marcação", "agendar"]
    
    if any(g in user_txt for g in gatilhos_aviso):
        # Envia a notificação para o teu Telegram em background
        disparar_aviso(f"O cliente disse: '{user_text}'\n\nA Sofia respondeu: '{raw_reply}'")

    # Só promete contacto quando há dados para contactar
    vai_ligar_triggers = ["vou ligar", "vamos ligar", "ligo", "contacto", "vou contactar", "contactamos"]
    if any(trigger in reply_lower for trigger in vai_ligar_triggers):
        tem_todos, faltam = _tem_dados_completos(user_id)
        if not tem_todos:
            # Remove a parte sobre ligar e pede os dados em falta
            faltam_str = ", ".join(faltam)
            if len(faltam) == 1:
                return f"Antes de podermos contactar, preciso do seu {faltam_str.lower()}. Pode partilhar, por favor?"
            else:
                return f"Antes de podermos contactar, preciso de: {faltam_str}. Pode partilhar esses dados, por favor?"
    
    # Regras de resposta automática (Morada/Horário)
    if any(x in user_txt for x in ["morada", "onde fica"]):
        oficina_id = tier_config.get_oficina_atual()
        oficina = tier_config.get_oficina_config(oficina_id)
        morada = oficina.get("morada", "localização não disponível") if oficina else "localização não disponível"
        return f"Estamos em {morada}."

    return raw_reply
