# deterministic_flow.py - Fluxo determinístico para coleta de dados
# DADOS PRINCIPAIS: Nome + Telemóvel + Assunto (Matrícula OPCIONAL)
import db
from typing import Optional, Tuple

# Estados do fluxo
WAITING_NAME = "WAITING_NAME"
WAITING_TELEMOVEL = "WAITING_TELEMOVEL"
WAITING_ASSUNTO = "WAITING_ASSUNTO"
COMPLETED = "COMPLETED"

def get_user_state(user_id: str, language: str) -> Tuple[str, Optional[dict]]:
    """Retorna estado atual do utilizador e dados parciais"""
    dados = db.obter_dados_parciais(user_id)
    
    if not dados:
        return (WAITING_NAME, None)
    
    if not dados.get('nome'):
        return (WAITING_NAME, dados)
    if not dados.get('telemovel'):
        return (WAITING_TELEMOVEL, dados)
    if not dados.get('assunto'):
        return (WAITING_ASSUNTO, dados)
    
    return (COMPLETED, dados)

def criar_registo_inicial(user_id: str, language: str):
    """Cria registo inicial na BD com idioma"""
    db.criar_ou_atualizar_cliente_idioma(user_id, language)

def get_next_question(state: str, language: str) -> str:
    """Retorna próxima pergunta determinística baseada no estado"""
    if language == "pt":
        questions = {
            WAITING_NAME: "Para podermos ajudá-lo, precisamos de alguns dados por escrito.\n\nDiga-me o seu nome, por favor?",
            WAITING_TELEMOVEL: "Qual o seu número de telefone, por favor? (por escrito)",
            WAITING_ASSUNTO: "Óptimo! Indique-nos o motivo do seu contacto. (por escrito)",
            COMPLETED: ""
        }
    else:  # english
        questions = {
            WAITING_NAME: "To assist you, we need some information in writing.\n\nWhat is your name, please?",
            WAITING_TELEMOVEL: "What is your phone number, please? (in writing)",
            WAITING_ASSUNTO: "Great! Please tell us the reason for your contact. (in writing)",
            COMPLETED: ""
        }
    
    return questions.get(state, "")

def is_audio_blocked(user_id: str) -> bool:
    """Verifica se deve bloquear áudio (durante coleta de dados)"""
    state, _ = get_user_state(user_id, "pt")  # idioma irrelevante aqui
    return state != COMPLETED

def validate_and_save_data(user_id: str, text: str, current_state: str, language: str) -> Tuple[str, str]:
    """Valida e guarda dados, retorna (novo_estado, resposta)"""
    text = text.strip()
    
    if current_state == WAITING_NAME:
        if len(text) < 3:
            return (WAITING_NAME, "Nome muito curto. Por favor, escreva o seu nome completo." if language == "pt" else "Name too short. Please write your full name.")
        
        db.guardar_dado_parcial(user_id, 'nome', text)
        new_state = WAITING_TELEMOVEL
        return (new_state, get_next_question(new_state, language))
    
    elif current_state == WAITING_TELEMOVEL:
        # Validação simples - aceita qualquer número com pelo menos 9 dígitos
        import re
        cleaned = re.sub(r'[\s\-\.\(\)]', '', text)
        digitos = re.findall(r'\d', cleaned)
        
        if len(digitos) < 9:
            return (WAITING_TELEMOVEL, "Por favor, escreva um número de telefone válido (mínimo 9 dígitos)" if language == "pt" else "Please write a valid phone number (minimum 9 digits)")
        
        db.guardar_dado_parcial(user_id, 'telemovel', cleaned)
        new_state = WAITING_ASSUNTO
        return (new_state, get_next_question(new_state, language))
    
    elif current_state == WAITING_ASSUNTO:
        db.guardar_dado_parcial(user_id, 'assunto', text)
        db.finalizar_dados_cliente(user_id)
        
        if language == "pt":
            response = "Muito obrigado! Registei os seus dados. Será contactado brevemente.\n\nNo entanto, se tiver mais alguma questão, podemos continuar por texto ou mensagem de voz."
        else:
            response = "Thank you very much! I've registered your details. You will be contacted shortly.\n\nHowever, if you have any other questions, we can continue by text or voice message."
        
        return (COMPLETED, response)
    
    return (current_state, "")

def is_deterministic_complete(user_id: str) -> bool:
    """Verifica se fluxo determinístico está completo"""
    state, _ = get_user_state(user_id, "pt")
    return state == COMPLETED

def has_cliente_data(user_id: str) -> bool:
    """Verifica se cliente já tem dados básicos registados (nome + telefone)"""
    dados = db.obter_dados_parciais(user_id)
    if not dados:
        return False
    
    # Considera que tem dados se tiver pelo menos nome E telefone
    return dados.get('nome') and dados.get('telemovel')

def get_user_data(user_id: str) -> Optional[dict]:
    """Retorna dados completos do utilizador"""
    return db.obter_dados_parciais(user_id)
