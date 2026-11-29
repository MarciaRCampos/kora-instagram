"""Agendador da Kora EduTech: publica no Instagram, no Facebook e no LinkedIn os posts de agenda/posts.yaml.

Roda no GitHub Actions a cada 15 minutos. Também pode rodar à mão:
    python agendador/publicar.py --validar      # confere a agenda e os arquivos, sem publicar
    python agendador/publicar.py --simular      # mostra o que publicaria agora, sem publicar
    python agendador/publicar.py                # publica o que estiver na hora

Segredos (GitHub > Settings > Secrets and variables > Actions):
    META_PAGE_TOKEN      token da Página da Kora no Facebook (vale para o Instagram ligado a ela)
    META_PAGE_ID         ID da Página do Facebook
    META_IG_ID           ID da conta do Instagram (profissional) ligada à Página
    LINKEDIN_TOKEN       token do LinkedIn com w_member_social (+ openid e profile)
Nenhum token é impresso no registro: o repositório é público.
"""
import json, os, re, sys, time, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import requests, yaml

RAIZ = Path(__file__).resolve().parent.parent
AGENDA = RAIZ / "agenda" / "posts.yaml"
ESTADO = RAIZ / "estado" / "publicados.json"
FUSO = ZoneInfo("America/Sao_Paulo")
GRAPH = "https://graph.facebook.com/v26.0"
LI_API = "https://api.linkedin.com"
LI_VERSAO = "202608"
MIDIA_BASE = os.environ.get("MIDIA_BASE", "https://marciarcampos.github.io/kora-instagram").rstrip("/")
TIPOS = {"imagem", "carrossel", "reel", "story"}
REDES = {"instagram", "facebook", "linkedin"}
TENTATIVAS = 3
JANELA_HORAS = 24          # posts atrasados mais que isso não saem sozinhos (evita surpresa)


class ErroPost(Exception):
    pass


# ----------------------------------------------------------------- agenda e estado
def carregar_agenda():
    if not AGENDA.exists():
        return []
    dados = yaml.safe_load(AGENDA.read_text(encoding="utf-8")) or []
    return dados


def validar(posts):
    erros, ids = [], set()
    for i, p in enumerate(posts, 1):
        nome = p.get("id", f"post {i}")
        if not p.get("id"):
            erros.append(f"{nome}: falta 'id'")
        elif p["id"] in ids:
            erros.append(f"{nome}: 'id' repetido")
        ids.add(p.get("id"))
        try:
            quando(p)
        except Exception:
            erros.append(f"{nome}: 'quando' deve ser 'AAAA-MM-DD HH:MM' (horário de Brasília)")
        if p.get("tipo") not in TIPOS:
            erros.append(f"{nome}: 'tipo' deve ser um de {sorted(TIPOS)}")
        redes = set(p.get("redes") or [])
        if not redes or not redes <= REDES:
            erros.append(f"{nome}: 'redes' deve ter só {sorted(REDES)}")
        if p.get("tipo") == "story" and "linkedin" in redes:
            erros.append(f"{nome}: o LinkedIn não tem Stories")
        midia = p.get("midia") or []
        if not midia:
            erros.append(f"{nome}: falta 'midia'")
        for m in midia:
            if not (RAIZ / m).exists() and not ja_publicado_tudo(p):
                erros.append(f"{nome}: arquivo não encontrado: {m}")
        if p.get("tipo") == "carrossel" and not 2 <= len(midia) <= 10:
            erros.append(f"{nome}: carrossel precisa de 2 a 10 imagens")
        if p.get("tipo") in {"reel", "story", "imagem"} and len(midia) != 1:
            erros.append(f"{nome}: '{p.get('tipo')}' usa exatamente 1 arquivo")
        if p.get("tipo") == "reel" and not str(midia[0] if midia else "").lower().endswith(".mp4"):
            erros.append(f"{nome}: Reel precisa de vídeo .mp4")
    return erros


def quando(p):
    return dt.datetime.strptime(str(p["quando"]), "%Y-%m-%d %H:%M").replace(tzinfo=FUSO)


ESTADO_CACHE = None
def estado():
    global ESTADO_CACHE
    if ESTADO_CACHE is None:
        ESTADO_CACHE = json.loads(ESTADO.read_text(encoding="utf-8")) if ESTADO.exists() else {}
    return ESTADO_CACHE


