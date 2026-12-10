# Radio VHF aéronautique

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

## Utilisation

- Accorder via le curseur, les boutons ou la saisie directe. L’espacement
  sélectionne une grille de canaux. Le grand saut est réglable en nombre de canaux.
- Enregistrer les favoris dans le navigateur. Les réglages radio sont partagés
  pendant l’exécution du serveur et réinitialisés à son redémarrage.
- Lancer un balayage autour de la porteuse courante. Il utilise l’espacement et
  le seuil de squelch sélectionnés. Cliquer sur un résultat l’accorde.
- Choisir 118,000 MHz en 25 kHz et un rayon de 100 kHz pour voir plusieurs
  résultats simulés avec les réglages par défaut.

## Noms de canaux

Les noms proviennent d’un fichier JSON local indexé par désignateur de canal
en millièmes de MHz. Le catalogue fourni est fictif. Préparer un fichier à
partir des publications aéronautiques de la région souhaitée, puis démarrer
avec `--catalogue chemin/vers/canaux.json`. Un canal sans entrée reste accessible.
Les désignateurs 118,000 et 118,005, par exemple, ont la même porteuse et
appartiennent à des grilles différentes. Ils ont chacun leur clé de catalogue.

## Intégration matérielle à venir

`radio.py` contient la logique d’accord et le contrat illustré par
`SimulatedReceiver`. Le serveur instancie ce simulateur dans `server.py`.
L’adaptateur du futur récepteur implémentera l’accord (porteuse en Hz et
espacement nominal), le volume, le squelch et la mesure d’un canal sur une
échelle de 0 à 100. Si la mesure exige de déplacer l’accord, l’adaptateur devra
restaurer le canal d’écoute. Les commandes et mesures sont simulées, sans flux
audio. Les détails d’accès au matériel et la restitution audio dépendent du
modèle. L’exécution a été vérifiée en environnement de développement.
