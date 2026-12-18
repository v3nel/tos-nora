# NORA for TerraMaster TOS 7

NORA is a self-hosted artifact registry and pull-through cache in one small binary: Docker (OCI), Maven, npm, PyPI, Cargo, Go modules, raw files and more, with a web UI, API tokens, curation rules and an audit log. No database is needed.

TOS 7 App Center package (Docker, x86_64 and aarch64) of [NORA](https://github.com/getnora-io/nora), published by Venel.

- Help and privacy policy (config.ini help link): https://v3nel.github.io/tos-nora/
- Privacy policy: [PRIVACY.md](PRIVACY.md)
- Web interface after install: http://<NAS-IP>:14000/ui/

## Features

- Registry and pull-through cache for Docker (OCI), Maven, npm, PyPI, Cargo, Go and raw files
- Published packages are never replaced by an upstream package of the same name
- Curation: allowlist, blocklist, minimum release age, quarantine
- Web UI, API tokens with read/write/admin roles, audit log, Prometheus metrics
- Authentication enabled by default in this package (htpasswd, bcrypt)

## How to use

1. On first start the package creates the user admin with a random password, stored in config/admin-password in the app data folder (DockerAppData/nora). Read it with the TOS file manager and sign in to the web UI at http://&lt;NAS-IP&gt;:14000/ui/.
2. Edit config/config.toml and set public_url = "http://&lt;NAS-IP&gt;:14000" so Docker, npm and other clients on your network get correct links, then restart the app.
3. Create API tokens in the web UI for CI or package managers. Examples: npm config set registry http://&lt;NAS-IP&gt;:14000/npm/, pip install --index-url http://&lt;NAS-IP&gt;:14000/simple/ requests.
4. To add users, append bcrypt lines to config/users.htpasswd (for example with htpasswd -nbB user password) and restart.

## Package details

| Item | Value |
|---|---|
| App ID | nora |
| Package version | 1.4.15 |
| Image | getnora/nora:1.4.15 (Docker Hub) |
| Multi-arch index digest | sha256:5462aa8f0fbfc97a644337fb001e06e8286ea86b8b6978bad4ffe751611b8e61 |
| x86_64 digest | sha256:1aaa29b54d03ff1895143e140fc147aa91ba33b5225e9ac4a8adbadf6740416d |
| aarch64 digest | sha256:48863cd95a1529ddc77b20d34c3bde888a258755e3110c5518bd0811f0190508 |
| User | 101:102 (non-root) |

Ports (NAS → container):

| NAS | Container | Use |
|---|---|---|
| 14000 | 4000 | web interface (http) |

Data folders:

| NAS | Container | Content |
|---|---|---|
| `DockerAppData/nora/config` | `/config` | config.toml, users.htpasswd and the generated admin-password (mode 600) |
| `DockerAppData/nora/data` | `/data` | stored and cached artifacts, API tokens |

Archives (dist/):

~~~
ce8fb1de65adc068193e83ac25007e478df3a2d7b049f7123593764fbcdea411  nora_x86_64.tar.gz
76a37c855a215fb7c82f1b12d04ccaa3c18430d47893f648660bd1e1820dd3ed  nora_aarch64.tar.gz
~~~

## Build and test

~~~sh
make build   # regenerate package/ and dist/ from tos7-spec.json + image-lock.json
make test    # static checks, official TOSAppSelfTestingTool, live Docker smoke test
~~~

No timezone is set: the containers use the NAS timezone. No root, no privileged mode, no host network, no reserved TOS port.

## License

Packaging files: MIT, see [LICENSE](LICENSE). NORA itself: MIT, see [NOTICE](NOTICE).
