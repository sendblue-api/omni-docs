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
FROZEN_REF = ROOT / "api-reference/wallet-openapi.yaml"
FROZEN = ROOT / "quickstart/wallet-pass.mdx"
NATIVE = ROOT / "quickstart/wallet-passes.mdx"
# Read from omni-docs main at 253c77998d40c82841af0e5a135518ff7b7d9f7f.
FROZEN_EXAMPLES_SHA256 = "ee41a3641b59dbf707c4e00142e7fec84b96f3e5ef5b7fcd25509771299f98cc"
FROZEN_BOOKMARKS_SHA256 = "2844b0fb24ada67417af5d3af411887433ad7a59564b5075d352794c36daa0d9"
# Anchors on the two workspace pages that the built-docs probe checks.
OLD_HEADINGS = {
    "wallet": ["existing-wallet-customers", "use-cases", "authentication", "where-to-find-everything"],
    "quickstart/wallet-pass": ["prerequisites", "step-by-step-walkthrough", "custom-artwork", "next-steps"],
}
NATIVE_PAGES = ["wallet-passes", "quickstart/wallet-passes", "wallet-passes/reference", "wallet-passes/webhooks"]
HISTORICAL_LINKS = [
    "/docs", "/docs#appointment-reminders", "/docs#ecommerce-loyalty", "/docs#webinars",
    "/docs#customization", "/docs#notifications", "/docs#pass-previewer", "/docs#quickstart",
    "/docs#usage", "/docs.md", "/llms.txt", "/openapi.yaml", "/examples/event-ticket-icon.png",
    "/examples/event-ticket-icon@2x.png", "/examples/membership-pass.json",
]


def blocks(path):
    found = re.findall(r"(?ms)^[ \t]*```(bash|json)\s*\n(.*?)^[ \t]*```[ \t]*$", path.read_text())
    return [(language, textwrap.dedent(source)) for language, source in found]


def slug(title):
    # The tag and summary generate URLs in the repo's Mintlify configuration.
    return title.lower().translate(str.maketrans("", "", "{}(),.'/")).replace(" ", "-")


def bookmark_map():
    pages = dict(OLD_HEADINGS)
    for path in NATIVE_PAGES:
        pages[path] = [slug(title) for title in re.findall(r"^## (.+)$", (ROOT / f"{path}.mdx").read_text(), re.M)]
    links = [f"/{page}{suffix}" for page, anchors in pages.items()
             for suffix in ["", *("#" + anchor for anchor in anchors)]]
    spec = yaml.safe_load(FROZEN_REF.read_bytes())
    frozen = {}
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method in {"get", "post", "patch", "put", "delete"}:
                href = f"/api-reference/{slug(op['tags'][0])}/{slug(op['summary'])}"
                frozen[f"{method.upper()} {path}"] = {"operation_id": op["operationId"], "href": href}
    rows = sorted(f"{endpoint}\t{row['operation_id']}\t{row['href']}" for endpoint, row in frozen.items())
    if hashlib.sha256("\n".join(rows).encode()).hexdigest() != FROZEN_BOOKMARKS_SHA256:
        raise ValueError("A historical endpoint, operation ID or browser bookmark changed")
    host = "https://wallet.sendblue.com"
    historical = [host + suffix for suffix in HISTORICAL_LINKS]
    return {"guide_bookmarks": links, "frozen_reference": frozen, "historical_links": historical}


def check():
    old = blocks(FROZEN)
    old_bytes = "\n".join(language + "\n" + code for language, code in old).encode()
    if hashlib.sha256(old_bytes).hexdigest() != FROZEN_EXAMPLES_SHA256:
        raise ValueError("The workspace quickstart's frozen examples changed")
    source = (ROOT / "wallet.mdx").read_text() + "\n" + FROZEN.read_text()
    if any("https://wallet.sendblue.com" + suffix not in source for suffix in HISTORICAL_LINKS):
        raise ValueError("An original historical guide or sample link disappeared")
    native = [block for path in NATIVE_PAGES for block in blocks(ROOT / f"{path}.mdx")]
    for language, source in old + native:
        if language == "bash":
            subprocess.run(["bash", "-n"], input=source, text=True, check=True)
        else:
            json.loads(source)
    config = json.loads((ROOT / "docs.json").read_text())
    guides = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "Guides")
    group = next(g for g in guides["groups"] if g["group"] == "Wallet Passes")
    if not (set(OLD_HEADINGS) | set(NATIVE_PAGES)) <= set(group["pages"]):
        raise ValueError("Expected native and workspace pages in the Wallet Passes catalog")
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
        hrefs = mapping["guide_bookmarks"] + [row["href"] for row in mapping["frozen_reference"].values()]
        args.link_probe.write_text("---\ntitle: Wallet bookmark check\n---\n\n" +
                                   "\n".join(f"- [{href}]({href})" for href in hrefs) + "\n")
    print(f"{len(mapping['guide_bookmarks'])} guide bookmarks and {len(mapping['frozen_reference'])} frozen endpoint URLs")


if __name__ == "__main__":
    main()
