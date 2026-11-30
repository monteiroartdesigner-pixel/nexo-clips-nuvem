"""NEXO Clips na nuvem: publica no Instagram os Reels que o PC deixou prontos (pedido do dono em 30/11/2026).

Roda no GitHub Actions, de plantao (--vigia: uma rodada de ate 6 h que chama a seguinte), mesmo com o PC desligado. O PC envia o video para a Meta antes da hora
(o conteiner vale 24 h) e escreve agenda.json; aqui so damos o "publicar" (media_publish) quando chega a hora e
anotamos o resultado em feito.json, que o PC le depois. So biblioteca padrao. Nunca imprime o token.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = os.environ["IG_BASE"].rstrip("/")
TOKEN = os.environ["IG_TOKEN"]
IG_USER = os.environ["IG_USER_ID"]
VALIDADE = timedelta(hours=24)       # depois disso o conteiner da Meta expira
PLANTAO_MIN = int(os.environ.get("PLANTAO_MIN") or 330)   # o GitHub corta a rodada em 6 h
VOLTA_S = 60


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


def main() -> bool:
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
    return mudou


def git(*args: str) -> bool:
    return subprocess.run(["git", *args], capture_output=True, text=True).returncode == 0


def guardar() -> None:
    """Sobe o feito.json para o repositorio (o PC le dali). Tenta 3 vezes, puxando a agenda nova antes."""
    git("add", "feito.json")
    if git("diff", "--cached", "--quiet"):
        return
    git("commit", "-q", "-m", "Instagram: resultado da publicacao")
    for _ in range(3):
        if git("pull", "-q", "--rebase") and git("push", "-q"):
            return
        time.sleep(5)
    print("nao conseguiu subir o feito.json; tenta de novo na proxima volta")


def vigia() -> None:
    """Fica de plantao (o cron do GitHub falha muito, 30/11/2026): a cada minuto puxa a agenda, publica o que
    venceu e guarda o resultado. Perto do limite de 6 h do GitHub, chama a proxima rodada e sai."""
    git("config", "user.name", "nexo-clips-nuvem")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    fim = time.time() + PLANTAO_MIN * 60
    while time.time() < fim:
        git("pull", "-q", "--rebase")
        try:
            if main():
                guardar()
        except Exception as e:  # noqa: BLE001 - agenda pela metade, rede: tenta na proxima volta
            print(f"volta com erro: {e.__class__.__name__}: {str(e)[:200]}")
        time.sleep(VOLTA_S)
    r = subprocess.run(["gh", "workflow", "run", "publicar-instagram.yml", "--ref", "main"],
                       capture_output=True, text=True)
    print("proxima rodada chamada" if r.returncode == 0 else f"nao chamou a proxima rodada: {r.stderr[:200]}")


if __name__ == "__main__":
    vigia() if "--vigia" in sys.argv else main()
