# ATC-tracker

Interface web en français et API locale pour un Raspberry Pi 1 modèle B. Le serveur
utilise la bibliothèque standard de Python et sert des fichiers statiques. Le
projet utilise les outils `rtl-sdr` du Pi et ne nécessite aucune compilation du front.

## Démarrer

Brancher la clé RTL-SDR et installer le paquet `rtl-sdr`. Puis, avec Python
3.7 ou plus récent, lancer depuis le dossier du projet :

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

Le service ouvre la clé RTL-SDR sous ce compte et écoute sur le port 3000. Le maintien de la session
systemd utilisateur permet de lancer le service au démarrage du Pi et de le
laisser tourner après la déconnexion SSH. Ouvrir
`http://NOM_DU_PI.local:3000` depuis le réseau local de confiance.

Après une mise à jour du code, redémarrer le service avec
`systemctl --user restart atc-tracker.service`. Les journaux sont disponibles
avec `journalctl --user -u atc-tracker.service`.

## Mettre à jour depuis une archive ZIP

Copier `ATC-tracker-main.zip` dans le dossier personnel du Pi. La première fois,
extraire le script de mise à jour dans un dossier temporaire et le lancer :

```sh
stage=$(mktemp -d) &&
python3 -m zipfile -e ~/ATC-tracker-main.zip "$stage" &&
python3 "$stage/ATC-tracker-main/scripts/update.py" ~/ATC-tracker-main.zip
```

Les fois suivantes, le script est déjà installé :

```sh
python3 ~/ATC-tracker/scripts/update.py ~/ATC-tracker-main.zip
```

Le script valide l’archive, conserve les fichiers locaux et redémarre le
service utilisateur sans modifier sa configuration. Il vérifie l’API RTL-SDR
sur le port 3000 et restaure la version précédente en cas d’échec. La clé
doit être branchée et disponible. Arrêter tout test RTL-SDR en cours avant
la mise à jour.

## Utilisation

- Accorder via le curseur, les boutons ou la saisie directe. L’espacement
  sélectionne une grille de canaux et démarre à 8,33 kHz. Le grand saut est réglable en nombre de canaux.
- Les favoris sont partagés entre les navigateurs et stockés sur le Pi dans
  `~/.local/share/atc-tracker/favorites.sqlite3` (ou sous `XDG_DATA_HOME`).
  Ce fichier est hors du dossier de l’application et survit aux mises à jour.
  `--favorites-db` permet de choisir un autre emplacement.
- Pour importer les anciens favoris, rouvrir l’application depuis le même
  navigateur, avec la même adresse et le même port qu’avant la mise à jour.
  Les entrées déjà présentes sur le Pi gardent leur nom.
- Les autres réglages radio sont partagés pendant l’exécution du serveur et
  réinitialisés à son redémarrage.
- Lancer un balayage autour de la porteuse courante. Il utilise l’espacement et
  le seuil de squelch sélectionnés. Cliquer sur un résultat l’accorde.
- Le vumètre indique le niveau audio de crête joué dans la page, après
  les filtres d’écoute, sur une échelle de −60 à 0 dBFS. Il retombe
  lorsque le squelch coupe le son. **Écoute forcée** ouvre l’écoute,
  tandis que le balayage continue d’utiliser le seuil réglé.

## Noms de canaux

