#!/usr/bin/env python3
"""Regenerate api-reference/wallet-openapi.yaml from the Wallet API's OpenAPI file.

The Wallet API is a separate service with its own host and its own API keys. Its
OpenAPI file (apps/wallet-api/openapi.yaml in sendblue-api/omni) also describes
routes customers never call: pass downloads, the Apple Wallet web service, the
hosted install pages, the Google Wallet handoff and the internal job runner. This
script keeps only the customer endpoints under /api/v1 and:

- states on every operation that it takes the Wallet host and a Wallet API key;
- keeps only the bearer scheme (described as the Wallet key) and the production server;
- applies the sidebar groups, short titles and tags in scripts/wallet_navigation.yaml;
- drops components nothing reaches;
- writes the "Wallet" group of the API reference tab in docs.json, which points
  at this file with its own `openapi` field. scripts/build_reference.py keeps
  that group when it regenerates the Omni groups.

Where the Wallet OpenAPI comes from, first match wins:
  --spec PATH              a file
  --omni-repo DIR          a checkout; reads <ref>:apps/wallet-api/openapi.yaml
  (neither)                GitHub, through `gh api` (needs access to the repo)

Usage:
  python3 scripts/build_wallet_reference.py --omni-repo ../omni          # write
  python3 scripts/build_wallet_reference.py --omni-repo ../omni --check  # exit 1 if stale
"""
import argparse
import copy
import json
import pathlib
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "api-reference" / "wallet-openapi.yaml"
OUT_PAGE = "api-reference/wallet-openapi.yaml"
CATALOG = pathlib.Path(__file__).with_name("wallet_navigation.yaml")
SOURCE = "apps/wallet-api/openapi.yaml"
REPO = "sendblue-api/omni"
METHODS = ("get", "post", "put", "patch", "delete")
PREFIX = "/api/v1/"
HOST = "https://wallet.sendblue.com"
GROUP = "Wallet"
TITLE_LIMIT = 40

NOTICE = (
    "**Wallet API.** Send this request to `https://wallet.sendblue.com/api/v1` with a Wallet "
    "workspace API key: `Authorization: Bearer <WALLET_API_KEY>`. Sendblue messaging credentials "
    "(`SK…` keys, `AC…` accounts) and `omni-api.sendblue.com` do not work here. "
    "See [Issue your first Wallet pass](/quickstart/wallet-pass)."
)
BEARER = (
    "A Wallet workspace API key, sent as `Authorization: Bearer <WALLET_API_KEY>`. Wallet keys are "
    "issued with your Wallet workspace and managed with `/api/v1/keys`. They are not Sendblue "
    "messaging credentials: `SK…` keys and `AC…` accounts are refused here, and Wallet keys are "
    "refused by `omni-api.sendblue.com`."
)
DESCRIPTION = """\
The Sendblue Wallet API: artwork, templates, passes, registrations, events,
webhooks and usage for Apple Wallet and Google Wallet passes.

Every operation here is served by `https://wallet.sendblue.com/api/v1` and
takes a Wallet workspace API key as a bearer token, not a Sendblue messaging
key. Start with [Issue your first Wallet pass](/quickstart/wallet-pass); the
[full Wallet guide](https://wallet.sendblue.com/docs) has every option and the
artwork previewer.
"""


class Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):  # write plain YAML, no anchors
        return True


