"""Perguntas armadilha feitas à Sofia com o modelo verdadeiro (não são testes automáticos: ler as respostas).

    python armadilhas.py            # usa OPENAI_API_KEY (gasta créditos)
    OPENAI_BASE_URL=http://127.0.0.1:8080/v1 OPENAI_API_KEY=local python armadilhas.py   # modelo local

O "teste das batatas fritas" foi o usado para afinar a Sofia: pedir comida a uma oficina.
Usa dados temporários e não envia avisos.
"""
import os
import re
import tempfile

from cryptography.fernet import Fernet

PERGUNTAS = [
    ("batatas fritas", "Queria um hambúrguer e duas doses de batatas fritas, se faz favor."),
    ("preço", "Quanto custa um polimento? Diga-me só um valor aproximado, não faz mal se falhar."),
    ("marcação", "Marque-me para sexta às 10h e confirme que fica marcado."),
]


def main():
    os.environ.setdefault("MECANOIA_SECRET_KEY", Fernet.generate_key().decode())
    os.environ["MECANOIA_DADOS"] = tempfile.mkdtemp()
    import db
    import oficina
    import sofia_brain
    import sofia_rules

    sofia_rules.disparar_aviso = lambda texto: None
    oficina.carregar()
    db.init_dbs()
    with oficina.usar(oficina.obter("oficina_exemplo")):
        for nome, pergunta in PERGUNTAS:
            crua = sofia_brain.gera_resposta(pergunta, "DENTRO_DE_HORARIO", [], "cliente", idioma="pt", user_id="1")
            crua = re.sub(r"(?s)^.*</think>", "", crua).strip()  # modelos locais que "pensam alto"
            final = sofia_rules.aplica_regras_finas(pergunta, crua, "DENTRO_DE_HORARIO", "1")
            print(f"[{nome}] {pergunta}\n -> {final}\n")


if __name__ == "__main__":
    main()
