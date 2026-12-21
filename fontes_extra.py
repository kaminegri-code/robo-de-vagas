"""Fontes extras do robô: Gupy (endereço alternativo) Remotive e Jooble (opcional)."""
import os

import requests

import vagas

TIMEOUT = 20
DIAG = {}


def _get(nome, url, **kw):
    try:
        r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": "Mozilla/5.0"}, **kw)
        DIAG[nome] = f"HTTP {r.status_code}"
        r.raise_for_status()
        return r.json()
    except Exception as e:
        DIAG.setdefault(nome, type(e).__name__)
        return None


def gupy_alternativa():
    """Endereço antigo da Gupy (/api/job com 'name'), usado se o novo vier vazio."""
    vagas_, lidas = [], 0
    for termo in vagas.CFG["buscas_gupy"]:
        dados = _get("Gupy alt", "https://portal.api.gupy.io/api/job",
                     params={"name": termo, "limit": 50, "offset": 0})
        for j in (dados or {}).get("data", []):
            lidas += 1
            vagas_.append({
                "id": "gupy:" + str(j.get("id")),
                "titulo": vagas.limpar(j.get("name")),
                "empresa": vagas.limpar(j.get("careerPageName")),
                "local": ", ".join(x for x in [j.get("city"), j.get("state")] if x),
                "texto": vagas.limpar(j.get("description")),
                "url": j.get("jobUrl") or "",
                "remoto": bool(j.get("isRemoteWork")),
            })
    DIAG["Gupy alt lidas"] = lidas
    return vagas_, lidas


def remotive():
    vagas_, lidas = [], 0
    for termo in ("project manager", "program manager", "scrum master", "pmo"):
        dados = _get("Remotive", "https://remotive.com/api/remote-jobs",
                     params={"search": termo, "limit": 50})
        for j in (dados or {}).get("jobs", []):
            lidas += 1
            loc = (j.get("candidate_required_location") or "").lower()
            if not any(x in loc for x in ("worldwide", "anywhere", "latam", "latin", "brazil", "brasil", "americas")):
                continue
            vagas_.append({
                "id": "remotive:" + str(j.get("id")),
                "titulo": vagas.limpar(j.get("title")),
                "empresa": vagas.limpar(j.get("company_name")),
                "local": "Remoto",
                "texto": vagas.limpar(j.get("description"))[:1500],
                "url": j.get("url") or "",
                "remoto": True,
            })
    DIAG["Remotive lidas"] = lidas
    return vagas_, lidas


def jooble():
    chave = os.getenv("JOOBLE_KEY")
    if not chave:
        DIAG["Jooble"] = "sem chave"
        return [], 0
    vagas_, lidas = [], 0
    buscas = [("gerente de projetos", "Caxias do Sul"), ("coordenador de projetos", "Caxias do Sul"),
              ("PMO", "Caxias do Sul"), ("analista de projetos senior", "Caxias do Sul"),
              ("gerente de projetos remoto", ""), ("PMO remoto", ""),
              ("coordenador de projetos home office", "")]
    for termo, onde in buscas:
        try:
            r = requests.post(f"https://jooble.org/api/{chave}", timeout=TIMEOUT,
                              json={"keywords": termo, "location": onde, "page": 1})
            DIAG["Jooble"] = f"HTTP {r.status_code}"
            r.raise_for_status()
            lista = r.json().get("jobs", [])
        except Exception as e:
            DIAG.setdefault("Jooble", type(e).__name__)
            continue
        for j in lista:
            lidas += 1
            vagas_.append({
                "id": "jooble:" + str(j.get("id")),
                "titulo": vagas.limpar(j.get("title")),
                "empresa": vagas.limpar(j.get("company")),
                "local": vagas.limpar(j.get("location")),
                "texto": vagas.limpar(j.get("snippet")),
                "url": j.get("link") or "",
                "remoto": False,
            })
    DIAG["Jooble lidas"] = lidas
    return vagas_, lidas


def todas(gupy_original):
    """Junta Gupy + extras e devolve (vagas, total_lidas) como o robô espera."""
    todas_, total = [], 0
    g, lg = gupy_original()
    DIAG["Gupy lidas"] = lg
    todas_ += g
    total += lg
    if lg == 0:
        g2, l2 = gupy_alternativa()
        todas_ += g2
        total += l2
    for fonte in (remotive, jooble):
        try:
            v, n = fonte()
        except Exception as e:
            DIAG[fonte.__name__] = type(e).__name__
            continue
        todas_ += v
        total += n
    return todas_, total
