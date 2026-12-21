"""Ponto de partida do robô (Gupy + fontes extras).

Sem a chave do Google Safe Browsing, o robô se protege com a lista de sites
permitidos (somente https) e a mensagem não afirma que o Google verificou.
"""
import os

import requests

import fontes_extra
import vagas

for dominio in ("jooble.org", "remotive.com", "remotive.io", "gupy.io"):
    if dominio not in vagas.CFG["dominios_permitidos"]:
        vagas.CFG["dominios_permitidos"].append(dominio)

if not os.environ.get("SAFE_BROWSING_KEY"):
    os.environ["SAFE_BROWSING_KEY"] = "nao-usado"
    vagas.links_perigosos = lambda urls: set()

    _original = vagas.montar_mensagem

    def _mensagem(v):
        return _original(v).replace("Link verificado no Google Safe Browsing",
                                    "Link de site permitido")

    vagas.montar_mensagem = _mensagem

_gupy = vagas.buscar_gupy
vagas.buscar_gupy = lambda: fontes_extra.todas(_gupy)

vagas.main()

if os.getenv("EXECUCAO_MANUAL"):
    linhas = "\n".join(f"• {k}: {v}" for k, v in fontes_extra.DIAG.items())
    try:
        requests.post(
            f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
            data={"chat_id": os.environ["TELEGRAM_CHAT_ID"],
                  "text": "🔎 Diagnóstico das fontes\n" + linhas},
            timeout=20)
    except Exception as e:
        print("Diagnóstico não enviado:", type(e).__name__)
