"""Manifeste et journal des changements de l'API zimb v1 (version de référence, copiée dans chaque projet).

À appeler après avoir construit le catalogue, à la place de l'écriture directe de catalogue.json :

    import manifeste
    manifeste.publier(dossier_api_v1, "play", catalogue, site="https://play.zimb.app", volatils=("details.installations_n",))

Fichiers écrits dans api/v1/ :
  catalogue.json      le catalogue complet, avec son numéro de « revision »
  manifeste.json      petit fichier lu par l'application à chaque synchronisation
  empreintes.json     {id: empreinte} de chaque élément (contrôle et réconciliation)
  journal/<n>.json    les changements de la révision n-1 à n : ajouts, modifs (éléments complets), suppressions (id)

Une révision n'est créée que si au moins un élément a changé : relancer sans changement ne touche à rien.
Les champs « volatils » (popularité, nombre de votes…) ne comptent pas dans l'empreinte : leur variation seule
ne crée pas de révision ; leur valeur est mise à jour la prochaine fois que l'élément change pour une autre raison.
"""
import hashlib, json, os
from datetime import datetime, timedelta, timezone

GARDER_JOURS = 30        # journaux conservés
GARDER_MAXI = 400        # et au plus ce nombre de révisions


def _lire(chemin, defaut=None):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defaut


def _ecrire(chemin, obj):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, chemin)
    return os.path.getsize(chemin)


def _sans(element, volatils):
    """Copie de l'élément sans les champs volatils (chemins pointés : « details.popularite »)."""
    e = json.loads(json.dumps(element))
    for chemin in volatils:
        o, parts = e, chemin.split(".")
        for p in parts[:-1]:
            o = o.get(p) if isinstance(o, dict) else None
            if o is None:
                break
        if isinstance(o, dict):
            o.pop(parts[-1], None)
    return e


def empreinte(element, volatils=()):
    brut = json.dumps(_sans(element, volatils), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(brut.encode("utf-8")).hexdigest()[:12]


NOUVEAUTES_JOURS = 7     # nouveautes.json : les arrivées des 7 derniers jours
NOUVEAUTES_PAR_JOUR = 10 # au plus 10 par jour, les mieux classées
NOUMEA = timezone(timedelta(hours=11))
CHAMPS_COURTS = ("id", "type", "titre", "sous_titre", "image", "url", "page", "etiquettes", "dispo_nc", "date", "note")


def _instant(valeur):
    """« 2026-11-29 » (minuit à Nouméa) ou date ISO complète → datetime UTC ; None si illisible."""
    if not valeur:
        return None
    try:
        v = str(valeur)
        d = datetime.fromisoformat(v + "T00:00:00+11:00" if len(v) == 10 else v.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=NOUMEA)).astimezone(timezone.utc)
    except ValueError:
        return None


def _nouveautes(dossier, projet, site, par_id, anciennes, ancien_catalogue, nouveaute, score, maintenant):
    """Met à jour nouveautes.json : chaque élément arrivé dans les 7 derniers jours, avec « ajoute_le ».
    Arrivée = nouvel id (date fournie par `nouveaute` si elle est récente, sinon maintenant),
    ou date d'arrivée qui change sur un élément connu (ex. nouvelle saison d'une série).
    Premier passage (pas encore de fichier) : amorcé avec les éléments dont `nouveaute` est récente."""
    f = os.path.join(dossier, "nouveautes.json")
    avant = _lire(f)
    limite = maintenant - timedelta(days=NOUVEAUTES_JOURS)
    entrees = {e["element"]["id"]: e for e in (avant or {}).get("elements", [])}
    recent = lambda d: d is not None and limite <= d <= maintenant + timedelta(days=1)
    for i, e in par_id.items():
        d = _instant(nouveaute(e)) if nouveaute else None
        if avant is None:
            if recent(d):
                entrees[i] = {"ajoute_le": d}
        elif i not in anciennes:
            entrees[i] = {"ajoute_le": d if recent(d) else maintenant}
        elif nouveaute and recent(d) and i in ancien_catalogue and _instant(nouveaute(ancien_catalogue[i])) != d:
            entrees[i] = {"ajoute_le": d}
    garde = []
    for i, x in entrees.items():
        quand = x["ajoute_le"] if isinstance(x["ajoute_le"], datetime) else _instant(x["ajoute_le"])
        if i in par_id and quand and quand >= limite:  # disparu du catalogue ou trop ancien : retiré
            garde.append((quand, i))
    # au plus N par jour (heure de Nouméa), les mieux classées
    par_jour = {}
    for quand, i in garde:
        par_jour.setdefault(quand.astimezone(NOUMEA).date(), []).append((quand, i))
    retenus = []
    for jour, liste in par_jour.items():
        liste.sort(key=lambda x: (score(par_id[x[1]]) if score else 0, x[0]), reverse=True)
        retenus += liste[:NOUVEAUTES_PAR_JOUR]
    retenus.sort(key=lambda x: x[0], reverse=True)
    elements = [{"ajoute_le": q.isoformat(timespec="seconds"),
                 "element": {k: par_id[i].get(k) for k in CHAMPS_COURTS if k in par_id[i]}} for q, i in retenus]
    nouveau = {"version": 1, "projet": projet, "jours": NOUVEAUTES_JOURS, "par_jour": NOUVEAUTES_PAR_JOUR, "elements": elements}
    if avant is None or avant.get("elements") != elements:
        _ecrire(f, dict(nouveau, maj=maintenant.isoformat(timespec="seconds")))
    return len(elements)


