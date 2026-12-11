# ATC-tracker

Interface web en français et API locale pour un Raspberry Pi 1 modèle B. Le serveur
utilise la bibliothèque standard de Python et sert des fichiers statiques. Il
n’y a ni dépendance à installer, ni compilation du front, ni service distant.

## Démarrer

Avec Python 3.7 ou plus récent sur le Pi, depuis le dossier du projet :

```sh
python3 server.py --host 0.0.0.0 --port 3000
```

Ouvrir `http://ADRESSE_DU_PI:3000` sur le réseau local de confiance. L’API
est partagée entre les navigateurs et fonctionne sans authentification. Pour
un accès depuis la machine qui lance le serveur, `python3 server.py` suffit.

## Démarrage automatique sur le Raspberry Pi

Placer le projet dans `~/ATC-tracker`. Pour un dépôt privé, on peut télécharger
l’archive ZIP depuis GitHub sur un ordinateur connecté, puis la transférer sur
le Pi par SCP et décompresser son contenu dans ce dossier.

Depuis une session SSH ouverte sous le compte qui héberge le projet :

```sh
cd ~/ATC-tracker
install -Dm644 deploy/atc-tracker.service ~/.config/systemd/user/atc-tracker.service
systemctl --user daemon-reload
sudo loginctl enable-linger "$(id -un)"
systemctl --user enable --now atc-tracker.service
systemctl --user status atc-tracker.service --no-pager
```

Le service tourne sous ce compte sur le port 3000. Le maintien de la session
systemd utilisateur permet de lancer le service au démarrage du Pi et de le
laisser tourner après la déconnexion SSH. Ouvrir
`http://NOM_DU_PI.local:3000` depuis le réseau local de confiance.

Après une mise à jour du code, redémarrer le service avec
`systemctl --user restart atc-tracker.service`. Les journaux sont disponibles
avec `journalctl --user -u atc-tracker.service`.

## Utilisation

- Accorder via le curseur, les boutons ou la saisie directe. L’espacement
  sélectionne une grille de canaux et démarre à 8,33 kHz. Le grand saut est réglable en nombre de canaux.
- Enregistrer les favoris dans le navigateur. Les réglages radio sont partagés
  pendant l’exécution du serveur et réinitialisés à son redémarrage.
- Lancer un balayage autour de la porteuse courante. Il utilise l’espacement et
  le seuil de squelch sélectionnés. Cliquer sur un résultat l’accorde.
- À 118,005 MHz, lancer un balayage de 100 kHz pour voir plusieurs
  résultats simulés avec les réglages par défaut.
- Le voyant vert s’allume quand le signal du canal courant atteint le seuil
  de squelch ou quand **Écoute forcée** est activée. Le balayage utilise
  le seuil réglé.

## Noms de canaux

Par défaut, `canaux-france.json` fournit les noms associés à 250 canaux et
483 entrées de stations ou services. Il couvre les aérodromes identifiés
par le code pays `FR` dans les données communautaires
[OurAirports](https://ourairports.com/data/), placées dans le domaine public
et récupérées le 10 décembre 2026. La couverture est partielle et les
entrées peuvent être anciennes. Pour une référence opérationnelle,
consulter les [publications du SIA](https://www.sia.aviation-civile.gouv.fr/).

Si plusieurs entrées partagent un canal, l’interface les affiche comme
stations possibles. Le mode simulation mesure des signaux fictifs.

Pour utiliser un autre catalogue, démarrer avec
`--catalogue chemin/vers/canaux.json`. Le fichier associe un désignateur en
millièmes de MHz (par exemple `"118005"`) à une liste de noms ou à un seul
nom. Les désignateurs 118,000 et 118,005 ont la même porteuse et chacun sa
propre clé. Le catalogue fictif reste disponible avec
`--catalogue canaux-demo.json`.

Pour mettre à jour le catalogue France, télécharger `airports.csv` et
`airport-frequencies.csv` depuis OurAirports, puis lancer :

```sh
python3 scripts/import_catalogue.py airports.csv airport-frequencies.csv > canaux-france.json
```

## Intégration matérielle à venir

`radio.py` contient la logique d’accord et le contrat illustré par
`SimulatedReceiver`. Le serveur instancie ce simulateur dans `server.py`.
L’adaptateur du futur récepteur implémentera l’accord (porteuse en Hz et
espacement nominal), le volume, le squelch et la mesure d’un canal sur une
échelle de 0 à 100. Si la mesure exige de déplacer l’accord, l’adaptateur devra
restaurer le canal d’écoute. Les commandes et mesures sont simulées, sans flux
audio. Les détails d’accès au matériel et la restitution audio dépendent du
modèle. L’exécution a été vérifiée en environnement de développement.
