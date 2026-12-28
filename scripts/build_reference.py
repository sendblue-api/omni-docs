#!/usr/bin/env python3
"""Regenerate api-reference/openapi.yaml from Omni's contract.

The contract (contracts/native/openapi.yaml in sendblue-api/omni) describes the
whole target API and marks each operation with x-status. This script keeps what
a customer can call today:

- operations whose x-status is "live" (everything else is dropped);
- schema members that are not marked x-status: planned;
- only the schemas, parameters, headers and responses still referenced.

It also replaces the contract's internal preamble with a customer one, keeps
only the production server, and turns x-permission / x-auth into a line of each
operation's description.

Where the contract comes from, first match wins:
  --contract PATH          a file
  --omni-repo DIR          a checkout; reads <ref>:contracts/native/openapi.yaml
  (neither)                GitHub, through `gh api` (needs access to the repo)

Usage:
  python3 scripts/build_reference.py --omni-repo ../omni          # write
  python3 scripts/build_reference.py --omni-repo ../omni --check  # exit 1 if stale
"""
import argparse
import copy
import json
import pathlib
import re
import subprocess
import sys

import yaml

from public_copy import monetary_field, unsafe_example, validate_public
from reference_navigation import build_navigation, uncatalogued

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "api-reference" / "openapi.yaml"
CONTRACT = "contracts/native/openapi.yaml"
REPO = "sendblue-api/omni"
METHODS = ("get", "post", "put", "patch", "delete")
CREDENTIALS = {
    "api_key": "an API key",
    "account_token": "the account token",
    "person": "a signed-in person",
    "admin": "a signed-in administrator",
}
DESCRIPTION = """\
The Sendblue API covers messages, numbers, calls, recordings, media, 10DLC
registration, [RCS business messaging](/rcs), billing and webhooks.

Operations on this page are live unless their description says otherwise,
and each description explains any account, pricing, or rollout requirements.
Requests and responses are JSON with `snake_case` names, at the root of the
host with no version prefix. See the guides for [authentication](/authentication), [idempotency](/idempotency),
[errors](/errors), [pagination](/pagination) and [webhooks](/webhooks).
"""


# The contract explains unavailable members in its own vocabulary; say it plainly.
MARKER = re.compile(r"\b(is|are) marked `x-status: planned`\s+in `\w+`")
# GitHub Push Protection flags AC/SK + 32 hex chars as credentials in public repos.
PLACEHOLDER_SID = re.compile(r"\b(AC|SK)[0-9a-fA-F]{32}\b")


def sanitize_sids(node, seen=None):
    if seen is None:
        seen = {"AC": {}, "SK": {}}

    def _replace(match):
        prefix = match.group(1)
        raw = match.group(0)
        table = seen[prefix]
        if raw not in table:
            table[raw] = f"{prefix}{'x' * 30}{len(table) + 1:02d}"
        return table[raw]

    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str):
                node[k] = PLACEHOLDER_SID.sub(_replace, v)
            else:
                sanitize_sids(v, seen)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, str):
                node[i] = PLACEHOLDER_SID.sub(_replace, v)
            else:
                sanitize_sids(v, seen)


def neutral_markup(prose):
    """Use XML for call instructions and replies.

    Field names such as `twiml` are inline code and stay as they are.
    """
    prose = re.sub(r"\b([Aa]) TwiML (?=`<)", r"\1n ", prose)  # a TwiML `<Enqueue>` -> an `<Enqueue>`
    prose = re.sub(r"\bTwiML (?=`<)", "", prose)
    prose = re.sub(r"\bin TwiML\b", "in call instructions", prose)
    prose = re.sub(r"\bTwiML(?=\s+(?:and\s+status\s+)?requests?\b)", "instruction", prose)
    prose = re.sub(r"\b([Aa]) TwiML\b", r"\1n XML", prose)
    return re.sub(r"\bTwiML\b", "XML", prose)


def brand_prose(text):
    """Use the public brand in prose, preserving inline code and URLs."""
    parts = re.split(r"(`[^`]*`|https?://[^\s)]+)", neutral_markup(text))
    for i in range(0, len(parts), 2):
        prose = parts[i].replace("Sendblue Omni", "Sendblue")
        prose = re.sub(r"\ban Omni\b", "a Sendblue", prose)
        prose = re.sub(r"\bAn Omni\b", "A Sendblue", prose)
        parts[i] = re.sub(r"\bOmni\b", "Sendblue", prose)
    return "".join(parts)


