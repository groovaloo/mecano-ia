import os
import re
import tempfile
import unicodedata
import logging
from openai import OpenAI
import httpx
from sofia_brain import gera_resposta
from sofia_rules import aplica_regras_finas
from db import update_session_after_message, list_messages, obter_usuarios_pendentes
from time_context import get_time_context
from datetime import time
import tier_config

log = logging.getLogger(__name__)


def limpar_texto_para_voz(texto: str) -> str:
    """Remove emojis e simbolos que nao devem ser lidos em voz alta."""
    emoji_pattern = re.compile(
        "["
        "\U0001F600-\U0001F64F"
        "\U0001F300-\U0001F5FF"
        "\U0001F680-\U0001F6FF"
        "\U0001F1E0-\U0001F1FF"
        "\U00002702-\U000027B0"
        "\U000024C2-\U0001F251"
        "]+",
        flags=re.UNICODE
    )
    texto_limpo = emoji_pattern.sub('', texto)
    texto_limpo = texto_limpo.replace('**', '').replace('__', '').replace('*', '').replace('`', '')
    texto_limpo = re.sub(r'\s+', ' ', texto_limpo)
    return texto_limpo.strip()


def detectar_idioma_texto(texto: str) -> str:
    """Detecta idioma do texto por heuristica simples. Retorna 'en', 'pt' ou None (não se sabe).

    Os acentos são tirados antes de comparar ("não" conta como "nao"). Palavras iguais nas duas
    línguas ("ok", "no") não decidem nada: devolvem None e a conversa fica no idioma que tinha.
    """
    t = unicodedata.normalize("NFKD", texto.lower().strip())
    t = "".join(c for c in t if not unicodedata.combining(c))
    
    # Frases curtas comuns - match exacto ou quase exacto
    en_short = ['bye', 'bye bye', 'goodbye', 'good bye', 'see you', 'thanks', 'thank you', 
                'hello', 'hi', 'hey', 'ok thanks', 'ok thank you', 'cheers', 'take care',
                'good morning', 'good afternoon', 'good evening', 'good night',
                'yes', 'sure', 'great', 'perfect', 'nice', 'cool']
    pt_short = ['adeus', 'ate logo', 'ate ja', 'obrigado', 'obrigada', 'ola', 'bom dia',
                'boa tarde', 'boa noite', 'tchau', 'xau', 'sim', 'nao', 'ok obrigado',
                'ok obrigada', 'ate breve', 'ate amanha', 'muito obrigado', 'muito obrigada']
    
    # Para mensagens curtas, tentar match directo primeiro
    if len(t.split()) <= 4:
        for phrase in en_short:
            if t == phrase or t.startswith(phrase + ' ') or t.endswith(' ' + phrase):
                return "en"
        for phrase in pt_short:
            if t == phrase or t.startswith(phrase + ' ') or t.endswith(' ' + phrase):
                return "pt"
    
    # Palavras tipicas de cada idioma (para frases mais longas)
    en_words = ['the ', ' is ', ' are ', ' was ', ' have ', ' can ', ' will ', ' would ', 
                ' your ', ' our ', ' we ', ' you ', 'please', 'thank', 'hello', 'sorry', 
                'could', 'should', 'about', 'with', 'this', 'that', 'from', 'been', 
                'service', 'bye ', 'goodbye', 'see you', 'take care']
    pt_words = [' da ', ' do ', ' de ', ' os ', ' as ', ' um ', ' uma ', ' nos ', ' seu ', 
                ' sua ', ' nao ', ' pode ', 'obrigad', 'servico', 'veiculo', 'oficina', 
                'contacto', 'pintura', 'limpeza', 'precisar', 'ajudar', 'disponivel', 
                'alguma', 'adeus', 'ate logo', 'bom dia', 'boa tarde']
    
    en_count = sum(1 for w in en_words if w in t)
    pt_count = sum(1 for w in pt_words if w in t)
    
    if en_count > pt_count:
        return "en"
    elif pt_count > en_count:
        return "pt"
    return None


def gerar_voz(client, texto: str, idioma: str = "pt") -> bytes:
    """Gera audio TTS com gpt-4o-mini-tts (económico, voz natural), instruções por idioma (PT-PT europeu ou EN)."""
    texto_limpo = limpar_texto_para_voz(texto)

    if idioma == "en":
        instructions = (
            "MANDATORY RULES: "
            "1. Speak EXCLUSIVELY in English. "
            "2. Use clear, professional English. "
            "3. Keep speech short, clear and professional. "
            "4. Friendly but not exaggerated tone."
        )
    else:
        instructions = (
            "REGRAS OBRIGATORIAS: "
            "1. Fala EXCLUSIVAMENTE em Portugues de Portugal (PT-PT), com sotaque europeu. "
            "2. NUNCA uses portugues brasileiro nem ingles. "
            "3. Evita termos brasileiros: usa 'contacto' (nao 'contato'), 'registo' (nao 'registro'). "
            "4. Mantem a fala curta, clara e profissional. "
            "5. Tom simpatico mas nao exagerado."
        )

    resp = client.audio.speech.create(
        model="gpt-4o-mini-tts",
        voice="shimmer",
        input=texto_limpo,
        instructions=instructions,
        response_format="opus",
        speed=1.2,
    )

    data = getattr(resp, "content", None)
    if data is None:
        try:
            data = resp.read()
        except Exception:
            data = bytes(resp)
    if isinstance(data, memoryview):
        data = data.tobytes()
    return bytes(data) if data else b""


