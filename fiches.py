"""Un endpoint et une page par élément (version de référence, copiée dans chaque projet).

    import fiches
    fiches.preparer(elements, site)          # ajoute à chaque élément "page" et "api" (avant manifeste.publier)
    fiches.publier(racine, site, nom_site, elements, sections=..., infos=..., categorie="tv", mention=...)

Écrit, pour chaque élément :
  api/v1/elements/<slug>.json   l'élément complet (avec "medias")
  f/<slug>/index.html           une page statique légère : aperçu de partage (Open Graph), image, description,
                                vidéos (image d'abord, lecteur YouTube sans cookies chargé au clic seulement),
                                sections propres au projet, infos, et en pied la mention des sources (« mention »,
                                HTML : attribution exigée par TMDB, IGDB…).
Un fichier n'est réécrit que si son contenu change ; les éléments disparus perdent leur page et leur endpoint.

Apparence : la feuille commune https://api.zimb.app/design/zimb.css (jetons clair et sombre, EB Garamond
hébergée par zimb, composants « z- », voir DESIGN.md de zimb-api). La couleur de catégorie vient de
data-cat="<tv|play|cine|news>" sur <html> (var(--cat), une valeur claire et une sombre) : « categorie »,
déduite de l'adresse du site quand elle manque. « couleur » est gardé pour les appels existants, mais n'est plus lu.
Les sections des projets peuvent écrire var(--green), var(--red), var(--faint) et les classes « lignes » et « note ».
"""
import html, json, os, re, shutil
from urllib.parse import urlparse

E = lambda s: html.escape(str(s if s is not None else ""), quote=True)

DESIGN = "https://api.zimb.app/design"
CATEGORIES = ("tv", "play", "cine", "news")
# Bandeau commun : le hub (logo) puis les quatre catégories.
SITES = (("tv", "https://tv.zimb.app/", "Streaming"), ("play", "https://play.zimb.app/", "Jeux"),
         ("cine", "https://cine.zimb.app/", "Ciné"), ("news", "https://news.zimb.app/", "Actus"))
LOGO = ('<svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" viewBox="0 -1500 5369 1520"><path fill="currentColor" d="M117 0V-201L638 -838V-845H134V-1118H1054V-897L571 -280V-273H1073V0Z M1223.08 0V-1118H1572.08V0ZM1397.08 -1249Q1323.08 -1249 1270.08 -1298.5Q1217.08 -1348 1217.08 -1417Q1217.08 -1487 1270.08 -1536.0Q1323.08 -1585 1397.08 -1585Q1472.08 -1585 1525.08 -1536.5Q1578.08 -1488 1578.08 -1417Q1578.08 -1347 1525.08 -1298.0Q1472.08 -1249 1397.08 -1249Z M1721.1599999999999 0V-1118H2042.1599999999999L2062.16 -828H2038.1599999999999Q2064.16 -937 2115.66 -1004.0Q2167.16 -1071 2235.66 -1102.0Q2304.16 -1133 2380.16 -1133Q2500.16 -1133 2573.66 -1056.0Q2647.16 -979 2687.16 -804H2648.16Q2675.16 -921 2733.16 -994.0Q2791.16 -1067 2869.16 -1100.0Q2947.16 -1133 3031.16 -1133Q3136.16 -1133 3216.66 -1087.5Q3297.16 -1042 3343.16 -957.5Q3389.16 -873 3389.16 -754V0H3041.16V-675Q3041.16 -760 2996.66 -804.0Q2952.16 -848 2883.16 -848Q2834.16 -848 2797.66 -826.0Q2761.16 -804 2742.16 -764.5Q2723.16 -725 2723.16 -671V0H2388.16V-680Q2388.16 -757 2345.16 -802.5Q2302.16 -848 2232.16 -848Q2184.16 -848 2147.66 -826.0Q2111.16 -804 2090.66 -763.5Q2070.16 -723 2070.16 -664V0Z M4209.24 16Q4124.24 16 4061.74 -12.5Q3999.24 -41 3958.24 -86.0Q3917.24 -131 3895.24 -181H3883.24V0H3538.24V-1490H3887.24V-926H3895.24Q3916.24 -977 3956.74 -1024.0Q3997.24 -1071 4059.74 -1101.5Q4122.24 -1132 4211.24 -1132Q4329.24 -1132 4430.74 -1070.5Q4532.24 -1009 4594.74 -881.5Q4657.24 -754 4657.24 -558Q4657.24 -368 4597.24 -240.5Q4537.24 -113 4435.24 -48.5Q4333.24 16 4209.24 16ZM4090.24 -256Q4157.24 -256 4203.74 -293.5Q4250.24 -331 4274.24 -399.5Q4298.24 -468 4298.24 -558Q4298.24 -649 4274.24 -716.5Q4250.24 -784 4204.24 -821.5Q4158.24 -859 4090.24 -859Q4023.24 -859 3976.24 -822.5Q3929.24 -786 3904.24 -718.5Q3879.24 -651 3879.24 -558Q3879.24 -467 3904.24 -399.0Q3929.24 -331 3976.74 -293.5Q4024.24 -256 4090.24 -256Z"/>'
        '<path fill="#20B2AA" d="M5008.32 21Q4928.32 21 4873.82 -32.5Q4819.32 -86 4819.32 -165Q4819.32 -245 4873.82 -298.5Q4928.32 -352 5008.32 -352Q5088.32 -352 5142.82 -298.5Q5197.32 -245 5197.32 -165Q5197.32 -86 5142.82 -32.5Q5088.32 21 5008.32 21Z"/></svg>')
