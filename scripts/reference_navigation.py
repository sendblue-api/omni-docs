"""Apply the curated sidebar without changing API schemas or existing URLs."""
from collections import Counter
from pathlib import Path

import yaml

CATALOG = Path(__file__).with_suffix(".yaml")
METHODS = ("get", "post", "put", "patch", "delete")
# Where a live operation goes until someone places it in the catalog.
UNPLACED_SECTION = "Other"
UNPLACED_GROUP = "Uncategorized"
TITLE_LIMIT = 40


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


def _placed(catalog):
    return Counter(entry["endpoint"] for section in catalog for group in section["groups"]
                   for entry in group["endpoints"])


def uncatalogued(spec, catalog=None):
    """Live operations the catalog does not place yet, sorted."""
    if catalog is None:
        catalog = yaml.safe_load(CATALOG.read_text())
    return sorted(operations(spec).keys() - _placed(catalog).keys())


def fallback_title(endpoint, operation):
    """A sidebar title for an operation nobody has named: its contract summary, shortened."""
    title = " ".join(str(operation.get("summary") or "").split()).rstrip(".") or endpoint
    if len(title) > TITLE_LIMIT:
        title = title[:TITLE_LIMIT - 1].rstrip() + "…"
    return title


def build_navigation(spec, catalog=None):
    """Apply the catalog's placement and short labels, and return nested groups.

    A live operation missing from the catalog does not stop the build: a new Omni
    endpoint used to fail every sync until someone listed it, and the reference
    went stale meanwhile. It is published in a last group instead, titled from
    its contract summary, until it is placed. A catalog that lists an operation
    twice, or one that no longer exists, is still an error.
    """
    if catalog is None:
        catalog = yaml.safe_load(CATALOG.read_text())
    available = operations(spec)
    # Keep a pending section out until its spec arrives. Once any endpoint
    # exists, the same strict placement checks apply to the whole section.
    catalog = [section for section in catalog
               if not section.get("pending") or available.keys() & _placed([section]).keys()]
    counts = _placed(catalog)
    duplicates = sorted(key for key, count in counts.items() if count != 1)
    missing = sorted(available.keys() - counts.keys())
    unknown = sorted(counts.keys() - available.keys())
    if duplicates or unknown:
        raise ValueError(
            f"Update {CATALOG.name}: duplicate={duplicates}, unknown={unknown}"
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
                if not title or len(title) > TITLE_LIMIT:
                    raise ValueError(f"Use a short sidebar title: {entry['endpoint']}")
                available[entry["endpoint"]].setdefault("x-mint", {}).setdefault(
                    "metadata", {}
                )["sidebarTitle"] = title
                pages.append(entry["endpoint"])
            groups.append({"group": group["group"], "expanded": False, "pages": pages})
        navigation.append({"group": section["group"], "pages": groups})
    if missing:
        for endpoint in missing:
            available[endpoint].setdefault("x-mint", {}).setdefault("metadata", {})[
                "sidebarTitle"
            ] = fallback_title(endpoint, available[endpoint])
        navigation.append({
            "group": UNPLACED_SECTION,
            "pages": [{"group": UNPLACED_GROUP, "expanded": False, "pages": missing}],
        })
    return navigation
