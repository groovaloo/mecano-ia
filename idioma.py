"""Deteção simples do idioma de uma mensagem (português ou inglês)."""
import unicodedata

_EN_CURTAS = ['bye', 'bye bye', 'goodbye', 'good bye', 'see you', 'thanks', 'thank you',
              'hello', 'hi', 'hey', 'ok thanks', 'ok thank you', 'cheers', 'take care',
              'good morning', 'good afternoon', 'good evening', 'good night',
              'yes', 'sure', 'great', 'perfect', 'nice', 'cool']
_PT_CURTAS = ['adeus', 'ate logo', 'ate ja', 'obrigado', 'obrigada', 'ola', 'bom dia',
              'boa tarde', 'boa noite', 'tchau', 'xau', 'sim', 'nao', 'ok obrigado',
              'ok obrigada', 'ate breve', 'ate amanha', 'muito obrigado', 'muito obrigada']
_EN_PALAVRAS = ['the ', ' is ', ' are ', ' was ', ' have ', ' can ', ' will ', ' would ',
                ' your ', ' our ', ' we ', ' you ', 'please', 'thank', 'hello', 'sorry',
                'could', 'should', 'about', 'with', 'this', 'that', 'from', 'been',
                'service', 'bye ', 'goodbye', 'see you', 'take care']
_PT_PALAVRAS = [' da ', ' do ', ' de ', ' os ', ' as ', ' um ', ' uma ', ' nos ', ' seu ',
                ' sua ', ' nao ', ' pode ', 'obrigad', 'servico', 'veiculo', 'oficina',
                'contacto', 'pintura', 'limpeza', 'precisar', 'ajudar', 'disponivel',
                'alguma', 'adeus', 'ate logo', 'bom dia', 'boa tarde']


def detectar(texto: str) -> str | None:
    """Devolve 'en', 'pt' ou None (não se sabe).

    Os acentos são tirados antes de comparar ("não" conta como "nao"). Palavras iguais nas duas
    línguas ("ok", "no") não decidem nada: devolvem None e a conversa fica no idioma que tinha.
    """
    t = unicodedata.normalize("NFKD", (texto or "").lower().strip())
    t = "".join(c for c in t if not unicodedata.combining(c))

    if len(t.split()) <= 4:  # mensagens curtas: frases feitas
        for frases, lingua in ((_EN_CURTAS, "en"), (_PT_CURTAS, "pt")):
            if any(t == f or t.startswith(f + ' ') or t.endswith(' ' + f) for f in frases):
                return lingua

    en = sum(1 for w in _EN_PALAVRAS if w in t)
    pt = sum(1 for w in _PT_PALAVRAS if w in t)
    if en > pt:
        return "en"
    if pt > en:
        return "pt"
    return None
