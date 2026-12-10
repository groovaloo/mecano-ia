# admin_menu.py - Menu determinisico para o Patrao
# Botoes InlineKeyboard: Relatorios, Pendentes, Agenda, Agendar, Procurar carro/cliente, Historico
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import db
from cifra import cifrar, decifrar
import tier_config
from datetime import datetime, timedelta
from oficina import PorOficina
import sistema

# Estado do agendamento interactivo (por admin user)
agendar_state = PorOficina()

def get_admin_menu_keyboard():
    """Teclado InlineKeyboard para o patrao"""
    keyboard = [
        [
            InlineKeyboardButton("Relatorios", callback_data="admin_relatorios"),
            InlineKeyboardButton("Pendentes", callback_data="admin_pendentes")
        ],
        [
            InlineKeyboardButton("Ver agenda", callback_data="admin_agenda"),
            InlineKeyboardButton("Agendar", callback_data="admin_agendar")
        ],
        [
            InlineKeyboardButton("Procurar carro", callback_data="admin_procurar"),
            InlineKeyboardButton("Procurar cliente", callback_data="admin_procurar_cliente")
        ],
        [
            InlineKeyboardButton("Historico", callback_data="admin_historico")
        ]
    ]
    if sistema.configurado():
        keyboard.insert(0, [
            InlineKeyboardButton("Armazem (em falta)", callback_data="admin_armazem"),
            InlineKeyboardButton("Encomendas", callback_data="admin_encomendas")
        ])
    return InlineKeyboardMarkup(keyboard)

def get_admin_menu_message():
    """Mensagem do menu admin"""
    return "Patrao, o que precisa?"

def processar_admin_callback(callback_data):
    """Processa callback do menu admin e retorna texto + se deve mostrar menu novamente"""
    
    if callback_data == "admin_armazem":
        return (sistema.chamar("pecas_em_falta"), True)

    if callback_data == "admin_encomendas":
        return (sistema.chamar("listar_encomendas"), True)

    if callback_data == "admin_relatorios":
        return _gerar_relatorio()
    
    elif callback_data == "admin_pendentes":
        return _gerar_pendentes()
    
    elif callback_data == "admin_agenda":
        return _gerar_agenda()
    
    elif callback_data == "admin_agendar":
        return _iniciar_agendar()
    
    elif callback_data == "admin_procurar":
        return ("Escreva a matricula que quer procurar.", False)
    
    elif callback_data == "admin_procurar_cliente":
        return ("Escreva o nome do cliente que quer procurar.", False)
    
    elif callback_data == "admin_historico":
        return _gerar_historico()
    elif callback_data.startswith("admin_contactado_"):
        if db.marcar_contactado(callback_data[len("admin_contactado_"):]):
            return ("Pedido marcado como contactado.", True)
        return ("Esse pedido já não está pendente.", True)
    
    return ("Opcao nao reconhecida.", True)

def _gerar_relatorio():
    """Gera relatorio com dados da BD"""
    total_clientes = db.contar_clientes_registados()
    total_processos = db.contar_processos_abertos()
    clientes = db.listar_todos_clientes()
    
    texto = "RELATORIO GERAL\n\n"
    texto += f"Total clientes registados: {total_clientes}\n"
    texto += f"Processos abertos: {total_processos}\n"
    
    if clientes:
        texto += "\nUltimos clientes:\n"
        for c in clientes[:5]:
            nome = c.get('nome', '---')
            tel = c.get('telemovel', '---')
            assunto = c.get('assunto', '---')
            data = c.get('data_registo', '---')
            texto += f"\n{nome} - Tel: {tel}\nAssunto: {assunto}\nData: {data}\n"
    else:
        texto += "\nAinda nao ha clientes registados."
    
    return (texto, True)

LIMITE_TELEGRAM = 3800  # o Telegram aceita até 4096 caracteres por mensagem