LECTURE = '<svg aria-hidden="true" viewBox="0 0 10 12" width="10" height="12"><path fill="currentColor" d="M0 0L10 6L0 12Z"/></svg>'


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


def categorie_du_site(site):
    """« https://tv.zimb.app » → « tv » ; None si l'adresse ne dit pas la catégorie."""
    hote = (urlparse(site or "").hostname or "").split(".")[0]
    return hote if hote in CATEGORIES else None


# Mise en page propre aux fiches. Jetons, polices, bandeau, rubriques, boutons et puces : zimb.css.
CSS = """:root{--green:var(--dispo);--red:var(--absent);--faint:var(--filet)}
*,*::before,*::after{box-sizing:border-box}
.z-sites a[aria-current="true"]{color:var(--encre);background:linear-gradient(var(--cat),var(--cat)) left bottom/100% 2px no-repeat}
.f-retour{margin:4px 0 0}
.f-tete{display:grid;grid-template-columns:minmax(0,1fr) 104px;grid-template-areas:"titre titre" "texte visuel";gap:12px 16px;padding:8px 0 18px;border-bottom:2px solid var(--encre)}
.f-tete.sans{grid-template-columns:minmax(0,1fr);grid-template-areas:"titre" "texte"}
.f-tete h1{grid-area:titre;overflow-wrap:break-word;hyphens:auto}
.f-texte{grid-area:texte;min-width:0}
.f-visuel{grid-area:visuel;display:block;width:100%;background:var(--vignette);object-fit:cover}
.f-visuel.affiche{aspect-ratio:2/3}.f-visuel.icone{aspect-ratio:1;border-radius:22%}.f-visuel.libre{height:auto}
.f-st{margin:0}
.f-etiquettes{display:flex;flex-wrap:wrap;gap:4px 0;margin:10px 0 0;padding:0;list-style:none;color:var(--gris)}
.f-etiquettes li:not(:last-child)::after{content:"·";padding:0 .55em}
.f-type{color:var(--cat)}
.f-nc{margin:10px 0 0}
.f-tete .z-bouton{margin-top:14px}
.f-bloc{padding-bottom:14px}
.f-bloc>.z-rubrique-titre{margin:0 0 12px}
.f-desc{margin:0;max-width:68ch;white-space:pre-line;hyphens:auto}
.f-bloc a,.z-pied a{display:inline-block;padding-block:13px;margin-block:-13px}
.f-bloc p{margin:10px 0 0}.f-bloc>p:first-of-type:first-child{margin-top:0}
.video{position:relative;display:block;width:100%;max-width:720px;aspect-ratio:16/9;margin:0 0 10px;padding:0;border:0;border-radius:0;background:var(--vignette);color:var(--encre);cursor:pointer;overflow:hidden}
.video img{display:block;width:100%;height:100%;object-fit:cover}
.video span{position:absolute;left:12px;bottom:12px;display:inline-flex;align-items:center;gap:8px;min-height:var(--cible);padding:0 14px;border:1px solid var(--encre);background:var(--papier);color:var(--encre);font:500 var(--t-label)/1.2 var(--serif);letter-spacing:.08em;text-transform:uppercase;transition:background-color 150ms linear,color 150ms linear}
.video:hover span,.video:focus-visible span{background:var(--encre);color:var(--papier)}
.video iframe{display:block;width:100%;height:100%;border:0}
.note{color:var(--gris);font-size:var(--t-meta);font-style:italic}
.lignes{margin:0;padding:0;list-style:none}
.lignes li{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 12px;padding:10px 0;border-top:1px solid var(--filet)}
.lignes img{vertical-align:middle}
dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:6px 16px;align-items:baseline;margin:0}
dt{color:var(--gris);font-size:var(--t-meta)}dd{margin:0;overflow-wrap:anywhere}
code{font-family:var(--mono);font-size:var(--t-chiffres)}
.z-pied{border-top:0}.z-pied .mention img{height:12px;width:auto;margin-right:6px}
@media (min-width:641px){
.f-tete{grid-template-columns:minmax(0,1fr) 200px;grid-template-rows:auto 1fr;grid-template-areas:"titre visuel" "texte visuel";column-gap:28px;padding-top:14px}
.f-tete.sans{grid-template-columns:minmax(0,1fr);grid-template-rows:auto;grid-template-areas:"titre" "texte"}
.f-visuel{align-self:start}}"""