def _text(dumper, value):
    if "\n" in value:
        lines = [line.rstrip() for line in value.split("\n")]
        return dumper.represent_scalar("tag:yaml.org,2002:str", "\n".join(lines), style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", value)


Dumper.add_representer(str, _text)


class Loader(yaml.SafeLoader):
    """Read a time as the text the Wallet OpenAPI writes. A parsed timestamp re-dumps as
    '2027-01-16 14:00:00-05:00', which the API rejects as not ISO 8601; kept as text, the Dumper
    quotes it, so the page shows the exact value the API accepts."""


Loader.yaml_implicit_resolvers = {
    first: [resolver for resolver in resolvers if resolver[0] != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()}


def load_spec(args):
    if args.spec:
        return pathlib.Path(args.spec).read_text(), "file"
    if args.omni_repo:
        git = ["git", "-C", args.omni_repo]
        text = subprocess.check_output(git + ["show", f"{args.ref}:{SOURCE}"], text=True)
        sha = subprocess.check_output(git + ["rev-parse", args.ref], text=True).strip()
        return text, sha
    ref = args.ref.replace("origin/", "", 1) if args.ref.startswith("origin/") else args.ref
    text = subprocess.check_output(
        ["gh", "api", "-H", "Accept: application/vnd.github.raw",
         f"repos/{REPO}/contents/{SOURCE}?ref={ref}"], text=True)
    sha = subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/commits/{ref}", "--jq", ".sha"], text=True).strip()
    return text, sha


def refs(node, found):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str) and v.startswith("#/components/"):
                found.add(tuple(v.split("/")[2:4]))
            else:
                refs(v, found)
    elif isinstance(node, list):
        for v in node:
            refs(v, found)


def operations(spec):
    return {
        f"{method.upper()} {path}": op
        for path, item in spec["paths"].items()
        for method, op in item.items()
        if method in METHODS
    }


def navigation(spec, catalog=None):
    """The Wallet group for docs.json. Sets each operation's tag and sidebar title."""
    if catalog is None:
        catalog = yaml.safe_load(CATALOG.read_text())
    available = operations(spec)
    placed = [e["endpoint"] for g in catalog for e in g["endpoints"]]
    duplicates = sorted({e for e in placed if placed.count(e) > 1})
    missing = sorted(available.keys() - set(placed))
    unknown = sorted(set(placed) - available.keys())
    if duplicates or missing or unknown:
        raise ValueError(f"Update {CATALOG.name}: duplicate={duplicates}, "
                         f"missing={missing}, unknown={unknown}")
    groups = []
    for group in catalog:
        pages = []
        for entry in group["endpoints"]:
            title = entry["title"]
            if not title or len(title) > TITLE_LIMIT:
                raise ValueError(f"Use a short sidebar title: {entry['endpoint']}")
            op = available[entry["endpoint"]]
            op["tags"] = [group["tag"]]
            op.setdefault("x-mint", {}).setdefault("metadata", {})["sidebarTitle"] = title
            pages.append(entry["endpoint"])
        groups.append({"group": group["group"], "expanded": False, "pages": pages})
    return {"group": GROUP, "openapi": OUT_PAGE, "pages": groups}


def build(text):
    spec = yaml.load(text, Loader=Loader)
    out = copy.deepcopy(spec)
    total = len(operations(spec))
    out["paths"] = {p: i for p, i in out["paths"].items() if p.startswith(PREFIX)}
    for item in out["paths"].values():
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            op["security"] = [{"BearerAuth": []}]
            body = (op.get("description") or "").strip()
            op["description"] = NOTICE + ("\n\n" + body if body else "") + "\n"
    components = out.setdefault("components", {})
    components["securitySchemes"] = {
        "BearerAuth": {"type": "http", "scheme": "bearer", "description": BEARER}}
    out["security"] = [{"BearerAuth": []}]
    keep, frontier = set(), set()
    refs(out["paths"], frontier)
    while frontier:
        ref = frontier.pop()
        if ref in keep:
            continue
        keep.add(ref)
        found = set()
        refs(components.get(ref[0], {}).get(ref[1], {}), found)
        frontier |= found - keep
    for section in ("schemas", "parameters", "headers", "responses"):
        if section in components:
            components[section] = {k: v for k, v in components[section].items() if (section, k) in keep}
    out["servers"] = [{"url": HOST, "description": "Sendblue Wallet production"}]
    out["info"]["title"] = "Sendblue Wallet API"
    out["info"]["description"] = DESCRIPTION
    group = navigation(out)
    tags = []
    for g in yaml.safe_load(CATALOG.read_text()):
        tags.append({"name": g["tag"]})
    out = {k: out[k] for k in ("openapi", "info", "servers", "security") if k in out} | \
        {"tags": tags} | {k: v for k, v in out.items() if k not in ("openapi", "info", "servers", "security", "tags")}
    return out, group, len(operations(out)), total


def apply_group(config, group):
    api_tab = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "API reference")
    groups = [g for g in api_tab.get("groups", []) if not (isinstance(g, dict) and g.get("openapi") == OUT_PAGE)]
    api_tab["groups"] = groups + [group]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--spec")
    p.add_argument("--omni-repo")
    p.add_argument("--ref", default="origin/main")
    p.add_argument("--check", action="store_true", help="do not write; exit 1 if the committed files are stale")
    args = p.parse_args()
    text, source = load_spec(args)
    out, group, kept, total = build(text)
    config_path = ROOT / "docs.json"
    config = json.loads(config_path.read_text())
    apply_group(config, group)
    rendered_config = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
    header = ("# GENERATED by scripts/build_wallet_reference.py. Do not edit by hand.\n"
              f"# Source: {REPO} {SOURCE} ({kept} customer operations of {total}).\n")
    rendered = header + yaml.dump(out, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=100)
    if args.check:
        if not OUT.exists() or OUT.read_text() != rendered:
            print(f"stale: {OUT.relative_to(ROOT)} differs from the Wallet OpenAPI at {source}", file=sys.stderr)
            return 1
        if config_path.read_text() != rendered_config:
            print("stale: docs.json Wallet navigation differs from the catalog", file=sys.stderr)
            return 1
        print(f"up to date: {kept} Wallet operations (Wallet OpenAPI at {source})")
        return 0
    OUT.write_text(rendered)
    config_path.write_text(rendered_config)
    print(f"wrote {OUT.relative_to(ROOT)}: {kept} customer operations of {total} (Wallet OpenAPI at {source})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
