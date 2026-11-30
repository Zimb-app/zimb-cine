"""Séances des cinémas de Nouvelle-Calédonie, relevées pour une page légère.

Sources (API JSON publiques utilisées par les sites des cinémas) :
  - Cinécity (Nouméa)   : POST https://cinecity.nc/api/shows  {dateBegin, dateEnd}  → toute la semaine
  - Origin cinéma (Dumbéa) : GET https://api.origincine.zerd-cinemas.fr/api/v1/performances?date=AAAA-MM-JJ  → un jour
Sorties à venir (films sans séance dans la semaine) :
  - Cinécity : POST https://cinecity.nc/api/ondisplay {isReleasedSoon, isUpcoming}, puis GET api/movie/<id> (durée, genres)
  - Origin   : GET https://api.origincine.zerd-cinemas.fr/api/v1/movies?page=N  (champ is_coming_soon, trié par sortie)

Écrit :
  - index.html    : modele.html avec les données intégrées (une seule requête pour lire la page)
  - affiches/     : vignettes WebP de 120 px (≈ 4 Ko), fabriquées à partir des affiches des cinémas
  - bucket « images » de la base zimb : affiches WebP de 600 px (≈ 50 Ko, details.images.portrait),
                    envoyées seulement quand elles changent, retirées quand le film quitte l'affiche
  - api/v1/, f/   : l'API commune zimb et une fiche par film
Tout est écrit dans le dossier SORTIE (par défaut _site/), publié tel quel sur GitHub Pages : rien n'est commité.
Les données vivent dans la base commune zimb (Supabase) : le programme précédent y est lu (état « seances »)
pour savoir s'il a changé, et le catalogue y est publié (zimb_db.publier), d'où sont tirés manifeste et journal.
Ne réécrit rien si le programme n'a pas changé (le site n'est republié que lorsqu'il bouge).
"""
import hashlib, io, json, os, re, shutil, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

import fiches  # un endpoint et une page par film

ICI = os.path.dirname(os.path.abspath(__file__))
NOUMEA = timezone(timedelta(hours=11))
JOURS = int(os.environ.get("JOURS", "8"))
UA = "Mozilla/5.0 (compatible; cine.zimb.app; releve des seances)"
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CINEMAS = {
    "cc": {"nom": "Cinécity", "lieu": "Nouméa, centre-ville", "site": "https://cinecity.nc/horaires-films"},
    "or": {"nom": "Origin cinéma", "lieu": "Dumbéa, Koutio", "site": "https://origincine.nc/seances"},
}


SORTIE = os.path.abspath(os.environ.get("SORTIE") or os.path.join(ICI, "_site"))


# Pauses entre essais pour les API des cinémas : une panne passagère (503) dure souvent plus d'une minute
PAUSES_API = (10, 20, 40, 60)


def http(url, data=None, headers=None, pauses=(3, 6)):
    h = {"User-Agent": UA, "Accept": "application/json", "Accept-Language": "fr-FR,fr"}
    h.update(headers or {})
    for i in range(len(pauses) + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=h, method="POST" if data is not None else "GET")
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:  # réseau
            err = e
        if i < len(pauses):
            time.sleep(pauses[i])
    raise RuntimeError(f"{url} : {err}")


