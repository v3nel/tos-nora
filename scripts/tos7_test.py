#!/usr/bin/env python3
"""tos7_test.py - local validation of a generated TOS 7 Docker app repo (guide chapters 9 and 13).

Usage: python3 tos7_test.py <repo_dir> [--no-live] [--arch x86_64|aarch64|both] [--keep]

1. Static checks: config.ini, docker-compose.yml, .lang, .svg, archives, SHA256SUMS, PRIVACY.md, docs/index.html.
2. Official TOSAppSelfTestingTool -c on both archives and both package dirs.
3. docker compose config -q (chapter 13.2 step 2).
4. Live smoke test per arch if a Docker daemon is reachable (aarch64 through qemu binfmt):
   pull -> down -> create -> start (the TOS install order), non-root check, health, HTTP,
   restart persistence (down + create + start), logs scan, cleanup.
Exit code 0 only when nothing failed. Writes reports/tos7-test.json.
"""
import argparse, hashlib, json, os, pathlib, re, shutil, ssl, subprocess, sys, tarfile, time, urllib.request, urllib.error
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
RESERVED = {22, 80, 443, 445, 3306, 5050, 5432, 6379, 8181, 8443}
LANGS = ["zh-cn", "zh-hk", "en-us", "ko-kr", "ja-jp", "de-de", "fr-fr", "it-it", "es-es", "hu-hu", "pl-pl", "tr-tr",
         "ru-ru", "pt-pt", "cs-cz", "da-dk", "nl-nl", "nb-no", "sv-se", "el-gr", "ro-ro", "th-th", "vi-vn", "id-id",
         "ar-sa", "he-il"]
TOOL = "TOSAppSelfTestingTool_amd64"
TOOL_URL = "https://github.com/terramaster-tos/tos-app-pkg-tools/releases/download/v1.0.3-beta/" + TOOL
TOOL_SHA = "7d4fdc3ad5515322d1b947f344c293d66df6063a6047b1dbd57d5bdecad11234"
OCI = {"x86_64": "linux/amd64", "aarch64": "linux/arm64"}


class R:
    def __init__(self):
        self.items = []

    def add(self, level, check, msg=""):
        self.items.append({"level": level, "check": check, "msg": msg})
        if level != "PASS" or os.environ.get("TOS7_VERBOSE"):
            print(f"[{level}] {check}{(': ' + msg) if msg else ''}", flush=True)

    def ok(self, cond, check, msg="", warn=False):
        self.add("PASS" if cond else ("WARN" if warn else "FAIL"), check, "" if cond else msg)
        return cond

    def count(self, lvl):
        return sum(1 for i in self.items if i["level"] == lvl)


def sh(cmd, check=False, timeout=900, **kw):
    p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, timeout=timeout, **kw)
    if check and p.returncode:
        raise RuntimeError(f"{cmd}: {p.stderr[-800:]}")
    return p


# ------------------------------------------------------------------ static
def parse_lang(text):
    sec, out = None, {}
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1]
            out[sec] = {}
            continue
        k, _, v = line.partition("=")
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] == '"':
            v = v[1:-1]
        out.setdefault(sec, {})[k.strip()] = v
    return out


def compose_json(path):
    if not shutil.which("docker"):
        return None
    p = sh(["docker", "compose", "-f", str(path), "config", "--format", "json"])
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-600:])
    return json.loads(p.stdout)


def comment_in_sequences(text):
    in_seq, key_indent = None, 0
    for line in text.splitlines():
        st = line.strip()
        ind = len(line) - len(line.lstrip(" "))
        if st in ("volumes:", "ports:"):
            in_seq, key_indent = st[:-1], ind
            continue
        if in_seq:
            if st and ind <= key_indent:
                in_seq = None
            elif st.startswith("#") or " #" in st:
                return f"comment inside {in_seq} sequence: {st}"
    return None


