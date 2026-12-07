# language_selector.py - Selecao de idioma (dinamico a partir de tier_config)
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import tier_config


def _get_oficina():
    """Retorna config da oficina actual."""
    oficina_id = tier_config.get_oficina_atual()
    return tier_config.get_oficina_config(oficina_id) or {}


def get_language_selection_message():
    """Mensagem inicial com selecao de idioma - dinamica."""
    oficina = _get_oficina()
    nome = oficina.get("nome", "Oficina")
    area = oficina.get("area", {})

    return (
        f"{nome}\n"
        f"{area.get('pt', 'Servicos automoveis')} / {area.get('en', 'Automotive services')}\n\n"
        f"Escolha o seu idioma / Choose your language:"
    )


def get_language_keyboard():
    """Teclado com botoes para selecao de idioma."""
    keyboard = [
        [
            InlineKeyboardButton("\U0001F1F5\U0001F1F9 Portugues", callback_data="lang_pt"),
            InlineKeyboardButton("\U0001F1EC\U0001F1E7 English", callback_data="lang_en")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)