Par défaut, `canaux-france.json` fournit les noms associés à 250 canaux et
483 entrées de stations ou services. Il couvre les aérodromes identifiés
par le code pays `FR` dans les données communautaires
[OurAirports](https://ourairports.com/data/), placées dans le domaine public
et récupérées le 10 décembre 2026. La couverture est partielle et les
entrées peuvent être anciennes. Pour une référence opérationnelle,
consulter les [publications du SIA](https://www.sia.aviation-civile.gouv.fr/).

Si plusieurs entrées partagent un canal, l’interface les affiche comme
stations possibles.

Pour utiliser un autre catalogue, démarrer avec
`--catalogue chemin/vers/canaux.json`. Le fichier associe un désignateur en
millièmes de MHz (par exemple `"118005"`) à une liste de noms ou à un seul
nom. Les désignateurs 118,000 et 118,005 ont la même porteuse et chacun sa
propre clé.

Pour mettre à jour le catalogue France, télécharger `airports.csv` et
`airport-frequencies.csv` depuis OurAirports, puis lancer :

```sh
python3 scripts/import_catalogue.py airports.csv airport-frequencies.csv > canaux-france.json
```

## Réception avec la clé Nooelec RTL-SDR

Le backend prend en charge les clés RTL2832U compatibles avec `rtl-sdr`,
dont le modèle Nooelec à tuner R820T2. Sur le Pi, brancher la clé et son
antenne VHF, puis vérifier que le périphérique s’ouvre sous le compte habituel :

```sh
sudo apt install rtl-sdr
rtl_test -s 1024000
```

Arrêter `rtl_test` avec Ctrl+C pour libérer la clé avant de lancer
ATC-tracker. Pour un échec d’accès USB, vérifier les règles udev du paquet,
le pilote DVB et le journal. Fermer tout autre programme qui utilise la clé.

Ouvrir `http://rasploli.local:3000` et cliquer sur **Son sur cette page**.
Un deuxième clic coupe le son dans ce navigateur. Le volume et le squelch
s’appliquent au flux du canal courant. Le flux mono fonctionne sur le réseau
local sans dépendance de lecture supplémentaire sur le Pi. Pour écouter
également sur le Pi, installer `alsa-utils` et ajouter `--sdr-audio-device default`. La commande
`aplay -L` liste les autres périphériques ALSA disponibles.

Pour comparer avec le son brut, activer ou désactiver indépendamment les
filtres dans la page. Le passe-haut coupe les graves et démarre à 300 Hz.
Le passe-bas coupe les aigus et démarre à 2 700 Hz. Les deux coupures
sont réglables pendant l’écoute et les filtres démarrent désactivés.
Le filtrage se fait dans le navigateur et s’applique au son de cet onglet.

### Réduire le souffle

Cocher **Réduction du souffle** pendant la lecture. Commencer à **55 %** et
laisser passer quelques secondes d’audio pour que le profil de bruit se
stabilise. Comparer avec le bouton désactivé sur le même canal. Baisser
l’intensité si les consonnes deviennent moins nettes. Les silences produits
par le squelch ne sont pas utilisés pour estimer le bruit. Un changement de
canal déclenche une nouvelle estimation.

Le navigateur applique une atténuation par bandes sur le son AM démodulé.
Il estime le souffle à partir des minima récents du spectre et limite
l’atténuation pour éviter de couper entièrement les bandes utiles à la voix.
Le code s’inspire de la [soustraction spectrale de Boll](https://doi.org/10.1109/TASSP.1979.1163209)
et du principe des [minima spectraux de Martin](https://doi.org/10.1109/89.928915).
Le réglage agit sur le son de la page, après la réception. Il est adapté au
souffle relativement stable. Un brouillage de fréquence voisine ou un signal
qui surcharge le tuner se traite d’abord à la réception.

### Réduire la charge sur un Pi 1

Si le processus `rtl_fm` sature le CPU en écoute, arrêter le service
utilisateur avant d’essayer cette commande. Elle utilise la décimation
simple de `rtl_fm`, avec un débit USB d’environ 1,008 Méch/s pour les deux
espacements au lieu de 1,536 Méch/s avec le filtre de décimation `-F 9`
sur la version amont de l’outil.

```sh
systemctl --user stop atc-tracker.service
cd ~/ATC-tracker
python3 server.py --host 0.0.0.0 --port 3000 --sdr-low-cpu
```

Comparer sur le même canal et au même gain. Le mode allégé peut modifier la
réjection des signaux voisins. Si le compromis convient, ajouter
`--sdr-low-cpu` à la commande du service. Le réglage s’applique à l’écoute
continue. Le balayage utilise `rtl_power`.

Pour régler le gain ou une autre option au démarrage, ajouter l’option à
la ligne `ExecStart` du service utilisateur, puis lancer
`systemctl --user daemon-reload` et
`systemctl --user restart atc-tracker.service`.

Le tuner reçoit la porteuse correspondant au canal sélectionné. Les réglages
`--sdr-gain` (dB), `--sdr-ppm` (correction en ppm) et `--sdr-device` (index ou
numéro de série) sont optionnels. Le gain est automatique par défaut. Dans **Audio → Gain du tuner**, choisir
le mode automatique ou une des valeurs manuelles de la Nooelec R820T2.
Le changement coupe brièvement la capture sur le canal courant et
s’applique aussi au balayage. Après un redémarrage du service, le réglage
reprend sa valeur de lancement.
Le balayage suspend brièvement la réception puis reprend l’accord courant.
Les niveaux affichés sont des estimations relatives et leurs seuils devront
être vérifiés sur le Pi avec la clé. Une antenne adaptée à la bande
118–137 MHz est nécessaire pour évaluer la sensibilité.
