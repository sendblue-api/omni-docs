"""Apply the curated sidebar without changing API schemas or existing URLs."""
from collections import Counter
from pathlib import Path

import yaml

CATALOG = Path(__file__).with_suffix(".yaml")
METHODS = ("get", "post", "put", "patch", "delete")


def operations(spec):
    result = {
        f"{method.upper()} {path}": operation
        for path, item in spec["paths"].items()
        for method, operation in item.items()
        if method in METHODS
    }
    for name, item in spec.get("webhooks", {}).items():
        result[f"WEBHOOK {name}"] = item["post"]
    return result


def build_navigation(spec, catalog=None):
    """Validate exhaustive placement, apply short labels, return nested groups."""
    if catalog is None:
        catalog = yaml.safe_load(CATALOG.read_text())
    available = operations(spec)
    entries = [entry for section in catalog for group in section["groups"]
               for entry in group["endpoints"]]
    counts = Counter(entry["endpoint"] for entry in entries)
    duplicates = sorted(key for key, count in counts.items() if count != 1)
    missing = sorted(available.keys() - counts.keys())
    unknown = sorted(counts.keys() - available.keys())
    if duplicates or missing or unknown:
        raise ValueError(
            f"Update {CATALOG.name}: duplicate={duplicates}, "
            f"missing={missing}, unknown={unknown}"
        )
    navigation = []
    for section in catalog:
        groups = []
        for group in section["groups"]:
            if not group["endpoints"]:
                raise ValueError(f"Empty navigation group: {group['group']}")
            pages = []
            for entry in group["endpoints"]:
                title = entry["title"]
                if not title or len(title) > 40:
                    raise ValueError(f"Use a short sidebar title: {entry['endpoint']}")
                available[entry["endpoint"]].setdefault("x-mint", {}).setdefault(
                    "metadata", {}
                )["sidebarTitle"] = title
                pages.append(entry["endpoint"])
            groups.append({"group": group["group"], "expanded": False, "pages": pages})
        navigation.append({"group": section["group"], "pages": groups})
    return navigation