def texto_pendentes(pedidos, limite=LIMITE_TELEGRAM):
    """Lista dos pedidos por tratar, cortada para caber numa mensagem."""
    if not pedidos:
        return "Patrão, não há pedidos pendentes."
    texto = f"PEDIDOS PENDENTES ({len(pedidos)})\n\n"
    for n, c in enumerate(pedidos):
        bloco = (f"Nome: {c.get('nome') or '---'}\n"
                 f"Tel: {c.get('telemovel') or '---'}\n"
                 f"Assunto: {c.get('assunto') or '---'}\n"
                 f"Idioma: {c.get('idioma') or 'pt'}\n"
                 f"Data: {c.get('data_registo') or '---'}\n\n")
        if len(texto) + len(bloco) > limite:
            return texto + f"... e mais {len(pedidos) - n} pedido(s)."
        texto += bloco
    return texto


def _gerar_pendentes():
    """Pedidos por tratar, com um botão por pedido para o marcar como contactado."""
    pedidos = db.obter_usuarios_pendentes()
    texto = texto_pendentes(pedidos)
    if not pedidos:
        return (texto, True)
    botoes = [[InlineKeyboardButton(f"Contactado: {(c.get('nome') or '?')[:40]}",
                                    callback_data=f"admin_contactado_{c['user_id']}")]
              for c in pedidos[:20]]
    return (texto, InlineKeyboardMarkup(botoes + list(get_admin_menu_keyboard().inline_keyboard)))


def _gerar_agenda():
    """Gera vista da agenda"""
    try:
        conn = db.get_db_connection()
        cursor = conn.execute("""
            SELECT data, hora_inicio, hora_fim, tipo_servico, notas, status
            FROM agenda 
            WHERE status NOT IN ('cancelado', 'concluido')
            ORDER BY data, hora_inicio
            LIMIT 10
        """)
        rows = cursor.fetchall()
        conn.close()
        
        if not rows:
            return ("AGENDA\n\nSem marcações ativas.", True)
        
        texto = "AGENDA\n\n"
        for r in rows:
            try:
                data_fmt = datetime.strptime(r["data"], "%Y-%m-%d").strftime("%d/%m/%Y")
            except Exception:
                data_fmt = r["data"]
            notas = decifrar(r["notas"]) if r["notas"] else "-"
            texto += (
                f"{data_fmt} | {r['hora_inicio']}–{r['hora_fim']}\n"
                f"Serviço: {r['tipo_servico']}\n"
                f"Notas: {notas}\n"
                f"Estado: {r['status']}\n"
                f"----------------------\n"
            )
        return (texto, True)
    except Exception:
        return ("Agenda limpa por agora, Patrao.", True)

def _gerar_historico():
    """Gera historico de mensagens recentes"""
    mensagens = db.obter_historico_mensagens(limit=10)
    
    if not mensagens:
        return ("Sem historico de mensagens.", True)
    
    texto = "HISTORICO RECENTE\n\n"
    for m in mensagens:
        uid = m.get('user_id', '?')
        direcao = m.get('direction', '?')
        msg = m.get('text', '')
        if msg and len(msg) > 60:
            msg = msg[:60] + "..."
        texto += f"[{direcao}] ID {uid}: {msg}\n\n"
    
    return (texto, True)

# ============================================================================
# AGENDAMENTO INTERACTIVO (Step-by-step InlineKeyboard)
# ============================================================================
# Fluxo: Servico -> Dia -> Hora -> Nome cliente -> Confirmar

def _iniciar_agendar():
    """Passo 1: Mostra lista de servicos para escolher"""
    oficina_id = tier_config.get_oficina_atual()
    servicos = tier_config.get_servicos_oficina(oficina_id)
    
    if not servicos:
        return ("Nao ha servicos configurados.", True)
    
    keyboard = []
    row = []
    for i, nome_srv in enumerate(servicos):
        # Nomes curtos ficam 2 por linha, longos ficam sozinhos
        if len(nome_srv) <= 20 and len(row) < 2:
            row.append(InlineKeyboardButton(nome_srv, callback_data=f"agsrv_{i}"))
        else:
            if row:
                keyboard.append(row)
                row = []
            row.append(InlineKeyboardButton(nome_srv, callback_data=f"agsrv_{i}"))
    if row:
        keyboard.append(row)
    # Outro servico (escrever livre)
    keyboard.append([InlineKeyboardButton("Outro servico (escrever)", callback_data="agsrv_outro")])
    keyboard.append([InlineKeyboardButton("Cancelar", callback_data="ag_cancelar")])
    
    return ("AGENDAR - Passo 1/4\n\nEscolha o servico:", InlineKeyboardMarkup(keyboard))