def static_checks(repo, r):
    lock = json.loads((repo / "image-lock.json").read_text())
    spec = json.loads((repo / "tos7-spec.json").read_text())
    a = lock["app_id"]
    pages = f"https://{spec.get('github_owner', 'v3nel')}.github.io/tos-{a}/"
    ui = spec.get("ui")
    for pf in ("x86_64", "aarch64"):
        d = repo / "package" / pf
        tag = f"{pf}:"
        members = ["config.ini", f"{a}.lang", f"{a}.svg", "docker-compose.yml"]
        for m in members:
            b = (d / m).read_bytes()
            r.ok(not b.startswith(b"\xef\xbb\xbf") and b"\r" not in b, f"{tag}{m} UTF-8 without BOM/CRLF", "BOM or CRLF")
        try:
            cfg = json.loads((d / "config.ini").read_text())
            r.add("PASS", f"{tag}config.ini valid JSON")
        except Exception as e:
            r.add("FAIL", f"{tag}config.ini valid JSON", str(e))
            continue
        req = ["id", "icon", "publisher", "exec", "version", "help", "category", "platform", "application_type", "user",
               "depend", "compose_project"]
        r.ok(all(cfg.get(k) not in (None, "", [], {}) for k in req), f"{tag}config required fields", str([k for k in req if not cfg.get(k)]))
        r.ok(cfg["id"] == a and cfg["platform"] == pf and cfg["application_type"] == "docker", f"{tag}id/platform/type")
        r.ok(cfg["help"] == pages and cfg["help"].startswith("https://") and "github.com/" not in cfg["help"],
             f"{tag}help is a public docs page (P2)", cfg["help"])
        r.ok(cfg["publisher"] == spec.get("publisher", "Venel"), f"{tag}publisher")
        r.ok(cfg.get("beta") is False and cfg.get("low_version") == "7.0" and cfg.get("exec") is True, f"{tag}beta/low_version/exec")
        r.ok(re.fullmatch(r"\d+(\.\d+){0,2}", cfg["version"]) is not None and cfg["version"] == lock["version"], f"{tag}version <=3 numeric segments")
        r.ok("DockerEngine" in cfg["depend"] and cfg.get("relation") == ["docker", "DockerEngine"], f"{tag}depend/relation")
        r.ok(1 <= len(cfg["category"]) <= 3, f"{tag}category 1-3")
        r.ok("type" not in cfg, f"{tag}no type with open_path")
        if ui:
            r.ok(cfg.get("open_path") is True and cfg.get("path", "").startswith(f"{ui['protocol']}://" + chr(36) + "{ip}:" + str(ui["host_port"])),
                 f"{tag}open_path/path use ip and UI port", cfg.get("path", ""))
        text = (d / "docker-compose.yml").read_text()
        low = text.lower()
        for banned in ("privileged", "network_mode", "docker.sock", "ghcr.io", "quay.io", ":latest", "cap_add", "/volume*", "pid: host", "ipc: host"):
            r.ok(banned not in low, f"{tag}compose has no '{banned}'")
        r.ok(re.search(r"(^|[\s\"'-])TZ=", text) is None and "Asia/Shanghai" not in text, f"{tag}no default TZ")
        c = comment_in_sequences(text)
        r.ok(c is None, f"{tag}no comments inside volumes/ports (9.3 rule 3)", c or "")
        r.ok(re.search(r"^\s*- \.?/?\.\./", text, re.M) is None, f"{tag}no parent-relative mounts")
        # --- Upgraded static checks (F3, S1/S2/S5/S6/S7/S11, F10) ---
        r.ok(re.search(r"^\s+init:\s*true\b", text, re.M) is not None, f"{tag}compose has init: true (F3)")
        r.ok(re.search(r"^\s+stop_grace_period:\s*\S+", text, re.M) is not None, f"{tag}compose has stop_grace_period (F3)")
        r.ok(re.search(r'^\s+user:\s*["\']?(?!0:|root)[^\s"\']+', text, re.M) is not None, f"{tag}compose sets non-root user (S1)")
        r.ok(re.search(r"^\s+cap_drop:\s*\n\s+-\s*ALL\b", text, re.M) is not None, f"{tag}compose sets cap_drop: [ALL] (S11)")
        r.ok("no-new-privileges:true" in text, f"{tag}compose sets no-new-privileges:true (S11)")
        sens_mount = re.search(r'^\s+-\s*["\']?(/etc|/root|/boot|/proc|/sys|/dev|/var/run/docker\.sock)(:|/|\s|$)', text, re.M)
        r.ok(sens_mount is None, f"{tag}no sensitive host mounts (S7)", sens_mount.group(0).strip() if sens_mount else "")
        img_lines = [m.group(1).strip().strip('"\'') for m in re.finditer(r"^\s+image:\s*(.+)$", text, re.M)]
        for img in img_lines:
            norm_img = img[10:] if img.startswith("docker.io/") else img
            m_img = re.fullmatch(r"([a-z0-9._-]+(?:/[a-z0-9._-]+)?):([A-Za-z0-9._-]+)@(sha256:[0-9a-f]{64})", norm_img)
            r.ok(bool(m_img) and m_img.group(2) != "latest", f"{tag}image pinned tag@sha256 from Docker Hub (S5)", img)
        hc_secret = re.findall(r'^\s+-\s*["\']?([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_KEY|PRIVATE_KEY|TOKEN))=([^\s"\']*)', text, re.M)
        bad_secrets = [f"{k}=" for k, v in hc_secret if not k.endswith(("_FILE", "_PATH", "_URL", "_HEADER", "_NAME"))]
        r.ok(not bad_secrets, f"{tag}no hardcoded credentials in environment (S6)", ", ".join(bad_secrets))
        echo_secret = re.search(r"\b(echo|printf)\b[^\n]*(SECRET|PASSWORD|TOKEN|PRIVATE_KEY|API_KEY)", text)
        r.ok(echo_secret is None, f"{tag}wrapper does not echo secrets to logs (F10)", echo_secret.group(0)[:80] if echo_secret else "")
        try:
            cj = compose_json(d / "docker-compose.yml")
            if cj is None:
                r.add("WARN", f"{tag}docker compose config", "docker not installed: YAML checked by the official tool only")
            else:
                r.add("PASS", f"{tag}docker compose config -q")
        except Exception as e:
            r.add("FAIL", f"{tag}docker compose config -q", str(e))
            cj = None
        if cj:
            digests = {lock["platforms"][pf]["manifest_digest"]}
            if lock.get("setup_image"):
                digests.add(lock["setup_image"]["platforms"][pf]["manifest_digest"])
            for name, svc in cj["services"].items():
                img = svc.get("image", "")
                m = re.fullmatch(r"([a-z0-9._/-]+):([A-Za-z0-9._-]+)@(sha256:[0-9a-f]{64})", img)
                r.ok(bool(m) and m.group(3) in digests and m.group(2) != "latest" and img.count("/") <= 1,
                     f"{tag}{name} image pinned tag@digest from Docker Hub for {pf}", img)
                u = str(svc.get("user", ""))
                r.ok(bool(u) and u.split(":")[0] not in ("0", "root"), f"{tag}{name} non-root user", u or "no user")
                r.ok(not svc.get("privileged") and not svc.get("network_mode") and not svc.get("cap_add"), f"{tag}{name} no privileged/host net/cap_add")
                r.ok("ALL" in (svc.get("cap_drop") or []), f"{tag}{name} cap_drop ALL", warn=True)
                r.ok(any("no-new-privileges" in x for x in (svc.get("security_opt") or [])), f"{tag}{name} no-new-privileges", warn=True)
                r.ok((svc.get("logging") or {}).get("driver") == "json-file", f"{tag}{name} json-file logging", warn=True)
                r.ok(bool(((svc.get("deploy") or {}).get("resources") or {}).get("limits")), f"{tag}{name} resource limits", warn=True)
                r.ok("TZ" not in (svc.get("environment") or {}), f"{tag}{name} no TZ env")
                for p in svc.get("ports") or []:
                    hp = int(p.get("published", 0))
                    r.ok(hp not in RESERVED and hp >= 1024, f"{tag}{name} host port {hp} not reserved")
                    r.ok(not p.get("host_ip"), f"{tag}{name} port {hp} not bound to a fixed host IP", warn=True)
                for v in svc.get("volumes") or []:
                    if v.get("type") == "bind":
                        r.ok(v["source"].startswith(f"/Volume1/DockerAppData/{a}/"), f"{tag}{name} bind under DockerAppData/{a}", v["source"])
                    elif v.get("type") == "volume":
                        r.add("WARN", f"{tag}{name} named volume", f"{v.get('source')} lives outside DockerAppData")
            meta = cj.get("x-app-meta")
            if ui:
                r.ok(bool(meta) and int(meta["web"]["port"]) == ui["host_port"] and meta["web"]["protocol"] == ui["protocol"],
                     f"{tag}x-app-meta web.port/protocol", str(meta))
        langs = parse_lang((d / f"{a}.lang").read_text())
        r.ok(all(l in langs for l in LANGS), f"{tag}lang has all 26 languages", str([l for l in LANGS if l not in langs]))
        r.ok(all(langs[l].get(k) for l in langs for k in ("name", "auth", "descript")), f"{tag}lang name/auth/descript non-empty")
        en = langs.get("en-us", {})
        r.ok(lock["license"] in en.get("descript", "") and pages in en.get("release_note", ""), f"{tag}lang declares license and help page")
        svg = (d / f"{a}.svg").read_bytes()
        try:
            root = ET.fromstring(svg)
            n = sum(1 for _ in root.iter())
            bad = [e.tag for e in root.iter() if e.tag.rsplit("}", 1)[-1].lower() in {"script", "foreignobject", "iframe", "object", "embed", "image"}]
            r.ok(len(svg) <= 50 * 1024 and n <= 50 and not bad and root.get("viewBox") == "0 0 512 512", f"{tag}svg icon rules", f"{len(svg)}B {n} tags {bad}")
        except ET.ParseError as e:
            r.add("FAIL", f"{tag}svg parses", str(e))
        arc = repo / "dist" / f"{a}_{pf}.tar.gz"
        with tarfile.open(arc, "r:gz") as t:
            r.ok(t.getnames() == members, f"{tag}archive members", str(t.getnames()))
            for m in members:
                r.ok(t.extractfile(m).read() == (d / m).read_bytes(), f"{tag}archive {m} matches package dir")
    sums = (repo / "SHA256SUMS").read_text().split("\n")
    for line in filter(None, sums):
        h, f = line.split()
        r.ok(hashlib.sha256((repo / f).read_bytes()).hexdigest() == h, f"SHA256SUMS {f}")
    pv = (repo / "PRIVACY.md").read_text().lower()
    for sec in ("retention", "your rights", "security measures", "third-part", "deletion channel"):
        r.ok(sec in pv, f"PRIVACY.md section '{sec}' (C4)")
    ix = (repo / "docs/index.html").read_text()
    lx = ix.lower()
    r.ok("<script" not in lx and not re.search(r"<(link|img|iframe)[^>]+(src|href)=\"https?://", lx) and "@import" not in lx,
         "docs/index.html self-contained (no JS/external assets)")
    r.ok("how to use" in lx and "privacy policy" in lx and "retention" in lx and "deletion" in lx, "docs/index.html has usage + full privacy policy")
    for req_doc in ("LICENSE", "NOTICE", "README.md"):
        dp = repo / req_doc
        r.ok(dp.is_file() and dp.stat().st_size > 20, f"{req_doc} present and non-empty (C2/C10)")
    r.ok((repo / "docs" / ".nojekyll").is_file(), "docs/.nojekyll present for GitHub Pages (P2)")
    for kw in ("access", "deletion", "third-part"):
        r.ok(kw in pv, f"PRIVACY.md covers '{kw}' (C7/C8)")
    r.ok(("rectification" in pv or "correction" in pv), "PRIVACY.md covers rectification/correction (C7)")
    r.ok(("third-part" in lx or "third part" in lx) and ("rectification" in lx or "correction" in lx), "docs/index.html covers C7/C8 rights & third-party sharing")
    import shutil as _shutil
    if _shutil.which("trivy"):
        r.add("PASS", "trivy available for CVE scan (T1/S10)")
    else:
        r.add("WARN", "trivy not installed (T1/S10)", "check Docker Hub for latest stable multi-arch tag before submission")
    return lock, spec


