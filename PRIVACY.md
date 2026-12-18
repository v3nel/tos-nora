# Privacy policy — NORA for TerraMaster TOS 7

Last updated: 2026-12-17. This policy covers the TOS 7 package of NORA published by Venel (https://github.com/v3nel/tos-nora). The package runs the upstream application (https://github.com/getnora-io/nora) on your own NAS.

## 1. Who is responsible

The package is self-hosted. You, the owner of the NAS, are the only controller of the data the application stores. The package author (Venel) does not run any server for this app and receives no data from your installation: no telemetry, no analytics and no crash reports are added by the package.

## 2. What is stored, and where

All data stays on your NAS, under the application data folder:

- Packages and images you publish, and copies of upstream packages cached through the proxy.
- User names with bcrypt password hashes (users.htpasswd), API tokens, and an audit log of registry actions.
- DockerAppData/nora/config (mounted at /config): config.toml, users.htpasswd and the generated admin-password (mode 600)
- DockerAppData/nora/data (mounted at /data): stored and cached artifacts, API tokens

## 3. Retention period

Data is kept on your NAS until you delete it in the application or remove the application data folder. Container logs are rotated automatically (3 files of 10 MB). Uninstalling the app keeps this folder unless you choose to delete the application data in the App Center; when you do, it is removed.

## 4. Your rights (access, correction, export, deletion)

Because the data is on your own device, you can exercise every right directly: read, copy or export the files in the application data folder with the TOS file manager, correct or delete records in the application itself, and erase everything by uninstalling the app with "delete data" (or by deleting the folder). If other people use your instance, you are responsible for answering their requests (GDPR articles 15 to 21 where they apply).

## 5. Security measures

- The containers run as a non-root user (UID:GID 101:102), with all Linux capabilities dropped and no-new-privileges set.
- No privileged mode, no host network, no Docker socket and no reserved TOS system port are used.
- The image is pulled from Docker Hub and pinned by digest (getnora/nora:1.4.15).
- Authentication is enabled by default: a random admin password is generated on first start and stored with mode 600; passwords are stored as bcrypt hashes.
- Keep the NAS and this app updated, use strong passwords, and do not expose the port to the Internet without a reverse proxy with HTTPS.

## 6. Sharing with third parties

The package itself shares nothing. Network connections made by the application:

- When a client asks for a package that is not cached, NORA downloads it from the upstream registry of that format (for example Docker Hub, Maven Central, registry.npmjs.org, PyPI, crates.io, proxy.golang.org). Only the package name and version requested are sent.
- No data is sent to the package author or to any analytics service.

## 7. Deletion channel and contact

- To delete all data: App Center → NORA → Uninstall → choose to delete the application data, or delete the folder DockerAppData/nora in the file manager.
- Questions about this package or this policy: open an issue at https://github.com/v3nel/tos-nora/issues (no account data is needed; do not post personal data).
- Questions about the application itself: https://github.com/getnora-io/nora/issues

## Résumé en français

Toutes les données restent sur votre NAS, dans le dossier DockerAppData/nora. L'auteur du paquet ne reçoit aucune donnée (pas de télémétrie). Conservation : jusqu'à ce que vous les supprimiez. Vos droits (accès, rectification, export, suppression) s'exercent directement sur le NAS. Suppression : désinstaller l'app en choisissant de supprimer les données, ou supprimer le dossier. Contact : https://github.com/v3nel/tos-nora/issues
