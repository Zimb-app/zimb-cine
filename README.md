# Ciné NC : les séances de Cinécity et d'Origin cinéma, sur une page légère

Site : https://cine.zimb.app · API : https://cine.zimb.app/api/v1/seances.json

Les sites des cinémas pèsent plusieurs Mo (Cinécity ≈ 6 Mo, Origin ≈ 4 Mo pour la page d'accueil).
Cette page contient toutes les séances de la semaine des deux salles en **≈ 23 Ko compressés**, plus des
vignettes d'affiches de ≈ 3 Ko chargées à la demande. Elle reste lisible hors connexion (`sw.js`).

| Fichier | Rôle |
|---|---|
| `fetch_cine.py` | Relève les séances, fusionne les films des deux salles, fabrique les vignettes, construit le site dans `_site/`. |
| `modele.html` | La page, avec l'emplacement `/*DONNEES*/null` où le relevé insère les données. |
| `sw.js` | Copie hors connexion : réseau d'abord (4 s), sinon la copie enregistrée. |
| `zimb_db.py` | Accès à la base commune zimb (Supabase) : publication du catalogue, état, export de l'API. |
| `fiches.py`, `manifeste.py` | Modules communs d'api.zimb.app : une page par film, empreintes des éléments. |
| `zimb_images.py` | Module commun d'api.zimb.app : affiches légères (WebP 600 px) dans le bucket `images` de la base zimb. |
| `.github/workflows/releve.yml` | Relevé toutes les 2 heures ; met le site en ligne seulement si le programme a changé. |

## Données : rien dans Git

Le dépôt ne contient que le code. À chaque relevé :

1. le programme précédent est lu dans la base commune zimb (Supabase, état `cine/seances`) ;
2. s'il a changé, les films sont publiés dans la base (`zimb_publier`), qui calcule révisions et journal ;
3. le site est construit dans `_site/` : `index.html` (données intégrées), `affiches/`, `api/v1/`, `f/` ;
4. `_site/` est mis en ligne sur GitHub Pages par le workflow (aucun commit), puis le programme est retenu dans la base.

Les vignettes sont gardées d'un relevé à l'autre dans le cache de GitHub Actions.

Affiches pour l'application : une version WebP de 600 px de large (≈ 50 Ko au lieu de 500 Ko chez Cinécity) est
déposée dans le bucket public `images` de la base zimb (`cine/<slug>/affiche-600.webp`) et donnée dans
`details.images.portrait` du catalogue (et `images` dans `seances.json`). Elle n'est envoyée que si l'affiche
change, et retirée du bucket quand le film n'est plus à l'affiche.
Secret nécessaire : `SUPABASE_SECRET_KEY` (secret de l'organisation Zimb-app).

## Sources

Les API JSON publiques qu'utilisent les sites des cinémas eux-mêmes :

- **Cinécity** : `POST https://cinecity.nc/api/shows` avec `{"dateBegin", "dateEnd"}` (ISO, +11:00), toute la semaine en un appel.
- **Origin cinéma** (ex-MK2 Dumbéa) : `GET https://api.origincine.zerd-cinemas.fr/api/v1/performances?date=AAAA-MM-JJ`, un jour par appel.

Sorties à venir (films annoncés, sans séance dans la semaine relevée) : onglet « Bientôt » de la page, et une fiche par film.

- **Cinécity** : `POST https://cinecity.nc/api/ondisplay` avec `{"isReleasedSoon": true, "isUpcoming": true}` (rubrique « Bientôt »),
  puis `GET https://cinecity.nc/api/movie/<id>` pour la durée et les genres ; date de sortie dans `infos.fr.released`.
- **Origin cinéma** : `GET https://api.origincine.zerd-cinemas.fr/api/v1/movies?page=N`, films avec `is_coming_soon` (liste triée par sortie).

Les titres diffèrent parfois d'un cinéma à l'autre (« Dune 3 », « Dune Troisieme Partie ») : deux films qui ont la même
bande-annonce YouTube sont aussi fusionnés.

Quelques requêtes toutes les deux heures, soit moins qu'un seul visiteur sur leurs sites. Chaque horaire renvoie
vers la page du film chez le cinéma, pour réserver.

Les films des deux salles sont fusionnés par titre normalisé. Les mentions d'événement en fin de titre
(« cinéma d'ici et d'ailleurs », « séance unique », « ciné-goûter »…) deviennent une étiquette de la séance.

Si un cinéma ne répond pas, rien n'est mis en ligne (la page garde le programme précédent) et le workflow échoue,
ce qui envoie un e-mail.

## API `api/v1/seances.json`

```
{ "version": 1, "maj": "2026-11-29T13:47+11:00", "fuseau": "Pacific/Noumea",
  "cinemas": { "cc": {"nom", "lieu", "site"}, "or": {…} },
  "films":   [ {"id", "titre", "duree_min", "genres", "age", "synopsis", "vignette", "reserver": {"cc": url, "or": url}, "bande_annonce",
                "sortie": "2026-12-16" | null (date de sortie, si elle est à venir)} ],
  "a_venir": [ <id des films sans séance cette semaine, par date de sortie> ],
  "seances": [ {"film": <id du film>, "cinema": "cc"|"or", "debut": "2026-11-29T14:00" (heure locale), "version": "VF"|"VOST",
                "options": ["3D", "VIP", "Premium", "complet", "presque complet", "séance unique", …], "salle", "prix_xpf"} ] }
```
`prix_xpf` : plein tarif, connu pour Cinécity seulement.