def processar_chamada_sofia(audio_bytes=None, user_id=None, role="cliente", texto_utilizador=None, idioma=None):
    try:
        timeout = httpx.Timeout(60.0, connect=10.0)
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=timeout)
        usar_tts = False

        # Se for texto, usa diretamente. Se for audio, transcreve.
        if texto_utilizador:
            texto_utilizador = texto_utilizador.strip()
        elif audio_bytes:
            usar_tts = True

            # Whisper aceita .ogg/.oga nativamente - NAO precisa de ffmpeg
            try:
                with tempfile.NamedTemporaryFile(suffix=".oga") as f:  # apagado ao sair
                    f.write(audio_bytes)
                    f.seek(0)
                    trans = client.audio.transcriptions.create(model="whisper-1", file=(f.name, f.read()))
                texto_utilizador = (getattr(trans, "text", "") or "").strip()
            except Exception as e:
                print(f"Erro na transcricao (OpenAI): {e}", flush=True)
                texto_utilizador = ""
            if not texto_utilizador:
                return "Nao consegui perceber o audio. Pode repetir, por favor?"
        else:
            return "Nenhuma mensagem recebida."

        if not texto_utilizador:
            print("Erro: Texto do utilizador vazio após processamento.")
            return "Erro ao processar a mensagem."

        update_session_after_message(user_id, texto_utilizador, 'user')

        if role == "patrão":
            # Fetch pending users for the boss role
            pendentes = obter_usuarios_pendentes()
            if pendentes:
                historico = [
                    {"role": "user", "content": "Pedidos pendentes: " + "; ".join(
                        f"{p.get('nome') or '?'} ({p.get('assunto') or 'sem assunto'})" for p in pendentes)}
                ]
            else:
                historico = [
                    {"role": "user", "content": "Não há pendentes"}
                ]
            historico.append({"role": "user", "content": texto_utilizador})
        else:
            rows = list_messages(user_id, limit=6)
            historico = [{"role": "user" if r['direction']=='user' else "assistant", "content": r['text']} 
                         for r in reversed(rows)]

        # Determina o contexto real usando time_context.py
        t_info = get_time_context()
        if t_info["is_weekend"] or t_info["is_holiday"]:
            contexto = "FORA_DE_HORARIO"
        else:
            # Buscar horário da oficina atual
            oficina_id = tier_config.get_oficina_atual()
            horario_dict = tier_config.get_horario_oficina(oficina_id)
            
            # Determinar dia da semana em português
            dias_semana = {
                0: "segunda", 1: "terca", 2: "quarta", 
                3: "quinta", 4: "sexta", 5: "sabado", 6: "domingo"
            }
            dia_semana = dias_semana[t_info["now"].weekday()]
            horario_hoje = horario_dict.get(dia_semana, "fechado")
            
            if horario_hoje == "fechado":
                contexto = "FORA_DE_HORARIO"
            else:
                # Parsear horário (ex: "08:30-18:30")
                try:
                    inicio_str, fim_str = horario_hoje.split("-")
                    h_inicio, m_inicio = map(int, inicio_str.split(":"))
                    h_fim, m_fim = map(int, fim_str.split(":"))
                    HORARIO_INICIO = time(h_inicio, m_inicio)
                    HORARIO_FIM = time(h_fim, m_fim)
                    
                    agora = t_info["now"].time()
                    if HORARIO_INICIO <= agora <= HORARIO_FIM:
                        contexto = "DENTRO_DE_HORARIO"
                    else:
                        contexto = "FORA_DE_HORARIO"
                except Exception:
                    contexto = "FORA_DE_HORARIO"

        res_texto = gera_resposta(texto_utilizador, contexto, historico, role, idioma=idioma, user_id=user_id)

        # Aplica as regras finas (verifica dados, bloqueia agendamentos, etc.)
        if role != "patrão":  # filtros de preços e avisos são para clientes
            res_texto = aplica_regras_finas(texto_utilizador, res_texto, contexto, user_id, idioma=idioma or "pt")

        update_session_after_message(user_id, res_texto, 'assistant')

        if not usar_tts:
            return res_texto

        # Voz: detectar idioma da RESPOSTA (nao do botao)
        try:
            voz_idioma = detectar_idioma_texto(res_texto) or idioma or "pt"
            audio_data = gerar_voz(client, res_texto, idioma=voz_idioma)
            if audio_data:
                return audio_data
            else:
                print(f"[WARN] TTS retornou vazio, fallback para texto", flush=True)
                return res_texto
        except Exception as e:
            print(f"Erro no audio (TTS): {e}", flush=True)
            return res_texto
    except Exception:
        log.exception("Falha ao responder ao cliente %s", user_id)
        return _sem_resposta(idioma)


def _sem_resposta(idioma=None) -> str:
    """Resposta quando a IA não está disponível (sem chave, sem rede, erro do fornecedor)."""
    try:
        telefone = (tier_config.get_oficina_config(tier_config.get_oficina_atual()) or {}).get("telefone")
    except Exception:
        telefone = None
    if idioma == "en":
        return "I can't answer right now. Please try again later" + (f" or call us on {telefone}." if telefone else ".")
    return "De momento não consigo responder. Tente mais tarde" + (f" ou ligue-nos para o {telefone}." if telefone else ".")