def publier(dossier, projet, catalogue, site, volatils=(), nouveaute=None, score=None):
    """Écrit catalogue, manifeste, empreintes et, s'il y a du changement, une nouvelle entrée de journal ;
    tient à jour nouveautes.json. `nouveaute(element)` donne sa date d'arrivée connue (ou None),
    `score(element)` sert à garder les plus intéressantes quand un jour en compte trop.
    Retourne (revision, nb_ajouts, nb_modifs, nb_suppressions)."""
    maintenant = datetime.now(timezone.utc)
    ancien = _lire(os.path.join(dossier, "manifeste.json"), {}) or {}
    anciennes = _lire(os.path.join(dossier, "empreintes.json"), {}) or {}
    anciennes = anciennes.get("empreintes", anciennes) if isinstance(anciennes, dict) else {}
    ancien_catalogue = {e["id"]: e for e in (_lire(os.path.join(dossier, "catalogue.json"), {}) or {}).get("elements", [])} if nouveaute else {}
    revision = int(ancien.get("revision") or 0)

    elements = catalogue.get("elements", [])
    par_id = {}
    for e in elements:  # un id en double garderait la dernière version : on garde la première, comme l'affichage
        par_id.setdefault(e["id"], e)
    nouvelles = {i: empreinte(e, volatils) for i, e in par_id.items()}

    ajouts = [par_id[i] for i in nouvelles if i not in anciennes]
    modifs = [par_id[i] for i in nouvelles if i in anciennes and anciennes[i] != nouvelles[i]]
    suppressions = [i for i in anciennes if i not in nouvelles]
    change = bool(ajouts or modifs or suppressions) or not ancien

    journal = list(ancien.get("journal") or [])
    if change:
        revision += 1
        if ancien:  # la toute première révision n'a pas de journal : l'application charge le catalogue complet
            entree = {"version": 1, "projet": projet, "revision": revision, "precedente": revision - 1,
                      "maj": maintenant.isoformat(timespec="seconds"),
                      "ajouts": ajouts, "modifs": modifs, "suppressions": suppressions}
            octets = _ecrire(os.path.join(dossier, "journal", f"{revision}.json"), entree)
            journal.insert(0, {"revision": revision, "maj": entree["maj"], "ajouts": len(ajouts), "modifs": len(modifs),
                               "suppressions": len(suppressions), "octets": octets,
                               "url": f"{site}/api/v1/journal/{revision}.json"})
        # ménage : au-delà de 30 jours (ou de 400 révisions), les journaux disparaissent ;
        # une application plus en retard recharge simplement le catalogue complet
        limite = (maintenant - timedelta(days=GARDER_JOURS)).isoformat()
        journal = [j for j in journal if j["maj"] >= limite][:GARDER_MAXI]
        dossier_journal = os.path.join(dossier, "journal")
        if os.path.isdir(dossier_journal):
            gardes = {f"{j['revision']}.json" for j in journal}
            for n in os.listdir(dossier_journal):
                if n.endswith(".json") and n not in gardes:
                    os.remove(os.path.join(dossier_journal, n))

    f_catalogue = os.path.join(dossier, "catalogue.json")
    if change or not os.path.exists(os.path.join(dossier, "nouveautes.json")):
        _nouveautes(dossier, projet, site, par_id, anciennes if ancien else {}, ancien_catalogue, nouveaute, score, maintenant)
    if change or not os.path.exists(f_catalogue):
        _ecrire(f_catalogue, dict(catalogue, revision=revision))
    if change or "nouveautes" not in ancien:
        _ecrire(os.path.join(dossier, "empreintes.json"), {"version": 1, "projet": projet, "revision": revision, "empreintes": nouvelles})
        _ecrire(os.path.join(dossier, "manifeste.json"), {
            "version": 1,
            "projet": projet,
            "revision": revision,
            "maj": maintenant.isoformat(timespec="seconds"),
            "total": len(par_id),
            "catalogue": {"url": f"{site}/api/v1/catalogue.json", "octets": os.path.getsize(f_catalogue)},
            "empreintes": f"{site}/api/v1/empreintes.json",
            "nouveautes": f"{site}/api/v1/nouveautes.json",
            # une application à la révision r peut se mettre à jour par le journal si r >= rattrapable_depuis
            "rattrapable_depuis": (journal[-1]["revision"] - 1) if journal else revision,
            "journal": journal,
            "volatils": list(volatils),
        })
    return revision, len(ajouts), len(modifs), len(suppressions)
