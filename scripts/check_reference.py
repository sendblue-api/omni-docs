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
from build_reference import rcs_examples
from reference_navigation import build_navigation, operations, uncatalogued
import check_wallet_docs

ROOT = pathlib.Path(__file__).resolve().parent.parent
errors = []
spec = (ROOT / "api-reference" / "openapi.yaml").read_text()
for marker in ("x-status", "x-auth", "x-permission"):
    if marker in spec:
        errors.append(f"api-reference/openapi.yaml contains {marker}: regenerate it with scripts/build_reference.py")
# Prevent hex AC/SK placeholder SIDs from triggering GitHub Push Protection.
SID_PATTERN = re.compile(r"\b(?:AC|SK)[0-9a-fA-F]{32}\b")
PRIVATE_COPY = re.compile(
    r"\b(?:telnyx|twilio|t-mobile|at&(?:amp;)?t|verizon|u\.?s\.? cellular|the campaign registry|"
    r"stripe|sinch|vonage|plivo|messagebird|commas)\b|"
    r"\$\s*\d|\bUSD\s+\d|\b\d+(?:\.\d+)?\s+(?:US )?(?:dollars?|cents?|USD)\b|"
    r"""\b(?:amount|amount_micro_usd|price_micro_usd|expected_price_micro_usd|price|unit_price)["']?\s*:\s*["']?\d""",
    re.I,
)
for path in [ROOT / "docs.json", *sorted((ROOT / "api-reference").rglob("*.yaml")), *sorted(ROOT.rglob("*.mdx"))]:
    text = path.read_text()
    if SID_PATTERN.search(text):
        errors.append(f"{path.relative_to(ROOT)} contains a 32-hex AC/SK placeholder SID; use non-hex x placeholders")
    # Shell positional arguments in code samples are not prices.
    text = re.sub(r'(?<=[@-])\$\d(?=[;"])', '', text)
    if PRIVATE_COPY.search(text):
        errors.append(f"{path.relative_to(ROOT)} includes a provider name or fixed monetary amount")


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
rcs_send = parsed["paths"]["/rcs/messages"]["post"]["requestBody"]["content"]["application/json"]
if rcs_send.get("examples") != rcs_examples():
    errors.append("RCS guide and reference examples differ. Regenerate the reference.")
if parsed.get("servers") != [{"url": "https://omni-api.sendblue.com", "description": "Production"}]:
    errors.append("Public API examples must use the Omni production origin")
available = operations(parsed)
api_tab = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "API reference")
try:
    check_wallet_docs.check()
    check_wallet_docs.bookmark_map()
except ValueError as error:
    errors.append(str(error))

placed = []
for page in pages(config["navigation"]):
    if page in available:
        placed.append(page)
        continue
    if not (ROOT / f"{page}.mdx").exists():
        errors.append(f"docs.json names a page with no file: {page}")
counts = Counter(placed)
for endpoint in available:
    if counts[endpoint] != 1:
        errors.append(f"Navigation must include {endpoint} exactly once (found {counts[endpoint]})")
try:
    labeled = copy.deepcopy(parsed)
    expected = build_navigation(labeled)
    if api_tab["groups"] != expected or labeled != parsed:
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