def public_description(text):
    """Keep the wire format intact while describing callbacks and eligibility generically."""
    replacements = {
        "Words and phrases the speech is likely to hold, separated by commas.": "A comma-separated list of words and phrases likely to appear in the speech.",
        "Twilio's parameter names": "the same parameter names",
        "Twilio's form": "the standard form",
        "Twilio-style status callback": "form-encoded status callback",
        "A zero monthly price means Sendblue covers the recurring fee.\n": "",
        " Zero for a linked portal registration.": "",
        "WhatsApp's `FB.login`": "the authorization window",
        "`FB.login`": "the authorization window",
        "Agora media": "media",
        "Agora SDK": "media SDK",
        "checks Agora": "checks the media channel",
        "An Agora error": "A media service error",
        "Agora MP4": "MP4",
        "Agora tokens": "media tokens",
        "Twilio-style form": "form",
        "Twilio-compatible one": "compatibility API",
        "`X-Twilio-Signature`": "the callback signature header",
        "I-Twilio-Idempotency-Token": "the callback idempotency header",
        "The Campaign Registry's standard use cases": "Standard campaign use cases",
        "a qualifying T-Mobile or U.S. Cellular": "a qualifying network",
        "with the callback signature header using the account token": "using the account token",
        "Millionths of a US dollar. 1 USD is 1000000.": "Millionths of a US dollar.",
    }
    text = re.sub(r"\bMeta\b", "WhatsApp", text)
    for source, public in replacements.items():
        text = text.replace(source, public)
    text = re.sub(r"The default range is \$[\d,.]+\s+to\s+\$[\d,.]+\.\s*", "", text)
    text = re.sub(r"The carrier does not accept T-Mobile or AT&T\s+numbers as test devices\.",
                  "Some mobile networks do not support test invitations.", text)
    return re.sub(r"USD from \$[\d,.]+ to \$[\d,.]+ in whole cents", "USD in whole cents within the account's checkout range", text)


def neutral_schemas(schemas):
    # Preserve the wire properties without enumerating implementation choices.
    fields = schemas.get("CallTranscriptionStart", {}).get("properties", {})
    descriptions = {
        "transcription_engine": "Omit for automatic selection.",
        "speech_model": "Supported models depend on the transcription engine.",
        "profanity_filter": "Mask profanity on supported single-track sessions. Set to false for both tracks.",
        "enable_automatic_punctuation": "Add punctuation when supported by the selected engine.",
    }
    for name, description in descriptions.items():
        if name in fields:
            fields[name].pop("enum", None)
            fields[name]["description"] = description
    provider = schemas.get("FacetimeMediaSession", {}).get("properties", {}).get("provider")
    if provider:
        provider.pop("enum", None)
        provider["description"] = "Media service identifier."


def reword(node):
    if isinstance(node, dict):
        # Never substitute a made-up quote in a typed example. Drop the example,
        # leaving the field, its type, validation and required status intact.
        for name, schema in (node.get("properties") or {}).items():
            if isinstance(schema, dict) and monetary_field(name, schema):
                schema.pop("example", None)
                schema.pop("examples", None)
        examples = node.get("examples")
        if isinstance(examples, dict):
            node["examples"] = {name: ex for name, ex in examples.items() if not unsafe_example(ex)}
            if not node["examples"]:
                del node["examples"]
        elif unsafe_example(examples):
            del node["examples"]
        if unsafe_example(node.get("example")):
            del node["example"]
        for k, v in node.items():
            if k in ("description", "summary") and isinstance(v, str):
                node[k] = public_description(brand_prose(MARKER.sub(r"\1 not available yet", v)))
            else:
                reword(v)
    elif isinstance(node, list):
        for v in node:
            reword(v)


SECURITY = {
    "person": "A person's session: `Authorization: Bearer <ID token>`, the ID token the Sendblue "
              "sign-in issues. The person acts in their company's root account with the role of their seat.",
    "bearer": "`Authorization: Bearer <credential id>.<secret>`: an API key ID (`SK…`) with the key's "
              "secret, or an account ID (`AC…`) with the account's token. An existing Sendblue API key "
              "is accepted in the same form.",
    "legacyKeyId": "The ID of an existing Sendblue API key (or of an `SK…` key or `AC…` account), sent "
                   "together with `sb-api-secret-key`.",
    "legacyKeySecret": "The credential's secret, sent together with `sb-api-key-id`.",
}