def salvar_estado():
    ESTADO.parent.mkdir(exist_ok=True)
    ESTADO.write_text(json.dumps(estado(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ja_publicado_tudo(p):
    st = estado().get(p.get("id"), {})
    return all(st.get(r, {}).get("ok") for r in (p.get("redes") or []))


def url_midia(caminho):
    return f"{MIDIA_BASE}/{caminho}"


def eh_video(caminho):
    return caminho.lower().endswith((".mp4", ".mov"))


def legenda(p, rede):
    return (p.get(f"legenda_{rede}") or p.get("legenda") or "").strip()


# ----------------------------------------------------------------- HTTP com mensagens claras
def pedir(metodo, url, **kw):
    for tentativa in range(3):
        r = requests.request(metodo, url, timeout=120, **kw)
        if r.status_code in (429, 500, 502, 503, 504) and tentativa < 2:
            time.sleep(10 * (tentativa + 1)); continue
        if r.status_code >= 400:
            try:
                det = r.json().get("error", r.json())
                msg = det.get("message") if isinstance(det, dict) else str(det)
            except Exception:
                msg = r.text[:300]
            raise ErroPost(f"{r.status_code} em {url.split('?')[0].replace(GRAPH, '')}: {msg}")
        return r
    raise ErroPost("sem resposta do servidor")


# ----------------------------------------------------------------- Instagram
def ig(caminho, token, **dados):
    return pedir("POST", f"{GRAPH}/{caminho}", data={**dados, "access_token": token}).json()


def ig_esperar(container, token, limite=600):
    t0 = time.time()
    while time.time() - t0 < limite:
        r = pedir("GET", f"{GRAPH}/{container}", params={"fields": "status_code,status", "access_token": token}).json()
        s = r.get("status_code")
        if s == "FINISHED":
            return
        if s in ("ERROR", "EXPIRED"):
            raise ErroPost(f"Instagram não processou a mídia: {r.get('status')}")
        time.sleep(10)
    raise ErroPost("Instagram demorou demais para processar o vídeo")


def publicar_instagram(p):
    token, conta = os.environ["META_PAGE_TOKEN"], os.environ["META_IG_ID"]
    tipo, midia, texto = p["tipo"], p["midia"], legenda(p, "instagram")
    base = {"is_ai_generated": "false"}
    if tipo == "imagem":
        c = ig(f"{conta}/media", token, image_url=url_midia(midia[0]), caption=texto, **({"alt_text": p["alt"]} if p.get("alt") else {}))["id"]
    elif tipo == "reel":
        extra = {"thumb_offset": str(p["capa_ms"])} if p.get("capa_ms") else {}
        c = ig(f"{conta}/media", token, media_type="REELS", video_url=url_midia(midia[0]), caption=texto, share_to_feed="true", **extra, **base)["id"]
        ig_esperar(c, token)
    elif tipo == "story":
        campo = "video_url" if eh_video(midia[0]) else "image_url"
        c = ig(f"{conta}/media", token, media_type="STORIES", **{campo: url_midia(midia[0])})["id"]
        if eh_video(midia[0]):
            ig_esperar(c, token)
    else:  # carrossel
        filhos = []
        for m in midia:
            campo = {"media_type": "VIDEO", "video_url": url_midia(m)} if eh_video(m) else {"image_url": url_midia(m)}
            f = ig(f"{conta}/media", token, is_carousel_item="true", **campo)["id"]
            if eh_video(m):
                ig_esperar(f, token)
            filhos.append(f)
        c = ig(f"{conta}/media", token, media_type="CAROUSEL", children=",".join(filhos), caption=texto)["id"]
        ig_esperar(c, token)
    pub = ig(f"{conta}/media_publish", token, creation_id=c)["id"]
    try:
        link = pedir("GET", f"{GRAPH}/{pub}", params={"fields": "permalink", "access_token": token}).json().get("permalink")
    except ErroPost:
        link = None
    return link or f"https://www.instagram.com/koraedutech/"


# ----------------------------------------------------------------- Facebook
def fb_video(tipo_ep, pagina, token, url, descricao=None):
    """Reels e Stories em vídeo: start -> upload pelo endereço público -> finish."""
    ini = pedir("POST", f"{GRAPH}/{pagina}/{tipo_ep}", data={"upload_phase": "start", "access_token": token}).json()
    vid = ini["video_id"]
    pedir("POST", ini.get("upload_url") or f"https://rupload.facebook.com/video-upload/v26.0/{vid}",
          headers={"Authorization": f"OAuth {token}", "file_url": url})
    fim = {"upload_phase": "finish", "video_id": vid, "access_token": token}
    if tipo_ep == "video_reels":
        fim.update(video_state="PUBLISHED", description=descricao or "")
    pedir("POST", f"{GRAPH}/{pagina}/{tipo_ep}", data=fim)
    return vid


def publicar_facebook(p):
    token, pagina = os.environ["META_PAGE_TOKEN"], os.environ["META_PAGE_ID"]
    tipo, midia, texto = p["tipo"], p["midia"], legenda(p, "facebook")
    if tipo == "imagem":
        r = pedir("POST", f"{GRAPH}/{pagina}/photos", data={"url": url_midia(midia[0]), "message": texto, "access_token": token}).json()
        return f"https://facebook.com/{r.get('post_id') or r['id']}"
    if tipo == "carrossel":
        ids = [pedir("POST", f"{GRAPH}/{pagina}/photos", data={"url": url_midia(m), "published": "false", "access_token": token}).json()["id"] for m in midia]
        dados = {"message": texto, "access_token": token}
        for i, f in enumerate(ids):
            dados[f"attached_media[{i}]"] = json.dumps({"media_fbid": f})
        r = pedir("POST", f"{GRAPH}/{pagina}/feed", data=dados).json()
        return f"https://facebook.com/{r['id']}"
    if tipo == "reel":
        vid = fb_video("video_reels", pagina, token, url_midia(midia[0]), texto)
        return f"https://facebook.com/reel/{vid}"
    # story
    if eh_video(midia[0]):
        fb_video("video_stories", pagina, token, url_midia(midia[0]))
    else:
        foto = pedir("POST", f"{GRAPH}/{pagina}/photos", data={"url": url_midia(midia[0]), "published": "false", "access_token": token}).json()["id"]
        pedir("POST", f"{GRAPH}/{pagina}/photo_stories", data={"photo_id": foto, "access_token": token})
    return f"https://facebook.com/{pagina}"


# ----------------------------------------------------------------- LinkedIn (perfil pessoal)
RESERVADOS = re.compile(r"([\\|{}@\[\]()<>#*_~])")
def texto_linkedin(t):
    """O LinkedIn usa 'little text': escapa símbolos reservados e transforma #tag em hashtag."""
    partes, pos = [], 0
    for m in re.finditer(r"#(\w+)", t):
        partes.append(RESERVADOS.sub(r"\\\1", t[pos:m.start()]))
        partes.append("{hashtag|\\#|" + m.group(1) + "}")
        pos = m.end()
    partes.append(RESERVADOS.sub(r"\\\1", t[pos:]))
    return "".join(partes)


def li_cab(token, json_=True):
    h = {"Authorization": f"Bearer {token}", "LinkedIn-Version": LI_VERSAO, "X-Restli-Protocol-Version": "2.0.0"}
    if json_:
        h["Content-Type"] = "application/json"
    return h


def li_autor(token):
    if os.environ.get("LINKEDIN_PERSON_URN"):
        return os.environ["LINKEDIN_PERSON_URN"]
    sub = pedir("GET", f"{LI_API}/v2/userinfo", headers={"Authorization": f"Bearer {token}"}).json()["sub"]
    return f"urn:li:person:{sub}"


def li_imagem(token, autor, caminho):
    r = pedir("POST", f"{LI_API}/rest/images?action=initializeUpload", headers=li_cab(token),
              json={"initializeUploadRequest": {"owner": autor}}).json()["value"]
    pedir("PUT", r["uploadUrl"], headers={"Authorization": f"Bearer {token}"}, data=(RAIZ / caminho).read_bytes())
    return r["image"]


def li_video(token, autor, caminho):
    dados = (RAIZ / caminho).read_bytes()
    r = pedir("POST", f"{LI_API}/rest/videos?action=initializeUpload", headers=li_cab(token),
              json={"initializeUploadRequest": {"owner": autor, "fileSizeBytes": len(dados), "uploadCaptions": False, "uploadThumbnail": False}}).json()["value"]
    etags = []
    for parte in r["uploadInstructions"]:
        up = pedir("PUT", parte["uploadUrl"], headers={"Content-Type": "application/octet-stream"},
                   data=dados[parte["firstByte"]:parte["lastByte"] + 1])
        etags.append(up.headers.get("etag", "").strip('"'))
    pedir("POST", f"{LI_API}/rest/videos?action=finalizeUpload", headers=li_cab(token),
          json={"finalizeUploadRequest": {"video": r["video"], "uploadToken": r.get("uploadToken", ""), "uploadedPartIds": etags}})
    time.sleep(30)   # dá tempo do LinkedIn processar o vídeo
    return r["video"]


def publicar_linkedin(p):
    token = os.environ["LINKEDIN_TOKEN"]
    autor = li_autor(token)
    tipo, midia = p["tipo"], p["midia"]
    corpo = {"author": autor, "commentary": texto_linkedin(legenda(p, "linkedin")), "visibility": "PUBLIC",
             "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
             "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
    if tipo == "carrossel":
        corpo["content"] = {"multiImage": {"images": [{"id": li_imagem(token, autor, m), "altText": p.get("alt", "")} for m in midia]}}
    elif eh_video(midia[0]):
        corpo["content"] = {"media": {"id": li_video(token, autor, midia[0]), "title": p.get("titulo", "Kora EduTech")}}
    else:
        corpo["content"] = {"media": {"id": li_imagem(token, autor, midia[0]), "altText": p.get("alt", "")}}
    r = pedir("POST", f"{LI_API}/rest/posts", headers=li_cab(token), json=corpo)
    urn = r.headers.get("x-restli-id", "")
    return f"https://www.linkedin.com/feed/update/{urn}" if urn else "https://www.linkedin.com/in/"


PUBLICAR = {"instagram": publicar_instagram, "facebook": publicar_facebook, "linkedin": publicar_linkedin}
SEGREDOS = {"instagram": ["META_PAGE_TOKEN", "META_IG_ID"], "facebook": ["META_PAGE_TOKEN", "META_PAGE_ID"], "linkedin": ["LINKEDIN_TOKEN"]}


def limpar(posts):
    """Apaga a mídia dos posts já publicados em todas as redes (as redes guardam a própria cópia)."""
    em_uso = {m for p in posts if not ja_publicado_tudo(p) for m in (p.get("midia") or [])}
    for p in posts:
        if ja_publicado_tudo(p):
            for m in p.get("midia") or []:
                arq = RAIZ / m
                if m not in em_uso and arq.exists():
                    arq.unlink()
                    print("Mídia apagada (já publicada):", m)


# ----------------------------------------------------------------- rodada
def main():
    posts = carregar_agenda()
    erros = validar(posts)
    if "--validar" in sys.argv:
        print("\n".join(erros) if erros else f"Agenda ok: {len(posts)} posts.")
        sys.exit(1 if erros else 0)
    invalidos = {e.split(":")[0] for e in erros}
    for e in erros:
        print("Agenda com problema (post ignorado):", e)
    agora = dt.datetime.now(FUSO)
    simular = "--simular" in sys.argv
    falhas, feitos = [], []
    for p in sorted(posts, key=lambda x: str(x.get("quando"))):
        try:
            hora = quando(p)
        except Exception:
            continue
        if p.get("id") in invalidos:
            continue
        if hora > agora or agora - hora > dt.timedelta(hours=JANELA_HORAS):
            continue
        st = estado().setdefault(p["id"], {})
        for rede in p["redes"]:
            r = st.setdefault(rede, {"ok": False, "tentativas": 0})
            if r["ok"] or r["tentativas"] >= TENTATIVAS:
                continue
            if simular:
                print(f"[simulação] publicaria {p['id']} no {rede}"); continue
            faltam = [s for s in SEGREDOS[rede] if not os.environ.get(s)]
            if faltam:
                print(f"{p['id']} · {rede}: ainda não configurado ({', '.join(faltam)})"); continue
            r["tentativas"] += 1
            try:
                r["url"] = PUBLICAR[rede](p)
                r.update(ok=True, publicado_em=dt.datetime.now(FUSO).strftime("%Y-%m-%d %H:%M"))
                r.pop("erro", None)
                feitos.append(f"{p['id']} · {rede}: {r['url']}")
            except (ErroPost, KeyError, requests.RequestException) as e:
                r["erro"] = str(e)[:400]
                falhas.append(f"{p['id']} · {rede} (tentativa {r['tentativas']}/{TENTATIVAS}): {r['erro']}")
            salvar_estado()
    if not simular:
        limpar(posts)
    for f in feitos:
        print("Publicado:", f)
    for f in falhas:
        print("ERRO:", f)
    if not feitos and not falhas:
        print("Nada para publicar agora.")
    # erro definitivo (3 tentativas) faz a rodada falhar, e o GitHub manda e-mail
    definitivos = [f for f in falhas if f"{TENTATIVAS}/{TENTATIVAS}" in f]
    sys.exit(1 if definitivos else 0)


if __name__ == "__main__":
    main()