def propre(t):
    """Texte lisible : lettres « grasses » Unicode → normales, espaces nettoyés."""
    t = unicodedata.normalize("NFKC", t or "")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def cle(titre):
    t = unicodedata.normalize("NFKD", titre or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(3d|vost|vostfr|vf|vo|avant[- ]premiere)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def casse(titre):
    """Les titres Cinécity sont en capitales : « HUNGER GAMES : LEVER… » → « Hunger games : lever… »."""
    if titre and titre.upper() == titre:
        t = titre.lower()
        t = re.sub(r"(^|[:!?.]\s+)([a-zà-ÿ])", lambda m: m.group(1) + m.group(2).upper(), t)
        return t
    return titre


EVENEMENTS = re.compile(r"\s*[-–:]\s*(cin[ée]ma d.ici et d.ailleurs|s[ée]ances? seniors?|s[ée]ance unique|cin[ée][- ]?go[uû]ter|"
                        r"cin[ée][- ]?d[ée]bat|avant[- ]premi[eè]re|s[ée]ance sp[ée]ciale|ciné[- ]?club)\s*$", re.I)


def scinde(titre):
    """« Club kid - cinema d'ici et d'ailleurs » → (« Club kid », « cinema d'ici et d'ailleurs »)."""
    m = EVENEMENTS.search(titre or "")
    return (titre[:m.start()].strip(), m.group(1).lower()) if m else (titre, None)


def age(v):
    if v in (None, "", 0, "0", "G", "Tout public", "TP", "U"):
        return "Tout public" if v not in (None, "", 0, "0") else None
    m = re.search(r"\d+", str(v))
    return f"-{m.group(0)}" if m else str(v)


# ---------------------------------------------------------------- Cinécity

def film_cc(m):
    """Fiche d'un film Cinécity (« movie » de api/shows, ou api/movie/<id>)."""
    fr = (m.get("infos") or {}).get("fr") or {}
    titre, evt_cc = scinde(propre(fr.get("title") or m.get("name")))
    poster = (fr.get("poster") or {}).get("small") or (fr.get("poster") or {}).get("medium")
    sortie = fr.get("released")
    return {
        "src": "cc", "id": m["id"], "titre": casse(titre), "cle": cle(titre), "evt": evt_cc,
        "duree": m.get("duration") or None, "genres": [g["name"] for g in m.get("genre") or []],
        "age": age(m.get("minAge") or fr.get("certification")), "synopsis": propre(fr.get("synopsis")),
        "affiche": ("https://cinecity.nc" + poster) if poster else None,
        "lien": f"https://cinecity.nc/films/{m.get('alias')}" if m.get("alias") else CINEMAS["cc"]["site"],
        "bande_annonce": f"https://www.youtube.com/watch?v={fr['trailer']}" if fr.get("trailer") else None,
        # « released » : minuit, heure de Nouméa, en millisecondes
        "sortie": datetime.fromtimestamp(sortie / 1000, NOUMEA).date().isoformat() if isinstance(sortie, (int, float)) and sortie > 0 else None,
    }


def cinecity_bientot():
    """Films « Prochainement » et « À venir » de Cinécity (rubrique « Bientôt » du site)."""
    corps = json.dumps({"isReleasedSoon": True, "isUpcoming": True}).encode()
    liste = json.loads(http("https://cinecity.nc/api/ondisplay", data=corps, headers={"Content-Type": "application/json"}, pauses=PAUSES_API))
    films = []
    for m in liste or []:
        detail = http(f"https://cinecity.nc/api/movie/{m['id']}")  # durée, genres, âge : absents de la liste
        films.append(dict(film_cc(json.loads(detail) if detail else m), bientot=True))
    return films


def cinecity(debut, fin):
    corps = json.dumps({"dateBegin": debut.isoformat(), "dateEnd": fin.isoformat()}).encode()
    donnees = json.loads(http("https://cinecity.nc/api/shows", data=corps, headers={"Content-Type": "application/json"}, pauses=PAUSES_API))
    films, seances = [], []
    for f in donnees:
        m = f["movie"]
        film = film_cc(m)
        evt_cc = film["evt"]
        films.append(film)
        for jour in f.get("shows") or []:
            for s in jour.get("shows") or []:
                if s.get("isCanceled") or s.get("showType") != "public":
                    continue
                salle = (s.get("room") or {}).get("name", "").strip()
                places = (s.get("seats") or {}).get("free")
                cap = (s.get("seats") or {}).get("cap") or 0
                options = []
                if s.get("is3D"): options.append("3D")
                if salle.startswith("VIP"): options.append("VIP")
                if evt_cc: options.append(evt_cc)
                if isinstance(places, int) and cap:
                    if places <= 0: options.append("complet")
                    elif places / cap < 0.1: options.append("presque complet")
                seances.append({
                    "film": m["id"], "cine": "cc", "debut": s["projectionBeginStr"][:16],
                    "version": "VOST" if s.get("lang") == "VO" else (s.get("lang") or "VF"),
                    "options": options, "salle": salle, "prix": (s.get("prices") or {}).get("full") or None,
                })
    return films, seances


# ---------------------------------------------------------------- Origin cinéma

def film_or(m, fid=None):
    fid = fid or m.get("external_id")
    titre, _ = scinde(propre(m.get("title")))
    return {
        "src": "or", "id": fid, "titre": titre, "cle": cle(titre),
        "duree": m.get("duration") or None, "genres": m.get("genres") or [], "age": age(m.get("rating")),
        "synopsis": propre(m.get("synopsis")), "affiche": m.get("poster_url"),
        "lien": f"https://origincine.nc/films/{fid}-{m.get('slug')}#seances" if m.get("slug") else CINEMAS["or"]["site"],
        "bande_annonce": m.get("trailer_url"),
        "sortie": (m.get("release_date") or "")[:10] or None,
    }


def origin_bientot(aujourdhui):
    """Films « Prochainement » d'Origin : la liste des films est triée par date de sortie, la plus récente d'abord."""
    films = []
    for page in range(1, 6):
        brut = http(f"https://api.origincine.zerd-cinemas.fr/api/v1/movies?page={page}", pauses=PAUSES_API)
        d = json.loads(brut) if brut else {}
        liste = d.get("data") or []
        films += [dict(film_or(m), bientot=True) for m in liste if m.get("is_coming_soon") and m.get("external_id")]
        sorties = [m.get("release_date") or "" for m in liste]
        if not liste or min(sorties)[:10] < aujourdhui or page >= ((d.get("pagination") or {}).get("last_page") or 1):
            break
        time.sleep(0.5)
    return films


def origin(jours):
    films, seances, vus = {}, [], set()
    for j in jours:
        brut = http(f"https://api.origincine.zerd-cinemas.fr/api/v1/performances?date={j.isoformat()}", pauses=PAUSES_API)
        for p in (json.loads(brut).get("data") if brut else None) or []:
            if p.get("is_school") or p["id"] in vus or p.get("sales_channel") not in (None, "all", "web"):
                continue
            vus.add(p["id"])
            m = p.get("movie") or {}
            fid = m.get("external_id") or p.get("movie_external_id")
            titre, evt_or = scinde(propre(m.get("title")))
            if fid not in films:
                films[fid] = film_or(m, fid)
            v = p.get("version_info") or {}
            options = []
            if p.get("is_3d"): options.append("3D")
            if p.get("is_premium"): options.append("Premium")
            if evt_or: options.append(evt_or)
            elif "EVENT" in (v.get("perf_type") or ""): options.append("événement")
            if p.get("is_full"): options.append("complet")
            elif p.get("is_almost_full"): options.append("presque complet")
            seances.append({
                "film": fid, "cine": "or", "debut": p["show_time"][:16].replace(" ", "T"),
                "version": "VOST" if v.get("version") == "VO" else (v.get("version") or "VF"),
                "options": options, "salle": p.get("screen_name"), "prix": None,
            })
        time.sleep(0.5)
    return list(films.values()), seances


# ---------------------------------------------------------------- Vignettes

def vignette(url):
    """Vignette WebP 120 px de large, ≈ 4 Ko. Le nom dépend de l'URL source : rien à refaire si elle existe."""
    if not url:
        return None
    nom = "affiches/" + hashlib.sha1(url.encode()).hexdigest()[:12] + ".webp"
    chemin = os.path.join(SORTIE, nom)
    if os.path.exists(chemin):
        return nom
    try:
        from PIL import Image
        brut = http(url, headers={"Accept": "*/*"})
        if not brut:
            return None
        im = Image.open(io.BytesIO(brut)).convert("RGB")
        im.thumbnail((120, 180))
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        im.save(chemin, "WEBP", quality=60, method=6)
        return nom
    except Exception as e:
        print(f"  vignette impossible ({url}) : {e}")
        return None


# ---------------------------------------------------------------- Assemblage

def ecrire_api(nom, obj):
    with open(os.path.join(SORTIE, "api", "v1", nom), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def main():
    maintenant = datetime.now(NOUMEA)
    debut = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    fin = debut + timedelta(days=JOURS) - timedelta(seconds=1)
    jours = [(debut + timedelta(days=i)).date() for i in range(JOURS)]

    erreurs = []
    try:
        f_cc, s_cc = cinecity(debut, fin)
        print(f"Cinécity : {len(f_cc)} films, {len(s_cc)} séances")
    except Exception as e:
        erreurs.append(f"Cinécity : {e}"); f_cc, s_cc = [], []
    try:
        f_or, s_or = origin(jours)
        print(f"Origin : {len(f_or)} films, {len(s_or)} séances")
    except Exception as e:
        erreurs.append(f"Origin : {e}"); f_or, s_or = [], []
    try:
        b_cc = cinecity_bientot()
        print(f"Cinécity, bientôt : {len(b_cc)} films")
    except Exception as e:
        erreurs.append(f"Cinécity (bientôt) : {e}"); b_cc = []
    try:
        b_or = origin_bientot(jours[0].isoformat())
        print(f"Origin, bientôt : {len(b_or)} films")
    except Exception as e:
        erreurs.append(f"Origin (bientôt) : {e}"); b_or = []

    import zimb_db
    precedent = zimb_db.etat_lire("cine", "seances", {}) or {}
    # Un cinéma injoignable : on ne publie rien (la page garde le programme précédent, complet)
    # et le workflow échoue, ce qui envoie un e-mail. Un cinéma sans séance, sans erreur, est normal.
    if erreurs:
        print("Erreurs :", *erreurs, sep="\n  ")
        if precedent:
            sys.exit(1)

    # Fusion des films des deux cinémas par titre normalisé, ou par bande-annonce commune
    # (« Dune 3 » chez Cinécity, « Dune Troisieme Partie » chez Origin : même vidéo YouTube)
    films, par_cle, par_ba, renvoi = [], {}, {}, {}
    for f in f_or + f_cc + b_or + b_cc:  # Origin d'abord : ses titres ont une casse normale ; les séances avant les sorties
        k, yt = f["cle"], fiches.youtube_id(f.get("bande_annonce"))
        if k not in par_cle and yt in par_ba:
            par_cle[k] = par_ba[yt]
        if k in par_cle:
            g = par_cle[k]
            # Origin écrit parfois sans accents ni apostrophes (« Le Noel D Ernest ») : on prend le titre le plus complet
            riche = lambda t: sum(1 for c in t if ord(c) > 127 or c in "'’")
            if riche(f["titre"]) > riche(g["titre"]):
                g["titre"] = f["titre"]
            g["liens"].setdefault(f["src"], f["lien"])
            for champ in ("duree", "age", "synopsis", "affiche", "bande_annonce", "sortie"):
                if not g.get(champ) and f.get(champ):
                    g[champ] = f[champ]
            if not g["genres"]:
                g["genres"] = f["genres"]
            g["bientot"] = g.get("bientot") or f.get("bientot", False)
        else:
            g = {k2: f.get(k2) for k2 in ("titre", "duree", "genres", "age", "synopsis", "affiche", "bande_annonce", "sortie")}
            g["liens"] = {f["src"]: f["lien"]}
            g["bientot"] = f.get("bientot", False)
            par_cle[k] = g
            films.append(g)
        if yt:
            par_ba.setdefault(yt, g)
        renvoi[(f["src"], f["id"])] = g

    seances = []
    for s in s_or + s_cc:
        g = renvoi.get((s["cine"], s["film"]))
        if g is None or s["debut"][:10] < jours[0].isoformat():
            continue
        seances.append((g, s))

    avec_seances = {id(g) for g, _ in seances}
    # Sorties à venir : films annoncés par un cinéma, sans séance dans la semaine relevée
    # (une sortie déjà passée sans séance n'est plus « à venir » : on l'ignore)
    bientot = [g for g in films if id(g) not in avec_seances and g["bientot"] and (g["sortie"] or "9") >= jours[0].isoformat()]
    utiles = [g for g in films if id(g) in avec_seances] + bientot
    for g in utiles:
        g["affiche_src"] = g.pop("affiche", None)
        g["vignette"] = vignette(g["affiche_src"])
    utiles.sort(key=lambda g: g["titre"].lower())
    index = {id(g): i for i, g in enumerate(utiles)}

    # Affiches légères (WebP, 600 px de large) dans le bucket « images » : seules les nouvelles ou les modifiées
    # sont envoyées, celles des films qui ne sont plus à l'affiche sont retirées
    import zimb_images
    def grande(u):  # Cinécity : « /small » (111 × 150) → « /medium » ; Origin : déjà en 600 × 800
        return u[:-len("small")] + "medium" if u and u.startswith("https://cinecity.nc/") and u.endswith("/small") else u
    slug_de = lambda g: fiches.slug(f"cine:{cle(g['titre']).replace(' ', '-')}")
    legeres = zimb_images.appliquer("cine", {
        slug_de(g): [zimb_images.Variante("portrait", "affiche-600.webp", grande(g["affiche_src"]), 600)] for g in utiles})

    donnees = {
        "cinemas": CINEMAS,
        "jours": [j.isoformat() for j in jours],
        "films": [{"t": g["titre"], "d": g["duree"], "g": g["genres"][:2], "a": g["age"], "s": g["synopsis"],
                   "v": g["vignette"], "l": g["liens"], "ba": g["bande_annonce"],
                   "f": "f/" + fiches.slug(f"cine:{cle(g['titre']).replace(' ', '-')}") + "/",
                   **({"so": g["sortie"]} if g["sortie"] and g["sortie"] >= jours[0].isoformat() else {})} for g in utiles],
        # films à venir (sans séance cette semaine), par date de sortie
        "bientot": sorted((index[id(g)] for g in bientot), key=lambda i: (utiles[i]["sortie"] or "9", utiles[i]["titre"].lower())),
        "affiches": [g["affiche_src"] for g in utiles],
        "images": [legeres.get(slug_de(g)) for g in utiles],
        "seances": sorted([[index[id(g)], s["cine"], s["debut"], s["version"], s["options"], s["salle"], s["prix"]]
                           for g, s in seances], key=lambda x: (x[2], x[1], x[0])),
    }
    # Les vignettes plus utilisées sont supprimées
    gardees = {f["v"] for f in donnees["films"] if f["v"]}
    dossier = os.path.join(SORTIE, "affiches")
    if os.path.isdir(dossier):
        for n in os.listdir(dossier):
            if "affiches/" + n not in gardees:
                os.remove(os.path.join(dossier, n))

    ancien = {k: v for k, v in precedent.items() if k != "maj"}
    if ancien == donnees and not os.environ.get("FORCER"):
        print("Programme inchangé.")
        sortie_workflow("publier", "non")
        return
    donnees["maj"] = maintenant.isoformat(timespec="minutes")
    # retenu dans la base seulement après la mise en ligne (étape finale du workflow)
    json.dump(donnees, open(os.path.join(ICI, "_etat_seances.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # API publique, lisible (noms de champs explicites, URL absolues) : pour une future appli mobile zimb
    api = {
        "version": 1, "maj": donnees["maj"], "fuseau": "Pacific/Noumea", "cinemas": CINEMAS,
        "films": [{"id": i, "titre": f["t"], "duree_min": f["d"], "genres": f["g"], "age": f["a"], "synopsis": f["s"],
                   "vignette": f"https://cine.zimb.app/{f['v']}" if f["v"] else None, "reserver": f["l"], "bande_annonce": f["ba"],
                   "sortie": f.get("so")}
                  for i, f in enumerate(donnees["films"])],
        "a_venir": donnees["bientot"],
        "seances": [{"film": s[0], "cinema": s[1], "debut": s[2], "version": s[3], "options": s[4], "salle": s[5], "prix_xpf": s[6]}
                    for s in donnees["seances"]],
    }
    for i, f in enumerate(api["films"]):
        f["affiche"] = donnees["affiches"][i]
        f["images"] = donnees["images"][i]
    os.makedirs(os.path.join(SORTIE, "api", "v1"), exist_ok=True)
    ecrire_api("seances.json", api)

    # Contrat commun zimb : catalogue (forme commune à tous les projets) + index
    def dur(m): return f"{m // 60} h {m % 60:02d}" if m else None
    elements, seances_de = [], {}
    for i, f in enumerate(api["films"]):
        ss = [s for s in api["seances"] if s["film"] == i]
        seances_de[f"cine:{cle(f['titre']).replace(' ', '-')}"] = ss
        a_venir = [s for s in ss if s["debut"] >= maintenant.strftime("%Y-%m-%dT%H:%M")] or ss
        cines = sorted({s["cinema"] for s in ss}) or sorted(f["reserver"])
        prochain = not ss  # sortie à venir, pas encore de séance
        elements.append({
            "id": f"cine:{cle(f['titre']).replace(' ', '-')}", "type": "film", "titre": f["titre"],
            "sous_titre": " · ".join(x for x in (dur(f["duree_min"]), ", ".join(f["genres"] or []), f["age"]) if x) or None,
            "description": f["synopsis"], "image": f["vignette"], "url": next(iter(f["reserver"].values()), None),
            "etiquettes": [CINEMAS[c]["nom"] for c in cines] + sorted({s["version"] for s in ss}) + (f["genres"] or []),
            "dispo_nc": True, "date": a_venir[0]["debut"] if a_venir else f["sortie"], "note": None,
            "details": {"film": i, "duree_min": f["duree_min"], "age": f["age"], "genres": f["genres"], "affiche": f["affiche"],
                        "reserver": f["reserver"], "bande_annonce": f["bande_annonce"], "nb_seances": len(ss),
                        "prochaines_seances": [{k: s[k] for k in ("cinema", "debut", "version", "options")} for s in a_venir[:6]],
                        "sortie": f["sortie"], "a_venir": prochain,
                        **({"images": f["images"]} if f["images"] else {})},
            "action": "Voir chez le cinéma" if prochain else "Réserver",
            "medias": [{"type": "youtube", "id": fiches.youtube_id(f["bande_annonce"]), "titre": "Bande-annonce"}]
                      if fiches.youtube_id(f["bande_annonce"]) else [],
        })
    fiches.preparer(elements, "https://cine.zimb.app")
    # base commune : révisions et journal calculés par Supabase, puis fichiers publics tirés de la base
    r = zimb_db.publier("cine", elements, score=lambda e: e["details"].get("nb_seances") or 0)
    rev = zimb_db.exporter(os.path.join(SORTIE, "api", "v1"), "cine", "https://cine.zimb.app", entete={"maj": donnees["maj"]})
    print(f"API : révision {rev} ({r['ajouts']} ajouts, {r['modifs']} modifs, {r['suppressions']} suppressions)")

    JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    MOIS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
    def jour_fr(iso):
        d = datetime.fromisoformat(iso[:10])
        return f"{JOURS_FR[d.weekday()]} {d.day} {MOIS_FR[d.month - 1]}"
    def sections(e):
        ss = sorted(seances_de.get(e["id"], []), key=lambda x: x["debut"])
        par_jour = {}
        for x in ss:
            par_jour.setdefault(x["debut"][:10], {}).setdefault(x["cinema"], []).append(x)
        lignes = ""
        for j, cines in par_jour.items():
            txt = " · ".join(f"<b>{fiches.E(CINEMAS[c]['nom'])}</b> " + ", ".join(
                fiches.E(x["debut"][11:16]) + (f" <small>{fiches.E(' '.join(([] if x['version'] == 'VF' else [x['version']]) + x['options']))}</small>"
                                               if x["version"] != "VF" or x["options"] else "") for x in l) for c, l in cines.items())
            lignes += f"<li><span>{fiches.E(jour_fr(j))}</span><span>{txt}</span></li>"
        resa = " · ".join(f'<a href="{fiches.E(u)}" rel="noopener">Réserver chez {fiches.E(CINEMAS[c]["nom"])}</a>'
                          for c, u in (e["details"].get("reserver") or {}).items())
        if not lignes:  # sortie à venir
            d = e["details"]
            quand = f"Sortie le {fiches.E(jour_fr(d['sortie']))}" if d.get("sortie") else "Sortie prochaine"
            chez = " et ".join(f'<a href="{fiches.E(u)}" rel="noopener">{fiches.E(CINEMAS[c]["nom"])}</a>' for c, u in (d.get("reserver") or {}).items())
            return [("Prochainement", f'<p>{quand}{" chez " + chez if chez else ""}.</p>'
                     f'<p class="note">Les séances apparaîtront ici dès que le cinéma les aura publiées.</p>')]
        return [("Séances de la semaine", f'<ul class="lignes">{lignes}</ul><p class="note">Relevées toutes les 2 heures ; '
                 f'vérifiez sur le site du cinéma avant de partir.</p><p>{resa}</p>')] if lignes else []
    def infos(e):
        d = e["details"]
        return [("Sortie", fiches.E(jour_fr(d["sortie"])) if d.get("sortie") else None),
                ("Durée", fiches.E(dur(d.get("duree_min")))), ("Âge", fiches.E(d.get("age"))),
                ("Genres", fiches.E(", ".join(d.get("genres") or []))), ("Séances", fiches.E(d.get("nb_seances")) if d.get("nb_seances") else None)]
    ecr, sup_f = fiches.publier(SORTIE, "https://cine.zimb.app", "Ciné NC", elements, sections=sections, infos=infos, couleur="#C2410C", badge_nc=False,
                   mention='Horaires, affiches et bandes-annonces : <a href="https://cinecity.nc" rel="noopener">Cinécity</a> et '
                           '<a href="https://origincine.nc" rel="noopener">Origin cinéma</a>.')
    print(f"Fiches : {ecr} fichiers écrits, {sup_f} supprimés")
    ecrire_api("index.json", {
        "version": 1, "projet": "cine", "nom": "Ciné NC",
        "description": "Séances de la semaine et sorties à venir de Cinécity (Nouméa) et d'Origin cinéma (Dumbéa).",
        "site": "https://cine.zimb.app", "maj": donnees["maj"], "frequence": "toutes les 2 heures",
        "fichiers": {"catalogue": "https://cine.zimb.app/api/v1/catalogue.json", "seances": "https://cine.zimb.app/api/v1/seances.json",
                     "element": "https://cine.zimb.app/api/v1/elements/<slug>.json", "page": "https://cine.zimb.app/f/<slug>/",
                     "manifeste": "https://cine.zimb.app/api/v1/manifeste.json"},
        "types": ["film"], "total": len(elements), "fuseau": "Pacific/Noumea", "revision": rev,
    })

    modele = open(os.path.join(ICI, "modele.html"), encoding="utf-8").read()
    page_donnees = {k: v for k, v in donnees.items() if k not in ("affiches", "images")}  # grandes affiches : utiles à l'API, pas à la page
    bloc = json.dumps(page_donnees, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = modele.replace("/*DONNEES*/null", bloc)
    open(os.path.join(SORTIE, "index.html"), "w", encoding="utf-8").write(page)
    for f in ("sw.js", "CNAME"):  # fichiers statiques du site
        shutil.copy(os.path.join(ICI, f), os.path.join(SORTIE, f))
    sortie_workflow("publier", "oui")
    print(f"Écrit : {len(donnees['films'])} films (dont {len(donnees['bientot'])} à venir), {len(donnees['seances'])} séances, index.html {len(page.encode()) // 1024} Ko")


def sortie_workflow(nom, valeur):
    """Indique au workflow s'il faut publier (GITHUB_OUTPUT)."""
    f = os.environ.get("GITHUB_OUTPUT")
    if f:
        with open(f, "a", encoding="utf-8") as o:
            o.write(f"{nom}={valeur}\n")


if __name__ == "__main__":
    main()
