import sqlite3
from cifra import CAMPOS_SENSIVEIS, cifrar, decifrar, verificar_chave
import oficina

def get_db_connection(user_id=None):
    # SISTEMA SHADOW: Bases de dados separadas por role
    o = oficina.atual()  # cada oficina tem a sua pasta de dados
    if user_id and str(user_id) == str(o.admin_id):
        db_name = 'sofia_admin.sqlite3'
    else:
        db_name = 'sofia_cliente.sqlite3'

    o.pasta.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(o.pasta / db_name)
    conn.row_factory = sqlite3.Row
    conn.execute('''CREATE TABLE IF NOT EXISTS clientes
                    (id INTEGER PRIMARY KEY AUTOINCREMENT,
                     user_id TEXT UNIQUE,
                     nome TEXT,
                     telemovel TEXT,
                     matricula TEXT,
                     assunto TEXT,
                     idioma TEXT,
                     data_registo DATE,
                     estado TEXT)''')
    # bases antigas: acrescentar a coluna do estado do pedido (novo / contactado)
    if "estado" not in [c[1] for c in conn.execute("PRAGMA table_info(clientes)")]:
        conn.execute("ALTER TABLE clientes ADD COLUMN estado TEXT")
    conn.execute('''CREATE TABLE IF NOT EXISTS sessions
                    (id INTEGER PRIMARY KEY AUTOINCREMENT,
                     user_id TEXT,
                     status TEXT,
                     last_text TEXT)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS messages
                    (id INTEGER PRIMARY KEY AUTOINCREMENT,
                     user_id TEXT, text TEXT, direction TEXT)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS processos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cliente_id TEXT,
                    status TEXT CHECK( status IN ('aberto','concluido') ),
                    data_inicio DATE)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pecas_encomendas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    processo_id INTEGER,
                    descricao TEXT,
                    fornecedor TEXT,
                    codigo TEXT,
                    data DATE)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS agenda (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    oficina_id TEXT,
                    data DATE,
                    hora_inicio TEXT,
                    hora_fim TEXT,
                    tipo_servico TEXT,
                    status TEXT,
                    notas TEXT)''')
    return conn

