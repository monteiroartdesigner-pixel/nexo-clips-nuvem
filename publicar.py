"""NEXO Clips na nuvem: publica no Instagram os Reels que o PC deixou prontos (pedido do dono em 30/11/2026).

Roda no GitHub Actions, nos horarios da agenda, mesmo com o PC desligado. O PC envia o video para a Meta antes da hora
(o conteiner vale 24 h) e escreve agenda.json; aqui so damos o "publicar" (media_publish) quando chega a hora e
anotamos o resultado em feito.json, que o PC le depois. So biblioteca padrao. Nunca imprime o token.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = os.environ["IG_BASE"].rstrip("/")
TOKEN = os.environ["IG_TOKEN"]
IG_USER = os.environ["IG_USER_ID"]
VALIDADE = timedelta(hours=24)       # depois disso o conteiner da Meta expira


def chamar(metodo: str, caminho: str, dados: dict | None = None) -> tuple[int, dict]:
    params = {**(dados or {}), "access_token": TOKEN}
    url = f"{BASE}/{caminho}"
    corpo = None
    if metodo == "GET":
        url += "?" + urllib.parse.urlencode(params)
    else:
        corpo = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=corpo, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, {"error": {"message": f"rede: {e.__class__.__name__}"}}


def erro(resp: dict) -> str:
    e = resp.get("error") if isinstance(resp, dict) else None
    return str((e or {}).get("message") or e or resp)[:300]


def main() -> None:
    agenda = json.load(open("agenda.json", encoding="utf-8"))
    feito = json.load(open("feito.json", encoding="utf-8")) if os.path.exists("feito.json") else {}
    agora = datetime.now(timezone.utc)
    mudou = False
    for post in sorted(agenda.get("posts", []), key=lambda p: p["quando"]):
        pid = str(post["id"])
        if pid in feito:
            continue
        quando = datetime.fromisoformat(post["quando"])
        if quando > agora:
            continue
        criado = datetime.fromisoformat(post["preparado_em"])
        if agora - criado > VALIDADE:
            feito[pid] = {"erro": "conteiner expirado (mais de 24 h)", "em": agora.isoformat(timespec="seconds")}
            mudou = True
            continue
        cod, st = chamar("GET", post["conteiner"], {"fields": "status_code"})
        status = st.get("status_code", "")
        if status == "PUBLISHED":
            feito[pid] = {"ja_publicado": True, "em": agora.isoformat(timespec="seconds")}
            mudou = True
            continue
        if status in ("ERROR", "EXPIRED"):
            feito[pid] = {"erro": f"conteiner {status}", "em": agora.isoformat(timespec="seconds")}
            mudou = True
            continue
        if status != "FINISHED":
            print(f"#{pid}: conteiner ainda nao pronto ({cod} {status or erro(st)}); tenta na proxima rodada")
            continue
        cod, r = chamar("POST", f"{IG_USER}/media_publish", {"creation_id": post["conteiner"]})
        if cod == 200 and r.get("id"):
            feito[pid] = {"media_id": r["id"], "em": agora.isoformat(timespec="seconds")}
            print(f"#{pid}: publicado ({r['id']})")
        else:
            print(f"#{pid}: falhou ao publicar ({cod}): {erro(r)}")
            if 400 <= cod < 500 and cod != 429:
                feito[pid] = {"erro": f"media_publish {cod}: {erro(r)}", "em": agora.isoformat(timespec="seconds")}
        mudou = True
    if mudou:
        with open("feito.json", "w", encoding="utf-8") as f:
            json.dump(feito, f, ensure_ascii=False, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
