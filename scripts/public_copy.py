"""Privacy checks shared by generation and offline docs CI."""
import re

# Keep wire names and customer-facing products (for example Google Wallet).
PROVIDER = re.compile(
    r"(?<![a-z0-9])(?:telnyx|twilio|t[- ]?mobile|at&(?:amp;)?t|verizon|u\.?s\.? cellular|"
    r"(?:the )?campaign registry|stripe|sinch|vonage|plivo|messagebird|commas|agora(?:\.io)?|"
    r"deepgram|google(?!\s+wallet\b)|bandwidth\.com|openai|elevenlabs|sendgrid|mailgun|"
    r"braintree|adyen|telesign|infobip|nexmo|facebook|fb\.login)(?![a-z0-9])", re.I,
)
SUPPLIER_FIELD = re.compile(r"(?:[a-z0-9_]+_)?(?:provider|vendor|carrier|transcription_engine)", re.I)
MONEY_FIELD = r"(?:[a-z0-9_]+_)?(?:amount|price|fee|cost|balance|rate|micro_usd|usd|cents)"
MONEY = re.compile(
    r"(?:[$€£]|\b(?:USD|EUR|GBP))\s*\.?\d|\b\d+(?:\.\d+)?\s*(?:¢|(?:US )?(?:dollars?|cents?|USD|EUR|GBP)\b)|"
    rf"""\b{MONEY_FIELD}["']?\s*[:=]\s*["']?-?\.?\d""", re.I,
)


def private_copy(text):
    return bool(PROVIDER.search(text) or MONEY.search(text) or re.search(r"\bMeta\b", text))


def unsafe_example(value):
    """Inspect nested response objects as well as examples in prose."""
    if isinstance(value, dict):
        return any(((re.fullmatch(MONEY_FIELD, str(k), re.I) or SUPPLIER_FIELD.fullmatch(str(k)))
                    and v is not None)
                   or unsafe_example(v) for k, v in value.items())
    if isinstance(value, list):
        return any(map(unsafe_example, value))
    return isinstance(value, str) and private_copy(value)


def monetary_field(name, schema):
    return (re.fullmatch(MONEY_FIELD, name, re.I)
            or re.search(r"\b(?:micro_usd|USD|US dollars?|cents?)\b",
                         str(schema.get("description", "")), re.I))


def validate_public(spec, config):
    """Reject unsafe text, even if escaped or wrapped in the serialized output."""
    def check(node):
        if isinstance(node, str) and private_copy(node):
            raise ValueError("Public reference contains a provider name or fixed monetary amount")
        if isinstance(node, dict):
            for name, schema in (node.get("properties") or {}).items():
                if not isinstance(schema, dict):
                    continue
                values = [schema.get(k) for k in ("example", "examples", "default", "const")]
                values.extend(schema.get("enum", []))
                if monetary_field(name, schema) and any(re.search(r"\d", str(v)) for v in values if v is not None):
                    raise ValueError("Public reference contains a fixed monetary value")
                if SUPPLIER_FIELD.fullmatch(name) and any(v not in (None, "auto") for v in values):
                    raise ValueError("Public reference identifies a service provider")
            for key, value in node.items():
                check(key)
                check(value)
                if key in ("example", "examples") and unsafe_example(value):
                    raise ValueError("Public reference contains a private example")
        elif isinstance(node, list):
            for value in node:
                check(value)

    check(spec)
    check(config)
