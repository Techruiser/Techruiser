#!/usr/bin/env python3
"""Gera os painéis SVG do perfil e o README.md. Só biblioteca padrão.

Teste local sem rede:  python3 scripts/build.py --demo
"""
import argparse
import base64
import html
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
W = 840
AGENT = "wired-profile/1.0"
# hash da imagem "sem capa" padrão do Last.fm (uma estrela cinza)
NO_COVER = "2a96cbd8b46e442fc41c2b86b821562f"


def warn(msg):
    print(f"::warning::{msg}", file=sys.stderr)


# ---------------------------------------------------------------- rede

def fetch(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(), r.headers.get_content_type()


def github(path, token):
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return json.loads(fetch("https://api.github.com" + path, headers)[0])


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def get_commits(user, token, ignore, limit=6):
    """Commits reais dos repositórios públicos do usuário, mais novos primeiro."""
    q = urllib.parse.quote(user)
    repos = github(f"/users/{q}/repos?sort=pushed&per_page=30&type=owner", token)
    skip = {user.lower()} | {r.lower() for r in ignore}
    found, visited = [], 0
    for repo in repos:
        if repo["name"].lower() in skip or repo.get("private"):
            continue
        try:
            items = github(f"/repos/{repo['full_name']}/commits?author={q}&per_page={limit}", token)
        except Exception as e:  # repositório vazio responde 409
            warn(f"{repo['name']}: {e}")
            continue
        for c in items:
            info = c["commit"]
            lines = info["message"].strip().splitlines()
            found.append({
                "repo": repo["name"],
                "msg": lines[0] if lines else "(sem mensagem)",
                "sha": c["sha"][:7],
                "date": parse_iso(info["committer"]["date"]),
                "desc": repo.get("description") or "",
            })
        visited += 1
        if visited == 10:
            break
    found.sort(key=lambda c: c["date"], reverse=True)
    return found[:limit]


def parse_tracks(data):
    items = data["recenttracks"]["track"]
    if isinstance(items, dict):
        items = [items]
    out = []
    for t in items:
        images = {i.get("size"): i.get("#text", "") for i in t.get("image", [])}
        uts = t.get("date", {}).get("uts")
        out.append({
            "name": t.get("name", "?"),
            "artist": t.get("artist", {}).get("#text", "?"),
            "album": t.get("album", {}).get("#text", ""),
            "now": t.get("@attr", {}).get("nowplaying") == "true",
            "date": datetime.fromtimestamp(int(uts), timezone.utc) if uts else None,
            "image": images.get("large") or images.get("medium") or "",
        })
    return out


def get_tracks(user, key):
    query = urllib.parse.urlencode({
        "method": "user.getrecenttracks", "user": user,
        "api_key": key, "format": "json", "limit": 6,
    })
    return parse_tracks(json.loads(fetch("https://ws.audioscrobbler.com/2.0/?" + query)[0]))


def get_cover(url):
    """Baixa a capa e embute no SVG (imagem externa não carrega dentro de SVG)."""
    parts = urllib.parse.urlparse(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or NO_COVER in url:
        return None
    if not (host.endswith(".fastly.net") or host.endswith(".last.fm")):
        return None
    try:
        body, kind = fetch(url)
    except Exception as e:
        warn(f"capa: {e}")
        return None
    if kind not in ("image/jpeg", "image/png", "image/gif", "image/webp") or len(body) > 500_000:
        return None
    return f"data:{kind};base64,{base64.b64encode(body).decode()}"


# ---------------------------------------------------------------- texto

def clean(s):
    s = re.sub(r"\s+", " ", str(s))
    return "".join(ch for ch in s if unicodedata.category(ch)[0] != "C").strip()


def esc(s):
    return html.escape(clean(s), quote=True)


def width(ch):
    return 1.7 if unicodedata.east_asian_width(ch) in "WF" else 1


def fit(s, size, max_px):
    """Corta o texto para caber (Courier: cada letra = 0.6 * tamanho)."""
    s = clean(s)
    cells = max_px / (size * 0.6)
    if sum(map(width, s)) <= cells:
        return esc(s)
    out, used = "", 1
    for ch in s:
        used += width(ch)
        if used > cells:
            break
        out += ch
    return esc(out.rstrip()) + "…"


# ---------------------------------------------------------------- desenho

def font_css():
    css = ""
    for weight in (400, 700):
        data = (ROOT / "assets" / f"courier-prime-latin-{weight}-normal.woff2").read_bytes()
        css += ("@font-face{font-family:'CP';font-weight:%d;src:url(data:font/woff2;base64,%s) "
                "format('woff2')}" % (weight, base64.b64encode(data).decode()))
    return css


BASE_CSS = """
text{font-family:'CP','Courier New',monospace;font-size:15px;fill:#cfc6dc}
.b{font-weight:700}.d{fill:#7d6e98}.v{fill:#b092e0}.r{fill:#d0537c}.w{fill:#f1ecf8}
.s{font-size:13px}.l{font-size:25px}
.blink{animation:blink 1.4s steps(1) infinite}@keyframes blink{50%{opacity:.15}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}.move{display:none}}
"""


def svg(height, label, body, extra_css=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height}" '
            f'viewBox="0 0 {W} {height}" role="img" aria-label="{esc(label)}">'
            f"<style>{font_css()}{BASE_CSS}{extra_css}</style>{body}</svg>")


def panel(height, layer, title, content, meta="", extra_css=""):
    """Painel escuro com o cabo na lateral, comum a todas as camadas."""
    body = f'''<defs><pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse">
<rect width="4" height="1" fill="#b092e0" opacity=".055"/></pattern></defs>
<rect x=".5" y=".5" width="{W-1}" height="{height-1}" fill="#0f0a17" stroke="#2f2242"/>
<rect width="{W}" height="{height}" fill="url(#scan)"/>
<path d="M26 0V{height}" stroke="#4b3967" stroke-width="1.5" fill="none"/>
<path d="M31 0V22C31 30 26 28 26 36" stroke="#4b3967" fill="none" opacity=".6"/>
<circle class="blink" cx="26" cy="34" r="4.5" fill="#b092e0"/>
<path d="M26 34H42" stroke="#4b3967"/>
<text x="50" y="39"><tspan class="r b">layer {layer:02d}</tspan><tspan class="d"> :: </tspan><tspan class="v">{esc(title)}</tspan></text>
<text x="{W-24}" y="39" text-anchor="end" class="d s">{esc(meta)}</text>
<path d="M50 52H{W-24}" stroke="#2f2242" stroke-dasharray="2 5"/>
{content}'''
    return svg(height, title, body, extra_css)


def header(name, subtitle):
    h = 280
    wires = [
        "M-20 62Q150 112 168 70", "M168 70Q420 150 668 54", "M668 54Q760 100 860 66",
        "M-20 84Q130 128 196 70", "M196 70Q430 178 696 54", "M696 54Q780 96 860 92",
        "M-20 108Q120 140 182 100", "M182 100Q440 196 682 84", "M682 84Q770 134 860 128",
        "M-20 30Q400 96 860 12", "M168 70Q90 190 -20 205", "M696 54Q760 170 860 190",
    ]
    lines = "".join(
        f'<path id="w{i}" d="{d}" fill="none" stroke="#17101f" stroke-width="{1.6 if i < 9 else .8}"/>'
        for i, d in enumerate(wires))
    pulses = "".join(
        f'<circle class="move" r="2.6" fill="#a3265a"><animateMotion dur="{dur}s" begin="-{begin}s" '
        f'repeatCount="indefinite"><mpath href="#w{wire}"/></animateMotion></circle>'
        for wire, dur, begin in ((1, 7, 0), (4, 9, 2.5), (7, 11, 1), (9, 13, 4)))

    def pole(x):
        ins = "".join(f'<rect x="{x+dx-3}" y="{y}" width="6" height="8" rx="2"/>'
                      for dx, y in ((-14, 62), (14, 62), (0, 92)))
        return (f'<g fill="#17101f"><path d="M{x-5} 24h10l4 256h-18z"/>'
                f'<rect x="{x-40}" y="68" width="80" height="6"/><rect x="{x-28}" y="98" width="56" height="5"/>'
                f'<rect x="{x+8}" y="116" width="20" height="34" rx="5"/>{ins}'
                f'<path d="M{x} 130L{x-34} 74M{x} 130L{x+34} 74" stroke="#17101f" stroke-width="2"/></g>')

    # manchas vermelhas e roxas dentro das sombras do chão
    ground = "M0 280V232L92 232L128 214H250L262 236H388L420 252H548L600 222H702L724 240H840V280Z"
    spots = "".join(
        f'<ellipse cx="{x}" cy="{y}" rx="{rx}" ry="{ry}" fill="{c}" opacity="{o}"/>'
        for x, y, rx, ry, c, o in (
            (60, 262, 46, 9, "#6d1536", .9), (190, 238, 30, 12, "#4a2275", .8), (214, 262, 12, 5, "#8b1d42", .9),
            (350, 258, 64, 8, "#43195f", .85), (505, 270, 40, 7, "#771a38", .9), (640, 240, 34, 10, "#5a1233", .95),
            (668, 258, 9, 4, "#9a2349", .9), (790, 264, 52, 10, "#3f2170", .85)))

    title = fit(name, 66, 360)
    body = f'''<defs>
<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#bdb2cf"/><stop offset=".55" stop-color="#e9e5ee"/><stop offset="1" stop-color="#cfc3d6"/></linearGradient>
<filter id="grain"><feTurbulence type="fractalNoise" baseFrequency=".9" numOctaves="2" seed="7"/>
<feColorMatrix values="0 0 0 0 .1 0 0 0 0 .05 0 0 0 0 .15 0 0 0 .22 0"/></filter>
<clipPath id="g"><path d="{ground}"/></clipPath>
<filter id="stain" x="-30%" y="-100%" width="160%" height="300%">
<feTurbulence type="fractalNoise" baseFrequency=".05 .12" numOctaves="3" seed="3"/>
<feDisplacementMap in="SourceGraphic" scale="30" xChannelSelector="R" yChannelSelector="G"/></filter></defs>
<rect width="{W}" height="{h}" fill="url(#sky)"/>
{lines}{pole(182)}{pole(682)}{pulses}
<path d="{ground}" fill="#120b1b"/><g clip-path="url(#g)"><g filter="url(#stain)">{spots}</g></g>
<g text-anchor="middle">
<text x="423" y="176" class="b" style="font-size:66px;fill:#a3265a;opacity:.55">{title}</text>
<text x="417" y="172" class="b" style="font-size:66px;fill:#5b3a99;opacity:.55">{title}</text>
<text x="420" y="174" class="b" style="font-size:66px;fill:#17101f">{title}</text>
<text x="420" y="204" style="fill:#2c2038;letter-spacing:3px">{fit(subtitle, 15, 330)}</text>
</g>
<text x="20" y="26" class="s" style="fill:#2c2038">layer 00 — sinal aberto<tspan class="blink">_</tspan></text>
<text x="816" y="150" style="fill:#2c2038;writing-mode:tb;font-size:14px;letter-spacing:4px">接続中</text>
<rect width="{W}" height="{h}" filter="url(#grain)"/>'''
    return svg(h, f"{name} — {subtitle}", body)


def working(cfg, commits, when):
    w = cfg.get("trabalhando_em", {})
    manual = w.get("modo") == "manual" and w.get("projeto")
    if manual:
        name, note, foot = w["projeto"], w.get("nota", ""), "definido à mão"
    elif commits:
        c = commits[0]
        name, note = c["repo"], c["desc"] or c["msg"]
        foot = f"detectado pelo último commit · {when(c['date'])}"
    else:
        name, note, foot = "silêncio", "nenhum commit público encontrado", "automático"
    content = f'''<text x="50" y="90" class="b w l">{fit(name, 25, 730)}<tspan class="r blink"> ▌</tspan></text>
<text x="50" y="117">{fit(note, 15, 760)}</text>
<text x="50" y="142" class="d s">{esc(foot)}</text>'''
    return panel(160, 1, "trabalhando agora em", content)


def now_playing(tracks, cover, when, stamp):
    if not tracks:
        content = ('<text x="50" y="94" class="w b l">sem sinal</text>'
                   '<text x="50" y="122" class="d">nada captado do last.fm por enquanto</text>')
        return panel(150, 2, "frequência", content, stamp)
    head, history = tracks[0], tracks[1:6]
    art = (f'<image x="50" y="68" width="72" height="72" href="{cover}" preserveAspectRatio="xMidYMid slice"/>'
           if cover else
           '<rect x="50" y="68" width="72" height="72" fill="#1c1329"/>'
           '<circle cx="86" cy="104" r="22" fill="none" stroke="#4b3967"/><circle cx="86" cy="104" r="4" fill="#4b3967"/>')
    status = "● tocando agora" if head["now"] else "última faixa" + (f" · {when(head['date'])}" if head["date"] else "")
    album = " — ".join(x for x in (head["artist"], head["album"]) if x)
    content = f'''{art}<rect x="50" y="68" width="72" height="72" fill="none" stroke="#4b3967"/>
<text x="140" y="83" class="{'r' if head['now'] else 'd'} s">{esc(status)}</text>
<text x="140" y="111" class="w b" style="font-size:20px">{fit(head['name'], 20, 590)}</text>
<text x="140" y="136" class="v">{fit(album, 15, 590)}</text>'''
    if head["now"]:
        for i, dur in enumerate((.9, 1.3, .7, 1.1, .8)):
            content += (f'<rect class="eq" x="{756 + i*12}" y="92" width="6" height="44" fill="#6e4fa8" '
                        f'style="animation-duration:{dur}s"/>')
    y = 168
    if history:
        content += f'<path d="M50 156H{W-24}" stroke="#2f2242"/>'
    for t in history:
        y += 24
        label = when(t["date"]) if t["date"] else "agora"
        content += (f'<text x="50" y="{y}" class="d s">{esc(label)}</text>'
                    f'<text x="164" y="{y}" class="s">{fit(t["name"], 13, 330)}</text>'
                    f'<text x="{W-24}" y="{y}" text-anchor="end" class="d s">{fit(t["artist"], 13, 290)}</text>')
    css = (".eq{transform-box:fill-box;transform-origin:bottom;animation:eq 1s ease-in-out infinite alternate}"
           "@keyframes eq{from{transform:scaleY(.15)}to{transform:scaleY(1)}}")
    return panel(y + 24 if history else 164, 2, "frequência", content, stamp, css)


def commits_panel(commits, when):
    if not commits:
        return panel(110, 3, "registro", '<text x="50" y="86" class="d">nenhum commit público encontrado</text>')
    content, y = "", 78
    for i, c in enumerate(commits):
        content += (f'<text x="50" y="{y}" class="d s">{esc(when(c["date"]))}</text>'
                    f'<text x="164" y="{y}" class="v s b">{fit(c["repo"], 13, 520)}</text>'
                    f'<text x="{W-24}" y="{y}" text-anchor="end" class="d s">{esc(c["sha"])}</text>'
                    f'<text x="164" y="{y+21}" class="{"w" if i == 0 else ""}">{fit(c["msg"], 15, 650)}</text>')
        y += 50
    return panel(y - 6, 3, "registro", content, "últimos commits")


def guestbook():
    content = '''<text x="50" y="86" class="w b" style="font-size:19px">todo mundo deixa um rastro.</text>
<text x="50" y="112" class="v">escreva o seu no guestbook →<tspan class="r blink"> ▌</tspan></text>'''
    return panel(132, 4, "guestbook", content)


# ---------------------------------------------------------------- dados de teste

def demo_data():
    now = datetime.now(timezone.utc)
    commits = [
        {"repo": f"repo-exemplo-{'abcabc'[i]}", "msg": msg, "sha": f"{(i + 3) * 1234567:07x}"[:7],
         "date": now - timedelta(hours=7 * i + 1), "desc": "descrição de exemplo do repositório"}
        for i, msg in enumerate([
            "exemplo: corrige leitura do arquivo de configuração",
            "exemplo: adiciona comando novo", "exemplo: ajusta o tema roxo",
            "exemplo: uma mensagem de commit bem comprida para testar o corte do texto na borda do painel inteiro",
            "exemplo: refatora <tags> & \"aspas\"", "exemplo: primeiro commit"])]
    tracks = [{"name": f"faixa de exemplo {i}", "artist": "artista fictício", "album": "álbum inventado",
               "now": i == 0, "date": None if i == 0 else now - timedelta(minutes=4 * i), "image": ""}
              for i in range(1, 6)]
    tracks.insert(0, {"name": "テスト · faixa de exemplo", "artist": "artista fictício",
                      "album": "álbum inventado", "now": True, "date": None, "image": ""})
    return commits, tracks


# ---------------------------------------------------------------- principal

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="usa dados falsos, sem rede")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    user = os.environ.get("GITHUB_REPOSITORY_OWNER") or "SEU_USUARIO"
    repo = (os.environ.get("GITHUB_REPOSITORY") or f"{user}/{user}").split("/")[1]
    tz = ZoneInfo(cfg.get("fuso", "America/Sao_Paulo"))

    def when(d):
        return d.astimezone(tz).strftime("%d/%m %H:%M")

    commits, tracks, cover = [], [], None
    lastfm = cfg.get("lastfm_user", "").strip()
    if args.demo:
        commits, tracks = demo_data()
    else:
        try:
            commits = get_commits(user, os.environ.get("GITHUB_TOKEN"), cfg.get("ignorar_repos", []))
        except Exception as e:
            warn(f"github: {e}")
        key = os.environ.get("LASTFM_API_KEY", "").strip()
        if lastfm and key:
            try:
                tracks = get_tracks(lastfm, key)
            except Exception as e:
                warn(f"last.fm: {e}")
        else:
            warn("last.fm desligado: preencha lastfm_user e o secret LASTFM_API_KEY")
        if tracks:
            cover = get_cover(tracks[0]["image"])

    stamp = "last.fm" + (f" / {lastfm}" if lastfm else "")

    DIST.mkdir(exist_ok=True)
    files = {
        "header.svg": header(cfg.get("nome") or user, cfg.get("subtitulo", "")),
        "working.svg": working(cfg, commits, when),
        "now.svg": now_playing(tracks, cover, when, stamp),
        "commits.svg": commits_panel(commits, when),
        "guestbook.svg": guestbook(),
    }
    for name, content in files.items():
        (DIST / name).write_text(content, encoding="utf-8")

    values = {
        "{USER}": user,
        "{NOME}": esc(cfg.get("nome") or user),
        "{RAW}": f"https://raw.githubusercontent.com/{user}/{repo}/output",
        "{LASTFM_URL}": "https://www.last.fm/user/" + urllib.parse.quote(lastfm) if lastfm else "https://www.last.fm",
        "{GUESTBOOK_URL}": esc(cfg.get("guestbook_url") or f"https://{user.lower()}.github.io/{repo}/"),
    }
    readme = (ROOT / "README.tpl.md").read_text(encoding="utf-8")
    for k, v in values.items():
        readme = readme.replace(k, v)
    target = DIST / "README.preview.md" if args.demo else ROOT / "README.md"
    target.write_text(readme, encoding="utf-8")
    print(f"ok: {len(files)} painéis, {len(commits)} commits, {len(tracks)} faixas")


if __name__ == "__main__":
    main()
