#!/usr/bin/env python3
"""tos7_pack.py - Docker Hub image -> TerraMaster TOS 7 Docker app package (x86_64 + aarch64).

Usage:
  python3 tos7_pack.py specs/<app>.json [--out DIR] [--offline]

--offline reuses DIR/image-lock.json instead of querying Docker Hub.
Stdlib only. Output layout (chapter 9.2): <id>_<platform>.tar.gz holding exactly
config.ini, <id>.lang, <id>.svg, docker-compose.yml.
"""
import argparse, gzip, hashlib, html, json, pathlib, re, shutil, sys, tarfile, datetime
from string import Template

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tos7_registry as reg  # noqa: E402

RESERVED_PORTS = {22, 80, 443, 445, 3306, 5050, 5432, 6379, 8181, 8443}
CATEGORIES = {"Audio_Video_Entertainment", "Photography_Video", "Backup_Sync", "Development_Tools",
              "Utilities", "Web_Services", "Security", "Download", "Driver", "Artificial_Intelligence"}
LANGS = ["zh-cn", "zh-hk", "en-us", "ko-kr", "ja-jp", "de-de", "fr-fr", "it-it", "es-es", "hu-hu",
         "pl-pl", "tr-tr", "ru-ru", "pt-pt", "cs-cz", "da-dk", "nl-nl", "nb-no", "sv-se", "el-gr",
         "ro-ro", "th-th", "vi-vn", "id-id", "ar-sa", "he-il"]
PLATFORMS = ("x86_64", "aarch64")
BT = chr(96)
DOLLAR = chr(36)
SETUP_IMAGE = ("busybox", "1.37.0")


def MEMBERS(app_id):
    return ["config.ini", f"{app_id}.lang", f"{app_id}.svg", "docker-compose.yml"]


def die(msg):
    raise SystemExit(f"tos7_pack: {msg}")


# ---------------------------------------------------------------- spec
def load_spec(path):
    s = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    s.setdefault("publisher", "Venel")
    s.setdefault("github_owner", "v3nel")
    s.setdefault("support_url", s["official_url"].rstrip("/") + "/issues")
    s.setdefault("upstream_version", s["tag"].lstrip("v").split("-")[0])
    s.setdefault("volumes", [])
    s.setdefault("env", {})
    s.setdefault("extra_ports", [])
    s.setdefault("limits", {"cpus": "1.0", "memory": "512M"})
    s.setdefault("healthcheck", "image")
    s["repo_name"] = f"tos-{s['app_id']}"
    s["pages_url"] = f"https://{s['github_owner']}.github.io/{s['repo_name']}/"
    s["repo_url"] = f"https://github.com/{s['github_owner']}/{s['repo_name']}"
    validate_spec(s)
    return s


