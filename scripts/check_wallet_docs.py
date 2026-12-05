#!/usr/bin/env python3
"""Check the customer examples and emit links for Mintlify's built-page anchor check."""
import argparse
import hashlib
import json
import re
import subprocess
import textwrap
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "scripts/fixtures/workspace-quickstart.mdx.fixture"
NATIVE = ROOT / "quickstart/wallet-passes.mdx"
# Read from omni-docs main at 253c77998d40c82841af0e5a135518ff7b7d9f7f.
FROZEN_EXAMPLES_SHA256 = "ee41a3641b59dbf707c4e00142e7fec84b96f3e5ef5b7fcd25509771299f98cc"
NATIVE_PAGES = ["wallet", "wallet-passes", "quickstart/wallet-passes", "wallet-passes/reference", "wallet-passes/webhooks"]


def blocks(path):
    found = re.findall(r"(?ms)^[ \t]*```(bash|json)\s*\n(.*?)^[ \t]*```[ \t]*$", path.read_text())
    return [(language, textwrap.dedent(source)) for language, source in found]


def slug(title):
    # The tag and summary generate URLs in the repo's Mintlify configuration.
    return title.lower().translate(str.maketrans("", "", "{}(),.'/")).replace(" ", "-")


def bookmark_map():
    links = []
    for page in NATIVE_PAGES:
        links.append(f"/{page}")
        headings = re.findall(r"^## (.+)$", (ROOT / f"{page}.mdx").read_text(), re.M)
        links.extend(f"/{page}#{slug(title)}" for title in headings)
    spec = yaml.safe_load((ROOT / "api-reference/openapi.yaml").read_bytes())
    endpoints = {}
    for path, item in spec["paths"].items():
        if path == "/wallet-passes" or path.startswith("/wallet-passes/"):
            for method, op in item.items():
                if method in {"get", "post", "patch", "put", "delete"}:
                    href = f"/api-reference/{slug(op['tags'][0])}/{slug(op['summary'])}"
                    endpoints[f"{method.upper()} {path}"] = {"operation_id": op["operationId"], "href": href}
    if not endpoints:
        raise ValueError("The native Wallet Passes reference is missing")
    return {"guide_bookmarks": links, "native_reference": endpoints}


def check():
    old = blocks(FROZEN)
    old_bytes = "\n".join(language + "\n" + code for language, code in old).encode()
    if hashlib.sha256(old_bytes).hexdigest() != FROZEN_EXAMPLES_SHA256:
        raise ValueError("The workspace quickstart's frozen examples changed")
    retired = yaml.safe_load((ROOT / "api-reference/wallet-openapi.yaml").read_bytes())
    if retired.get("paths") != {}:
        raise ValueError("The retired Wallet OpenAPI download must have no endpoints")
    # Pages outside the navigation can still appear in Mintlify search or be opened by URL.
    for page in [*ROOT.rglob("*.mdx"), *ROOT.glob("api-reference/*.yaml"), ROOT / "docs.json"]:
        if re.search(r"\b(?:wallet\.sendblue\.com|sendblue-wallet-api\.vercel\.app)\b", page.read_text(), re.I):
            raise ValueError(f"Public page references the legacy Wallet host: {page.relative_to(ROOT)}")
    native = [block for path in NATIVE_PAGES for block in blocks(ROOT / f"{path}.mdx")]
    for language, source in old + native:
        if language == "bash":
            subprocess.run(["bash", "-n"], input=source, text=True, check=True)
        else:
            json.loads(source)
    config = json.loads((ROOT / "docs.json").read_text())
    guides = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "Guides")
    group = next(g for g in guides["groups"] if g["group"] == "Wallet Passes")
    if not set(NATIVE_PAGES) <= set(group["pages"]):
        raise ValueError("Expected the native pages in the Wallet Passes catalog")
    if not re.search(r'<Card\s+title="Wallet Passes"[^>]+href="/wallet"', (ROOT / "index.mdx").read_text()):
        raise ValueError("The Wallet Passes home card must still point to /wallet")
    if not any(item["href"] == "/wallet" for group in config["footer"]["links"] for item in group["items"]):
        raise ValueError("The footer's Wallet bookmark is missing")
    print(f"Checked {len(old)} frozen example blocks, {len(native)} native example blocks and the Wallet catalog")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=Path, help="write the public route and bookmark map as JSON")
    parser.add_argument("--link-probe", type=Path, help="write an MDX page in a temporary docs copy for mint broken-links --check-anchors")
    args = parser.parse_args()
    check()
    mapping = bookmark_map()
    if args.map:
        args.map.write_text(json.dumps(mapping, indent=2) + "\n")
    if args.link_probe:
        hrefs = mapping["guide_bookmarks"] + [row["href"] for row in mapping["native_reference"].values()]
        args.link_probe.write_text("---\ntitle: Wallet bookmark check\n---\n\n" +
                                   "\n".join(f"- [{href}]({href})" for href in hrefs) + "\n")
    print(f"{len(mapping['guide_bookmarks'])} guide bookmarks and {len(mapping['native_reference'])} native endpoint URLs")


if __name__ == "__main__":
    main()