# ------------------------------------------------------------------ official tool
def official_tool(repo, r):
    tool = HERE / "tools" / TOOL
    if not tool.exists():
        tool.parent.mkdir(parents=True, exist_ok=True)
        for cand in pathlib.Path("/workspace/tos-publish").glob(f"*/tools/{TOOL}"):
            shutil.copy2(cand, tool)
            break
        else:
            urllib.request.urlretrieve(TOOL_URL, tool)
        tool.chmod(0o755)
    if hashlib.sha256(tool.read_bytes()).hexdigest() != TOOL_SHA:
        r.add("FAIL", "official tool checksum", str(tool))
        return
    a = json.loads((repo / "image-lock.json").read_text())["app_id"]
    rep = repo / "reports"
    rep.mkdir(exist_ok=True)
    for pf in ("x86_64", "aarch64"):
        for target in (repo / "dist" / f"{a}_{pf}.tar.gz", repo / "package" / pf):
            p = sh([str(tool), "-c", str(target), "-o", str(rep)])
            out = p.stdout + p.stderr
            fails = re.findall(r"\[FAIL\][^\n]*", out)
            warns = re.findall(r"\[WARN[^\]]*\][^\n]*", out)
            name = f"TOSAppSelfTestingTool -c {target.relative_to(repo)}"
            if p.returncode or fails:
                r.add("FAIL", name, "; ".join(fails)[:600] or out[-600:])
            elif warns:
                r.add("WARN", name, "; ".join(warns)[:600])
            else:
                r.add("PASS", name)
    dst = repo / "dist" / "self-test"
    dst.mkdir(exist_ok=True)
    for f in rep.glob("*.md"):
        shutil.copy2(f, dst / f.name)