def cliente_tem_ficha(user_id):
    conn = get_db_connection(user_id)
    # Verifica se o user_id existe E tem dados básicos preenchidos
    cursor = conn.execute("SELECT nome, telemovel FROM clientes WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    # Só retorna True se existir E tiver pelo menos nome OU telemóvel
    if row and (row[0] or row[1]):
        return True
    return False

get_db = get_db_connection

def update_session_after_message(user_id, text, direction='user'):
    conn = get_db_connection(user_id)
    conn.execute("INSERT INTO messages (user_id, text, direction) VALUES (?, ?, ?)", 
                 (user_id, text, direction))
    conn.commit()
    conn.close()

def list_messages(user_id, limit=6):
    conn = get_db_connection(user_id)
    # Pega as últimas mensagens para a Sofia ter contexto
    rows = conn.execute("SELECT * FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?", 
                        (user_id, limit)).fetchall()
    conn.close()
    return rows

def obter_usuarios_pendentes():
    """Pedidos por tratar: clientes que acabaram o registo (nome, telemóvel, assunto)
    e ainda não foram marcados como contactados. Mais antigos primeiro, já decifrados."""
    conn = get_db_connection()
    rows = conn.execute("""
        SELECT user_id, nome, telemovel, assunto, idioma, data_registo
        FROM clientes WHERE data_registo IS NOT NULL AND estado = 'novo'
        ORDER BY data_registo, id
    """).fetchall()
    conn.close()
    return [_decifrar_cliente(r) for r in rows]


def marcar_contactado(user_id):
    """O responsável já tratou do pedido: sai dos pendentes. Devolve True se havia pedido."""
    conn = get_db_connection()
    n = conn.execute("UPDATE clientes SET estado = 'contactado' WHERE user_id = ? AND estado = 'novo'",
                     (str(user_id),)).rowcount
    conn.commit()
    conn.close()
    return n > 0

def obter_processo_ativo(cliente_id):
    conn = get_db_connection(cliente_id)
    processo = conn.execute("SELECT * FROM processos WHERE cliente_id = ? AND status = 'aberto'", (cliente_id,)).fetchone()
    conn.close()
    return processo

def criar_ou_atualizar_cliente_idioma(user_id, idioma):
    """Cria ou atualiza apenas o idioma do cliente"""
    conn = get_db_connection(user_id)
    # Verifica se já existe
    cursor = conn.execute("SELECT id FROM clientes WHERE user_id = ?", (user_id,))
    existe = cursor.fetchone()
    
    if existe:
        # Atualiza idioma
        conn.execute("UPDATE clientes SET idioma = ? WHERE user_id = ?", (idioma, user_id))
    else:
        # Cria novo registo apenas com user_id e idioma
        conn.execute("INSERT INTO clientes (user_id, idioma) VALUES (?, ?)", (user_id, idioma))
    
    conn.commit()
    conn.close()

def obter_idioma_cliente(user_id):
    """Retorna o idioma do cliente se existir"""
    conn = get_db_connection(user_id)
    cursor = conn.execute("SELECT idioma FROM clientes WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

# === FUNÇÕES PARA FLUXO DETERMINÍSTICO ===

def _decifrar_cliente(linha):
    dados = dict(linha)
    for campo in CAMPOS_SENSIVEIS:
        if campo in dados:
            dados[campo] = decifrar(dados[campo])
    return dados

def obter_dados_parciais(user_id):
    """Retorna dados parciais do utilizador durante coleta"""
    conn = get_db_connection(user_id)
    cursor = conn.execute("""
        SELECT nome, matricula, telemovel, assunto, data_registo, idioma
        FROM clientes WHERE user_id = ?
    """, (user_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    dados = {
        'nome': row[0],
        'matricula': row[1],
        'telemovel': row[2],
        'assunto': row[3],
        'data_registo': row[4],
        'idioma': row[5]
    }
    return _decifrar_cliente(dados)

def guardar_dado_parcial(user_id, campo, valor):
    """Guarda um dado parcial (nome, matricula, telemovel, assunto)"""
    # Whitelist de campos permitidos
    ALLOWED_FIELDS = {'nome', 'telemovel', 'matricula', 'assunto', 'idioma'}
    if campo not in ALLOWED_FIELDS:
        raise ValueError(f"Campo não permitido: {campo}")

    conn = get_db_connection(user_id)
    if campo in CAMPOS_SENSIVEIS:
        valor = cifrar(valor)
    # Verifica se já existe registo
    cursor = conn.execute("SELECT user_id FROM clientes WHERE user_id = ?", (user_id,))
    existe = cursor.fetchone()
    if existe:
        conn.execute(f"UPDATE clientes SET {campo} = ? WHERE user_id = ?", (valor, user_id))
    else:
        conn.execute(f"INSERT INTO clientes (user_id, {campo}) VALUES (?, ?)", (user_id, valor))
    conn.commit()
    conn.close()
def obter_dado_parcial(user_id, campo):
    """Obtém um dado parcial específico"""
    dados = obter_dados_parciais(user_id)
    return dados.get(campo) if dados else None

def finalizar_dados_cliente(user_id):
    """Marca dados como completos"""
    conn = get_db_connection(user_id)
    conn.execute("UPDATE clientes SET data_registo = datetime('now'), estado = 'novo' WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

# === FUNCOES ADMIN (MENU PATRAO) ===

def listar_todos_clientes():
    """Lista todos os clientes com dados registados (já decifrados)"""
    conn = get_db_connection()
    rows = conn.execute("""
        SELECT user_id, nome, telemovel, matricula, assunto, idioma, data_registo
        FROM clientes WHERE nome IS NOT NULL
        ORDER BY data_registo DESC
    """).fetchall()
    conn.close()
    return [_decifrar_cliente(r) for r in rows]

def _procurar(campo, texto):
    # A cifra não permite procurar em SQL: decifra-se e filtra-se aqui (chega para uma oficina).
    texto = texto.casefold()
    return [c for c in listar_todos_clientes() if texto in (c[campo] or "").casefold()]

def procurar_por_matricula(matricula):
    """Procura cliente por matricula (parcial)"""
    return _procurar("matricula", matricula)

def procurar_por_nome(nome):
    """Procura cliente por nome (parcial, case-insensitive)"""
    return _procurar("nome", nome)

def obter_historico_mensagens(user_id=None, limit=20):
    """Obtem historico de mensagens. Se user_id=None, mostra todas."""
    conn = get_db_connection()
    if user_id:
        cursor = conn.execute("""
            SELECT user_id, text, direction
            FROM messages WHERE user_id = ?
            ORDER BY id DESC LIMIT ?
        """, (user_id, limit))
    else:
        cursor = conn.execute("""
            SELECT user_id, text, direction
            FROM messages ORDER BY id DESC LIMIT ?
        """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def contar_clientes_registados():
    """Conta total de clientes com dados completos"""
    conn = get_db_connection()
    cursor = conn.execute("SELECT COUNT(*) FROM clientes WHERE nome IS NOT NULL AND data_registo IS NOT NULL")
    count = cursor.fetchone()[0]
    conn.close()
    return count

def contar_processos_abertos():
    """Conta processos abertos"""
    conn = get_db_connection()
    cursor = conn.execute("SELECT COUNT(*) FROM processos WHERE status = 'aberto'")
    count = cursor.fetchone()[0]
    conn.close()
    return count


def apagar_cliente(user_id):
    """Apaga tudo de um cliente (ficha, mensagens, sessão, processos e peças). Devolve nº de registos apagados."""
    conn = get_db_connection()
    n = 0
    # primeiro as peças: dependem dos processos
    n += conn.execute("DELETE FROM pecas_encomendas WHERE processo_id IN "
                      "(SELECT id FROM processos WHERE cliente_id = ?)", (str(user_id),)).rowcount
    n += conn.execute("DELETE FROM processos WHERE cliente_id = ?", (str(user_id),)).rowcount
    for t in ("clientes", "messages", "sessions"):
        n += conn.execute(f"DELETE FROM {t} WHERE user_id = ?", (str(user_id),)).rowcount
    conn.commit()
    conn.close()
    return n


def init_dbs():
    """Verifica a chave e cria as duas bases de cada oficina, antes de chegar qualquer cliente."""
    for o in oficina.todas():
        with oficina.usar(o):
            verificar_chave()
            for uid in (o.admin_id, None):
                get_db_connection(uid).close()