def validate_spec(s):
    for k in ("app_id", "name", "image", "tag", "pkg_version", "license", "official_url", "category", "summary"):
        if not s.get(k):
            die(f"spec is missing {k}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", s["app_id"]) or s["app_id"].startswith("tos"):
        die("app_id must be lowercase alnum/._- and must not start with 'tos'")
    reg.check_tag(s["tag"])
    if not re.fullmatch(r"\d+(\.\d+){0,2}", s["pkg_version"]):
        die("pkg_version must have at most 3 numeric segments (e.g. 0.11.0)")
    if not (1 <= len(s["category"]) <= 3) or any(c not in CATEGORIES for c in s["category"]):
        die(f"category must be 1-3 of {sorted(CATEGORIES)}")
    env = s["env"]
    if isinstance(env, list):
        env = dict(e.split("=", 1) for e in env)
        s["env"] = env
    if any(k.upper() == "TZ" for k in env):
        die("never set TZ: the NAS timezone must apply")
    ports = []
    if s.get("ui"):
        ports.append(s["ui"]["host_port"])
        s["ui"].setdefault("protocol", "http")
        s["ui"].setdefault("path", "/")
        if s["ui"]["protocol"] not in ("http", "https"):
            die("ui.protocol must be http or https")
    ports += [p["host"] for p in s["extra_ports"]]
    for p in ports:
        if p in RESERVED_PORTS or p < 1024:
            die(f"host port {p} is reserved or privileged")
    if len(set(ports)) != len(ports):
        die("duplicate host ports")
    for v in s["volumes"]:
        if not re.fullmatch(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*", v["host_subpath"]) or ".." in v["host_subpath"]:
            die(f"bad host_subpath {v['host_subpath']}")
    if not s["summary"].get("en-us"):
        die("summary.en-us is required")


# ---------------------------------------------------------------- image lock
def resolve_lock(s, out, offline):
    lock_path = out / "image-lock.json"
    if offline:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        if lock["repository"] != s["image"] or lock["tag"] != s["tag"]:
            die("image-lock.json does not match the spec image; rerun without --offline")
        lock["version"] = s["pkg_version"]
        return lock
    r = reg.resolve(s["image"], s["tag"])
    if str(s.get("uid", "auto")) != "auto":
        uidgid = f"{s['uid']}:{s['gid']}"
    else:
        uidgid = reg.uid_of(s["image"], s["tag"], r["image_config"].get("User"))
    if uidgid.split(":")[0] == "0":
        die("image user resolves to root; set a non-root uid/gid the image supports")
    lock = {
        "app_id": s["app_id"], "version": s["pkg_version"], "license": s["license"],
        "repository": r["repository"], "tag": s["tag"], "index_digest": r["index_digest"],
        "resolved_on": datetime.date.today().isoformat(),
        "registry": f"https://registry-1.docker.io/v2/{reg.norm_repo(s['image'])}/manifests/{s['tag']}",
        "user": uidgid, "ui": bool(s.get("ui")),
        "host_ports": ([s["ui"]["host_port"]] if s.get("ui") else []) + [p["host"] for p in s["extra_ports"]],
        "support_url": s["support_url"], "help_url": s["pages_url"],
        "platforms": r["platforms"], "image_config": r["image_config"],
        "notes": "Each package pins the per-architecture manifest digest (tag@sha256). index_digest is the multi-arch list. No TZ is set.",
    }
    if s.get("setup"):
        b = reg.resolve(s["setup"].get("image", SETUP_IMAGE[0]), s["setup"].get("tag", SETUP_IMAGE[1]), with_config=False)
        lock["setup_image"] = {"repository": b["repository"], "tag": b["tag"], "index_digest": b["index_digest"], "platforms": b["platforms"]}
    return lock


# ---------------------------------------------------------------- yaml helpers
def q(v):
    """Double-quoted YAML scalar (JSON string syntax), with compose $ escaping."""
    return json.dumps(str(v).replace(DOLLAR, DOLLAR * 2), ensure_ascii=False)


def block(script, indent):
    pad = " " * indent
    body = script.replace(DOLLAR, DOLLAR * 2).rstrip("\n").split("\n")
    return "|\n" + "\n".join((pad + ln) if ln.strip() else "" for ln in body)


def seq(key, items, indent=4):
    if not items:
        return ""
    pad = " " * indent
    return f"{pad}{key}:\n" + "".join(f"{pad}  - {i}\n" for i in items)


def healthcheck_yaml(hc, image_cfg, indent=4):
    if hc == "image":
        ih = (image_cfg or {}).get("Healthcheck")
        if not ih or not ih.get("Test") or ih["Test"] == ["NONE"]:
            return ""

        def ns(x, d):
            return f"{int((x or d) / 1e9)}s"
        hc = {"test": ih["Test"], "interval": ns(ih.get("Interval"), 30e9), "timeout": ns(ih.get("Timeout"), 5e9),
              "retries": ih.get("Retries") or 3, "start_period": ns(ih.get("StartPeriod"), 10e9)}
    if not hc:
        return ""
    pad = " " * indent
    t = hc["test"]
    test = "[" + ", ".join(q(x) for x in t) + "]" if isinstance(t, list) else q(t)
    out = f"{pad}healthcheck:\n{pad}  test: {test}\n"
    for k in ("interval", "timeout", "retries", "start_period"):
        if k in hc:
            out += f"{pad}  {k}: {hc[k]}\n"
    return out


def hardening(limits, indent=4):
    pad = " " * indent
    return (f"{pad}init: true\n{pad}stop_grace_period: 30s\n"
            f"{pad}cap_drop:\n{pad}  - ALL\n{pad}security_opt:\n{pad}  - no-new-privileges:true\n"
            f"{pad}logging:\n{pad}  driver: json-file\n{pad}  options:\n{pad}    max-size: \"10m\"\n{pad}    max-file: \"3\"\n"
            f"{pad}deploy:\n{pad}  resources:\n{pad}    limits:\n{pad}      cpus: \"{limits['cpus']}\"\n{pad}      memory: {limits['memory']}\n")


def render_compose(s, lock, platform):
    a = s["app_id"]
    root = f"/Volume1/DockerAppData/{a}"
    image_ref = f"{lock['repository']}:{lock['tag']}@{lock['platforms'][platform]['manifest_digest']}"
    vols = [f"{root}/{v['host_subpath']}:{v['container_path']}" + (":ro" if v.get("ro") else "") for v in s["volumes"]]
    out = [f"# {s['name']} for TerraMaster TOS 7 ({platform}). Generated by tos7-packager.",
           f"# Image: {lock['repository']}:{lock['tag']} pinned by digest. Runs as UID:GID {lock['user']}.",
           "# Timezone is not set: containers use the NAS timezone (guide chapter 9.3, rule 7).",
           "# No comments inside the volumes or ports sequences (guide chapter 9.3, rule 3).", ""]
    if s.get("compose_notes"):
        out += [f"# {ln}" for ln in s["compose_notes"]] + [""]
    out.append("services:")
    st = s.get("setup")
    if st:
        sref = f"{lock['setup_image']['repository']}:{lock['setup_image']['tag']}@{lock['setup_image']['platforms'][platform]['manifest_digest']}"
        wanted = st.get("volumes", [x["host_subpath"] for x in s["volumes"]])
        svols = [f"{root}/{v['host_subpath']}:{v['container_path']}" for v in s["volumes"] if v["host_subpath"] in wanted]
        script = "set -eu\numask 077\ntrap 'exit 0' TERM INT\n" + st["script"].rstrip("\n") + "\nwhile true; do\n  sleep 3600 &\n  wait $!\ndone\n"
        y = (f"  {a}-setup:\n    image: {sref}\n    container_name: {a}-setup\n    restart: unless-stopped\n"
             f"    user: \"{lock['user']}\"\n" + seq("volumes", svols) +
             f"    command:\n      - /bin/sh\n      - -c\n      - {block(script, 8)}\n" +
             healthcheck_yaml({"test": ["CMD", "/bin/sh", "-c", st["ready_test"]], "interval": "2s", "timeout": "3s",
                               "retries": 30, "start_period": "1s"}, None) +
             hardening({"cpus": "0.10", "memory": "32M"}))
        out.append(y)
    ports = []
    if s.get("ui"):
        ports.append(q(f"{s['ui']['host_port']}:{s['ui']['container_port']}"))
    ports += [q(f"{p['host']}:{p['container']}") for p in s["extra_ports"]]
    env = [q(f"{k}={v}") for k, v in s["env"].items()]
    y = f"  {a}:\n    image: {image_ref}\n    container_name: {a}\n    restart: unless-stopped\n    user: \"{lock['user']}\"\n"
    if st:
        y += f"    depends_on:\n      {a}-setup:\n        condition: service_healthy\n"
    if s.get("init_script"):
        y += "    entrypoint:\n      - /bin/sh\n      - -c\n      - " + block("set -eu\numask 077\n" + s["init_script"], 8) + "\n"
    else:
        if s.get("entrypoint"):
            y += seq("entrypoint", [q(x) for x in s["entrypoint"]])
        if s.get("command"):
            y += seq("command", [q(x) for x in s["command"]])
    y += seq("ports", ports) + seq("environment", env) + seq("volumes", vols)
    y += healthcheck_yaml(s["healthcheck"], lock.get("image_config"))
    y += hardening(s["limits"])
    out.append(y)
    if s.get("ui"):
        out.append(f"x-app-meta:\n  web:\n    port: {s['ui']['host_port']}\n    protocol: {s['ui']['protocol']}\n")
    return "\n".join(out).replace("\n\n\n", "\n\n")


# ---------------------------------------------------------------- config.ini
def render_config(s, platform):
    cfg = {"id": s["app_id"], "icon": f"/images/icons/{s['app_id']}.svg", "publisher": s["publisher"]}
    if s.get("ui"):
        ui = s["ui"]
        path = ui["path"] if ui["path"] != "/" else ""
        cfg["path"] = ui["protocol"] + "://" + DOLLAR + "{ip}:" + str(ui["host_port"]) + path
    cfg["exec"] = True
    if s.get("ui"):
        cfg["open_path"] = True
    cfg.update({
        "help": s["pages_url"], "version": s["pkg_version"], "beta": False, "low_version": "7.0",
        "category": s["category"], "depend": ["DockerEngine"], "relation": ["docker", "DockerEngine"],
        "platform": platform, "official": s["official_url"], "application_type": "docker",
        "compose_project": s["app_id"], "user": s["app_id"], "allow_open_in_mobile": False,
    })
    return json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- lang
def web_url(s, host="<NAS-IP>"):
    ui = s.get("ui")
    if not ui:
        return ""
    return f"{ui['protocol']}://{host}:{ui['host_port']}" + (ui["path"] if ui["path"] != "/" else "")


def render_lang(s, lock):
    i18n = json.loads((HERE / "templates/i18n.json").read_text(encoding="utf-8"))
    web = web_url(s)
    fmt = dict(license=s["license"], support=s["support_url"], web=web, privacy=s["pages_url"],
               uid=lock["user"].split(":")[0], pkg_version=s["pkg_version"], name=s["name"],
               upstream_version=s["upstream_version"], app_id=s["app_id"])

    def clean(t):
        return " ".join(t.replace('"', "'").split())
    parts = []
    for lg in LANGS:
        p = {k: v.format(**fmt) for k, v in i18n[lg].items()}
        summary = s["summary"].get(lg) or s["summary"]["en-us"]
        imp_d = s.get("important") or {}
        important = imp_d.get(lg) or imp_d.get("en-us", "")
        descript = f"{summary} {p['oss']} {p['support']}"
        notes = [p["pkg"], p["privacy"]] + ([p["web"]] if web else [])
        release = "</br>".join(f"{n}. {t}" for n, t in enumerate(notes, 1))
        imp = " ".join(x for x in [important, p["web"] if web else "", p["needs"], p["nonroot"], p["data"],
                                    p["privacy"], s.get("copyright", "")] if x)
        parts.append(f"[{lg}]\nname = \"{clean(s['name'])}\"\nauth = \"{clean(s['publisher'])}\"\n"
                     f"descript = \"{clean(descript)}\"\nrelease_note = \"{clean(release)}\"\nimportant = \"{clean(imp)}\"\n")
    return "\n".join(parts)


# ---------------------------------------------------------------- icon
def render_icon(s):
    if s.get("icon_svg"):
        return pathlib.Path(s["icon_svg"]).read_text(encoding="utf-8")
    h = hashlib.sha256(s["app_id"].encode()).hexdigest()
    palette = ["#0F766E", "#1D4ED8", "#7C3AED", "#BE123C", "#C2410C", "#15803D", "#0369A1", "#4338CA", "#A21CAF", "#B45309"]
    color = s.get("icon_color") or palette[int(h[:2], 16) % len(palette)]
    letters = html.escape(s.get("icon_text") or s["name"][:2])
    size = 220 if len(letters) <= 2 else 150
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512" fill="none">\n'
            f'  <title>{html.escape(s["name"])}</title>\n'
            f'  <rect x="48" y="48" width="416" height="416" rx="96" fill="{color}"/>\n'
            f'  <rect x="96" y="372" width="320" height="20" rx="10" fill="#FFFFFF" fill-opacity="0.35"/>\n'
            f'  <text x="256" y="300" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-weight="700" '
            f'font-size="{size}" fill="#FFFFFF">{letters}</text>\n</svg>\n')


