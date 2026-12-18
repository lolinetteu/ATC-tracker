# ATC-tracker

Interface web en français et API locale pour un Raspberry Pi 1 modèle B. Le serveur
utilise la bibliothèque standard de Python et sert des fichiers statiques. Le
projet utilise les outils `rtl-sdr` du Pi et ne nécessite aucune compilation du front.

## Démarrer

Installer le paquet `rtl-sdr`. Puis, avec Python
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

La page s’ouvre même si la clé est absente ou déjà utilisée. Elle affiche un
message d’attente et active les commandes dès que le récepteur fournit des
données. Après chaque échec, le serveur réessaie cinq secondes plus tard.
Si le flux s’interrompt pendant l’écoute, il reprend les derniers réglages
dès que la clé redevient disponible. Le silence du squelch ne déclenche
aucune reconnexion.

Pour vérifier le démarrage depuis le Pi, lancer

```sh
curl -i --max-time 5 http://127.0.0.1:3000/api/radio
lsusb
```

Le code HTTP 200 indique que la radio répond. Le code 503 avec
`connecting` ou `waiting-for-receiver` indique que le serveur fonctionne
et cherche le récepteur. Si la clé n’apparaît pas dans `lsusb`, vérifier
son branchement et l’alimentation USB du Pi. En cas de connexion refusée,
vérifier le service avec `systemctl --user status atc-tracker.service -l`.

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
sur le port 3000 et restaure la version précédente en cas d’échec. Par défaut,
la clé doit être branchée et disponible. Arrêter tout test RTL-SDR en cours
avant la mise à jour.

Pour installer la mise à jour même si la clé est indisponible, utiliser le
script de la nouvelle archive avec l’option `--allow-offline` :

```sh
stage=$(mktemp -d) &&
python3 -m zipfile -e ~/ATC-tracker-main.zip "$stage" &&
python3 "$stage/ATC-tracker-main/scripts/update.py" --allow-offline ~/ATC-tracker-main.zip
```

Cette option accepte aussi le service actif en état `waiting-for-receiver`.
Un serveur qui ne répond pas entraîne toujours la restauration de la version précédente.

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

### Faire ressortir les voix dans le bruit

1. Sur un canal avec une émission régulière, activer **Son sur cette page** puis
   **Écoute forcée** pour éviter que le squelch coupe les voix faibles.
   Pour le premier essai, laisser le passe-haut et le passe-bas décochés.
2. Cocher **Réduction du bruit AM** et commencer à **65 %**. L’option
   **Atténuer le souffle continu** apparaît, cochée par défaut. La décocher
   puis la recocher pendant un message ATIS pour comparer avec le filtre
   précédent. Garder le même gain et le même volume pour ce test.
3. Si les consonnes semblent étouffées, essayer **40 à 50 %** ou laisser
   l’option de souffle décochée, surtout sur les signaux très faibles. Si les voix
   sont claires mais le souffle reste gênant, augmenter progressivement.
   Pour finir, désactiver l’écoute forcée et ajuster le squelch à l’oreille.
   Décocher **Réduction du bruit AM** ou régler l’intensité à zéro rétablit
   l’audio habituel.

**AM synchrone** indique qu’une porteuse a été repérée près du centre du canal.
Le navigateur en suit la phase pour extraire la voix et estime le bruit sur
la composante en quadrature. En l’absence de pic suffisamment net, il revient
à la détection d’enveloppe (**AM classique**) et estime le bruit sur l’audio.
Le changement de méthode ne ferme jamais le squelch. Une porteuse détectée
peut aussi être un parasite.

Le traitement atténue les impulsions isolées et privilégie la bande latérale
la moins perturbée lorsqu’une raie domine sur un seul côté. Après démodulation,
le filtre de Wiener estime le bruit par bandes d’environ 210 Hz. Pour limiter
l’atténuation des débuts de mots, il analyse aussi les 21 ms suivantes et
les fréquences voisines. Quand la porteuse faiblit, il réduit la correction.
La bande de 210 à 3 100 Hz est privilégiée, avec des transitions douces aux
extrémités. Si le tuner sature, diminuer son gain.

L’option **Atténuer le souffle continu** réduit le bruit résiduel entre les
mots et dans les bandes peu occupées pendant la parole. Elle estime la
présence de voix entre 220 et 3 050 Hz et relâche progressivement la
correction dans les aigus pour préserver les consonnes. Elle ne modifie
ni le seuil de squelch ni le gain du tuner.

Cette adaptation s’inspire des travaux sur [l’anticipation des débuts de
parole](https://israelcohen.com/wp-content/uploads/2018/05/SPL_Sep2004.pdf)
et [l’estimation de la présence de parole](https://israelcohen.com/wp-content/uploads/2018/05/sp_Nov2001.pdf),
ainsi que du [traitement par bandes de SpeexDSP](https://github.com/xiph/speexdsp/blob/master/libspeexdsp/preprocess.c).

Le calcul s’effectue dans chaque navigateur. Avec le filtre actif, le Pi
transmet les paires I/Q déjà produites par `rtl_fm` au lieu du son mono,
soit environ 48 ko/s en 8,33 kHz et 96 ko/s en 25 kHz par auditeur,
hors en-têtes HTTP. Le retard du filtre est d’environ 43 ms. Le mode
`--sdr-low-cpu` reste compatible. La sortie locale ALSA reste inchangée.

Pour contrôler le traitement sans matériel, depuis le dossier du projet
sur une machine de développement avec Python et Node.js 18 ou plus récent, lancer

```sh
python3 -m unittest discover -s tests
node tests/noise-reducer.test.js
```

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
