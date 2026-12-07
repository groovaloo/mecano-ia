# time_context.py — Contexto temporal para a Sofia (Portugal continental)

from datetime import datetime
from typing import Literal, Dict, Any
import zoneinfo

# Fuso horário de Portugal continental
PT_ZONE = zoneinfo.ZoneInfo("Europe/Lisbon")

Periodo = Literal["manha", "tarde", "noite"]
DiaNoite = Literal["dia", "noite"]

# Nomes dos dias da semana em PT-PT (0 = segunda)
DIAS_PT = [
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
]

# Feriados nacionais simples (apenas exemplo; podes ajustar depois)
# Formato: (mes, dia)
FERIADOS_PT = {
    (1, 1),    # 1 de Janeiro
    (4, 25),   # 25 de Abril
    (5, 1),    # 1 de Maio
    (6, 10),   # 10 de Junho
    (8, 15),   # 15 de Agosto
    (10, 5),   # 5 de Outubro
    (11, 1),   # 1 de Novembro
    (12, 1),   # 1 de Dezembro
    (12, 8),   # 8 de Dezembro
    (12, 25),  # 25 de Dezembro
}


def _periodo_do_dia(hour: int) -> Periodo:
    """
    Classificação simples:
    - 06–11 -> manhã
    - 12–19 -> tarde
    - resto -> noite
    """
    if 6 <= hour < 12:
        return "manha"
    if 12 <= hour < 20:
        return "tarde"
    return "noite"


def _dia_ou_noite(now: datetime) -> DiaNoite:
    """
    Aproximação grosseira de dia/noite que muda com a estação.

    Inverno (out–mar): dia ~ 08h–19h
    Verão (abr–set):   dia ~ 07h–21h
    """
    m = now.month
    h = now.hour

    if m in (10, 11, 12, 1, 2, 3):
        # outono/inverno
        return "dia" if 8 <= h < 19 else "noite"
    else:
        # primavera/verão
        return "dia" if 7 <= h < 21 else "noite"


def get_time_context() -> Dict[str, Any]:
    """
    Devolve um dicionário com o contexto temporal actual em Portugal continental.
    Serve para o backend decidir:
    - se é fim-de-semana,
    - se é feriado (opcional),
    - se é de dia ou de noite,
    - que saudação usar (bom dia/tarde/noite),
    - etc.
    """
    now = datetime.now(PT_ZONE)
    dow = now.weekday()  # 0 = segunda, 6 = domingo
    is_weekend = dow >= 5

    periodo = _periodo_do_dia(now.hour)
    dia_noite = _dia_ou_noite(now)
    is_holiday = (now.month, now.day) in FERIADOS_PT

    dia_semana = DIAS_PT[dow]

    # Sugestão de saudação textual em PT
    if periodo == "manha":
        saudacao = "Bom dia"
    elif periodo == "tarde":
        saudacao = "Boa tarde"
    else:
        saudacao = "Boa noite"

    return {
        "now": now,                          # datetime completo
        "iso": now.isoformat(),              # string ISO
        "dia_semana": dia_semana,            # ex.: "sexta-feira"
        "is_weekend": is_weekend,            # True/False
        "is_holiday": is_holiday,            # True/False (feriados nacionais simples)
        "periodo": periodo,                  # "manha" / "tarde" / "noite"
        "dia_noite": dia_noite,              # "dia" / "noite"
        "saudacao": saudacao,                # "Bom dia" / "Boa tarde" / "Boa noite"
    }