# ---------------------------------------------------------------- docs
def li(items):
    return "\n".join(f"<li>{x}</li>" for x in items)


def privacy_ctx(s):
    pv = s.get("privacy", {})
    a = s["app_id"]
    vols = [f"DockerAppData/{a}/{v['host_subpath']} (mounted at {v['container_path']}): {v.get('note', 'application data')}" for v in s["volumes"]]
    return {
        "stored": pv.get("stored", []) + vols,
        "network": pv.get("network", ["The app does not contact any third-party service by itself."]),
        "retention": pv.get("retention", "Data is kept on your NAS until you delete it in the application or remove the application data folder. Container logs are rotated automatically (3 files of 10 MB)."),
        "security": pv.get("security", []),
    }


def render_docs(s, lock):
    pc = privacy_ctx(s)
    sec = [f"The containers run as a non-root user (UID:GID {lock['user']}), with all Linux capabilities dropped and no-new-privileges set.",
           "No privileged mode, no host network, no Docker socket and no reserved TOS system port are used.",
           f"The image is pulled from Docker Hub and pinned by digest ({lock['repository']}:{lock['tag']})."] + pc["security"]
    ctx = dict(name=s["name"], app_id=s["app_id"], publisher=s["publisher"], repo_url=s["repo_url"],
               pages_url=s["pages_url"], support_url=s["support_url"], official_url=s["official_url"],
               date=datetime.date.today().isoformat(),
               stored_md="\n".join(f"- {x}" for x in pc["stored"]), network_md="\n".join(f"- {x}" for x in pc["network"]),
               retention=pc["retention"], security_md="\n".join(f"- {x}" for x in sec))
    privacy_md = Template((HERE / "templates/privacy.md.tmpl").read_text(encoding="utf-8")).substitute(ctx)
    h = html.escape
    ui = s.get("ui")
    ports = ([f"{ui['host_port']} → {ui['container_port']} (web interface, {ui['protocol']})"] if ui else []) + \
            [f"{p['host']} → {p['container']} ({h(p.get('note', ''))})" for p in s["extra_ports"]]
    hctx = dict(ctx, name=h(s["name"]), summary=h(s["summary"]["en-us"]), web=h(web_url(s) or "(no web interface)"),
                license=h(s["license"]), features=li(h(x) for x in s.get("features_en", [])), usage=li(s.get("usage_en", [])),
                stored=li(h(x) for x in pc["stored"]), network=li(h(x) for x in pc["network"]), retention=h(pc["retention"]),
                security=li(h(x) for x in sec), image=h(f"{lock['repository']}:{lock['tag']}"), ports=li(ports),
                volumes=li(f"DockerAppData/{s['app_id']}/{v['host_subpath']} → {v['container_path']}" for v in s["volumes"]),
                uid=lock["user"], version=s["pkg_version"], upstream_version=s["upstream_version"])
    index = Template((HERE / "templates/index.html.tmpl").read_text(encoding="utf-8")).substitute(hctx)
    return privacy_md, index


