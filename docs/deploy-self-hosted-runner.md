# Déploiement cpu_m avec un runner GitHub Actions auto-hébergé

Ce guide permet de déployer une release fusionnée vers le RevPi **cpu_m** (Casa Melissano, `192.168.10.5`, arbre `/home/pi/revpi-melissano`, fuseau `Europe/Rome`) depuis GitHub ou Grok Build, même lorsque le PC Windows du bureau est éteint.

Le dépôt public est un extrait : il ne publie **aucun fichier d’unité systemd**. Tant qu’aucune unité réelle n’est ajoutée au dépôt, le workflow peut copier les fichiers, mais il refuse tout redémarrage de service. `energy_web` est bloqué dans tous les cas.

Le dépôt est **public**. N’exécutez jamais de workflow issu d’une pull request non fiable sur le runner du RevPi. Les workflows de déploiement ne se déclenchent que manuellement (`workflow_dispatch`).

## Garde-fous appliqués à chaque exécution

- Déclenchement manuel uniquement, `dry_run` à `true` par défaut.
- Aucun redémarrage entre `01:30` et `02:30` `Europe/Rome`.
- `energy_web` n’est jamais redémarré.
- Avant toute copie ou tout redémarrage : les coils Modbus `2000`, `2001` et `2002` doivent être `False` (irrigation à l’arrêt). Lecture via `cpu_m.modbus_image.ModbusImageReader` et le catalogue `cpu_m.modbus_catalog`, paramètres `modbus.host` / `modbus.port` / `modbus.unit_id` de `config.yaml`.
- `irrigation.yaml`, `secrets.yaml` et `revpi_pw.txt` ne sont jamais lus, affichés, écrasés ni modifiés.
- Le déploiement n’installe aucun paquet et ne réécrit pas l’historique git.
- Chaque fichier modifié est copié dans `/home/pi/bak-<lot-ou-horodatage>/` avant écriture.
- Contrôle de syntaxe et d’import Python avant redémarrage.
- Seuls les services demandés, dans l’ordre demandé, sont redémarrés ; chacun doit être `active`, avoir un nouveau PID, et un journal propre.
- Retour arrière : workflow **Rollback RevPi cpu_m**, ou `BACKUP_DIR=/home/pi/bak-… bash scripts/rollback_revpi.sh`.

## 1. Installer le runner sur le RevPi

Connectez-vous au RevPi (Termius, ou Cockpit si SSH est indisponible). Vérifiez d’abord l’architecture :

```bash
uname -m
```

Correspondance du paquet runner :

| `uname -m` | Paquet GitHub |
| --- | --- |
| `aarch64` | `linux-arm64` |
| `armv7l` ou `armv6l` | `linux-arm` |
| `x86_64` | `linux-x64` |

Créez un compte dédié, sans privilèges généraux :

```bash
sudo useradd --create-home --shell /bin/bash github-runner
sudo usermod -aG systemd-journal github-runner
```

Donnez à ce compte l’écriture uniquement sur l’arbre de production et le répertoire parent des sauvegardes (adaptez le groupe si besoin) :

```bash
sudo setfacl -m u:github-runner:rwx /home/pi/revpi-melissano
sudo setfacl -m u:github-runner:rwx /home/pi
```

Sur GitHub : dépôt `dmf-lab-0208/cpu-m-home-automation` → **Settings** → **Actions** → **Runners** → **New self-hosted runner**. Choisissez Linux et l’architecture lue plus haut. Copiez **exactement** l’URL, la version et l’empreinte SHA-256 affichées (le jeton expire au bout d’une heure).

