import asyncio
import os
import logging
import signal
from io import BytesIO
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardMarkup
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CallbackQueryHandler, CommandHandler
from telegram.constants import ChatAction

from audio_handler import processar_chamada_sofia
import deterministic_flow as df
from sofia_rules import aplica_regras_finas, _tem_dados_completos
from language_selector import (
    get_language_selection_message, 
    get_language_keyboard
)
from admin_menu import (
    get_admin_menu_keyboard,
    get_admin_menu_message,
    processar_admin_callback,
    procurar_carro,
    procurar_cliente,
    processar_agendar_callback,
    processar_agendar_nome
)
import db
import oficina
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from datetime import datetime

scheduler = AsyncIOScheduler()

# Função para enviar lista de clientes pendentes ao responsável
async def enviar_lista_pendentes(bot):
    admin_id = oficina.atual().admin_id
    rows = db.obter_usuarios_pendentes()
    if not rows:
        await bot.send_message(chat_id=admin_id, text="Patrão, nao ha pedidos pendentes.")
        return
    resumo = "PEDIDOS PENDENTES\n\n"
    for uid, msg in rows:
        resumo += f"ID {uid}: {msg[:50]}...\n"
    await bot.send_message(chat_id=admin_id, text=resumo)

load_dotenv()
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # o URL do httpx contém o token do bot
logger = logging.getLogger(__name__)

# Armazenar idiomas escolhidos pelos utilizadores
user_languages = oficina.PorOficina()
# Rastrear se a pergunta de dados ja foi mostrada ao utilizador
data_question_shown = oficina.PorOficina()
# Rastrear se admin esta a esperar matricula para procurar carro
admin_waiting_matricula = oficina.PorOficina()
# Rastrear se admin esta a esperar nome para procurar cliente
admin_waiting_nome = oficina.PorOficina()
# Rastrear se admin esta a esperar dados para agendar
admin_waiting_agendar = oficina.PorOficina()

async def handle_admin_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Processa callbacks do menu admin"""
    query = update.callback_query
    await query.answer()
    
    user_id = str(query.from_user.id)
    if int(user_id) != oficina.atual().admin_id:
        return
    
    callback_data = query.data
    
    # Callbacks do fluxo de agendamento interactivo (agsrv_, agdia_, aghor_, ag_cancelar)
    if callback_data.startswith("agsrv_") or callback_data.startswith("agdia_") or callback_data.startswith("aghor_") or callback_data == "ag_cancelar":
        resultado = processar_agendar_callback(callback_data)
        texto, markup_or_bool = resultado
        
        if isinstance(markup_or_bool, InlineKeyboardMarkup):
            await query.message.reply_text(texto, reply_markup=markup_or_bool)
        elif markup_or_bool is False:
            # Espera input texto (nome do cliente)
            admin_waiting_agendar[user_id] = True
            await query.message.reply_text(texto)
        else:
            # Cancelado ou erro - mostrar menu principal
            keyboard = get_admin_menu_keyboard()
            await query.message.reply_text(texto, reply_markup=keyboard)
        return
    
    # Callbacks normais do menu admin
    resultado = await asyncio.to_thread(processar_admin_callback, callback_data)
    texto = resultado[0]
    segundo = resultado[1]
    
    # admin_agendar retorna (texto, InlineKeyboardMarkup) com botoes de servico
    if isinstance(segundo, InlineKeyboardMarkup):
        await query.message.reply_text(texto, reply_markup=segundo)
    elif segundo is True:
        keyboard = get_admin_menu_keyboard()
        await query.message.reply_text(texto, reply_markup=keyboard)
    elif callback_data == "admin_procurar":
        admin_waiting_matricula[user_id] = True
        await query.message.reply_text(texto)
    elif callback_data == "admin_procurar_cliente":
        admin_waiting_nome[user_id] = True
        await query.message.reply_text(texto)
    else:
        await query.message.reply_text(texto)

async def handle_language_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Processa a selecao de idioma - envia apresentacao completa da oficina"""
    query = update.callback_query
    await query.answer()
    
    user_id = str(query.from_user.id)
    language = query.data.split("_")[1]  # lang_pt -> pt, lang_en -> en
    
    # Armazenar idioma
    user_languages[user_id] = language
    db.criar_ou_atualizar_cliente_idioma(user_id, language)
    
    # Criar registo inicial na BD
    df.criar_registo_inicial(user_id, language)
    
    # Confirmar idioma na msg original (substitui botoes)
    idioma_texto = "Idioma: Portugues" if language == "pt" else "Language: English"
    await query.edit_message_text(idioma_texto)

    # INICIAR FLUXO DETERMINÍSTICO - Pedir nome primeiro
    data_question_shown[user_id] = True
    primeira_pergunta = df.get_next_question(df.WAITING_NAME, language)
    await context.bot.send_message(chat_id=query.from_user.id, text=primeira_pergunta)