def _agendar_escolher_dia(servico_key):
    """Passo 2: Mostra proximos dias uteis para escolher"""
    # Guardar servico no estado
    agendar_state['servico'] = servico_key
    
    # Obter nome do servico
    oficina_id = tier_config.get_oficina_atual()
    servicos = tier_config.get_servicos_oficina(oficina_id)
    nome_srv = servico_key
    agendar_state['servico_nome'] = nome_srv
    
    # Gerar proximos 7 dias uteis (seg-sab, excluir domingo)
    horario = tier_config.get_horario_oficina(oficina_id)
    dias_semana_pt = {0: "Seg", 1: "Ter", 2: "Qua", 3: "Qui", 4: "Sex", 5: "Sab", 6: "Dom"}
    
    keyboard = []
    hoje = datetime.now().date()
    dias_adicionados = 0
    dia_check = hoje + timedelta(days=1)  # comecar amanha
    
    while dias_adicionados < 7:
        dia_nome_key = {0: "segunda", 1: "terca", 2: "quarta", 3: "quinta", 4: "sexta", 5: "sabado", 6: "domingo"}
        dia_key = dia_nome_key[dia_check.weekday()]
        horario_dia = horario.get(dia_key, "fechado")
        
        if horario_dia != "fechado":
            dia_label = f"{dias_semana_pt[dia_check.weekday()]} {dia_check.strftime('%d/%m')}"
            dia_data = dia_check.strftime('%Y-%m-%d')
            keyboard.append([InlineKeyboardButton(dia_label, callback_data=f"agdia_{dia_data}")])
            dias_adicionados += 1
        
        dia_check += timedelta(days=1)
    
    keyboard.append([InlineKeyboardButton("Cancelar", callback_data="ag_cancelar")])
    
    return (f"AGENDAR - Passo 2/4\n\nServico: {nome_srv}\n\nEscolha o dia:", InlineKeyboardMarkup(keyboard))


def _agendar_escolher_hora(dia_str):
    """Passo 3: Mostra slots de hora disponiveis para o dia escolhido"""
    agendar_state['dia'] = dia_str
    
    # Parsear dia
    dia_date = datetime.strptime(dia_str, '%Y-%m-%d').date()
    dias_semana_pt = {0: "Seg", 1: "Ter", 2: "Qua", 3: "Qui", 4: "Sex", 5: "Sab", 6: "Dom"}
    dia_label = f"{dias_semana_pt[dia_date.weekday()]} {dia_date.strftime('%d/%m')}"
    agendar_state['dia_label'] = dia_label
    
    # Obter horario do dia
    oficina_id = tier_config.get_oficina_atual()
    horario = tier_config.get_horario_oficina(oficina_id)
    dia_nome_key = {0: "segunda", 1: "terca", 2: "quarta", 3: "quinta", 4: "sexta", 5: "sabado", 6: "domingo"}
    dia_key = dia_nome_key[dia_date.weekday()]
    horario_dia = horario.get(dia_key, "09:00-18:00")
    
    try:
        inicio_str, fim_str = horario_dia.split("-")
        h_inicio, m_inicio = map(int, inicio_str.split(":"))
        h_fim, m_fim = map(int, fim_str.split(":"))
    except Exception:
        h_inicio, m_inicio = 9, 0
        h_fim, m_fim = 18, 0
    
    # Gerar slots de 1 hora
    keyboard = []
    row = []
    hora = h_inicio
    while hora < h_fim:
        hora_label = f"{hora:02d}:{m_inicio:02d}"
        row.append(InlineKeyboardButton(hora_label, callback_data=f"aghor_{hora_label}"))
        if len(row) == 3:
            keyboard.append(row)
            row = []
        hora += 1
    if row:
        keyboard.append(row)
    
    keyboard.append([InlineKeyboardButton("Cancelar", callback_data="ag_cancelar")])
    
    nome_srv = agendar_state.get('servico_nome', '?')
    return (f"AGENDAR - Passo 3/4\n\nServico: {nome_srv}\nDia: {dia_label}\n\nEscolha a hora:", InlineKeyboardMarkup(keyboard))