# ------------------------------------------------------------------ live
def docker_ok():
    return shutil.which("docker") and sh(["docker", "info"], timeout=30).returncode == 0


def http_status(url, timeout=5, headers=None, method="GET", body=None):
    ctx = ssl._create_unverified_context()

    class NoRedir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    op = urllib.request.build_opener(NoRedir, urllib.request.HTTPSHandler(context=ctx))
    try:
        with op.open(urllib.request.Request(url, headers=headers or {}, method=method, data=body), timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def live(repo, lock, spec, pf, r, keep=False):
    a = lock["app_id"]
    smoke = spec.get("smoke", {})
    ui = spec.get("ui")
    tag = f"live {pf}:"
    tmp = pathlib.Path(f"/tmp/tos7-smoke/{a}-{pf}")
    sh(["sudo", "rm", "-rf", str(tmp)])
    tmp.mkdir(parents=True)
    data = tmp / "DockerAppData" / a
    text = (repo / "package" / pf / "docker-compose.yml").read_text().replace(f"/Volume1/DockerAppData/{a}", str(data))
    cj_path = tmp / "docker-compose.yml"
    cj_path.write_text(text)
    cj = compose_json(cj_path)
    # pin the emulated platform and emulate the TOS chown of bind sources to the service user
    for name, svc in cj["services"].items():
        svc["platform"] = OCI[pf]
        for v in svc.get("volumes") or []:
            if v.get("type") == "bind":
                pathlib.Path(v["source"]).mkdir(parents=True, exist_ok=True)
                sh(["sudo", "chown", "-R", svc["user"], v["source"]])
    run = tmp / "run.json"
    run.write_text(json.dumps(cj))
    proj = f"tos7smoke{re.sub('[^a-z0-9]', '', a)}{pf[:3]}"
    dc = ["docker", "compose", "-p", proj, "-f", str(run)]
    timeout = int(smoke.get("timeout_s", 180)) * (3 if pf == "aarch64" else 1)

    def up(stage):
        for step in ("pull", "down", "create", "start"):
            p = sh(dc + [step], timeout=1800)
            if p.returncode:
                r.add("FAIL", f"{tag}{stage} compose {step}", p.stderr[-600:])
                return False
        r.add("PASS", f"{tag}{stage} pull/down/create/start")
        return wait(stage)

    def wait(stage):
        t0 = time.time()
        names = list(cj["services"].keys())
        url = None
        if ui:
            url = f"{ui['protocol']}://127.0.0.1:{ui['host_port']}{smoke.get('path', ui.get('path', '/'))}"
        expect = set(smoke.get("status", [200, 301, 302, 303, 307, 308, 401]))
        last = {}
        while time.time() - t0 < timeout:
            states = {}
            for n in names:
                cn = cj["services"][n].get("container_name", n)
                p = sh(["docker", "inspect", "-f", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.RestartCount}}|{{.State.Pid}}", cn])
                states[n] = p.stdout.strip().split("|") if p.returncode == 0 else ["missing", "", "0", "0"]
            last = states
            healthy = all(s[0] == "running" and s[1] in ("", "healthy") for s in states.values())
            code = http_status(url) if url else 200
            if healthy and (code in expect):
                r.add("PASS", f"{tag}{stage} running+healthy, HTTP {code} after {int(time.time() - t0)}s", "")
                for n, s in states.items():
                    st = pathlib.Path(f"/proc/{s[3]}/status")
                    uid = next((l.split()[1] for l in st.read_text().splitlines() if l.startswith("Uid:")), "?") if st.exists() else "?"
                    r.ok(uid not in ("0", "?"), f"{tag}{stage} {n} process uid {uid} (non-root)", f"uid={uid}")
                    r.ok(s[2] == "0", f"{tag}{stage} {n} restart count 0", f"restarts={s[2]}")
                return True
            if any(s[0] in ("exited", "dead") for s in states.values()):
                break
            time.sleep(3)
        r.add("FAIL", f"{tag}{stage} not ready within {timeout}s", f"states={last} http={http_status(url) if url else '-'}")
        return False

    def run_checks(checks, stage):
        import base64
        for chk in checks:
            url = f"{ui['protocol']}://127.0.0.1:{ui['host_port']}{chk['path']}"
            hdr = dict(chk.get("headers", {}))
            hdr = {k: v.replace("@ORIGIN@", f"{ui['protocol']}://127.0.0.1:{ui['host_port']}") for k, v in hdr.items()}
            if chk.get("basic_auth"):
                user, rel = chk["basic_auth"]
                pw = sh(["sudo", "cat", str(data / rel)]).stdout.strip()
                hdr["Authorization"] = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
            if chk.get("bearer_file"):
                tok = sh(["sudo", "cat", str(data / chk["bearer_file"])]).stdout.strip()
                hdr["Authorization"] = "Bearer " + tok
            body = None
            if "json" in chk:
                body = json.dumps(chk["json"]).encode()
                hdr["Content-Type"] = "application/json"
            code = http_status(url, headers=hdr, method=chk.get("method", "GET"), body=body)
            r.ok(code in chk["status"], f"{tag}{stage} {chk.get('method', 'GET')} {chk['path']}{' (auth)' if (chk.get('basic_auth') or chk.get('bearer_file')) else ''} -> {code}", f"expected {chk['status']}")

    def logs():
        p = sh(dc + ["logs", "--no-color", "--tail", "400"])
        return p.stdout + p.stderr

    def files():
        p = sh(["sudo", "find", str(data), "-mindepth", "1", "-printf", "%P\n"])
        return set(filter(None, p.stdout.split("\n")))

    ok = False
    try:
        ok = up("first start")
        lg = logs()
        bad = re.findall(r"[^\n]*(permission denied|EACCES|read-only file system|panic|Traceback)[^\n]*", lg, re.I)
        r.ok(not bad, f"{tag}logs free of permission/panic errors", "; ".join(x if isinstance(x, str) else x[0] for x in bad)[:400], warn=True)
        if ok:
            time.sleep(int(smoke.get("settle_s", 5)))
            before = files()
            r.ok(bool(before), f"{tag}app wrote data under DockerAppData/{a}", "no files written", warn=True)
            run_checks(smoke.get("checks", []), "first start")
            ok = up("after restart")
            after = files()
            run_checks(smoke.get("after_checks", []), "after restart")
            transient = re.compile(smoke.get("transient_re", r"(staging|(^|/)lock$|\.lock$|\.pid$|(^|/)tmp(/|$)|\.tmp$|\.sock$|-wal$|-shm$|-journal$)"))
            ign = re.compile(smoke["persist_ignore_re"]) if smoke.get("persist_ignore_re") else None
            missing = sorted(x for x in before - after if not transient.search(x) and not (ign and ign.search(x)))
            r.ok(not missing, f"{tag}data persisted across down/create/start", str(missing[:10]))
        if not ok:
            (repo / "reports").mkdir(exist_ok=True)
            (repo / "reports" / f"live-{pf}.log").write_text(logs())
            print(logs()[-2500:])
    finally:
        if not keep:
            sh(dc + ["down", "-v", "--remove-orphans"], timeout=300)
            sh(["sudo", "rm", "-rf", str(tmp)])
            r.add("PASS", f"{tag}cleanup (compose down -v, data removed)")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--no-live", action="store_true")
    ap.add_argument("--arch", default="both", choices=["x86_64", "aarch64", "both"])
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    repo = pathlib.Path(args.repo).resolve()
    r = R()
    lock, spec = static_checks(repo, r)
    official_tool(repo, r)
    if args.no_live:
        r.add("WARN", "live smoke test", "skipped (--no-live)")
    elif not docker_ok():
        r.add("WARN", "live smoke test", "no Docker daemon reachable; run tos7_env.sh")
    else:
        for pf in (["x86_64", "aarch64"] if args.arch == "both" else [args.arch]):
            live(repo, lock, spec, pf, r, args.keep)
    (repo / "reports").mkdir(exist_ok=True)
    summary = {"app_id": lock["app_id"], "pass": r.count("PASS"), "warn": r.count("WARN"), "fail": r.count("FAIL"),
               "time": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "items": r.items}
    (repo / "reports" / "tos7-test.json").write_text(json.dumps(summary, indent=1))
    print(f"== {lock['app_id']}: {summary['pass']} pass, {summary['warn']} warn, {summary['fail']} fail")
    sys.exit(1 if summary["fail"] else 0)


if __name__ == "__main__":
    main()
