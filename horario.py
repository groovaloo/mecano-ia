"""Horário: hora de Portugal continental, feriados nacionais e se a oficina está aberta agora."""
from datetime import date, datetime, timedelta
import zoneinfo

PT_ZONE = zoneinfo.ZoneInfo("Europe/Lisbon")
DIAS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")

# Feriados nacionais de data fixa (mês, dia)
FERIADOS_FIXOS = {(1, 1), (4, 25), (5, 1), (6, 10), (8, 15), (10, 5), (11, 1), (12, 1), (12, 8), (12, 25)}


def pascoa(ano: int) -> date:
    """Domingo de Páscoa (calendário gregoriano, algoritmo de Meeus/Jones/Butcher)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(ano, mes, dia)


def feriado(dia: date, municipal: str | None = None) -> bool:
    """Feriado nacional (fixos, Sexta-feira Santa, Páscoa, Corpo de Deus) ou o municipal da oficina ("MM-DD")."""
    if (dia.month, dia.day) in FERIADOS_FIXOS:
        return True
    p = pascoa(dia.year)
    if dia in (p - timedelta(days=2), p, p + timedelta(days=60)):
        return True
    return bool(municipal) and dia.strftime("%m-%d") == municipal


def agora() -> datetime:
    return datetime.now(PT_ZONE)


def oficina_aberta(dados_oficina: dict, momento: datetime | None = None) -> bool:
    """True se a oficina está aberta no momento dado (por omissão, agora em Lisboa).
    Usa o horário do JSON (já validado ao arrancar) e fecha nos feriados."""
    momento = momento or agora()
    if feriado(momento.date(), dados_oficina.get("feriado_municipal")):
        return False
    valor = dados_oficina.get("horario", {}).get(DIAS[momento.weekday()], "fechado")
    if valor == "fechado":
        return False
    abre, fecha = valor.split("-")
    return abre <= momento.strftime("%H:%M") < fecha
