"""Várias oficinas no mesmo processo (multi-tenant).

Cada oficina tem:
  - configuração em oficinas/<id>.json (nome, plano, morada, horário, serviços; sem segredos);
  - bot e responsável próprios, no .env: TELEGRAM_TOKEN_<ID> e ADMIN_ID_<ID>;
  - bases de dados próprias, em dados/<id>/;
  - se quiser, chave de cifra própria: MECANOIA_SECRET_KEY_<ID>.

A oficina "atual" é guardada numa ContextVar: cada pedido corre com a sua. Sem oficina
ativa o código falha, em vez de escolher uma por omissão e misturar dados.
"""
import json
import os
import re
import unicodedata
from collections.abc import MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from pathlib import Path

PASTA_CONFIG = Path(__file__).resolve().parent / "oficinas"
OBRIGATORIOS = ("nome", "tier", "morada", "horario", "especialidades")
PLANOS = ("basic", "standard", "premium")
DIAS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")


def _sem_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def validar_horario(horario: dict, ficheiro: str = "") -> dict:
    """Devolve o horário com os 7 dias sem acentos ("terça" -> "terca").
    Cada dia é "fechado" ou "HH:MM-HH:MM" com a abertura antes do fecho; um erro impede o arranque."""
    limpo = {_sem_acentos(str(k)).strip().lower(): str(v).strip().lower() for k, v in horario.items()}
    desconhecidos = sorted(set(limpo) - set(DIAS))
    if desconhecidos:
        raise ValueError(f"{ficheiro}: dias desconhecidos no horário: {', '.join(desconhecidos)}")
    faltam = [d for d in DIAS if d not in limpo]
    if faltam:
        raise ValueError(f"{ficheiro}: faltam dias no horário: {', '.join(faltam)}")
    for dia, valor in limpo.items():
        if valor == "fechado":
            continue
        m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)", valor)
        if not m or m.group(1) + m.group(2) >= m.group(3) + m.group(4):
            raise ValueError(f"{ficheiro}: horário de {dia} inválido: '{valor}' (usar 09:00-18:00 ou fechado)")
    if all(v == "fechado" for v in limpo.values()):
        raise ValueError(f"{ficheiro}: a oficina não abre nenhum dia")
    return limpo


@dataclass(frozen=True)
class Oficina:
    id: str
    dados: dict
    admin_id: int = 0
    token: str = ""

    @property
    def pasta(self) -> Path:
        return Path(os.getenv("MECANOIA_DADOS", "dados")) / self.id


_registo: dict[str, Oficina] = {}
_atual: ContextVar[Oficina] = ContextVar("oficina")


def carregar(pasta=None) -> list[Oficina]:
    """Lê oficinas/*.json. Uma configuração errada impede o arranque."""
    pasta = Path(pasta or os.getenv("MECANOIA_OFICINAS") or PASTA_CONFIG)
    novas = {}
    for ficheiro in sorted(pasta.glob("*.json")):
        oid = ficheiro.stem
        if not re.fullmatch(r"[a-z0-9_]+", oid):
            raise ValueError(f"{ficheiro.name}: o nome só pode ter a-z, 0-9 e _")
        dados = json.loads(ficheiro.read_text(encoding="utf-8"))
        falta = [c for c in OBRIGATORIOS if c not in dados]
        if falta:
            raise ValueError(f"{ficheiro.name}: faltam os campos {', '.join(falta)}")
        if dados["tier"] not in PLANOS:
            raise ValueError(f"{ficheiro.name}: tier tem de ser um de {PLANOS}")
        dados["horario"] = validar_horario(dados["horario"], ficheiro.name)
        municipal = dados.get("feriado_municipal")
        if municipal is not None and not re.fullmatch(r"(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", str(municipal)):
            raise ValueError(f"{ficheiro.name}: feriado_municipal tem de ser MM-DD (ex.: 05-15)")
        sufixo = oid.upper()
        novas[oid] = Oficina(
            id=oid,
            dados={**dados, "oficina_id": oid},
            admin_id=int(os.getenv(f"ADMIN_ID_{sufixo}") or 0),
            token=os.getenv(f"TELEGRAM_TOKEN_{sufixo}", "").strip(),
        )
    tokens = [o.token for o in novas.values() if o.token]
    if len(tokens) != len(set(tokens)):
        raise ValueError("Duas oficinas com o mesmo TELEGRAM_TOKEN.")
    _registo.clear()
    _registo.update(novas)
    return list(novas.values())


def todas() -> list[Oficina]:
    return list(_registo.values()) or carregar()


def obter(oid: str):
    todas()
    return _registo.get(oid)


def atual() -> Oficina:
    try:
        return _atual.get()
    except LookupError:
        raise RuntimeError("Nenhuma oficina ativa: usar 'with oficina.usar(...)'.") from None


@contextmanager
def usar(o: Oficina):
    marca = _atual.set(o)
    try:
        yield o
    finally:
        _atual.reset(marca)


def na_oficina(o: Oficina, funcao):
    """Envolve um handler assíncrono para correr sempre dentro da sua oficina."""
    @wraps(funcao)
    async def envolvido(*args, **kwargs):
        with usar(o):
            return await funcao(*args, **kwargs)
    return envolvido


class PorOficina(MutableMapping):
    """Dicionário de estado em memória, separado por oficina."""

    def __init__(self):
        self._todos = {}

    def _d(self):
        return self._todos.setdefault(atual().id, {})

    def __getitem__(self, k):
        return self._d()[k]

    def __setitem__(self, k, v):
        self._d()[k] = v

    def __delitem__(self, k):
        del self._d()[k]

    def __iter__(self):
        return iter(self._d())

    def __len__(self):
        return len(self._d())
