# Sendblue Omni API docs

Source of [omni-docs.sendblue.com](https://omni-docs.sendblue.com), published by Mintlify from the `main` branch of this repository.

| Path | What |
| --- | --- |
| `docs.json` | Mintlify site settings, branding, and navigation |
| `*.mdx`, `quickstart/*.mdx`, `imessage/*.mdx` | Hand-written guides and quickstarts |
| `api-reference/openapi.yaml` | **Generated.** Live API reference — do not edit by hand |
| `scripts/build_reference.py` | Filters Omni's contract down to live operations |
| `scripts/reference_navigation.yaml` | Curated sections, endpoint order, and short sidebar labels |
| `scripts/check_reference.py` | Verifies the generated spec and navigation |

## Syncing the API reference

`contracts/native/openapi.yaml` in `sendblue-api/omni` is the source of truth. `scripts/build_reference.py` keeps only operations marked `x-status: live`, strips planned fields and unreferenced components, and writes `api-reference/openapi.yaml`.

```bash
pip install -r requirements.txt
python3 scripts/build_reference.py --omni-repo ../omni          # from a local checkout
python3 scripts/build_reference.py                              # from GitHub via gh
python3 scripts/build_reference.py --omni-repo ../omni --check  # exit 1 if stale
```

The `Sync API reference` workflow (`.github/workflows/sync-reference.yml`) runs hourly and opens a pull request whenever the contract changes. To enable it on GitHub:

1. Add the repository secret `OMNI_READ_TOKEN` — a fine-grained PAT with read-only **Contents** access to `sendblue-api/omni`.
2. In **Settings → Actions → General**, enable **Allow GitHub Actions to create and approve pull requests**.

The generator uses Sendblue in public description prose while preserving technical identifiers, URLs, and titles. Other reference wording comes from Omni's contract; edit `contracts/native/openapi.yaml` in Omni to change it. Sidebar labels and placement belong in `scripts/reference_navigation.yaml`. The generator applies these labels with `x-mint.metadata.sidebarTitle` and updates only the API reference tab's groups in `docs.json`. It preserves the source summaries, tags, and generated URLs.

The catalog places every live endpoint and the outbound webhook. When Omni adds an endpoint the catalog doesn't list yet, the sync still runs: the endpoint is published under **Other → Uncategorized**, titled from its contract summary, and the sync pull request names it so it can be placed deliberately. `scripts/check_reference.py` prints a warning for each one until it is placed. A catalog entry listed twice, or one for an endpoint Omni removed, still fails the sync. Run the generator after editing the catalog, and commit both `api-reference/openapi.yaml` and `docs.json`. The checker verifies exhaustive navigation and detects stale labels; do not edit generated groups by hand.

## Syncing the Wallet API reference

The **Wallet** group of the API reference documents a separate service, the Sendblue Wallet API (`https://wallet.sendblue.com/api/v1`, its own workspace API keys). Its source of truth is `apps/wallet-api/openapi.yaml` in `sendblue-api/omni`. `scripts/build_wallet_reference.py` keeps only the customer endpoints under `/api/v1` (no pass downloads, Apple Wallet web service, hosted install pages, Google Wallet handoff or internal job runner), adds the Wallet host and key notice to every operation, and writes `api-reference/wallet-openapi.yaml` and the Wallet group in `docs.json`. Sidebar groups, short titles and URL tags live in `scripts/wallet_navigation.yaml`; a Wallet endpoint missing from it fails the build, so a new endpoint gets a deliberate place.

When the Wallet OpenAPI changes, run one command and commit both files:

```bash
python3 scripts/build_wallet_reference.py --omni-repo ../omni          # from a local checkout
python3 scripts/build_wallet_reference.py                              # from GitHub via gh
python3 scripts/build_wallet_reference.py --omni-repo ../omni --check  # exit 1 if stale
```

The hourly Omni sync leaves the Wallet group alone: `scripts/build_reference.py` keeps any reference group that carries its own `openapi` file, and `scripts/check_reference.py` checks the Wallet file and its navigation separately.

## Preview and validate locally

The Mintlify CLI requires Node 20.17+ (Node 22 LTS recommended; Node 25 is not supported).

```bash
npx mint@latest dev            # preview at http://localhost:3000
npx mint@latest validate       # build & schema validation (same as CI)
npx mint@latest broken-links   # link check (same as CI)
python3 scripts/check_reference.py
```

## Writing rules

- Document only what is live. Leave out planned behaviour, or state plainly when something is not available yet.
- Base all behaviour on Omni's contract and docs. Never describe undocumented or unverified behaviour.
- Internal progress trackers do not belong in this repository.

## Guide organization

`quickstart/setup.mdx` is the first-request path. WhatsApp has an overview, a connection walkthrough, and a template/reply messaging walkthrough. iMessage starts with `p2p-imessage.mdx` and `imessage-messaging.mdx`; focused guides under `imessage/` cover attachments, groups, interactions, delivery/billing, and limits/errors. Keep the compatibility anchors on `imessage-messaging.mdx` so older section links still reach the new guides.

When the API contract changes, review the task guides as well as regenerating the reference. Required-header lists and endpoint counts belong to the generated reference, not a duplicated exhaustive list in a guide. Check new request examples against the current OpenAPI schemas and the owning behavior documentation before publishing.
