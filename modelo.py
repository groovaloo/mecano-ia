"""Fornecedor do modelo de linguagem: OpenAI ou um servidor local compatível (ex.: llama-server).

Configuração no .env:
    LLM_URL=http://127.0.0.1:8080/v1   # se existir, usa o modelo local (sem custos, os dados não saem do PC)
    LLM_MODELO=...                     # nome do modelo (por omissão: gpt-4o-mini na OpenAI, "local" no servidor local)
    LLM_TEMPO_LIMITE=60                # segundos à espera de uma resposta
    OPENAI_API_KEY=...                 # usada quando não há LLM_URL (e sempre para a voz)

Quem chama não sabe qual é o fornecedor: pede `conversar(...)`. Se o modelo não estiver
configurado ou falhar, levanta ModeloIndisponivel; a conversa decide o que dizer ao cliente.
"""
import os

from openai import OpenAI


class ModeloIndisponivel(RuntimeError):
    """Sem modelo configurado, sem rede ou erro do fornecedor."""


def _local() -> str:
    return os.getenv("LLM_URL", "").strip()


def disponivel() -> bool:
    return bool(_local() or os.getenv("OPENAI_API_KEY"))


def nome() -> str:
    return os.getenv("LLM_MODELO") or ("local" if _local() else "gpt-4o-mini")


def tempo_limite() -> float:
    try:
        return float(os.getenv("LLM_TEMPO_LIMITE", "60"))
    except ValueError:
        return 60.0


def cliente() -> OpenAI:
    """Cliente compatível com a API da OpenAI, com tempo limite e sem novas tentativas escondidas."""
    if not disponivel():
        raise ModeloIndisponivel("Sem modelo: definir LLM_URL (local) ou OPENAI_API_KEY.")
    if _local():
        return OpenAI(base_url=_local(), api_key=os.getenv("LLM_CHAVE") or "local",
                      timeout=tempo_limite(), max_retries=0)
    return OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=tempo_limite(), max_retries=1)


def conversar(messages, **extra):
    """Uma volta de conversa: devolve a mensagem do modelo (com texto ou pedidos de ferramentas)."""
    llm = cliente()
    try:
        return llm.chat.completions.create(model=nome(), messages=messages, temperature=0.3,
                                           **extra).choices[0].message
    except Exception as e:  # rede, tempo limite, chave errada, modelo em baixo
        raise ModeloIndisponivel(str(e)) from e
