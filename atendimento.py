"""Conversa com o cliente, igual em qualquer canal (Telegram, WhatsApp).

O canal só recebe a mensagem e mostra as respostas; as regras ficam aqui:
1. primeiro contacto: escolha do idioma;
2. fluxo fixo por escrito: nome, telefone, assunto (sem IA, sem áudio);
3. depois, conversa livre com a Sofia (texto ou voz), com os filtros de `sofia_rules`.

O patrão não passa por aqui: tem o seu menu no Telegram (`main.py`).
Corre de forma síncrona: o canal chama-o numa thread (`asyncio.to_thread`), que leva a oficina atual.
"""
from __future__ import annotations

from dataclasses import dataclass

import db
import deterministic_flow as df
import oficina
from audio_handler import detectar_idioma_texto, processar_chamada_sofia
from language_selector import get_language_selection_message

IDIOMAS = ("pt", "en")


@dataclass
class Resposta:
    texto: str = ""
    voz: bytes | None = None
    escolher_idioma: bool = False  # o canal mostra os botões Português / English


# Idioma escolhido e "pergunta do nome já mostrada", por oficina
user_languages = oficina.PorOficina()
data_question_shown = oficina.PorOficina()


def escolher_idioma(user_id: str, language: str) -> list[Resposta]:
    """O cliente carregou num botão de idioma: guarda-o e começa o fluxo fixo."""
    if language not in IDIOMAS:
        language = "pt"
    user_languages[user_id] = language
    db.criar_ou_atualizar_cliente_idioma(user_id, language)
    df.criar_registo_inicial(user_id, language)
    data_question_shown[user_id] = True
    confirmacao = "Idioma: Portugues" if language == "pt" else "Language: English"
    return [Resposta(confirmacao), Resposta(df.get_next_question(df.WAITING_NAME, language))]


def atender(user_id: str, texto: str = "", audio: bytes | None = None) -> list[Resposta]:
    """Uma mensagem do cliente (texto, ou áudio já descarregado) -> respostas a enviar."""
    texto = (texto or "").strip()

    # 1. Primeiro acesso: escolher idioma
    idioma_db = db.obter_idioma_cliente(user_id)
    if not idioma_db:
        return [Resposta(get_language_selection_message(), escolher_idioma=True)]
    user_languages[user_id] = idioma_db

    # 2. Fluxo fixo (nome, telefone, assunto), enquanto não estiver completo
    _state, dados = df.get_user_state(user_id, idioma_db)
    registado = dados and dados.get("nome") and dados.get("telemovel") and dados.get("assunto")
    if not registado:
        if not df.is_deterministic_complete(user_id):
            state, _ = df.get_user_state(user_id, idioma_db)
            if state == df.WAITING_NAME and user_id not in data_question_shown:
                df.criar_registo_inicial(user_id, idioma_db)
                data_question_shown[user_id] = True
                return [Resposta(df.get_next_question(df.WAITING_NAME, idioma_db))]
            if audio is not None:
                return [Resposta("Por favor, use texto para responder as perguntas." if idioma_db == "pt"
                                 else "Please use text to answer the questions.")]
            _novo, resposta = df.validate_and_save_data(user_id, texto, state, idioma_db)
            return [Resposta(resposta)]
        data_question_shown.pop(user_id, None)

    # 3. Conversa livre com a Sofia
    idioma = user_languages.get(user_id, idioma_db)
    if texto:
        idioma = detectar_idioma_texto(texto) or idioma
    if audio is not None:
        resposta = processar_chamada_sofia(audio_bytes=audio, user_id=user_id, role="cliente", idioma=idioma)
        return [Resposta(voz=resposta) if isinstance(resposta, bytes) else Resposta(resposta)]
    resposta = processar_chamada_sofia(texto_utilizador=texto, user_id=user_id, role="cliente", idioma=idioma)
    return [Resposta(resposta)]