```bash
sudo -iu github-runner
mkdir -p ~/actions-runner && cd ~/actions-runner
# Remplacez VERSION, ARCH et SHA256 par les valeurs de la page GitHub.
curl -fL -o "actions-runner-linux-ARCH-VERSION.tar.gz" \
  "https://github.com/actions/runner/releases/download/vVERSION/actions-runner-linux-ARCH-VERSION.tar.gz"
echo "SHA256  actions-runner-linux-ARCH-VERSION.tar.gz" | sha256sum -c -
tar xzf "./actions-runner-linux-ARCH-VERSION.tar.gz"
./config.sh --url https://github.com/dmf-lab-0208/cpu-m-home-automation \
  --token JETON_DE_LA_PAGE --labels revpi --unattended
exit
```

Installez le service systemd du runner sous le compte dédié :

```bash
cd /home/github-runner/actions-runner
sudo ./svc.sh install github-runner
sudo ./svc.sh start
sudo ./svc.sh status
```

Le runner doit apparaître **Idle** dans GitHub, avec les labels `self-hosted`, `linux`, `revpi`.

### sudoers minimal

```bash
sudo cp /home/pi/revpi-melissano/deploy/sudoers.github-runner.example \
  /etc/sudoers.d/github-runner-revpi
sudo chmod 0440 /etc/sudoers.d/github-runner-revpi
sudo visudo -cf /etc/sudoers.d/github-runner-revpi
```

N’ajoutez une ligne `systemctl restart` que pour une unité réellement présente sur le RevPi **et** publiée ensuite comme fichier `*.service` dans le dépôt. N’ajoutez jamais `energy_web`.

Vérifiez les unités réellement installées, sans rien inventer :

```bash
systemctl list-unit-files --type=service
```

## 2. Lancer un déploiement

1. Fusionnez la release sur `main` (ou créez le tag).
2. GitHub → **Actions** → **Deploy RevPi cpu_m** → **Run workflow**.
3. Laissez `dry_run` à `true` pour le premier passage.
4. Relisez le journal : coils d’irrigation, liste des fichiers, services.
5. Relancez avec `dry_run` à `false` seulement après ce contrôle.

`ref` accepte `main` ou un tag. `services` est une liste séparée par des virgules, dans l’ordre de redémarrage. Laissez-la vide tant que le dépôt ne publie aucune unité.

En cas d’échec après copie : **Actions** → **Rollback RevPi cpu_m**, indiquez le répertoire `/home/pi/bak-…` affiché dans le journal.

## 3. Variante : runner sur un PC Windows du LAN

Si le RevPi ne doit pas héberger le runner, installez-le sur un PC Windows **allumé** du réseau `192.168.10.x`. Le PC du bureau peut rester éteint ; cette machine de site doit rester joignable.

1. Sur GitHub, créez un runner **Windows**.
2. Installez-le comme service Windows, labels `revpi-lan`.
3. Déposez la clé `cursor_revpi` hors du dépôt, accessible seulement au compte du runner.
4. Le job se connecte en SSH : `ssh -i cursor_revpi cursor@192.168.10.5`, puis exécute les mêmes scripts dans `/home/pi/revpi-melissano`.

Cette variante n’est **pas** le workflow par défaut (`runs-on: [self-hosted, linux, revpi]`). Elle sert seulement si le runner Linux du RevPi est indisponible. Le PC Windows doit rester allumé ; sinon le déploiement attend.

## 4. Accès de secours

Avant de compter sur le runner :

- [ ] Termius ouvre une session SSH vers `192.168.10.5`.
- [ ] L’interface web **Cockpit** du RevPi répond encore si SSH est coupé.
- [ ] Un compte local peut lire `systemctl status` et `journalctl` sans le runner.
- [ ] Un répertoire `/home/pi/bak-…` récent est présent après chaque déploiement réel.
- [ ] `energy_web` n’apparaît dans aucune règle sudoers du runner.
- [ ] Un `dry_run` a réussi depuis GitHub alors que le PC Windows du bureau était éteint.

Si le runner est hors ligne : ouvrez Cockpit, vérifiez le service `actions.runner.*`, puis relancez-le. Si Cockpit est aussi injoignable, utilisez Termius. Ne redémarrez pas `energy_web` pour « débloquer » un déploiement.
