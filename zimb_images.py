"""Images légères (WebP) dans Supabase Storage, bucket public « images » (version de référence, copiée dans chaque projet).

Les boutiques et les cinémas publient des images lourdes (icônes PNG de 350 Ko, bannières de 900 Ko…). Le relevé
télécharge l'original, le redimensionne, le convertit en WebP (Pillow) et l'envoie dans le bucket ; l'élément reçoit
« details.images » ({"carre": url, "portrait": url, "paysage": url}), qui pointe vers ces versions.

    import zimb_images
    demandes = {"com.exemple": [zimb_images.Variante("carre", "icone-480.webp", source, 480, 480)], ...}
    images = zimb_images.appliquer("play", demandes)   # {"com.exemple": {"carre": "https://…/icone-480.webp?v=…"}}
    for e in elements: e["details"]["images"] = images.get(fiches.slug(e["id"]))   # avant zimb_db.publier

- Chemins stables : <projet>/<slug>/<nom> (slug de fiches.slug()). Le paramètre « ?v= » (empreinte de l'original)
  change quand l'image change : l'application et le CDN ne gardent pas une ancienne version.
- Rien n'est réenvoyé si l'adresse source n'a pas changé ; si elle change, l'original est retéléchargé et comparé
  à l'empreinte retenue : même image, pas d'envoi. L'état vit dans la base (zimb_db.etat, clé « images »).
- Purge : à chaque relevé, les fichiers du projet qu'aucun élément du catalogue ne demande plus sont retirés du
  bucket (élément sorti du catalogue). Rien d'autre n'est jamais retiré.
- Une image impossible à télécharger ou à convertir : l'élément garde la version déjà en ligne, ou n'a pas de
  champ « images » pour cette variante ; le relevé continue.

Lecture publique par adresse seulement (pas de listage) ; écriture réservée à la clé secrète (secret GitHub
SUPABASE_SECRET_KEY). Bucket et fonction zimb_images_liste : zimb-api/supabase/migrations/20261129200000_images.sql.
"""
import hashlib, io, json, os, time, urllib.error, urllib.parse, urllib.request
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

import zimb_db

BUCKET = "images"
CLE_ETAT = "images"
UA = "Mozilla/5.0 (compatible; zimb.app; images legeres)"
CACHE = "public, max-age=2592000"  # 30 jours : l'adresse change (« ?v= ») quand l'image change
QUALITE = 78

# largeur et hauteur : recadrage au centre à ce format ; hauteur None : largeur maximale, proportions gardées
Variante = namedtuple("Variante", "cle nom source largeur hauteur", defaults=(None,))


def _base():
    return os.environ["SUPABASE_URL"].rstrip("/") + "/storage/v1"


def _entetes(**plus):
    cle = os.environ["SUPABASE_SECRET_KEY"].strip()
    return {"apikey": cle, "Authorization": f"Bearer {cle}", **plus}


def adresse(chemin, version):
    return f"{_base()}/object/public/{BUCKET}/{urllib.parse.quote(chemin)}?v={version}"


def _telecharger(url, essais=3):
    for i in range(essais):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or i == essais - 1:  # 4xx : inutile de réessayer
                raise
        except (urllib.error.URLError, TimeoutError):
            if i == essais - 1:
                raise
        time.sleep(3 * (i + 1))


