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

## Réception avec la clé Nooelec RTL-SDR

Le backend prend en charge les clés RTL2832U compatibles avec `rtl-sdr`,
dont le modèle Nooelec à tuner R820T2 indiqué pour ce projet. Le mode
simulation reste le mode par défaut. Sur le Pi, installer les outils puis
brancher la clé et son antenne VHF :

```sh
sudo apt install rtl-sdr alsa-utils
rtl_test -t
```

Vérifier que `rtl_test` ouvre la clé sous le compte habituel. Le test
peut afficher « No E4000 tuner found » après avoir identifié un tuner R820T.
Pour un échec d’accès USB, vérifier les règles udev du paquet, le pilote
DVB qui peut réclamer la clé et le journal avant de relancer. Fermer tout
autre programme qui utilise la clé.

Pour tester sur le port 3001 pendant que le service de simulation tourne :

```sh
cd ~/ATC-tracker
python3 server.py --host 0.0.0.0 --port 3001 --receiver rtl-sdr
```

Ouvrir `http://rasploli.local:3001` et cliquer sur **Son sur cette page**.
Un deuxième clic coupe le son dans ce navigateur. Le volume et le squelch
s’appliquent au flux du canal courant. Le flux mono fonctionne sur le réseau
local sans dépendance de lecture supplémentaire sur le Pi. Pour écouter
également sur le Pi, ajouter `--sdr-audio-device default`. La commande
`aplay -L` liste les autres périphériques ALSA disponibles.

Pour comparer avec le son brut, activer ou désactiver indépendamment les
filtres dans la page. Le passe-haut coupe les graves et démarre à 300 Hz.
Le passe-bas coupe les aigus et démarre à 2 700 Hz. Les deux coupures
sont réglables pendant l’écoute et les filtres démarrent désactivés.
Le filtrage se fait dans le navigateur et s’applique au son de cet onglet.

Une fois le test réussi, ajouter les mêmes options à la ligne `ExecStart`
du service utilisateur, en conservant le port 3000, puis lancer
`systemctl --user daemon-reload` et
`systemctl --user restart atc-tracker.service`. Arrêter le test sur le port
3001 avant le redémarrage pour libérer la clé.

Le tuner reçoit la porteuse correspondant au canal sélectionné. Les réglages
`--sdr-gain` (dB), `--sdr-ppm` (correction en ppm) et `--sdr-device` (index ou
numéro de série) sont optionnels. Le gain est automatique par défaut.
Le balayage suspend brièvement la réception puis reprend l’accord courant.
Les niveaux affichés sont des estimations relatives et leurs seuils devront
être vérifiés sur le Pi avec la clé. Une antenne adaptée à la bande
118–137 MHz est nécessaire pour évaluer la sensibilité.
