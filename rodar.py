"""Ponto de partida do robô.

Se existir a chave do Google Safe Browsing (SAFE_BROWSING_KEY), a checagem do Google
é usada. Sem a chave, o robô continua protegido pela lista de sites permitidos
(somente https de gupy.io e adzuna) e a mensagem não afirma que o Google verificou.
"""
import os

import vagas

if not os.environ.get("SAFE_BROWSING_KEY"):
    os.environ["SAFE_BROWSING_KEY"] = "nao-usado"
    vagas.links_perigosos = lambda urls: set()

    _original = vagas.montar_mensagem

    def _mensagem(v):
        return _original(v).replace("Link verificado no Google Safe Browsing",
                                    "Link de site permitido")

    vagas.montar_mensagem = _mensagem

vagas.main()
