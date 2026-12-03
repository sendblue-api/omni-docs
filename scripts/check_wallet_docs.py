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
FROZEN_REFERENCE_SHA256 = "10d5da1c1a6a7ba8eeca7061f9d5ccac17f95fbecc18812bd25623484cd505f3"
OLD_HEADINGS = {
    "wallet": ["use-cases", "authentication", "where-to-find-everything"],
    "quickstart/wallet-pass": ["prerequisites", "step-by-step-walkthrough", "custom-artwork", "next-steps"],
}
NATIVE_PAGES = ["wallet-passes", "quickstart/wallet-passes", "wallet-passes/reference"]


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
    if len(frozen) != 34 or len({row["href"] for row in frozen.values()}) != 34:
        raise ValueError("Expected 34 distinct historical operation bookmarks")
    return {"guide_bookmarks": links, "frozen_reference": frozen}


def check():
    old = blocks(FROZEN)
    old_bytes = "\n".join(language + "\n" + code for language, code in old).encode()
    if hashlib.sha256(old_bytes).hexdigest() != FROZEN_EXAMPLES_SHA256:
        raise ValueError("The workspace quickstart's frozen examples changed")
    if hashlib.sha256(FROZEN_REF.read_bytes()).hexdigest() != FROZEN_REFERENCE_SHA256:
        raise ValueError("The workspace reference changed from the frozen docs base")
    for language, source in old + blocks(NATIVE):
        if language == "bash":
            subprocess.run(["bash", "-n"], input=source, text=True, check=True)
        else:
            json.loads(source)
    config = json.loads((ROOT / "docs.json").read_text())
    guides = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "Guides")
    group = next(g for g in guides["groups"] if g["group"] == "Wallet Passes")
    if set(group["pages"]) != set(OLD_HEADINGS) | set(NATIVE_PAGES):
        raise ValueError("Expected native and workspace pages in the Wallet Passes catalog")
    if not re.search(r'<Card\s+title="Wallet Passes"[^>]+href="/wallet"', (ROOT / "index.mdx").read_text()):
        raise ValueError("The Wallet Passes home card must still point to /wallet")
    if not any(item["href"] == "/wallet" for group in config["footer"]["links"] for item in group["items"]):
        raise ValueError("The footer's Wallet bookmark is missing")
    print(f"Checked {len(old)} frozen example blocks, {len(blocks(NATIVE))} native shell blocks and the Wallet catalog")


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
    print(f"{len(mapping['guide_bookmarks'])} guide bookmarks and 34 frozen endpoint URLs")


if __name__ == "__main__":
    main()
