# Package Check Report

- Subject: /workspace/tos-remediate/tos-nora/dist/nora_aarch64.tar.gz
- Checked at: 2026-12-28 14:00:04
- Tool version: 1.0.3
- Package kind: docker package (with UI)
- Verdict: **check passed**

## [1/2] File Integrity

- [PASS] `C01` config.ini must exist and be readable
- [PASS] `F21` an image file named after config.ini.id must exist in the app (png/svg etc.)
- [PASS] `F03` <app_id>.lang must exist and match config.ini.id
- [PASS] `F20` docker apps must include docker-compose.yml

Group: passed 4 / failed 0 / warnings 0

## [2/2] File Conformance

- [PASS] `C02` config.ini must be valid JSON (comments/trailing commas forbidden)
- [PASS] `C10` all required fields must be present
- [PASS] `C11` field types must match the spec (string/bool/int/array)
- [PASS] `C12` id may only contain alnum . _ - and must not start with . or -
- [PASS] `C13` platform must be x86_64 or aarch64
- [PASS] `C14` application_type must be 'deb' or 'docker'
- [PASS] `C15` application_type must match the detected package kind
- [PASS] `C16` category must contain 1 to 3 entries
- [PASS] `C17` category values must be in the allowed set
- [PASS] `C18` category must not contain duplicates
- [PASS] `C27` user must be non-empty when share_folders is used
- [PASS] `C23` open_path must be true (open in a new page)
- [PASS] `C25` docker app relation must include 'docker' and 'DockerEngine'
- [PASS] `C26` compose_project must follow docker compose naming rules
- [PASS] `C28` system_id/compose_project may only contain safe filename chars
- [PASS] `L01` the lang file must contain at least one language section
- [PASS] `L03` name/auth/descript must be present and non-empty in every section
- [PASS] `D10` docker-compose.yml must not be empty
- [PASS] `D16` compose uses './' relative mounts; verify ownership of those files
- [PASS] `D17` docker-compose.yml must be valid YAML with non-empty services and an image per service
- [PASS] `D11` UI docker apps must append top-level x-app-meta
- [PASS] `D12` x-app-meta must contain web.port
- [PASS] `D13` x-app-meta.web.port must be a numeric port
- [PASS] `D14` x-app-meta must contain web.protocol
- [PASS] `D15` web.protocol should be http or https

Group: passed 25 / failed 0 / warnings 0
