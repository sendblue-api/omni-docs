#!/usr/bin/env python3
"""Checks that need no access to the Omni repository.

- api-reference/openapi.yaml carries no status markers (it is the filtered file);
- every page in docs.json exists, and no progress page is published.
"""
import json
import copy
from collections import Counter
import pathlib
import re
import sys

import yaml
from reference_navigation import build_navigation, operations, uncatalogued
import build_wallet_reference as wallet
import check_wallet_docs

ROOT = pathlib.Path(__file__).resolve().parent.parent
errors = []
spec = (ROOT / "api-reference" / "openapi.yaml").read_text()
for marker in ("x-status", "x-auth", "x-permission"):
    if marker in spec:
        errors.append(f"api-reference/openapi.yaml contains {marker}: regenerate it with scripts/build_reference.py")
# Prevent hex AC/SK placeholder SIDs from triggering GitHub Push Protection.
SID_PATTERN = re.compile(r"\b(?:AC|SK)[0-9a-fA-F]{32}\b")
for path in [ROOT / "api-reference" / "openapi.yaml", *sorted(ROOT.rglob("*.mdx"))]:
    if SID_PATTERN.search(path.read_text()):
        errors.append(f"{path.relative_to(ROOT)} contains a 32-hex AC/SK placeholder SID; use non-hex x placeholders")


def pages(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, list):
        for item in node:
            yield from pages(item)
    elif isinstance(node, dict):
        for key in ("tabs", "groups", "pages"):
            yield from pages(node.get(key, []))


config = json.loads((ROOT / "docs.json").read_text())
parsed = yaml.safe_load(spec)
if parsed.get("servers") != [{"url": "https://omni-api.sendblue.com", "description": "Production"}]:
    errors.append("Public API examples must use the Omni production origin")
available = operations(parsed)
api_tab = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "API reference")
wallet_groups = [g for g in api_tab.get("groups", []) if isinstance(g, dict) and g.get("openapi")]
omni_groups = [g for g in api_tab.get("groups", []) if g not in wallet_groups]

# The Wallet API: its own file, host and key (scripts/build_wallet_reference.py).
wallet_spec = yaml.safe_load(wallet.OUT.read_text())
wallet_available = wallet.operations(wallet_spec)
if wallet_spec.get("servers") != [{"url": wallet.HOST, "description": "Sendblue Wallet production"}]:
    errors.append("Wallet reference must use the Wallet production origin")
if list(wallet_spec.get("components", {}).get("securitySchemes", {})) != ["BearerAuth"]:
    errors.append("Wallet reference must offer only the Wallet bearer key")
for endpoint, op in wallet_available.items():
    if not endpoint.split(" ", 1)[1].startswith(wallet.PREFIX):
        errors.append(f"Wallet reference publishes a non-customer route: {endpoint}")
    if not op.get("description", "").startswith(wallet.NOTICE):
        errors.append(f"Wallet reference page lacks the Wallet host and key notice: {endpoint}")
try:
    labeled_wallet = copy.deepcopy(wallet_spec)
    if wallet_groups != [wallet.navigation(labeled_wallet)] or labeled_wallet != wallet_spec:
        errors.append("Wallet reference navigation is stale; run scripts/build_wallet_reference.py")
except ValueError as error:
    errors.append(str(error))

try:
    check_wallet_docs.check()
    check_wallet_docs.bookmark_map()
except ValueError as error:
    errors.append(str(error))

placed, wallet_placed = [], []
for page in pages([t if t is not api_tab else {"groups": omni_groups}
                   for t in config["navigation"]["tabs"]]):
    if page in available:
        placed.append(page)
        continue
    if not (ROOT / f"{page}.mdx").exists():
        errors.append(f"docs.json names a page with no file: {page}")
for page in pages({"groups": wallet_groups}):
    if page in wallet_available:
        wallet_placed.append(page)
    else:
        errors.append(f"Wallet navigation names an operation the Wallet reference lacks: {page}")
counts = Counter(placed)
for endpoint in available:
    if counts[endpoint] != 1:
        errors.append(f"Navigation must include {endpoint} exactly once (found {counts[endpoint]})")
wallet_counts = Counter(wallet_placed)
for endpoint in wallet_available:
    if wallet_counts[endpoint] != 1:
        errors.append(f"Wallet navigation must include {endpoint} exactly once (found {wallet_counts[endpoint]})")
try:
    labeled = copy.deepcopy(parsed)
    expected = build_navigation(labeled)
    if omni_groups != expected or labeled != parsed:
        errors.append("Reference labels or navigation are stale; run scripts/build_reference.py")
except ValueError as error:
    errors.append(str(error))
for internal in ("progress.mdx", "in-flight.mdx"):
    if (ROOT / internal).exists():
        errors.append(f"{internal} is an internal page and must not be in this repository")
# Not an error: the reference stays current. It is a reminder to place them.
for endpoint in uncatalogued(parsed):
    print(f"::warning::{endpoint} is not in scripts/reference_navigation.yaml; it is published under Uncategorized")
for line in errors:
    print(line, file=sys.stderr)
sys.exit(1 if errors else 0)
