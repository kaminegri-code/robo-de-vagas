"""Ponto de partida do robô (Gupy + fontes extras).

Sem a chave do Google Safe Browsing, o robô se protege com a lista de sites
permitidos (somente https) e a mensagem não afirma que o Google verificou.
"""
import os

import requests

import fontes_extra
import vagas

vagas.CFG["max_dias_vaga"] = 7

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


# --- diagnóstico dos descartes (só aparece em execução manual) ---
_titulo_ok, _local_ok = vagas.titulo_ok, vagas.local_ok
_cargo_nao, _regiao_nao = [], []


def _t(v):
    ok = _titulo_ok(v)
    if not ok:
        _cargo_nao.append(v["titulo"])
    return ok


def _l(v):
    res = _local_ok(v)
    if not res[0]:
        _regiao_nao.append(f'{v["titulo"]} ({v["local"] or "sem local"})')
    return res


vagas.titulo_ok, vagas.local_ok = _t, _l

vagas.main()

if os.getenv("EXECUCAO_MANUAL"):
    fontes_extra.DIAG["Fora do cargo"] = len(_cargo_nao)
    fontes_extra.DIAG["Cargo ok, fora da região"] = "; ".join(_regiao_nao[:5])[:500] or "nenhuma"
    fontes_extra.DIAG["Exemplos fora do cargo"] = "; ".join(_cargo_nao[:5])[:300] or "nenhuma"
    linhas = "\n".join(f"• {k}: {v}" for k, v in fontes_extra.DIAG.items())
    try:
        requests.post(
            f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
            data={"chat_id": os.environ["TELEGRAM_CHAT_ID"],
                  "text": "🔎 Diagnóstico das fontes\n" + linhas},
            timeout=20)
    except Exception as e:
        print("Diagnóstico não enviado:", type(e).__name__)
