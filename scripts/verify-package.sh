#!/usr/bin/env bash
# Check the Umbrel package files locally. This does not install on an Umbrel.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "${ROOT}"
APP=karpuz-zokor

echo "== app store manifest =="
python3 - << 'PY'
import pathlib, re, sys, yaml
text = pathlib.Path("umbrel-app-store.yml").read_text()
match = re.search(r'(?m)^id:\s*"([^"]+)"\s*$', text)
if not match:
    sys.exit("umbrel-app-store.yml is missing an id")
store_id = match.group(1)
apps = list(pathlib.Path(".").glob("*/umbrel-app.yml"))
if not apps:
    sys.exit("no app manifests found")
for manifest in apps:
    folder = manifest.parent.name
    if not (folder == store_id or folder.startswith(store_id + "-")):
        sys.exit(f"{folder} does not match or start with {store_id}-")
    app = yaml.safe_load(manifest.read_text())
    if app.get("id") != folder:
        sys.exit(f"{manifest}: id {app.get('id')!r} does not match folder {folder}")
    for key in ("manifestVersion", "name", "version", "port", "description"):
        if key not in app:
            sys.exit(f"{manifest}: missing {key}")
    for key in ("website", "submission", "support"):
        val = str(app.get(key) or "")
        if "github.com/karpuzmining/zokor" not in val:
            sys.exit(f"{manifest}: {key} should point at github.com/karpuzmining/zokor, got {val!r}")
    icon = str(app.get("icon") or "")
    if not icon.startswith("https://raw.githubusercontent.com/karpuzmining/zokor/main/"):
        sys.exit(f"{manifest}: icon should point at raw.githubusercontent.com/karpuzmining/zokor/main/, got {icon!r}")
print(f"store id {store_id} prefixes {len(apps)} app(s); manifests parse")
PY

echo "== compose file =="
python3 - << 'PY'
import sys, yaml
c = yaml.safe_load(open("karpuz-zokor/docker-compose.yml"))
s = c["services"]
for name in ("app_proxy", "portal", "zakura", "redis", "s-nomp"):
    if name not in s:
        sys.exit(f"missing service {name}")
if s["app_proxy"]["environment"]["APP_HOST"] != "karpuz-zokor_portal_1":
    sys.exit("app_proxy does not point at the portal")
if "mining" not in (s["portal"].get("networks") or []):
    sys.exit("portal must join the mining network to reach Zakura RPC and Redis")
if str(s["s-nomp"]["environment"].get("REGTEST_SHARE_CHECK")) != "0":
    sys.exit("s-nomp must run with REGTEST_SHARE_CHECK=0")
if s["s-nomp"].get("image") != "ghcr.io/karpuzmining/zokor-s-nomp:749658d@sha256:d436292a8b567af01d06861825e09713b5f120eb75832f8bf108de861dda96ac":
    sys.exit("s-nomp must use the published ghcr.io image pinned to its multi-arch index digest")
if s["s-nomp"]["environment"].get("NETWORK") != "Mainnet":
    sys.exit("s-nomp must run on Mainnet")
for name, svc in s.items():
    env = svc.get("environment") or {}
    for key in env if isinstance(env, dict) else []:
        if "MINER_ADDRESS" in key or key == "POOL_ADDRESS":
            sys.exit(f"{name} sets {key}; the payout address must come from the operator")
published = [p for svc in s.values() for p in (svc.get("ports") or [])]
if any("8232" in str(p) for p in published):
    sys.exit("RPC port must not be published")
print("services, pinned s-nomp image, app_proxy target, mainnet share checks, no baked payout address, RPC not published")
PY
# umbreld removes app_proxy before docker compose up and runs the gateway itself,
# so validate the file without that service.
CFG="$(mktemp)"
python3 - ${APP}/docker-compose.yml "${CFG}" << 'PY'
import pathlib, sys
src, dst = map(pathlib.Path, sys.argv[1:])
out, skip = [], False
for line in src.read_text().splitlines(True):
    if line.startswith("  app_proxy:"):
        skip = True
        continue
    if skip:
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            skip = False
        else:
            continue
    out.append(line)
dst.write_text("".join(out))
PY
APP_DATA_DIR=/tmp/karpuz-zokor-config-check docker compose --file "${CFG}" config --quiet
rm -f "${CFG}"
echo "docker compose config: ok"

