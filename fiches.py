"""Un endpoint et une page par élément (version de référence, copiée dans chaque projet).

    import fiches
    fiches.preparer(elements, site)          # ajoute à chaque élément "page" et "api" (avant manifeste.publier)
    fiches.publier(racine, site, nom_site, elements, sections=..., infos=..., couleur=..., mention=...)

Écrit, pour chaque élément :
  api/v1/elements/<slug>.json   l'élément complet (avec "medias")
  f/<slug>/index.html           une page statique légère : aperçu de partage (Open Graph), image, description,
                                vidéos (image d'abord, lecteur YouTube sans cookies chargé au clic seulement),
                                sections propres au projet, infos, et en pied la mention des sources (« mention »,
                                HTML : attribution exigée par TMDB, IGDB…).
Un fichier n'est réécrit que si son contenu change ; les éléments disparus perdent leur page et leur endpoint.
"""
import html, json, os, re, shutil

E = lambda s: html.escape(str(s if s is not None else ""), quote=True)


def slug(element_id):
    """« tv:movie-123 » → « movie-123 », « play:steam:42 » → « steam-42 »."""
    reste = element_id.split(":", 1)[1] if ":" in element_id else element_id
    return re.sub(r"[^A-Za-z0-9._-]+", "-", reste).strip("-.") or "element"


