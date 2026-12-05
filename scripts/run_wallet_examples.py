#!/usr/bin/env python3
"""Run the published Bash examples against isolated stock or integrated listeners.

Use disposable, scoped credentials and fixture-only provider/receiver transports.
Each listener argument is a loopback origin. curl retains the public Host and, for
HTTPS, its TLS name. CURL_CA_BUNDLE may point to the fixture CA. The transcript
includes spec hashes, operation IDs, statuses and field names. With --fixture,
it also includes the fixture's exchange IDs. Private response bytes exist only
in the temporary run directory.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import yaml
from check_wallet_docs import FROZEN, NATIVE, blocks

NATIVE_HOST = "omni-api.sendblue.com"
DOCS_HOST = "omni-docs.sendblue.com"
HOLDER_HOST = "wallet.sendblue.com"
APPLE_HOST = "sendblue-wallet-api.vercel.app"
FIXTURE_LISTENERS = {NATIVE_HOST: "native", HOLDER_HOST: "frozen_management", APPLE_HOST: "passkit",
                     DOCS_HOST: "frozen_management"}
WALLET_SPEC_SHA = "050ba1330c82c40e9e0c681c74da988724d71cfddb5c2edc4a70c2354867517c"
STATIC_FILES = {"/examples/event-ticket-icon.png", "/examples/event-ticket-icon@2x.png",
                "/examples/membership-pass.json"}
SCRIPT = Path(__file__).resolve()
DOCS_ARTWORK = {"/examples/event-ticket-icon.png", "/examples/event-ticket-icon@2x.png"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def listener(value):
    target = urlsplit(value)
    if (target.scheme not in {"http", "https"} or target.hostname != "127.0.0.1"
            or not target.port or target.path not in {"", "/"} or target.query or target.fragment
            or target.username is not None or target.password is not None):
        raise argparse.ArgumentTypeError("Use a loopback fixture origin with an explicit port")
    return value


def capture(args):
    """Capture one real HTTP exchange. Never follow a redirect or dial a public listener."""
    origins = json.loads(os.environ["DOC_EXAMPLE_ORIGINS"])
    urls = [arg for arg in args if arg.startswith(("http://", "https://"))]
    require(len(urls) == 1, "Expected one documented request URL")
    url = urlsplit(urls[0])
    # The isolated fixture serves the original sample icons on its holder listener.
    fixture_host = url.netloc
    if url.netloc == DOCS_HOST:
        require(url.path in DOCS_ARTWORK and "-o" in args, "Unexpected docs sample request")
        fixture_host = HOLDER_HOST
    require(url.scheme == "https" and fixture_host in origins, "Unexpected example host")
    target = urlsplit(listener(origins[fixture_host]))
    args = list(args)
    # Use HTTP only for a plain fixture. The original public authority stays on the wire.
    args[args.index(urls[0])] = urlunsplit(url._replace(scheme=target.scheme, netloc=fixture_host))
    calls = Path(os.environ["DOC_EXAMPLE_CALLS"])
    index = len(list(calls.glob("*.json")))
    body = calls / f"{index:03d}.body"
    profile = ["curl", "-q", "--noproxy", "*", "--max-time", "45", "--max-redirs", "0",
               "--proto", f"={target.scheme}", "--connect-to", f"::{target.hostname}:{target.port}"]
    output = None
    if "-o" in args:
        i = args.index("-o")
        output = Path(args[i + 1])
        del args[i:i + 2]
    headers = body.with_suffix(".headers")
    run = subprocess.run(profile + args + ["-D", str(headers), "-o", str(body), "-w", "%{http_code}\n%{method}\n%{content_type}"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    result = run.stdout.decode().split("\n")
    require(len(result) == 3 and result[0].isdigit(), "Fixture transport returned no HTTP result")
    # Original URL is private here (it can contain an install token). Never include it in output.
    record = {"step": os.environ["DOC_EXAMPLE_STEP"], "host": url.netloc, "path": url.path,
              "method": result[1], "status": int(result[0]), "type": result[2].split(";")[0]}
    (calls / f"{index:03d}.json").write_text(json.dumps(record))
    require(run.returncode == 0, f"Fixture request failed in {record['step']} (HTTP {record['status']})")
    data = body.read_bytes()
    if url.netloc == DOCS_HOST:
        require(data == (SCRIPT.parents[1] / url.path.lstrip("/")).read_bytes(),
                "Published sample artwork differs from the fixture")
    if output is not None:
        output.write_bytes(data)
        return b""
    return data


def bundle(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return json.loads(archive.read("pass.json"))


def holder(action):
    """Exercise protocol bytes. Visible iPhone evidence comes from the device exercise."""
    pass_file = Path("fixture-pass.json")
    if action == "install":
        link = os.environ["DOC_INSTALL_URL"]
        require(re.fullmatch(r"https://wallet\.sendblue\.com/studio-north/[A-Za-z0-9_-]{43}", link),
                "Unexpected personal install URL")
        page = capture(["-A", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile Safari/604.1", link])
        require((link + ".pkpass").encode() in page, "iPhone page lacks the signed-pass link")
        card = bundle(capture([link + ".pkpass"]))
        require(card["webServiceURL"] == f"https://{APPLE_HOST}/api/passkit", "PassKit origin changed")
        pass_file.write_text(json.dumps(card))
        listing = f"{card['webServiceURL']}/v1/devices/docs-fixture/registrations/{card['passTypeIdentifier']}"
        register = f"{listing}/{card['serialNumber']}"
        capture([register, "-H", f"Authorization: ApplePass {card['authenticationToken']}",
                 "-H", "Content-Type: application/json", "-d", json.dumps({"pushToken": "ab" * 32})])
        changes = json.loads(capture([listing]))
        require(card["serialNumber"] in changes["serialNumbers"], "PassKit did not list the registration")
        Path("fixture-tag").write_text(changes["lastUpdated"])
    else:
        original = json.loads(pass_file.read_text())
        listing = f"{original['webServiceURL']}/v1/devices/docs-fixture/registrations/{original['passTypeIdentifier']}"
        changes = json.loads(capture([listing + "?passesUpdatedSince=" + Path("fixture-tag").read_text()]))
        require(original["serialNumber"] in changes["serialNumbers"], "PassKit did not list the edited serial")
        latest = (f"{original['webServiceURL']}/v1/passes/{original['passTypeIdentifier']}/"
                  f"{original['serialNumber']}")
        card = bundle(capture([latest, "-H", f"Authorization: ApplePass {original['authenticationToken']}"]))
        require(card["serialNumber"] == original["serialNumber"], "Edit changed the installed serial")
    values = [f["value"] for fields in card["storeCard"].values() if isinstance(fields, list)
              for f in fields if f.get("key") == "points"]
    require(values == [240 if action == "install" else 315], "Signed pass contains the wrong points balance")


NATIVE_STEPS = ["key", "key-replay", "art", "template", "issue", "issue-replay", "list", "read", "edit", "usage"]
FROZEN_STEPS = ["setup", "key", "art", "template", "issue", "edit", "hook"]


def run_blocks(flow, path, names, directory, env):
    samples = [code for language, code in blocks(path) if language == "bash"]
    require(len(samples) == len(names), "Quickstart steps changed; check the executable examples")
    script = ['set -euo pipefail', 'umask 077', 'curl() { "$DOC_PYTHON" "$DOC_DRIVER" fixture-curl "$@"; }']
    bearer = '$PASS_KEY_ID.$PASS_KEY_SECRET' if flow == "native" else '$WALLET_API_KEY'
    usage = '$API/wallet-passes/usage' if flow == "native" else '$API/usage'

    def add(name, code):
        script.extend([f'export DOC_EXAMPLE_STEP={name}', code])

    for name, code in zip(names, samples, strict=True):
        if flow == "workspace" and name == "setup":
            code = code.replace("'your_wallet_workspace_api_key'", '"$WALLET_FIXTURE_KEY"')
        if flow == "workspace" and name == "issue":
            code = code.rstrip() + ' > issued.json\nPASS_ID=$(jq -er .id issued.json)\nINSTALL_URL=$(jq -er .installUrl issued.json)'
        if name in {"read", "edit"} and (name == "read" or flow == "workspace"):
            add("install", 'export DOC_INSTALL_URL="$INSTALL_URL"\n"$DOC_PYTHON" "$DOC_DRIVER" holder install')
        if name == "list":
            # Create a second item so the published cursor example runs both GETs on an empty fixture.
            add("page-fixture", 'RUN_ID="$RUN_ID-second-item" issue_pass >/dev/null')
        add(name, code)
        if name == ("key" if flow == "native" else "setup"):
            add("usage-before", f'curl "{usage}" -H "Authorization: Bearer {bearer}" >/dev/null')
        if name == "edit":
            add("fetch-edit", '"$DOC_PYTHON" "$DOC_DRIVER" holder latest')
    if flow == "native":
        add("denied", f'curl "$API/wallet-passes/signer" -H "Authorization: Bearer {bearer}" >/dev/null')
    else:
        add("list", f'curl "$API/passes?limit=1&offset=0" -H "Authorization: Bearer {bearer}" >/dev/null')
        add("usage", f'curl "{usage}" -H "Authorization: Bearer {bearer}" >/dev/null')
        add("denied", 'curl "$API/templates" -H "Authorization: Bearer nonexistent-synthetic-key" >/dev/null')
    run = subprocess.run(["bash"], input="\n".join(script), text=True, cwd=directory, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if run.returncode:
        calls = sorted((directory / "calls").glob("*.json"))
        last = json.loads(calls[-1].read_text()) if calls else {}
        raise ValueError(f"Quickstart failed. Last HTTP result: {last.get('step', 'none')} {last.get('status', '')}")


def operation(paths, call):
    # Literal paths and suffixes win over the generic /{client}/{token} holder route.
    for path in sorted(paths, key=lambda p: len(re.sub(r"\{[^}]+\}", "", p)), reverse=True):
        parts = re.split(r"(\{[^}]+\})", path)
        pattern = "".join(r"[^/]+" if part.startswith("{") else re.escape(part) for part in parts)
        op = paths[path].get(call["method"].lower())
        if op and re.fullmatch(pattern, call["path"]):
            return path, op["operationId"]
    raise ValueError(f"Selected spec lacks an operation in step {call['step']}")


def verify(directory, flow, specs):
    by_step, status = defaultdict(list), defaultdict(list)
    transcript = []
    for entry in sorted((directory / "calls").glob("*.json")):
        call = json.loads(entry.read_text())
        name = call["step"]
        status[name].append(call["status"])
        headers = {key.lower(): value.strip() for line in entry.with_suffix(".headers").read_text().splitlines()
                   if ":" in line for key, value in [line.split(":", 1)]}
        if call["host"] == NATIVE_HOST:
            require(headers.get("request-id"), f"Missing native Request-Id in {name}")
        elif call["path"].startswith("/api/v1/") and 200 <= call["status"] < 300:
            require(headers.get("cache-control") == "private, no-store" and headers.get("referrer-policy") == "no-referrer",
                    f"Historical response headers changed in {name}")
        fields = []
        if call["type"] == "application/json":
            response = json.loads(entry.with_suffix(".body").read_bytes())
            by_step[name].append(response)
            fields = sorted(response.keys())
        if call["host"] in {HOLDER_HOST, DOCS_HOST} and call["path"] in STATIC_FILES:
            path, op_id = call["path"], None
        else:
            path, op_id = operation(specs[call["host"]]["paths"], call)
        transcript.append({**call, "path": path, "operation_id": op_id, "fields": fields})

    native = flow == "native"
    expected = {"key": [201], "usage-before": [200], "art": [200, 200, 201, 201],
                "template": [201] if native else [200, 201], "issue": [201], "install": [200, 200, 201, 200],
                "edit": [200], "fetch-edit": [200, 200], "usage": [200], "denied": [403] if native else [401]}
    expected.update({"key-replay": [200], "issue-replay": [200], "page-fixture": [201],
                     "list": [200, 200], "read": [200]} if native else {"list": [200], "hook": [201]})
    require(dict(status) == expected, "Quickstart HTTP status sequence differs from the contract")
    issued, edited = by_step["issue"][0], by_step["edit"][0]
    require(issued["id"] == edited["id"] and edited["revision"] > issued["revision"], "Pass edit did not advance revision")
    variable = "rewardPoints" if native else "points"
    link = "install_url" if native else "installUrl"
    require(issued[link] == edited[link] and issued["variables"][variable] == 240 and edited["variables"][variable] == 315,
            "Issue/edit link or variable changed unexpectedly")
    require(any(c["step"] == "install" and c["type"] == "application/vnd.apple.pkpass" for c in transcript),
            "Expected the Apple pass attachment")
    before, after = by_step["usage-before"][0], by_step["usage"][0]
    price, amount = ("unit_price_micro_usd", "amount_micro_usd") if native else ("unitPriceCents", "amountCents")
    require(after["timezone"] == "UTC" and after["billing"][price] == (10000 if native else 1)
            and before["billing"][amount] == after["billing"][amount], "Historical billing projection changed")
    require(after["issued"] - before["issued"] == (2 if native else 1) and after["installed"] - before["installed"] == 1,
            "UTC usage delta differs from fixture issues and first registration")
    if native:
        key, replay = by_step["key"][0], by_step["key-replay"][0]
        require("secret" in key and "secret" not in replay and key["id"] == replay["id"], "Key replay leaked or changed the key")
        require(by_step["issue-replay"] == [issued], "Issue replay differs from the original result")
        require(by_step["read"][0]["installed_count"] == 1, "Fixture pass has no Apple registration")
        first, second = by_step["list"]
        require(first["next_cursor"] and len(first["data"]) == len(second["data"]) == 1
                and first["data"][0]["id"] != second["data"][0]["id"], "Cursor did not advance to a distinct pass")
        require(by_step["denied"][0]["error"]["code"] == "permission_denied", "Scoped key denial shape changed")
    else:
        require("key" in by_step["key"][0] and "secret" in by_step["hook"][0], "Frozen one-time fields changed")
        require(set(by_step["list"][0]) == {"data", "limit", "offset"}, "Frozen paging dialect changed")
        require(by_step["denied"][0] == {"error": "Invalid API key"}, "Frozen error dialect changed")
    return transcript


def match_fixture(path, flow, transcript):
    fixture = json.loads(path.read_text())
    require(isinstance(fixture, dict) and fixture.keys() == {"flow", "steps"}
            and fixture["flow"] == flow and isinstance(fixture["steps"], list) and fixture["steps"],
            "Expected an exchange fixture for the selected flow")
    steps = fixture["steps"]
    require(len(steps) == len(transcript),
            f"Exchange count differs from fixture (expected {len(steps)}, observed {len(transcript)})")
    matched, seen = [], set()
    for index, (step, exchange) in enumerate(zip(steps, transcript, strict=True), start=1):
        require(isinstance(step, dict), f"Invalid fixture step at position {index}")
        expected = step.copy()
        exchange_id = expected.pop("exchange_id", None)
        require(isinstance(exchange_id, str) and re.fullmatch(r"[a-z][a-z0-9_-]*(\.[a-z][a-z0-9_-]*)+", exchange_id)
                and exchange_id not in seen, f"Invalid or duplicate exchange ID at position {index}")
        observed = {"step": exchange["step"], "operation_id": exchange["operation_id"],
                    "method": exchange["method"], "path_template": exchange["path"],
                    "expected_status": exchange["status"], "listener": FIXTURE_LISTENERS[exchange["host"]]}
        require(observed == expected, f"Exchange differs from fixture at position {index}")
        seen.add(exchange_id)
        matched.append({**exchange, "exchange_id": exchange_id})
    return matched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flow", choices=["native", "workspace"])
    parser.add_argument("--wallet-listener", type=listener, required=True)
    parser.add_argument("--passkit-listener", type=listener, help="defaults to the Wallet fixture listener")
    parser.add_argument("--native-listener", type=listener)
    parser.add_argument("--wallet-spec", type=Path, required=True, help="pinned full historical apps/wallet-api/openapi.yaml")
    parser.add_argument("--native-spec", type=Path, help="slice 10's integrated contracts/native/openapi.yaml")
    parser.add_argument("--native-spec-sha256", help="signed release's native spec digest")
    parser.add_argument("--artifact", required=True, help="stock source pin or integrated serving artifact digest")
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, help="match ordered exchanges to the spec lane's flow JSON")
    parser.add_argument("--compare-workspace", type=Path, help="compare against a stock run of the same fixture")
    args = parser.parse_args()
    native = args.flow == "native"
    require(not native or (args.native_spec and args.native_spec_sha256 and args.native_listener),
            "Native examples require the integrated listener, contract and signed spec digest")
    cred = "SENDBLUE_ADMIN_CREDENTIAL" if native else "WALLET_FIXTURE_KEY"
    require(bool(os.environ.get(cred)), f"Load a disposable {cred} from the fixture")
    historical = args.wallet_spec.read_bytes()
    require(hashlib.sha256(historical).hexdigest() == WALLET_SPEC_SHA, "Historical contract differs from its source pin")
    spec = yaml.safe_load(historical)
    origins = {HOLDER_HOST: args.wallet_listener, APPLE_HOST: args.passkit_listener or args.wallet_listener}
    specs = {HOLDER_HOST: spec, APPLE_HOST: spec}
    hashes = {"workspace": WALLET_SPEC_SHA}
    if native:
        native_spec = args.native_spec.read_bytes()
        hashes["native"] = hashlib.sha256(native_spec).hexdigest()
        require(hashes["native"] == args.native_spec_sha256, "Native spec differs from the signed digest")
        specs[NATIVE_HOST] = yaml.safe_load(native_spec)
        origins[NATIVE_HOST] = args.native_listener
    document, names = (NATIVE, NATIVE_STEPS) if native else (FROZEN, FROZEN_STEPS)
    with tempfile.TemporaryDirectory(prefix="wallet-doc-examples-") as temp:
        directory = Path(temp)
        (directory / "calls").mkdir(mode=0o700)
        env = {**os.environ, "DOC_PYTHON": sys.executable, "DOC_DRIVER": str(SCRIPT),
               "DOC_EXAMPLE_CALLS": str(directory / "calls"), "DOC_EXAMPLE_ORIGINS": json.dumps(origins)}
        run_blocks(args.flow, document, names, directory, env)
        transcript = verify(directory, args.flow, specs)
    exchanges = match_fixture(args.fixture, args.flow, transcript) if args.fixture else transcript
    evidence = {"flow": args.flow, "artifact": args.artifact, "spec_sha256": hashes,
                "example_sha256": hashlib.sha256(document.read_bytes()).hexdigest(), "exchanges": exchanges}
    if args.compare_workspace:
        stock = json.loads(args.compare_workspace.read_text())
        # Match the same HTTP fields whether or not the stock run labeled its exchanges.
        stock_exchanges = [{key: value for key, value in exchange.items() if key != "exchange_id"}
                           for exchange in stock["exchanges"]]
        require(not native and stock["flow"] == args.flow and stock["spec_sha256"] == hashes
                and stock["example_sha256"] == evidence["example_sha256"] and stock_exchanges == transcript,
                "Historical documented exchange differs from stock")
    args.transcript.write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"{len(transcript)} documented fixture exchanges passed for {args.flow}; wrote {args.transcript}")


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["fixture-curl"]:
            sys.stdout.buffer.write(capture(sys.argv[2:]))
        elif sys.argv[1:2] == ["holder"]:
            holder(sys.argv[2])
        else:
            main()
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
        sys.exit(str(exc))