echo "== scripts =="
for f in ${APP}/exports.sh ${APP}/hooks/pre-start ${APP}/scripts/*.sh; do
  sh -n "$f"
done
bash -n ${APP}/scripts/run-zakura.sh
bash -n ${APP}/scripts/run-s-nomp.sh
test -x ${APP}/hooks/pre-start
cmp ${APP}/scripts/s-nomp-entrypoint.sh local/s-nomp-entrypoint.sh
echo "shell syntax ok; packaged s-nomp entrypoint matches local/s-nomp-entrypoint.sh"

echo "== every service whose script reads /data mounts the data directory =="
python3 - << 'PY'
import pathlib, re, sys, yaml

app = pathlib.Path("karpuz-zokor")
compose = yaml.safe_load((app / "docker-compose.yml").read_text())
PREFIX = "$" + "{APP_DATA_DIR}/"
DATA = PREFIX + "data"
reads = re.compile(r"(^|[^\w/])/data/", re.M)

def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]

def split_volume(vol):
    if isinstance(vol, str):
        parts = vol.split(":")
        return (parts[0], parts[1]) if len(parts) >= 2 else (None, None)
    if isinstance(vol, dict):
        return (vol.get("source"), vol.get("target"))
    return (None, None)

def mounted_scripts(service):
    found = []
    for vol in as_list(service.get("volumes")):
        source, _ = split_volume(vol)
        if isinstance(source, str) and source.startswith(PREFIX):
            rel = source[len(PREFIX):]
            if rel.startswith(("scripts/", "portal/")) and (app / rel).is_file():
                found.append(app / rel)
    return found

def reads_data(path):
    text = path.read_text(errors="replace")
    if reads.search(text):
        return True
    # A mounted script may run another packaged script.
    for other in (app / "scripts").glob("*.sh"):
        if other != path and other.name in text and reads.search(other.read_text(errors="replace")):
            return True
    return False

def mounts_data_dir(service):
    return any(split_volume(v) == (DATA, "/data") for v in as_list(service.get("volumes")))

problems = []
checked = []
for name, service in compose["services"].items():
    needs = [str(p.relative_to(app)) for p in mounted_scripts(service) if reads_data(p)]
    env = service.get("environment") or {}
    if isinstance(env, dict) and env.get("DATA_DIR") == "/data":
        needs.append("DATA_DIR=/data")
    if not needs:
        continue
    checked.append(name + " (" + ", ".join(needs) + ")")
    if not mounts_data_dir(service):
        problems.append("service " + name + " reads /data via " + ", ".join(needs) + " but does not mount " + DATA + " at /data")

if not any(c.startswith("s-nomp ") for c in checked):
    problems.append("s-nomp was not detected as a service that reads /data; the check is not working")
if problems:
    sys.exit("\n".join(problems))
print("data directory mounted for: " + "; ".join(checked))
PY

echo "== no wallet, key, or emoji in the package =="
python3 - << 'PY'
import pathlib, re, sys
bad = []
addr = re.compile(r"\b(t1|t3|tm)[1-9A-HJ-NP-Za-km-z]{33}\b|\b(bc1|tb1)[02-9ac-hj-np-z]{20,}\b|\bzs1[02-9ac-hj-np-z]{70,}\b|\bu1[02-9ac-hj-np-z]{40,}\b")
secret = re.compile(r"BEGIN [A-Z ]*PRIVATE KEY|mnemonic|seed phrase", re.I)
emoji = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
for p in [pathlib.Path("umbrel-app-store.yml"), *pathlib.Path("karpuz-zokor").rglob("*")]:
    if not p.is_file() or "__pycache__" in p.parts:
        continue
    # Images and fonts are binary; decoding them as text gives false matches.
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".ttf", ".woff", ".woff2"):
        continue
    text = p.read_text(errors="replace")
    for name, rx in (("address", addr), ("secret", secret), ("emoji", emoji)):
        if rx.search(text):
            bad.append(f"{p}: {name}")
if bad:
    sys.exit("\n".join(bad))
print("no addresses, keys, or emojis found")
PY

echo "== dashboard files, icon, and gallery =="
python3 - << 'PY'
import pathlib, struct, sys
app = pathlib.Path("karpuz-zokor")
for rel in ("portal/static/index.html", "portal/static/app.css", "portal/static/app.js", "portal/static/mark.svg",
            "portal/static/outfit.ttf", "portal/static/plex-mono.ttf", "portal/static/plex-mono-medium.ttf", "portal/static/OFL.txt",
            "icon.svg", "icon.png"):
    if not (app / rel).is_file():
        sys.exit(f"missing {app / rel}")
def png_size(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        sys.exit(f"{path} is not a PNG")
    return struct.unpack(">II", data[16:24])
if png_size(app / "icon.png") != (512, 512):
    sys.exit("icon.png must be 512x512")
gallery = sorted(list((app / "gallery").glob("*.png")) + list((app / "gallery").glob("*.jpg")))
if len(gallery) < 3:
    sys.exit("gallery needs at least 3 screenshots")
def jpeg_size(path):
    data = path.read_bytes()
    if data[:2] != b"\xff\xd8":
        sys.exit(f"{path} is not a JPEG")
    i = 2
    while i < len(data) - 8:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
        i += 2 + seglen
    sys.exit(f"{path} has no JPEG size")
for g in gallery:
    w, h = png_size(g) if g.suffix.lower() == ".png" else jpeg_size(g)
    if w != 1440:
        sys.exit(f"{g} is {w}px wide; gallery screenshots are 1440px wide")
# The rebrand replaced the navy and purple palette. Fail if any of it comes back.
old_colors = ("#d86aec", "#070b14", "#0a1120", "#0a1220", "#0d1526", "#121c31", "#1d2a42", "#31436a", "#080e1a")
for rel in ("portal/static/app.css", "portal/static/app.js", "portal/static/index.html",
            "portal/static/mark.svg", "icon.svg"):
    text = (app / rel).read_text().lower()
    for color in old_colors:
        if color in text:
            sys.exit(f"{rel} still uses the old color {color}")
# The store icon keeps its charcoal background. The dashboard mark has no
# background, so it blends with the near-black dashboard surfaces.
if 'fill="#1f2124"' not in (app / "icon.svg").read_text():
    sys.exit("icon.svg does not use the charcoal background #1f2124")
if "<rect" in (app / "portal/static/mark.svg").read_text():
    sys.exit("portal/static/mark.svg still has a background rectangle")
css = (app / "portal/static/app.css").read_text()
if "--bg: #0a0a0b;" not in css:
    sys.exit("portal/static/app.css page background --bg must be the near-black #0a0a0b")
if "--panel: #121214;" not in css:
    sys.exit("portal/static/app.css panel color --panel must be #121214")
if 'content="#0a0a0b"' not in (app / "portal/static/index.html").read_text():
    sys.exit("index.html theme-color must match the page background #0a0a0b")
if "mark.svg" not in (app / "portal/static/index.html").read_text():
    sys.exit("index.html does not reference mark.svg")
print(f"dashboard files present; icon 512x512; {len(gallery)} gallery screenshots 1440px wide; old palette absent")
PY

echo "== portal address tests =="
python3 -m unittest discover -s ${APP}/portal/tests -v
rm -rf ${APP}/portal/__pycache__ ${APP}/portal/tests/__pycache__

echo "== pre-start syncs portal and scripts and keeps data =="
STORE_ROOT="$(mktemp -d)"
APP_STALE="$(mktemp -d)"
DIRECT="$(mktemp -d)"
mkdir -p \
  "${STORE_ROOT}/app-stores/example/${APP}/portal" \
  "${STORE_ROOT}/app-stores/example/${APP}/scripts" \
  "${DIRECT}/portal" \
  "${DIRECT}/scripts" \
  "${APP_STALE}/portal" \
  "${APP_STALE}/scripts" \
  "${APP_STALE}/data/zakura"
printf 'old-ui\n' > "${APP_STALE}/portal/index.html"
printf 'old-script\n' > "${APP_STALE}/scripts/run-zakura.sh"
printf 'saved-address\n' > "${APP_STALE}/data/payout-address"
printf 'pruned\n' > "${APP_STALE}/data/storage-mode"
printf 'chain\n' > "${APP_STALE}/data/zakura/state"
SRC="${STORE_ROOT}/app-stores/example/${APP}"
printf 'from-store\n' > "${SRC}/portal/server.py"
for s in run-zakura.sh run-s-nomp.sh s-nomp-entrypoint.sh; do printf 'from-store\n' > "${SRC}/scripts/${s}"; done
printf 'from-env\n' > "${DIRECT}/portal/server.py"
for s in run-zakura.sh run-s-nomp.sh s-nomp-entrypoint.sh; do printf 'from-env\n' > "${DIRECT}/scripts/${s}"; done
UMBREL_ROOT="${STORE_ROOT}" APP_DATA_DIR="${APP_STALE}" sh "${ROOT}/${APP}/hooks/pre-start"
grep -q from-store "${APP_STALE}/portal/server.py"
test ! -f "${APP_STALE}/portal/index.html"
grep -q from-store "${APP_STALE}/scripts/run-s-nomp.sh"
grep -q saved-address "${APP_STALE}/data/payout-address"
grep -q pruned "${APP_STALE}/data/storage-mode"
grep -q chain "${APP_STALE}/data/zakura/state"
SCRIPT_APP_REPO_DIR="${DIRECT}" UMBREL_ROOT="${STORE_ROOT}" APP_DATA_DIR="${APP_STALE}" sh "${ROOT}/${APP}/hooks/pre-start"
grep -q from-env "${APP_STALE}/portal/server.py"
printf 'still-old\n' > "${APP_STALE}/portal/index.html"
SCRIPT_APP_REPO_DIR="" UMBREL_ROOT="${STORE_ROOT}/missing" APP_DATA_DIR="${APP_STALE}" sh "${ROOT}/${APP}/hooks/pre-start"
grep -q still-old "${APP_STALE}/portal/index.html"
grep -q saved-address "${APP_STALE}/data/payout-address"
grep -q pruned "${APP_STALE}/data/storage-mode"
# Multiple store checkouts: prefer matching installed version, else newest version.
MULTI_ROOT="$(mktemp -d)"
mkdir -p \
  "${MULTI_ROOT}/app-stores/a-newer/${APP}/portal" \
  "${MULTI_ROOT}/app-stores/a-newer/${APP}/scripts" \
  "${MULTI_ROOT}/app-stores/z-stale/${APP}/portal" \
  "${MULTI_ROOT}/app-stores/z-stale/${APP}/scripts"
printf 'version: "0.2.0"\n' > "${MULTI_ROOT}/app-stores/a-newer/${APP}/umbrel-app.yml"
printf 'from-newer\n' > "${MULTI_ROOT}/app-stores/a-newer/${APP}/portal/server.py"
for s in run-zakura.sh run-s-nomp.sh s-nomp-entrypoint.sh; do printf 'from-newer\n' > "${MULTI_ROOT}/app-stores/a-newer/${APP}/scripts/${s}"; done
printf 'version: "0.1.0"\n' > "${MULTI_ROOT}/app-stores/z-stale/${APP}/umbrel-app.yml"
printf 'from-stale\n' > "${MULTI_ROOT}/app-stores/z-stale/${APP}/portal/server.py"
for s in run-zakura.sh run-s-nomp.sh s-nomp-entrypoint.sh; do printf 'from-stale\n' > "${MULTI_ROOT}/app-stores/z-stale/${APP}/scripts/${s}"; done
rm -f "${APP_STALE}/umbrel-app.yml"
SCRIPT_APP_REPO_DIR="" UMBREL_ROOT="${MULTI_ROOT}" APP_DATA_DIR="${APP_STALE}" sh "${ROOT}/${APP}/hooks/pre-start"
grep -q from-newer "${APP_STALE}/portal/server.py"
printf 'version: "0.1.0"\n' > "${APP_STALE}/umbrel-app.yml"
SCRIPT_APP_REPO_DIR="" UMBREL_ROOT="${MULTI_ROOT}" APP_DATA_DIR="${APP_STALE}" sh "${ROOT}/${APP}/hooks/pre-start"
grep -q from-stale "${APP_STALE}/portal/server.py"
rm -rf "${STORE_ROOT}" "${APP_STALE}" "${DIRECT}" "${MULTI_ROOT}"
echo "pre-start: ok"

echo "All package checks passed. Nothing here installs or tests the app on an Umbrel."