def _agendar_pedir_nome(hora_str):
    """Passo 4: Pede o nome do cliente (texto livre)"""
    agendar_state['hora'] = hora_str
    
    nome_srv = agendar_state.get('servico_nome', '?')
    dia_label = agendar_state.get('dia_label', '?')
    
    return (f"AGENDAR - Passo 4/4\n\nServico: {nome_srv}\nDia: {dia_label}\nHora: {hora_str}\n\nEscreva o nome do cliente:", False)


def _agendar_confirmar_e_gravar(nome_cliente):
    """Passo final: Confirma e grava na agenda"""
    servico = agendar_state.get('servico', '?')
    servico_nome = agendar_state.get('servico_nome', '?')
    dia = agendar_state.get('dia', '?')
    dia_label = agendar_state.get('dia_label', '?')
    hora = agendar_state.get('hora', '?')
    
    # Calcular hora_fim (adicionar duracao do servico)
    oficina_id = tier_config.get_oficina_atual()
    duracao = 60
    
    try:
        h, m = map(int, hora.split(":"))
        hora_inicio = f"{h:02d}:{m:02d}"
        total_min = h * 60 + m + duracao
        hora_fim = f"{total_min // 60:02d}:{total_min % 60:02d}"
    except Exception:
        hora_inicio = hora
        hora_fim = hora
    
    # Gravar na BD
    try:
        conn = db.get_db_connection()
        conn.execute("""
            INSERT INTO agenda (oficina_id, data, hora_inicio, hora_fim, tipo_servico, status, notas)
            VALUES (?, ?, ?, ?, ?, 'agendado', ?)
        """, (oficina_id, dia, hora_inicio, hora_fim, servico_nome, cifrar(f"Cliente: {nome_cliente}")))
        conn.commit()
        conn.close()
        
        texto = (f"AGENDADO COM SUCESSO\n\n"
                f"Cliente: {nome_cliente}\n"
                f"Servico: {servico_nome}\n"
                f"Dia: {dia_label}\n"
                f"Hora: {hora_inicio} - {hora_fim}\n"
                f"Duracao estimada: {duracao} min")
    except Exception as e:
        texto = f"Erro ao gravar agendamento: {e}"
    
    # Limpar estado
    agendar_state.clear()
    
    return texto


def processar_agendar_callback(callback_data):
    """Processa callbacks do fluxo de agendamento interactivo.
    Retorna (texto, keyboard_or_bool):
      - (texto, InlineKeyboardMarkup) para mostrar botoes
      - (texto, False) para esperar input texto
      - (texto, True) para mostrar menu principal
    """
    if callback_data == "ag_cancelar":
        agendar_state.clear()
        return ("Agendamento cancelado.", True)
    
    if callback_data.startswith("agsrv_"):
        servico_key = callback_data[6:]
        if servico_key == "outro":
            # Pedir ao admin para escrever o servico
            agendar_state['waiting_servico_outro'] = True
            return ("AGENDAR\n\nEscreva o nome do servico:", False)
        nomes = list(tier_config.get_servicos_oficina(tier_config.get_oficina_atual()))
        if not servico_key.isdigit() or int(servico_key) >= len(nomes):
            return ("Servico desconhecido.", True)
        return _agendar_escolher_dia(nomes[int(servico_key)])
    
    if callback_data.startswith("agdia_"):
        dia_str = callback_data[6:]
        return _agendar_escolher_hora(dia_str)
    
    if callback_data.startswith("aghor_"):
        hora_str = callback_data[6:]
        return _agendar_pedir_nome(hora_str)
    
    return ("Opcao nao reconhecida.", True)