def youtube_id(url):
    m = re.search(r"(?:youtu\.be/|v=|/embed/|/shorts/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None


def preparer(elements, site):
    for e in elements:
        s = slug(e["id"])
        e["page"] = f"{site}/f/{s}/"
        e["api"] = f"{site}/api/v1/elements/{s}.json"
    return elements


CSS = """:root{--paper:#FFFCF0;--ink:#100F0F;--grey:#6F6E69;--faint:#E6E4D9;--green:#66800B;--red:#AF3029;
--serif:"Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif}
@media (prefers-color-scheme:dark){:root{--paper:#100F0F;--ink:#E6E4D9;--grey:#9F9D96;--faint:#343331;--green:#879A39;--red:#D14D41;color-scheme:dark}}
*{box-sizing:border-box}html{background:var(--paper)}body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.45 var(--serif)}
.wrap{max-width:760px;margin:0 auto;padding:0 max(16px,env(safe-area-inset-left,0px))}
a{color:inherit;text-underline-offset:3px}.k{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:14px 0 6px;border-bottom:1px solid var(--ink);font-size:.7rem;letter-spacing:1px;text-transform:uppercase;color:var(--grey)}
.k a{text-decoration:none}.tete{display:grid;grid-template-columns:minmax(0,1fr) 140px;gap:18px;padding:18px 0;border-bottom:2px solid var(--ink)}
.tete.sans{grid-template-columns:1fr}.tete img{width:140px;border:1px solid var(--faint);display:block}
.sur{font-size:.72rem;letter-spacing:1px;text-transform:uppercase}.sur i{display:inline-block;width:16px;height:2px;vertical-align:middle;margin-right:8px}
h1{margin:6px 0 4px;font-weight:400;font-size:clamp(1.9rem,1.2rem + 3vw,3rem);line-height:1.02;overflow-wrap:anywhere}
.st{margin:0;color:var(--grey);font-style:italic}.tags{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0;padding:0;list-style:none}
.tags li{font-size:.68rem;letter-spacing:.8px;text-transform:uppercase;border:1px solid currentColor;padding:2px 6px 1px;color:var(--grey)}
.tags li.ok{color:var(--green)}.tags li.ko{color:var(--red)}
.cta{display:inline-block;margin:14px 0 0;padding:10px 16px 9px;border:1px solid var(--ink);text-decoration:none;text-transform:uppercase;letter-spacing:1px;font-size:.78rem}
.cta:hover{background:var(--ink);color:var(--paper)}section{padding:16px 0;border-bottom:1px solid var(--ink)}
h2{margin:0 0 8px;font-weight:400;font-size:.8rem;letter-spacing:1.2px;text-transform:uppercase}
.desc{margin:0;white-space:pre-line;hyphens:auto}.video{position:relative;display:block;width:100%;aspect-ratio:16/9;border:0;padding:0;background:#000;cursor:pointer;overflow:hidden;margin:0 0 10px}
.video img{width:100%;height:100%;object-fit:cover;opacity:.85;display:block}.video span{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);background:rgba(0,0,0,.72);color:#fff;padding:10px 16px;font:600 .9rem system-ui,sans-serif}
.video iframe{width:100%;height:100%;border:0;display:block}.note{font-size:.8rem;color:var(--grey);font-style:italic}
dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 16px;margin:0}dt{color:var(--grey);font-size:.9rem}dd{margin:0;overflow-wrap:anywhere}
.lignes{margin:0;padding:0;list-style:none}.lignes li{padding:6px 0;border-top:1px solid var(--faint);display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
footer{padding:14px 0 30px;color:var(--grey);font-size:.85rem}footer p{margin:0 0 6px}.mention img{height:12px;width:auto;vertical-align:middle;margin-right:6px}
@media (max-width:560px){.tete{grid-template-columns:minmax(0,1fr) 96px}.tete img{width:96px}}"""

JS = """document.addEventListener('click',function(e){var b=e.target.closest('.video[data-yt]');if(!b)return;
var f=document.createElement('iframe');f.src='https://www.youtube-nocookie.com/embed/'+b.dataset.yt+'?autoplay=1&rel=0';
f.allow='autoplay; encrypted-media; picture-in-picture; fullscreen';f.allowFullscreen=true;f.title=b.getAttribute('aria-label')||'Vidéo';
b.replaceChildren(f);b.removeAttribute('data-yt');b.style.cursor='default'});"""


def page(e, site, nom_site, couleur, sections, infos, badge_nc=True, mention=""):
    titre, sous = e.get("titre") or "", e.get("sous_titre") or ""
    desc = (e.get("description") or "").strip()
    img = e.get("image")
    tags = []
    if badge_nc and e.get("dispo_nc") is True:
        tags.append('<li class="ok">Disponible en NC</li>')
    elif badge_nc and e.get("dispo_nc") is False:
        tags.append('<li class="ko">Absent en NC</li>')
    tags += [f"<li>{E(t)}</li>" for t in (e.get("etiquettes") or [])[:6]]
    videos = ""
    for m in e.get("medias") or []:
        if m.get("type") == "youtube" and m.get("id"):
            videos += (f'<button class="video" data-yt="{E(m["id"])}" aria-label="Lire la vidéo : {E(m.get("titre") or titre)}">'
                       f'<img src="https://i.ytimg.com/vi/{E(m["id"])}/hqdefault.jpg" alt="" loading="lazy" width="480" height="360">'
                       f'<span>▶ {E(m.get("titre") or "Bande-annonce")}</span></button>')
    if videos:
        videos = f'<section><h2>Vidéo</h2>{videos}<p class="note">Le lecteur YouTube (sans cookies) ne se charge qu’au clic.</p></section>'
    propres = "".join(f"<section><h2>{E(t)}</h2>{h}</section>" for t, h in (sections(e) if sections else []))
    lignes = [(k, v) for k, v in (infos(e) if infos else []) if v not in (None, "", [])]
    bloc_infos = ("<section><h2>Infos</h2><dl>" + "".join(f"<dt>{E(k)}</dt><dd>{v}</dd>" for k, v in lignes) + "</dl></section>") if lignes else ""
    og_desc = (desc or sous)[:200]
    cta = f'<a class="cta" href="{E(e["url"])}" rel="noopener">{E(e.get("action") or "Voir")} →</a>' if e.get("url") else ""
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(titre)} · {E(nom_site)}</title>
<meta name="description" content="{E(og_desc)}">
<link rel="canonical" href="{E(e.get("page"))}">
<meta property="og:type" content="website"><meta property="og:title" content="{E(titre)}"><meta property="og:description" content="{E(og_desc)}">
<meta property="og:url" content="{E(e.get("page"))}">{f'<meta property="og:image" content="{E(img)}">' if img else ""}
<meta name="twitter:card" content="{'summary_large_image' if img else 'summary'}">
<link rel="alternate" type="application/json" href="{E(e.get("api"))}">
<style>{CSS}</style></head><body><div class="wrap">
<div class="k"><a href="{E(site)}/">← {E(nom_site)}</a><a href="https://zimb.app/">zimb.app</a></div>
<div class="tete{'' if img else ' sans'}"><div>
<div class="sur" style="color:{E(couleur)}"><i style="background:{E(couleur)}"></i>{E((e.get("type") or "").replace("serie", "série"))}</div>
<h1>{E(titre)}</h1><p class="st">{E(sous)}</p><ul class="tags">{"".join(tags)}</ul>{cta}</div>
{f'<img src="{E(img)}" alt="">' if img else ""}</div>
{f'<section><h2>Résumé</h2><p class="desc">{E(desc)}</p></section>' if desc else ""}
{videos}{propres}{bloc_infos}
<footer>{f'<p class="mention">{mention}</p>' if mention else ""}<p>Données : <a href="{E(e.get("api"))}">{E(e.get("api", "").replace("https://", ""))}</a></p></footer>
</div><script>{JS}</script></body></html>
"""


def _ecrire_si_change(chemin, texte):
    if os.path.exists(chemin) and open(chemin, encoding="utf-8").read() == texte:
        return False
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as f:
        f.write(texte)
    return True


def publier(racine, site, nom_site, elements, sections=None, infos=None, couleur="#100F0F", badge_nc=True, mention=""):
    """Écrit endpoints et pages ; retourne (nb écrits, nb supprimés)."""
    d_api = os.path.join(racine, "api", "v1", "elements")
    d_pages = os.path.join(racine, "f")
    gardes, ecrits = set(), 0
    for e in elements:
        s = slug(e["id"])
        gardes.add(s)
        ecrits += _ecrire_si_change(os.path.join(d_api, f"{s}.json"),
                                    json.dumps({"version": 1, "element": e}, ensure_ascii=False, separators=(",", ":")))
        ecrits += _ecrire_si_change(os.path.join(d_pages, s, "index.html"), page(e, site, nom_site, couleur, sections, infos, badge_nc, mention))
    supprimes = 0
    if os.path.isdir(d_api):
        for n in os.listdir(d_api):
            if n.endswith(".json") and n[:-5] not in gardes:
                os.remove(os.path.join(d_api, n)); supprimes += 1
    if os.path.isdir(d_pages):
        for n in os.listdir(d_pages):
            if n not in gardes and os.path.isdir(os.path.join(d_pages, n)):
                shutil.rmtree(os.path.join(d_pages, n)); supprimes += 1
    return ecrits, supprimes