async def apagar_espera(context, chat_id, msg_espera):
    """Apaga a mensagem de espera se existir"""
    if msg_espera:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=msg_espera.message_id)
        except Exception:
            pass

async def responder(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message: return
    user_id = str(update.effective_user.id)
    msg_texto = (update.message.text or "").strip()
    msg_espera = None

    try:
        logger.info(f"--- MENSAGEM RECEBIDA --- ID: {user_id}")

        # INDICADOR DE ACTIVIDADE
        msg_espera = await update.message.reply_text("⏳ A pensar...")
        try:
            await update.message.chat.send_action(ChatAction.TYPING)
        except Exception:
            pass

        # 1. PRIORIDADE: PATRAO (bypassa tudo)
        if int(user_id) == oficina.atual().admin_id:
            role = 'patrão'

            # Se admin esta a esperar matricula para procurar carro
            if user_id in admin_waiting_matricula and msg_texto:
                del admin_waiting_matricula[user_id]
                resultado = procurar_carro(msg_texto)
                keyboard = get_admin_menu_keyboard()
                await apagar_espera(context, update.effective_chat.id, msg_espera)
                await update.message.reply_text(resultado, reply_markup=keyboard)
                return

            # Se admin esta a esperar nome para procurar cliente
            if user_id in admin_waiting_nome and msg_texto:
                del admin_waiting_nome[user_id]
                resultado = procurar_cliente(msg_texto)
                keyboard = get_admin_menu_keyboard()
                await apagar_espera(context, update.effective_chat.id, msg_espera)
                await update.message.reply_text(resultado, reply_markup=keyboard)
                return

            # Se admin esta a esperar dados para agendar
            if user_id in admin_waiting_agendar and msg_texto:
                del admin_waiting_agendar[user_id]
                resultado = processar_agendar_nome(msg_texto)
                await apagar_espera(context, update.effective_chat.id, msg_espera)
                if isinstance(resultado, tuple):
                    texto, markup = resultado
                    if isinstance(markup, InlineKeyboardMarkup):
                        await update.message.reply_text(texto, reply_markup=markup)
                    elif markup is False:
                        admin_waiting_agendar[user_id] = True
                        await update.message.reply_text(texto)
                    else:
                        keyboard = get_admin_menu_keyboard()
                        await update.message.reply_text(texto, reply_markup=keyboard)
                else:
                    keyboard = get_admin_menu_keyboard()
                    await update.message.reply_text(resultado, reply_markup=keyboard)
                return

            # Audio do patrao
            if update.message.voice:
                file = await context.bot.get_file(update.message.voice.file_id)
                input_data = bytes(await file.download_as_bytearray())
                resposta = await asyncio.to_thread(processar_chamada_sofia, audio_bytes=input_data, user_id=user_id, role=role, idioma="pt")
                keyboard = get_admin_menu_keyboard()
                await apagar_espera(context, update.effective_chat.id, msg_espera)
                if isinstance(resposta, bytes):
                    audio_io = BytesIO(resposta)
                    audio_io.name = "sofia_resposta.ogg"
                    await update.message.reply_voice(voice=audio_io)
                    await update.message.reply_text("Menu:", reply_markup=keyboard)
                else:
                    await update.message.reply_text(resposta, reply_markup=keyboard)
                return

            # Texto do patrao
            resposta = await asyncio.to_thread(processar_chamada_sofia, texto_utilizador=msg_texto, user_id=user_id, role=role, idioma="pt")
            keyboard = get_admin_menu_keyboard()
            await apagar_espera(context, update.effective_chat.id, msg_espera)
            await update.message.reply_text(resposta, reply_markup=keyboard)
            return

        # 2. VERIFICAR SE É PRIMEIRO ACESSO (sem idioma)
        idioma_db = db.obter_idioma_cliente(user_id)

        if not idioma_db:
            # Primeiro acesso - mostrar seleção de idioma
            await apagar_espera(context, update.effective_chat.id, msg_espera)
            msg = get_language_selection_message()
            keyboard = get_language_keyboard()
            await update.message.reply_text(msg, reply_markup=keyboard)
            return

        # Cliente já tem idioma
        user_languages[user_id] = idioma_db

        # 3. VERIFICAR SE CLIENTE JÁ TEM DADOS COMPLETOS (nome + telemovel + assunto)
        state, dados_cliente = df.get_user_state(user_id, idioma_db)
        cliente_registado = dados_cliente and dados_cliente.get('nome') and dados_cliente.get('telemovel') and dados_cliente.get('assunto')

        if not cliente_registado:
            # CLIENTE NOVO ou EM PROCESSO - verificar fluxo determinístico
            deterministic_complete = df.is_deterministic_complete(user_id)

            if not deterministic_complete:
                state, _ = df.get_user_state(user_id, idioma_db)

                # Se estado e WAITING_NAME e pergunta ainda nao foi mostrada
                if state == df.WAITING_NAME and user_id not in data_question_shown:
                    df.criar_registo_inicial(user_id, idioma_db)
                    primeira_pergunta = df.get_next_question(df.WAITING_NAME, idioma_db)
                    data_question_shown[user_id] = True
                    await apagar_espera(context, update.effective_chat.id, msg_espera)
                    await update.message.reply_text(primeira_pergunta)
                    return

                # BLOQUEAR AUDIO durante fluxo determinístico
                if update.message.voice:
                    blocked_msg = "Por favor, use texto para responder as perguntas." if idioma_db == "pt" else "Please use text to answer the questions."
                    await apagar_espera(context, update.effective_chat.id, msg_espera)
                    await update.message.reply_text(blocked_msg)
                    return

                # Processar dados deterministicos (nome, telefone, assunto)
                new_state, response = df.validate_and_save_data(user_id, msg_texto, state, idioma_db)
                await apagar_espera(context, update.effective_chat.id, msg_espera)
                await update.message.reply_text(response)
                return

            # 4. FLUXO DETERMINISTICO COMPLETO - Limpar flag
            if user_id in data_question_shown:
                del data_question_shown[user_id]

        # 5. CONVERSA NORMAL com Sofia
        role = "cliente"
        idioma_cliente = user_languages.get(user_id, idioma_db)

        from audio_handler import detectar_idioma_texto
        if msg_texto:
            idioma_detectado = detectar_idioma_texto(msg_texto)
            if idioma_detectado:
                idioma_cliente = idioma_detectado

        if update.message.voice:
            file = await context.bot.get_file(update.message.voice.file_id)
            input_data = bytes(await file.download_as_bytearray())
            resposta = await asyncio.to_thread(processar_chamada_sofia, audio_bytes=input_data, user_id=user_id, role=role, idioma=idioma_cliente)
            await apagar_espera(context, update.effective_chat.id, msg_espera)
            if isinstance(resposta, bytes):
                audio_io = BytesIO(resposta)
                audio_io.name = "sofia_resposta.ogg"
                await update.message.reply_voice(voice=audio_io)
            else:
                await update.message.reply_text(resposta)
            return

        # Texto normal
        resposta = await asyncio.to_thread(processar_chamada_sofia, texto_utilizador=msg_texto, user_id=user_id, role=role, idioma=idioma_cliente)
        await apagar_espera(context, update.effective_chat.id, msg_espera)
        await update.message.reply_text(resposta)

    except Exception as e:
        logger.error(f"ERRO: {e}", exc_info=True)
        try:
            await apagar_espera(context, update.effective_chat.id, msg_espera)
        except Exception:
            pass
        await update.message.reply_text("Em manutenção...")

def criar_app(o):
    """Um bot do Telegram por oficina; todos os pedidos correm dentro dessa oficina."""
    app = Application.builder().token(o.token).build()
    app.add_handler(CommandHandler("reset", oficina.na_oficina(o, reset_cliente_teste)))
    app.add_handler(CallbackQueryHandler(oficina.na_oficina(o, handle_language_selection), pattern="^lang_"))
    app.add_handler(CallbackQueryHandler(oficina.na_oficina(o, handle_admin_menu), pattern="^(admin|agsrv|agdia|aghor|ag)_"))
    app.add_handler(MessageHandler(filters.ALL, oficina.na_oficina(o, responder)))
    return app

async def correr(oficinas):
    scheduler = AsyncIOScheduler()
    apps = []
    parar = asyncio.Event()
    for sinal in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sinal, parar.set)
    try:
        for o in oficinas:
            app = criar_app(o)
            await app.initialize()
            apps.append(app)
            await app.start()
            await app.updater.start_polling()
            scheduler.add_job(oficina.na_oficina(o, enviar_lista_pendentes), 'cron', hour=9, minute=0, args=[app.bot])
            logger.info(f"Oficina online: {o.id}")
        scheduler.start()
        await parar.wait()
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        for app in reversed(apps):
            if app.updater.running:
                await app.updater.stop()
            if app.running:
                await app.stop()
            await app.shutdown()

def main():
    ativas = [o for o in oficina.carregar() if o.token and o.admin_id]
    if not ativas:
        raise SystemExit("Nenhuma oficina com TELEGRAM_TOKEN_<ID> e ADMIN_ID_<ID> no .env.")
    db.init_dbs()
    asyncio.run(correr(ativas))

async def reset_cliente_teste(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/reset [id] - só o patrão. Apaga o cliente de teste para recomeçar como se fosse novo."""
    if not update.effective_user or int(update.effective_user.id) != oficina.atual().admin_id:
        return
    alvo = context.args[0] if context.args else os.getenv("TESTE_CLIENTE_ID", "")
    if not alvo.isdigit() or int(alvo) == oficina.atual().admin_id:
        await update.message.reply_text("Indica o ID do cliente: /reset 123456789 (ou define TESTE_CLIENTE_ID no .env).")
        return
    n = db.apagar_cliente(alvo)
    await update.message.reply_text(f"Cliente {alvo} apagado ({n} registos). Na proxima mensagem comeca como cliente novo.")


if __name__ == "__main__":
    main()