JS = """document.addEventListener('click',function(e){var b=e.target.closest('.video[data-yt]');if(!b)return;
var f=document.createElement('iframe');f.src='https://www.youtube-nocookie.com/embed/'+b.dataset.yt+'?autoplay=1&rel=0';
f.allow='autoplay; encrypted-media; picture-in-picture; fullscreen';f.allowFullscreen=true;f.title=b.getAttribute('aria-label')||'Vidéo';
b.replaceChildren(f);b.removeAttribute('data-yt');b.style.cursor='default'});"""

# Un seul libellé par état NC (DESIGN.md, « Puce NC »).
PUCES = {True: ("dispo", "Dispo NC"), False: ("absent", "Absent NC"), None: ("verif", "À vérifier")}


def visuel(e, categorie):
    """(adresse, forme) : icône carrée d'un jeu, affiche 2:3 d'un film ou d'une série, sinon l'image telle quelle."""
    legeres = (e.get("details") or {}).get("images") or {}
    if categorie == "play" and legeres.get("carre"):
        return legeres["carre"], "icone"
    if categorie in ("tv", "cine"):
        return legeres.get("portrait") or e.get("image"), "affiche"
    return e.get("image"), "libre"


def rubrique(titre, contenu):
    return (f'<section class="z-rubrique f-bloc"><h2 class="z-rubrique-titre"><span class="z-trait" aria-hidden="true"></span>'
            f"{E(titre)}</h2>{contenu}</section>")


def bandeau(categorie):
    courant = ' aria-current="true"'
    liens = "".join(f'<a href="{u}"{courant if c == categorie else ""}>{n}</a>' for c, u, n in SITES)
    return (f'<nav class="z-bandeau" aria-label="Sites zimb"><a class="z-logo" href="https://zimb.app/" aria-label="zimb., accueil">{LOGO}</a>'
            f'<span class="z-sites">{liens}</span></nav>')


