#!/usr/bin/env python3
"""Docker Hub registry v2 helper (stdlib only).

resolve(repo, tag) -> dict with index digest, per-arch manifest digests,
image config (User, ExposedPorts, Volumes, Env, Entrypoint, Cmd, Healthcheck).
Fails loudly if the tag is 'latest'/unversioned or if amd64 or arm64 is missing.
CLI: python3 tos7_registry.py repo:tag [--config]
"""
import json, re, sys, urllib.request, urllib.error

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])
TAG_RE = re.compile(r"^v?\d+(\.\d+){0,3}([-_.+][0-9A-Za-z.\-_]+)?$")


class RegistryError(SystemExit):
    pass


def check_tag(tag):
    if tag.lower() in ("latest", "stable", "main", "master", "edge", "nightly", "dev") or not TAG_RE.match(tag):
        raise RegistryError(f"tag '{tag}' is not a pinned version tag (latest/unversioned tags are refused)")
    if any(m in tag.lower() for m in ("alpha", "beta", "rc")):
        raise RegistryError(f"tag '{tag}' is a pre-release")


def norm_repo(repo):
    if repo.startswith(("ghcr.io/", "quay.io/")) or repo.count("/") > 1:
        raise RegistryError(f"{repo}: only Docker Hub images are accepted")
    return repo if "/" in repo else "library/" + repo


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _get(url, token, accept=ACCEPT, head=False):
    req = urllib.request.Request(url, method="HEAD" if head else "GET",
                                 headers={"Authorization": f"Bearer {token}", "Accept": accept})
    try:
        with _opener.open(req, timeout=30) as r:
            return r.headers, (b"" if head else r.read())
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            # blob storage redirect: follow WITHOUT the registry bearer token
            with urllib.request.urlopen(e.headers["Location"], timeout=60) as r:
                return r.headers, r.read()
        raise


def token_for(repo):
    url = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{repo}:pull"
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)["token"]


def resolve(repo, tag, with_config=True):
    check_tag(tag)
    repo = norm_repo(repo)
    tok = token_for(repo)
    base = f"https://registry-1.docker.io/v2/{repo}"
    try:
        h, body = _get(f"{base}/manifests/{tag}", tok)
    except urllib.error.HTTPError as e:
        raise RegistryError(f"{repo}:{tag} not found on Docker Hub (HTTP {e.code})")
    index_digest = h.get("Docker-Content-Digest")
    doc = json.loads(body)
    if "manifests" not in doc:
        raise RegistryError(f"{repo}:{tag} is a single-arch manifest, not a multi-arch index")
    plats = {}
    for m in doc["manifests"]:
        p = m.get("platform", {})
        if p.get("os") != "linux":
            continue
        a = p.get("architecture")
        if a == "arm" or a == "unknown":
            continue
        if a == "arm64" and p.get("variant") not in (None, "v8"):
            continue
        plats.setdefault(a, m["digest"])
    missing = [a for a in ("amd64", "arm64") if a not in plats]
    if missing:
        raise RegistryError(f"{repo}:{tag} lacks linux/{' and linux/'.join(missing)} (has {sorted(plats)})")
    res = {"repository": repo.removeprefix("library/"), "tag": tag, "index_digest": index_digest,
           "platforms": {"x86_64": {"oci_architecture": "amd64", "manifest_digest": plats["amd64"]},
                         "aarch64": {"oci_architecture": "arm64", "manifest_digest": plats["arm64"]}}}
    if with_config:
        _, mb = _get(f"{base}/manifests/{plats['amd64']}", tok)
        cfg_digest = json.loads(mb)["config"]["digest"]
        _, cb = _get(f"{base}/blobs/{cfg_digest}", tok, accept="*/*")
        c = json.loads(cb).get("config", {})
        res["image_config"] = {k: c.get(k) for k in ("User", "ExposedPorts", "Volumes", "Env", "Entrypoint", "Cmd", "WorkingDir", "Healthcheck")}
    return res


if __name__ == "__main__":
    ref = sys.argv[1]
    repo, _, tag = ref.rpartition(":")
    print(json.dumps(resolve(repo, tag), indent=1))


def image_users(repo, tag, arch="amd64", names=("etc/passwd", "etc/group")):
    """Return {path: text} for etc/passwd and etc/group by scanning layers from the top."""
    import gzip, io, tarfile
    repo = norm_repo(repo)
    tok = token_for(repo)
    base = f"https://registry-1.docker.io/v2/{repo}"
    _, body = _get(f"{base}/manifests/{tag}", tok)
    doc = json.loads(body)
    dg = next(m["digest"] for m in doc["manifests"] if m.get("platform", {}).get("architecture") == arch)
    _, mb = _get(f"{base}/manifests/{dg}", tok)
    found = {}
    for layer in reversed(json.loads(mb)["layers"]):
        if layer.get("size", 0) > 200 * 1024 * 1024:
            continue
        _, blob = _get(f"{base}/blobs/{layer['digest']}", tok, accept="*/*")
        try:
            tf = tarfile.open(fileobj=io.BytesIO(blob), mode="r:*")
        except tarfile.TarError:
            continue
        for m in tf.getmembers():
            n = m.name.lstrip("./")
            if n in names and n not in found and m.isfile():
                found[n] = tf.extractfile(m).read().decode("utf-8", "replace")
        if len(found) == len(names):
            break
    return found


def uid_of(repo, tag, user):
    """Numeric 'uid:gid' for a named image user (or passthrough if already numeric)."""
    if user and user.replace(":", "").isdigit():
        return user if ":" in user else f"{user}:{user}"
    name = (user or "root").split(":")[0]
    f = image_users(repo, tag)
    for line in f.get("etc/passwd", "").splitlines():
        p = line.split(":")
        if p[0] == name:
            return f"{p[2]}:{p[3]}"
    raise RegistryError(f"user {name} not found in {repo}:{tag} /etc/passwd")