# ---------------------------------------------------------------- archive
def build_archive(pkg_dir, archive, members):
    with open(archive, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for name in members:
            ti = tar.gettarinfo(str(pkg_dir / name), arcname=name)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 0
            ti.mode = 0o644
            with open(pkg_dir / name, "rb") as fh:
                tar.addfile(ti, fh)
    return hashlib.sha256(archive.read_bytes()).hexdigest()


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_text(text if (text.endswith("\n") or text == "") else text + "\n", encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out")
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    s = load_spec(args.spec)
    out = pathlib.Path(args.out or f"/workspace/tos-publish/{s['repo_name']}").resolve()
    out.mkdir(parents=True, exist_ok=True)
    lock = resolve_lock(s, out, args.offline)
    a = s["app_id"]
    write(out / "image-lock.json", json.dumps(lock, indent=2) + "\n")
    spec_copy = {k: v for k, v in s.items() if k not in ("repo_name", "pages_url", "repo_url")}
    write(out / "tos7-spec.json", json.dumps(spec_copy, indent=2, ensure_ascii=False))
    lang, svg = render_lang(s, lock), render_icon(s)
    write(out / f"package/common/{a}.lang", lang)
    write(out / f"package/common/{a}.svg", svg)
    (out / "dist").mkdir(exist_ok=True)
    sums = []
    for pf in PLATFORMS:
        d = out / "package" / pf
        write(d / "config.ini", render_config(s, pf))
        write(d / "docker-compose.yml", render_compose(s, lock, pf))
        write(d / f"{a}.lang", lang)
        write(d / f"{a}.svg", svg)
        arc = out / "dist" / f"{a}_{pf}.tar.gz"
        sha = build_archive(d, arc, MEMBERS(a))
        write(out / "dist" / f"{arc.name}.sha256", f"{sha}  {arc.name}\n")
        sums.append(f"{sha}  dist/{arc.name}")
        print(f"built dist/{arc.name} sha256={sha}")
    write(out / "SHA256SUMS", "\n".join(sums) + "\n")
    privacy_md, index = render_docs(s, lock)
    write(out / "PRIVACY.md", privacy_md)
    write(out / "docs/index.html", index)
    write(out / "docs/.nojekyll", "")
    ui = s.get("ui")
    ports_md = ([f"| {ui['host_port']} | {ui['container_port']} | web interface ({ui['protocol']}) |"] if ui else []) + \
               [f"| {p['host']} | {p['container']} | {p.get('note', '')} |" for p in s["extra_ports"]]
    ctx = dict(name=s["name"], app_id=a, repo_url=s["repo_url"], pages_url=s["pages_url"], official_url=s["official_url"],
               license=s["license"], image=f"{lock['repository']}:{lock['tag']}", uid=lock["user"], version=s["pkg_version"],
               publisher=s["publisher"], year=datetime.date.today().year, copyright=s.get("copyright", ""),
               summary=s["summary"]["en-us"], web=web_url(s) or "none",
               digest_x86=lock["platforms"]["x86_64"]["manifest_digest"], digest_arm=lock["platforms"]["aarch64"]["manifest_digest"],
               index_digest=lock["index_digest"], sha_x86=sums[0].split()[0], sha_arm=sums[1].split()[0],
               ports="\n".join(ports_md),
               volumes="\n".join(f"| {BT}DockerAppData/{a}/{v['host_subpath']}{BT} | {BT}{v['container_path']}{BT} | {v.get('note', '')} |" for v in s["volumes"]),
               usage="\n".join(f"{i}. {re.sub('<[^>]+>', '', x)}" for i, x in enumerate(s.get("usage_en", []), 1)),
               features="\n".join(f"- {x}" for x in s.get("features_en", [])))
    for name in ("README.md", "LICENSE", "NOTICE", "Makefile", ".gitignore"):
        tmpl = (HERE / "templates" / (name.lstrip(".") + ".tmpl")).read_text(encoding="utf-8")
        write(out / name, Template(tmpl).substitute(ctx))
    sd = out / "scripts"
    if sd.exists():
        shutil.rmtree(sd)
    sd.mkdir()
    for f in ("tos7_pack.py", "tos7_registry.py", "tos7_test.py"):
        if (HERE / f).exists():
            shutil.copy2(HERE / f, sd / f)
    shutil.copytree(HERE / "templates", sd / "templates")
    print(f"generated {out}")


if __name__ == "__main__":
    main()