class Dumper(yaml.SafeDumper):
    pass


def _text(dumper, value):
    if "\n" in value:
        lines = [line.rstrip() for line in value.split("\n")]
        return dumper.represent_scalar("tag:yaml.org,2002:str", "\n".join(lines), style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", value)


Dumper.add_representer(str, _text)


def load_contract(args):
    if args.contract:
        return pathlib.Path(args.contract).read_text(), "file"
    if args.omni_repo:
        git = ["git", "-C", args.omni_repo]
        text = subprocess.check_output(git + ["show", f"{args.ref}:{CONTRACT}"], text=True)
        sha = subprocess.check_output(git + ["rev-parse", args.ref], text=True).strip()
        return text, sha
    ref = args.ref.removeprefix("origin/")
    sha = subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/commits/{ref}", "--jq", ".sha"], text=True).strip()
    text = subprocess.check_output(
        ["gh", "api", "-H", "Accept: application/vnd.github.raw",
         f"repos/{REPO}/contents/{CONTRACT}?ref={sha}"], text=True)
    return text, sha


def strip_planned(node):
    """Remove members marked x-status: planned, and every x-status marker."""
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            gone = [k for k, v in props.items() if isinstance(v, dict) and v.get("x-status") == "planned"]
            for k in gone:
                del props[k]
            if gone and isinstance(node.get("required"), list):
                node["required"] = [r for r in node["required"] if r not in gone]
        node.pop("x-status", None)
        for v in node.values():
            strip_planned(v)
    elif isinstance(node, list):
        for v in node:
            strip_planned(v)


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


class ContractLoader(yaml.SafeLoader):
    """OpenAPI uses YAML 1.2. Off and on are strings, unlike PyYAML's 1.1 defaults."""


def contract_bool(loader, node):
    value = loader.construct_scalar(node)
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


ContractLoader.add_constructor("tag:yaml.org,2002:bool", contract_bool)


def build(text):
    spec = yaml.load(text, Loader=ContractLoader)
    out = copy.deepcopy(spec)
    live = 0
    for path, item in list(out["paths"].items()):
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            if op.get("x-status") != "live":
                del item[method]
                continue
            live += 1
            notes = []
            if op.get("x-permission"):
                notes.append(f"Required permission: `{op.pop('x-permission')}`.")
            who = [CREDENTIALS[a] for a in op.pop("x-auth", []) if a in CREDENTIALS]
            if who:
                notes.append("Accepted credentials: " + ", ".join(who) + ".")
            if notes:
                op["description"] = ((op.get("description") or "").rstrip() + "\n\n" + " ".join(notes)).strip() + "\n"
        if not any(m in item for m in METHODS):
            del out["paths"][path]
    for item in (out.get("webhooks") or {}).values():
        for op in item.values():
            if isinstance(op, dict):
                op.pop("x-auth", None)
                op.pop("x-permission", None)
    strip_planned(out)
    neutral_schemas(out.get("components", {}).get("schemas", {}))
    reword(out)
    sanitize_sids(out)
    for name, scheme in out.get("components", {}).get("securitySchemes", {}).items():
        if name in SECURITY:
            scheme["description"] = SECURITY[name]

    # Keep only the components that the remaining operations reach.
    keep, frontier = set(), set()
    refs(out["paths"], frontier)
    refs(out.get("webhooks", {}), frontier)
    components = out.get("components", {})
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

    used_tags = {t for item in out["paths"].values() for m in METHODS if m in item for t in item[m].get("tags", [])}
    out["tags"] = [t for t in out.get("tags", []) if t["name"] in used_tags]
    # The shared contract also describes the compatibility host. The public
    # Wallet Passes reference documents only the Omni management API.
    for tag in out["tags"]:
        if tag["name"] == "Wallet Passes" and tag.get("description"):
            tag["description"] = re.sub(
                r" The historical Wallet hosts\s+`[^`]+` and `[^`]+` keep their\s+existing API and holder links\.",
                "", tag["description"])
    # The runtime contract uses a relative host root. Public docs need the
    # actual API origin, not the docs host, for request examples and Try it.
    out["servers"] = [{"url": "https://omni-api.sendblue.com", "description": "Production"}]
    out["info"]["title"] = "Sendblue Omni API"
    out["info"]["description"] = DESCRIPTION
    return out, live, sum(1 for i in spec["paths"].values() for m in METHODS if m in i)


def rcs_examples():
    """Use the same requests in the guide and in the API explorer."""
    overview = (ROOT / "rcs.mdx").read_text()
    guide = (ROOT / "quickstart/rcs-cards.mdx").read_text()
    text, card, carousel = [json.loads(body) for body in re.findall(r"-d '(\{.*?\})'", overview + guide, re.S)]
    return {
        "text": {"summary": "Text", "value": text},
        "card": {"summary": "Rich card", "value": card},
        "carousel": {"summary": "Carousel", "value": carousel},
    }


def refresh_rcs(live):
    """Refresh only branded RCS, leaving other channels on their published contract."""
    published = yaml.safe_load(OUT.read_text())
    published["info"]["description"] = live["info"]["description"]
    for path in list(published["paths"]):
        if path.startswith("/rcs/") and path not in live["paths"]:
            del published["paths"][path]
    for path, item in live["paths"].items():
        if path.startswith("/rcs/"):
            published["paths"][path] = item
    for name, schema in live["components"]["schemas"].items():
        if name.startswith("Rcs") or name == "ConnectedRcsAgentList":
            published["components"]["schemas"][name] = schema
    published["components"]["parameters"]["Limit20"] = live["components"]["parameters"]["Limit20"]
    reword(published)
    return published


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--contract")
    p.add_argument("--rcs-only", action="store_true",
                   help="refresh branded RCS without changing other published operations")
    p.add_argument("--omni-repo")
    p.add_argument("--ref", default="origin/main")
    p.add_argument("--check", action="store_true", help="do not write; exit 1 if the committed file is stale")
    p.add_argument("--report-unplaced", metavar="FILE",
                   help="write the live operations missing from the navigation catalog, one per line")
    args = p.parse_args()
    text, source = load_contract(args)
    out, live, total = build(text)
    if args.rcs_only:
        out = refresh_rcs(out)
        live = sum(m in item for item in out["paths"].values() for m in METHODS)
    send = out["paths"]["/rcs/messages"]["post"]
    send["description"] += "\nSee [rich cards, carousels and quick replies](/quickstart/rcs-cards).\n"
    send["requestBody"]["content"]["application/json"]["examples"] = rcs_examples()
    unplaced = uncatalogued(out)
    groups = build_navigation(out)
    config_path = ROOT / "docs.json"
    config = json.loads(config_path.read_text())
    api_tab = next(tab for tab in config["navigation"]["tabs"] if tab["tab"] == "API reference")
    api_tab.pop("pages", None)
    api_tab["groups"] = groups
    validate_public(out, config)
    if args.report_unplaced:
        pathlib.Path(args.report_unplaced).write_text("".join(f"{endpoint}\n" for endpoint in unplaced))
    for endpoint in unplaced:
        print(f"not in reference_navigation.yaml, published under Uncategorized: {endpoint}", file=sys.stderr)
    rendered_config = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
    header = ("# GENERATED by scripts/build_reference.py. Do not edit by hand.\n"
              f"# Source: {REPO} {CONTRACT} ({live} live operations of {total}).\n")
    if args.rcs_only:
        header = header.splitlines()[0] + f"\n# Source: {REPO} {CONTRACT} ({live} published operations).\n"
    rendered = header + yaml.dump(out, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=100)
    if args.check:
        if not OUT.exists() or OUT.read_text() != rendered:
            print(f"stale: {OUT.relative_to(ROOT)} differs from the contract at {source}", file=sys.stderr)
            return 1
        if config_path.read_text() != rendered_config:
            print("stale: docs.json API navigation differs from the catalog", file=sys.stderr)
            return 1
        print(f"up to date: {live} live operations (contract at {source})")
        return 0
    OUT.write_text(rendered)
    config_path.write_text(rendered_config)
    print(f"wrote {OUT.relative_to(ROOT)}: {live} live operations of {total} (contract at {source})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
