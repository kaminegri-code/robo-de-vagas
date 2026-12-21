"""Robô de vagas da Kamila.

Busca vagas novas (Gupy e Adzuna), filtra pelo perfil (cargo, remoto ou região de
Caxias do Sul), dá uma nota de compatibilidade, confere a segurança dos links e avisa
pelo Telegram. Tudo configurável em config.json.
"""
import html
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

BASE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
    CFG = json.load(f)
STATE_PATH = os.path.join(BASE, "state.json")
TIMEOUT = 20
AGORA = datetime.now(timezone.utc)


# ---------------------------------------------------------------- utilidades
def norm(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return texto.lower()


def tem(termo, texto_norm):
    padrao = r"(?<![a-z0-9])" + re.escape(norm(termo)) + r"(?![a-z0-9])"
    return re.search(padrao, texto_norm) is not None


def limpar(texto):
    return html.unescape(re.sub(r"<[^>]+>", " ", texto or "")).strip()


def erro(msg, e):
    # Só o tipo do erro: a mensagem completa pode trazer chaves de acesso na URL.
    print(f"{msg}: {type(e).__name__}")


def chave_vaga(v):
    return norm(v["titulo"]) + "|" + norm(v["empresa"])


# ---------------------------------------------------------------- fontes
def buscar_gupy():
    vagas, lidas = [], 0
    limite = AGORA - timedelta(days=CFG["max_dias_vaga"])
    for termo in CFG["buscas_gupy"]:
        for pagina in range(CFG.get("paginas_gupy", 2)):
            try:
                r = requests.get(
                    "https://portal.api.gupy.io/api/v1/jobs",
                    params={"jobName": termo, "limit": 50, "offset": pagina * 50},
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=TIMEOUT,
                )
                r.raise_for_status()
                dados = r.json().get("data", [])
            except Exception as e:
                erro(f"Gupy '{termo}'", e)
                break
            lidas += len(dados)
            for j in dados:
                publicada = j.get("publishedDate")
                if publicada:
                    try:
                        dt = datetime.fromisoformat(publicada.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        if dt < limite:
                            continue
                    except ValueError:
                        pass
                remoto = bool(j.get("isRemoteWork")) or j.get("workplaceType") == "remote"
                local = ", ".join(x for x in [j.get("city"), j.get("state")] if x)
                vagas.append({
                    "id": "gupy:" + str(j.get("id")),
                    "titulo": limpar(j.get("name")),
                    "empresa": limpar(j.get("careerPageName")),
                    "local": local,
                    "texto": limpar(j.get("description")),
                    "url": j.get("jobUrl") or "",
                    "remoto": remoto,
                })
            if len(dados) < 50:
                break
    return vagas, lidas


def adzuna_liberada(state):
    """Adzuna tem limite diário no plano gratuito: consulta no máximo 1x por hora
    (ou sempre que a execução for manual)."""
    if os.getenv("EXECUCAO_MANUAL"):
        return True
    ultima = state.get("last_adzuna")
    if not ultima:
        return True
    try:
        return AGORA - datetime.fromisoformat(ultima) >= timedelta(minutes=55)
    except ValueError:
        return True


def buscar_adzuna():
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        return [], 0, False
    vagas, lidas = [], 0
    for q in CFG["buscas_adzuna"]:
        params = {
            "app_id": app_id, "app_key": app_key, "results_per_page": 50,
            "what": q["what"], "sort_by": "date",
            "max_days_old": CFG["max_dias_vaga"], "content-type": "application/json",
        }
        if q.get("where"):
            params["where"] = q["where"]
            params["distance"] = q.get("distance", 60)
        try:
            r = requests.get("https://api.adzuna.com/v1/api/jobs/br/search/1",
                             params=params, timeout=TIMEOUT)
            r.raise_for_status()
            dados = r.json().get("results", [])
        except Exception as e:
            erro(f"Adzuna '{q['what']}'", e)
            continue
        lidas += len(dados)
        for j in dados:
            vagas.append({
                "id": "adzuna:" + str(j.get("id")),
                "titulo": limpar(j.get("title")),
                "empresa": limpar((j.get("company") or {}).get("display_name")),
                "local": limpar((j.get("location") or {}).get("display_name")),
                "texto": limpar(j.get("description")),
                "url": j.get("redirect_url") or "",
                "remoto": False,
            })
    return vagas, lidas, True


# ---------------------------------------------------------------- filtros
def titulo_ok(v):
    t = norm(v["titulo"])
    if any(tem(x, t) for x in CFG["excluir_no_titulo"]):
        return False
    return any(tem(x, t) for x in CFG["titulos"])


def local_ok(v):
    local = norm(v["local"])
    amostra = norm(v["titulo"] + " " + v["texto"][:800])
    if v.get("remoto") or any(tem(m, amostra) or tem(m, local) for m in CFG["marcas_remoto"]):
        return True, "Remoto"
    for cidade in CFG["cidades_ok"]:
        if tem(cidade, local):
            return True, v["local"]
    return False, ""


def nivel_ingles(blob):
    """Devolve (penalidade, aviso). A Kamila não declara inglês, então avisamos."""
    if re.search(r"(ingles (avancado|fluente)|fluencia (em|no) ingles|advanced english|"
                 r"fluent english|english (fluency|advanced))", blob):
        return 3, "Pede inglês avançado/fluente"
    if re.search(r"(ingles intermediario|intermediate english)", blob):
        return 1, "Pede inglês intermediário"
    if re.search(r"(?<![a-z])(ingles|english)(?![a-z])", blob):
        return 0, "Menciona inglês (veja o nível na vaga)"
    return 0, ""


def avaliar(v):
    """(nota 0-10 ou None, pontos fortes, lacunas, aviso de inglês)."""
    if len(v["texto"]) < 200:
        return None, [], [], ""
    blob = norm(v["titulo"] + " " + v["texto"])
    achados = {t: w for t, w in CFG["meu_perfil"].items() if tem(t, blob)}
    nota = 10 * min(1.0, sum(achados.values()) / CFG["peso_para_nota_10"])
    if any(tem(x, norm(v["titulo"])) for x in CFG["bonus_nivel"]):
        nota += 1
    pen, aviso = nivel_ingles(blob)
    nota = max(0.0, min(10.0, nota - pen))
    fortes = sorted(achados, key=achados.get, reverse=True)
    lacunas = [t for t in CFG["radar"] if tem(t, blob)]
    return round(nota, 1), fortes, lacunas, aviso


# ---------------------------------------------------------------- segurança
def dominio_ok(url):
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not host:
        return False
    return any(host == d or host.endswith("." + d) for d in CFG["dominios_permitidos"])


def links_perigosos(urls):
    """Google Safe Browsing. Se a consulta falhar, levanta exceção: na dúvida,
    nenhum link é enviado."""
    perigosos = set()
    chave = os.environ["SAFE_BROWSING_KEY"]
    for i in range(0, len(urls), 100):
        lote = urls[i:i + 100]
        corpo = {
            "client": {"clientId": "robo-de-vagas", "clientVersion": "2.0"},
            "threatInfo": {
                "threatTypes": ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE",
                                "POTENTIALLY_HARMFUL_APPLICATION"],
                "platformTypes": ["ANY_PLATFORM"],
                "threatEntryTypes": ["URL"],
                "threatEntries": [{"url": u} for u in lote],
            },
        }
        r = requests.post("https://safebrowsing.googleapis.com/v4/threatMatches:find",
                          params={"key": chave}, json=corpo, timeout=TIMEOUT)
        r.raise_for_status()
        for m in r.json().get("matches", []):
            perigosos.add(m["threat"]["url"])
    return perigosos


# ---------------------------------------------------------------- Telegram
def telegram(texto):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
            json={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": texto,
                  "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=TIMEOUT)
        if not r.ok:
            print(f"Telegram respondeu {r.status_code}")
        return r.ok
    except requests.RequestException as e:
        erro("Telegram", e)
        return False


def montar_mensagem(v):
    esc = html.escape
    linhas = [f"🎯 <b>{esc(v['titulo'])}</b>",
              f"🏢 {esc(v['empresa'] or 'Empresa não informada')} · 📍 {esc(v['local_final'])}"]
    if v["nota"] is None:
        linhas.append("⚪ Descrição curta ou indisponível: abra a vaga para avaliar.")
    else:
        linhas.append(f"⭐ Compatibilidade: <b>{v['nota']}/10</b>")
        if v["fortes"]:
            linhas.append("✅ Seu currículo cobre: " + esc(", ".join(v["fortes"][:6])))
        if v["lacunas"]:
            linhas.append("💡 A vaga cita e seu currículo não: " + esc(", ".join(v["lacunas"][:5])))
        if v["aviso_ingles"]:
            linhas.append("⚠️ " + esc(v["aviso_ingles"]))
    linhas.append(f"🔒 Link verificado no Google Safe Browsing · {esc(urlparse(v['url']).hostname or '')}")
    linhas.append(esc(v["url"]))
    return "\n".join(linhas)


# ---------------------------------------------------------------- estado
def carregar_estado():
    if not os.path.exists(STATE_PATH):
        return None
    with open(STATE_PATH, encoding="utf-8") as f:
        return json.load(f)


def salvar_estado(state):
    state["ids"] = state["ids"][-6000:]
    state["keys"] = state["keys"][-6000:]
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f)


# ---------------------------------------------------------------- execução
def main():
    for var in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SAFE_BROWSING_KEY"):
        if not os.getenv(var):
            sys.exit(f"Falta configurar o segredo {var}.")

    manual = bool(os.getenv("EXECUCAO_MANUAL"))
    state = carregar_estado()
    primeira = state is None
    state = state or {"ids": [], "keys": [], "last_adzuna": None}
    ids_vistos, chaves_vistas = set(state["ids"]), set(state["keys"])

    vagas_g, lidas_g = buscar_gupy()
    vagas_a, lidas_a, adz_ativa = [], 0, False
    if adzuna_liberada(state):
        vagas_a, lidas_a, adz_ativa = buscar_adzuna()
        if adz_ativa:
            state["last_adzuna"] = AGORA.isoformat()

    novas, ids_lote, chaves_lote = [], set(), set()
    for v in vagas_g + vagas_a:
        k = chave_vaga(v)
        if (not v["url"] or v["id"] in ids_vistos or v["id"] in ids_lote
                or k in chaves_vistas or k in chaves_lote):
            continue
        ids_lote.add(v["id"])
        chaves_lote.add(k)
        novas.append(v)

    descartadas, candidatas = [], []
    for v in novas:
        if not titulo_ok(v):
            descartadas.append(v); continue
        ok, local = local_ok(v)
        if not ok:
            descartadas.append(v); continue
        nota, fortes, lacunas, aviso = avaliar(v)
        if nota is not None and nota < CFG["nota_minima"]:
            descartadas.append(v); continue
        if not dominio_ok(v["url"]):
            print("Link fora da lista de sites permitidos; descartado.")
            descartadas.append(v); continue
        v.update(local_final=local, nota=nota, fortes=fortes, lacunas=lacunas,
                 aviso_ingles=aviso)
        candidatas.append(v)

    def marcar(lista):
        for v in lista:
            state["ids"].append(v["id"])
            state["keys"].append(chave_vaga(v))

    marcar(descartadas)
    enviados, falha_seguranca = 0, False
    limite_envio = CFG["max_envios_primeira_execucao"] if primeira else CFG["max_envios_por_execucao"]

    if candidatas:
        try:
            perigosos = links_perigosos([v["url"] for v in candidatas])
        except Exception as e:
            erro("Safe Browsing", e)
            falha_seguranca = True
            perigosos = None
        if perigosos is not None:
            candidatas.sort(key=lambda v: (v["nota"] is not None, v["nota"] or 0), reverse=True)
            if primeira:
                telegram("🤖 <b>Robô de vagas ativado!</b> Daqui para frente aviso aqui, assim que "
                         "aparecerem, as vagas que combinam com o seu perfil, com nota de "
                         "compatibilidade e checagem de segurança dos links. Seguem as melhores de agora:")
            for v in candidatas:
                if v["url"] in perigosos:
                    print("Link marcado como perigoso; descartado.")
                    marcar([v]); continue
                if enviados >= limite_envio:
                    if primeira:
                        marcar([v])  # na 1ª execução não acumulamos fila
                    continue       # nas demais, fica para a próxima execução
                if telegram(montar_mensagem(v)):
                    marcar([v])
                    enviados += 1
    elif primeira:
        telegram("🤖 <b>Robô de vagas ativado!</b> Ainda não há vagas novas compatíveis; "
                 "assim que surgirem, aviso aqui.")

    salvar_estado(state)

    resumo = (f"Gupy lidas: {lidas_g} · Adzuna lidas: "
              f"{lidas_a if adz_ativa else 'não consultada'} · novas: {len(novas)} · "
              f"compatíveis: {len(candidatas)} · enviadas: {enviados}")
    print(resumo)
    if manual:
        extra = "\n⚠️ A checagem de segurança falhou: nada foi enviado." if falha_seguranca else ""
        if lidas_g == 0:
            extra += "\n⚠️ O Gupy não devolveu vagas: confira o registro da execução no GitHub."
        telegram("🛠️ <b>Execução manual</b>\n" + html.escape(resumo) + extra)


if __name__ == "__main__":
    main()