def convertir(brut, largeur, hauteur=None):
    """Original (PNG, JPEG, WebP…) → WebP. Jamais agrandi."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(brut))
    im.load()
    alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA" if alpha else "RGB")
    if hauteur:  # recadrage au centre au format demandé
        rapport = largeur / hauteur
        if im.width / im.height > rapport:
            w = round(im.height * rapport)
            im = im.crop(((im.width - w) // 2, 0, (im.width - w) // 2 + w, im.height))
        else:
            h = round(im.width / rapport)
            im = im.crop((0, (im.height - h) // 2, im.width, (im.height - h) // 2 + h))
        if im.width > largeur:
            im = im.resize((largeur, hauteur), Image.LANCZOS)
    elif im.width > largeur:
        im = im.resize((largeur, round(im.height * largeur / im.width)), Image.LANCZOS)
    sortie = io.BytesIO()
    im.save(sortie, "WEBP", quality=QUALITE, method=6)
    return sortie.getvalue()


def _envoyer(chemin, donnees, essais=3):
    url = f"{_base()}/object/{BUCKET}/{urllib.parse.quote(chemin)}"
    for i in range(essais):
        req = urllib.request.Request(url, data=donnees, method="POST", headers=_entetes(**{
            "Content-Type": "image/webp", "x-upsert": "true", "cache-control": CACHE}))
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
                return
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code < 500 or i == essais - 1:
                raise RuntimeError(f"Storage {chemin} : HTTP {e.code} {detail}") from None
        except urllib.error.URLError:
            if i == essais - 1:
                raise
        time.sleep(3 * (i + 1))


def _retirer(chemins):
    for i in range(0, len(chemins), 500):
        corps = json.dumps({"prefixes": chemins[i:i + 500]}).encode()
        req = urllib.request.Request(f"{_base()}/object/{BUCKET}", data=corps, method="DELETE",
                                     headers=_entetes(**{"Content-Type": "application/json"}))
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()


def appliquer(projet, demandes, purger=True, paralleles=8):
    """`demandes` : {slug: [Variante, …]} pour tout le catalogue du projet. Retourne {slug: {cle: url}}
    (les slugs sans aucune image en ligne n'y figurent pas)."""
    voulues = {}  # chemin → (slug, Variante)
    for slug, variantes in demandes.items():
        for v in variantes:
            if v.source:
                voulues[f"{projet}/{slug}/{v.nom}"] = (slug, v)
    if not voulues:  # catalogue vide (relevé en panne) : on ne touche ni au bucket ni à l'état
        print("Images : aucune demandée, bucket laissé tel quel")
        return {}
    etat = zimb_db.etat_lire(projet, CLE_ETAT, {}) or {}
    en_ligne = zimb_db._appel("zimb_images_liste", {"p_prefixe": projet + "/"}) or {}  # {chemin: octets}

    def traiter(chemin):
        slug, v = voulues[chemin]
        avant = etat.get(chemin) or {}
        if avant.get("src") == v.source and chemin in en_ligne:
            return chemin, avant, "reprise"
        try:
            brut = _telecharger(v.source)
            sha = hashlib.sha1(brut).hexdigest()[:16]
            if avant.get("sha") == sha and chemin in en_ligne:
                return chemin, {**avant, "src": v.source}, "reprise"
            webp = convertir(brut, v.largeur, v.hauteur)
            _envoyer(chemin, webp)
            return chemin, {"src": v.source, "sha": sha, "v": sha[:10], "o": len(webp), "orig": len(brut)}, "envoi"
        except Exception as e:  # source injoignable, image illisible, refus du bucket
            print(f"  image {chemin} : {str(e)[:200]}")
            return chemin, (avant if chemin in en_ligne and avant.get("v") else None), "echec"

    with ThreadPoolExecutor(paralleles) as pool:
        resultats = list(pool.map(traiter, sorted(voulues)))

    nouvel_etat, images, compte, octets, origine = {}, {}, {"envoi": 0, "reprise": 0, "echec": 0}, 0, 0
    for chemin, info, quoi in resultats:
        compte[quoi] += 1
        if not info:
            continue
        nouvel_etat[chemin] = info
        slug, v = voulues[chemin]
        images.setdefault(slug, {})[v.cle] = adresse(chemin, info["v"])
        if quoi == "envoi":
            octets += info["o"]
            origine += info.get("orig") or 0

    retirees = []
    if purger:
        retirees = sorted(c for c in en_ligne if c not in voulues)
        if retirees:
            try:
                _retirer(retirees)
            except Exception as e:  # réessayé au prochain relevé
                print(f"  purge des images impossible : {str(e)[:200]}")
                retirees = []
    if nouvel_etat != etat:
        zimb_db.etat_ecrire(projet, CLE_ETAT, nouvel_etat)
    total = sum(i.get("o") or 0 for i in nouvel_etat.values())
    print(f"Images : {compte['envoi']} envoyées ({octets // 1024} Ko, originaux {origine // 1024} Ko), "
          f"{compte['reprise']} inchangées, {compte['echec']} en échec, {len(retirees)} retirées ; "
          f"{len(nouvel_etat)} en ligne pour {projet}, {total / 1048576:.1f} Mo")
    return images
