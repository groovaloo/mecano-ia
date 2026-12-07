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
from collections.abc import MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from pathlib import Path

PASTA_CONFIG = Path(__file__).resolve().parent / "oficinas"
OBRIGATORIOS = ("nome", "tier", "morada", "horario", "especialidades")
PLANOS = ("basic", "standard", "premium")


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
