"""Base commune zimb (Supabase) pour les relevés (version de référence, copiée dans chaque projet).

Remplace l'écriture des fichiers de manifeste.py : les données vivent dans la base, et les fichiers publics
sont régénérés à chaque relevé à partir d'elle, puis publiés sur GitHub Pages (jamais commités).

    import zimb_db
    r = zimb_db.publier("cine", elements, volatils=(...), nouveaute=lambda e: ..., score=lambda e: ...)
    zimb_db.exporter(dossier_api_v1, "cine", site, entete={"maj": ...}, volatils=(...))
    etat = zimb_db.etat_lire("play", "etat_jeux", {})       # à la place de etat_jeux.json
    zimb_db.etat_ecrire("play", "etat_jeux", etat)

Fichiers écrits par exporter() dans api/v1/ (mêmes noms et même forme qu'avec manifeste.py) :
  catalogue.json, empreintes.json, manifeste.json, nouveautes.json, journal/<n>.json

Variables d'environnement (secrets GitHub) :
  SUPABASE_URL         https://<ref>.supabase.co
  SUPABASE_SECRET_KEY  clé secrète du projet (sb_secret_…), jamais dans le code ni dans un fichier
"""
import json, os, time, urllib.error, urllib.request

import manifeste  # empreinte() : même calcul qu'avant, sans les champs volatils

NOUVEAUTES_JOURS = 7
NOUVEAUTES_PAR_JOUR = 10


def _appel(fonction, corps, essais=3):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/rpc/" + fonction
    cle = os.environ["SUPABASE_SECRET_KEY"].strip()
    donnees = json.dumps(corps, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    for i in range(essais):
        req = urllib.request.Request(url, data=donnees, method="POST", headers={
            "apikey": cle, "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                txt = r.read().decode("utf-8")
                return json.loads(txt) if txt else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            if e.code < 500 or i == essais - 1:
                raise RuntimeError(f"Supabase {fonction} : HTTP {e.code} {detail}") from None
        except urllib.error.URLError:
            if i == essais - 1:
                raise
        time.sleep(5 * (i + 1))


def publier(projet, elements, volatils=(), nouveaute=None, score=None):
    """Envoie le catalogue complet du projet ; la base calcule ajouts, modifs et suppressions.
    Retourne {"revision", "ajouts", "modifs", "suppressions", "premiere"}."""
    envoi = []
    for e in elements:
        x = dict(e)
        x["_empreinte"] = manifeste.empreinte(e, volatils)
        if nouveaute:
            x["_nouveaute"] = nouveaute(e)
        if score:
            x["_score"] = score(e)
        envoi.append(x)
    return _appel("zimb_publier", {"p_projet": projet, "p_elements": envoi})


def _ecrire(chemin, obj):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    return os.path.getsize(chemin)


def exporter(dossier, projet, site, entete=None, volatils=()):
    """Écrit les fichiers publics de l'API à partir de la base. `entete` : champs du catalogue autres que
    les éléments (« maj » des données, etc.). Retourne la révision."""
    d = _appel("zimb_export", {"p_projet": projet, "p_jours": NOUVEAUTES_JOURS, "p_par_jour": NOUVEAUTES_PAR_JOUR})
    rev, maj = d["revision"], d.get("maj")
    catalogue = {"version": 1, "projet": projet, **(entete or {}), "elements": d["elements"], "revision": rev}
    f_cat = os.path.join(dossier, "catalogue.json")
    _ecrire(f_cat, catalogue)
    _ecrire(os.path.join(dossier, "empreintes.json"), {"version": 1, "projet": projet, "revision": rev, "empreintes": d["empreintes"]})
    _ecrire(os.path.join(dossier, "nouveautes.json"), {"version": 1, "projet": projet, "jours": NOUVEAUTES_JOURS,
                                                       "par_jour": NOUVEAUTES_PAR_JOUR, "elements": d["nouveautes"], "maj": maj})
    d_journal = os.path.join(dossier, "journal")
    os.makedirs(d_journal, exist_ok=True)
    liste = []
    for j in d["journal"]:  # du plus récent au plus ancien
        octets = _ecrire(os.path.join(d_journal, f"{j['revision']}.json"), {"version": 1, "projet": projet, **j})
        liste.append({"revision": j["revision"], "maj": j["maj"], "ajouts": len(j["ajouts"]), "modifs": len(j["modifs"]),
                      "suppressions": len(j["suppressions"]), "octets": octets, "url": f"{site}/api/v1/journal/{j['revision']}.json"})
    gardes = {f"{j['revision']}.json" for j in liste}
    for n in os.listdir(d_journal):
        if n.endswith(".json") and n not in gardes:
            os.remove(os.path.join(d_journal, n))
    _ecrire(os.path.join(dossier, "manifeste.json"), {
        "version": 1, "projet": projet, "revision": rev, "maj": maj, "total": len(d["elements"]),
        "catalogue": {"url": f"{site}/api/v1/catalogue.json", "octets": os.path.getsize(f_cat)},
        "empreintes": f"{site}/api/v1/empreintes.json",
        "nouveautes": f"{site}/api/v1/nouveautes.json",
        # une application à la révision r peut se mettre à jour par le journal si r >= rattrapable_depuis
        "rattrapable_depuis": (liste[-1]["revision"] - 1) if liste else rev,
        "journal": liste,
        "volatils": list(volatils),
    })
    return rev


def etat_lire(projet, cle, defaut=None):
    v = _appel("zimb_etat_lire", {"p_projet": projet, "p_cle": cle})
    return defaut if v is None else v


def etat_ecrire(projet, cle, valeur):
    _appel("zimb_etat_ecrire", {"p_projet": projet, "p_cle": cle, "p_valeur": valeur})