def processar_agendar_nome(nome_texto):
    """Processa input de texto do admin durante agendamento.
    Pode ser: nome do servico (outro) ou nome do cliente."""
    
    # Se esta a esperar servico customizado
    if agendar_state.get('waiting_servico_outro'):
        del agendar_state['waiting_servico_outro']
        agendar_state['servico'] = 'outro'
        agendar_state['servico_nome'] = nome_texto
        # Prosseguir para escolher dia
        return _agendar_escolher_dia_directo()
    
    # Se nao, e o nome do cliente - gravar
    return _agendar_confirmar_e_gravar(nome_texto)


def _agendar_escolher_dia_directo():
    """Mostra dias disponiveis (usado apos servico 'outro')"""
    oficina_id = tier_config.get_oficina_atual()
    horario = tier_config.get_horario_oficina(oficina_id)
    dias_semana_pt = {0: "Seg", 1: "Ter", 2: "Qua", 3: "Qui", 4: "Sex", 5: "Sab", 6: "Dom"}
    
    keyboard = []
    hoje = datetime.now().date()
    dias_adicionados = 0
    dia_check = hoje + timedelta(days=1)
    
    while dias_adicionados < 7:
        dia_nome_key = {0: "segunda", 1: "terca", 2: "quarta", 3: "quinta", 4: "sexta", 5: "sabado", 6: "domingo"}
        dia_key = dia_nome_key[dia_check.weekday()]
        horario_dia = horario.get(dia_key, "fechado")
        
        if horario_dia != "fechado":
            dia_label = f"{dias_semana_pt[dia_check.weekday()]} {dia_check.strftime('%d/%m')}"
            dia_data = dia_check.strftime('%Y-%m-%d')
            keyboard.append([InlineKeyboardButton(dia_label, callback_data=f"agdia_{dia_data}")])
            dias_adicionados += 1
        
        dia_check += timedelta(days=1)
    
    keyboard.append([InlineKeyboardButton("Cancelar", callback_data="ag_cancelar")])
    nome_srv = agendar_state.get('servico_nome', '?')
    return (f"AGENDAR - Passo 2/4\n\nServico: {nome_srv}\n\nEscolha o dia:", InlineKeyboardMarkup(keyboard))


# ============================================================================

def procurar_carro(matricula_texto):
    """Procura carro por matricula e retorna resultado"""
    resultados = db.procurar_por_matricula(matricula_texto)
    
    if not resultados:
        return f"Nenhum carro encontrado com matricula '{matricula_texto}'."
    
    texto = f"Resultados para '{matricula_texto}':\n\n"
    for r in resultados:
        nome = r.get('nome', '---')
        tel = r.get('telemovel', '---')
        mat = r.get('matricula', '---')
        assunto = r.get('assunto', '---')
        texto += f"Cliente: {nome}\nMatricula: {mat}\nTel: {tel}\nAssunto: {assunto}\n\n"
    
    return texto


def procurar_cliente(nome_texto):
    """Procura cliente por nome e retorna resultado"""
    resultados = db.procurar_por_nome(nome_texto)
    
    if not resultados:
        return f"Nenhum cliente encontrado com nome '{nome_texto}'."
    
    texto = f"Resultados para '{nome_texto}':\n\n"
    for r in resultados:
        nome = r.get('nome', '---')
        tel = r.get('telemovel', '---')
        mat = r.get('matricula', '---')
        assunto = r.get('assunto', '---')
        data = r.get('data_registo', '---')
        idioma = r.get('idioma', '---')
        texto += f"Nome: {nome}\nTel: {tel}\nMatricula: {mat}\nAssunto: {assunto}\nIdioma: {idioma}\nData: {data}\n\n"
    
    return texto