def page(e, site, nom_site, couleur, sections, infos, badge_nc=True, mention="", categorie=None):
    categorie = categorie if categorie in CATEGORIES else categorie_du_site(site)
    titre, sous = e.get("titre") or "", e.get("sous_titre") or ""
    desc = (e.get("description") or "").strip()
    img = e.get("image")
    src, forme = visuel(e, categorie)
    type_ = (e.get("type") or "").replace("serie", "série")
    etiquettes = ([f'<li class="f-type">{E(type_)}</li>'] if type_ else []) + [f"<li>{E(t)}</li>" for t in (e.get("etiquettes") or [])[:6]]
    puce = ""
    if badge_nc(e) if callable(badge_nc) else badge_nc:
        classe, libelle = PUCES.get(e.get("dispo_nc"), PUCES[None])
        puce = f'<p class="f-nc"><span class="z-puce {classe}">{libelle}</span></p>'
    videos = ""
    for m in e.get("medias") or []:
        if m.get("type") == "youtube" and m.get("id"):
            videos += (f'<button class="video" type="button" data-yt="{E(m["id"])}" aria-label="Lire la vidéo : {E(m.get("titre") or titre)}">'
                       f'<img src="https://i.ytimg.com/vi/{E(m["id"])}/hqdefault.jpg" alt="" loading="lazy" width="480" height="360">'
                       f'<span>{LECTURE}{E(m.get("titre") or "Bande-annonce")}</span></button>')
    if videos:
        videos = rubrique("Vidéo", f'{videos}<p class="note">Le lecteur YouTube (sans cookies) ne se charge qu’au clic.</p>')
    propres = "".join(rubrique(t, h) for t, h in (sections(e) if sections else []))
    lignes = [(k, v) for k, v in (infos(e) if infos else []) if v not in (None, "", [])]
    bloc_infos = rubrique("Infos", "<dl>" + "".join(f"<dt>{E(k)}</dt><dd>{v}</dd>" for k, v in lignes) + "</dl>") if lignes else ""
    og_desc = (desc or sous)[:200]
    cta = f'<a class="z-bouton" href="{E(e["url"])}" rel="noopener">{E(e.get("action") or "Voir")} →</a>' if e.get("url") else ""
    cat = f' data-cat="{categorie}"' if categorie else ""
    return f"""<!doctype html>
<html lang="fr"{cat}><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(titre)} · {E(nom_site)}</title>
<meta name="description" content="{E(og_desc)}">
<meta name="theme-color" content="#FFFCF0" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#100F0F" media="(prefers-color-scheme: dark)">
<link rel="icon" href="{DESIGN}/logo-icone.svg" type="image/svg+xml">
<link rel="stylesheet" href="{DESIGN}/zimb.css">
<link rel="canonical" href="{E(e.get("page"))}">
<meta property="og:type" content="website"><meta property="og:title" content="{E(titre)}"><meta property="og:description" content="{E(og_desc)}">
<meta property="og:url" content="{E(e.get("page"))}">{f'<meta property="og:image" content="{E(img)}">' if img else ""}
<meta name="twitter:card" content="{'summary_large_image' if img else 'summary'}">
<link rel="alternate" type="application/json" href="{E(e.get("api"))}">
<style>{CSS}</style></head><body>
<header class="z-mesure">{bandeau(categorie)}
<p class="f-retour"><a class="z-action" href="{E(site)}/">← {E(nom_site)}</a></p></header>
<main class="z-mesure">
<div class="f-tete{'' if src else ' sans'}">
<h1 class="z-display">{E(titre)}</h1>
<div class="f-texte">{f'<p class="f-st z-meta">{E(sous)}</p>' if sous else ""}<ul class="f-etiquettes z-label">{"".join(etiquettes)}</ul>{puce}{cta}</div>
{f'<img class="f-visuel {forme}" src="{E(src)}" alt="">' if src else ""}</div>
{rubrique("Résumé", f'<p class="f-desc">{E(desc)}</p>') if desc else ""}
{videos}{propres}{bloc_infos}
</main>
<footer class="z-mesure z-pied">{f'<p class="mention">{mention}</p>' if mention else ""}<p>Données : <a href="{E(e.get("api"))}">{E(e.get("api", "").replace("https://", ""))}</a></p></footer>
<script>{JS}</script></body></html>
"""


def _ecrire_si_change(chemin, texte):
    if os.path.exists(chemin) and open(chemin, encoding="utf-8").read() == texte:
        return False
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as f:
        f.write(texte)
    return True


def publier(racine, site, nom_site, elements, sections=None, infos=None, couleur=None, badge_nc=True, mention="", categorie=None):
    """Écrit endpoints et pages ; retourne (nb écrits, nb supprimés).

    categorie : « tv », « play », « cine » ou « news » (couleur de catégorie de zimb.css, claire et sombre) ;
    déduite de l'adresse du site si elle manque. couleur : ancien paramètre, accepté mais ignoré.
    badge_nc : booléen, ou fonction (élément -> booléen) pour ne montrer la puce NC qu'aux éléments vérifiés en NC."""
    d_api = os.path.join(racine, "api", "v1", "elements")
    d_pages = os.path.join(racine, "f")
    gardes, ecrits = set(), 0
    for e in elements:
        s = slug(e["id"])
        gardes.add(s)
        ecrits += _ecrire_si_change(os.path.join(d_api, f"{s}.json"),
                                    json.dumps({"version": 1, "element": e}, ensure_ascii=False, separators=(",", ":")))
        ecrits += _ecrire_si_change(os.path.join(d_pages, s, "index.html"),
                                    page(e, site, nom_site, couleur, sections, infos, badge_nc, mention, categorie))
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
