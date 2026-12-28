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

The `Sync API reference` workflow (`.github/workflows/sync-reference.yml`) runs hourly on `main`. It checks out only the contract from Omni main, moves the file outside the docs tree and removes the private checkout. It checks the public copy before opening or refreshing a PR for changed output. It never publishes the input or diagnostic excerpts. To enable it on GitHub:

1. In `omni-docs` create the `reference-sync` environment. Under deployment branches and tags, allow only the branch `main`.
2. Add a dedicated read-only deploy key to `sendblue-api/omni`. Store its private half only as the `OMNI_READ_SSH_KEY` environment secret in `reference-sync`. The deploy key can read that repository. The workflow limits checkout to `contracts/native/openapi.yaml` and disables credential persistence for this step.
3. In **Settings → Actions → General**, enable **Allow GitHub Actions to create and approve pull requests**.

To refresh only branded RCS while other channels are on older snapshots, add `--rcs-only` to the build and check commands. This updates the RCS paths, schemas and pagination parameter from the same contract and retains the other published operations.

The generator uses Sendblue in public prose, removes fixed monetary examples and describes carrier and callback details without naming suppliers. Keep the original schema fields and callback wire format. Sidebar labels and placement belong in `scripts/reference_navigation.yaml`. The generator applies these labels with `x-mint.metadata.sidebarTitle` and updates only the API reference tab's groups in `docs.json`. Check redirects when public summaries or tags change. Run `python3 -m unittest discover -s scripts` to test the sync and privacy rules.

The catalog places every live endpoint and the outbound webhook. When Omni adds an endpoint the catalog doesn't list yet, the sync still runs: the endpoint is published under **Other → Uncategorized**, titled from its contract summary, and the sync pull request names it so it can be placed deliberately. `scripts/check_reference.py` prints a warning for each one until it is placed. Retired endpoints disappear along with any empty groups. Duplicate placements still fail the sync. Run the generator after editing the catalog, and commit both `api-reference/openapi.yaml` and `docs.json`. The checker verifies exhaustive navigation and detects stale labels; do not edit generated groups by hand.

The Wallet Passes endpoints come from this same native contract. The guides and API reference use the Omni production host. Sample icons for the iPhone quickstart live in `examples/`.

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
- Call the voice markup XML call instructions. Keep required field names such as `twiml` unchanged. Do not publish carrier identities or fixed monetary amounts in guides or generated examples.
- Internal progress trackers do not belong in this repository.

## Guide organization

`quickstart/setup.mdx` is the first-request path. WhatsApp has an overview, a connection walkthrough, and a template/reply messaging walkthrough. iMessage starts with `p2p-imessage.mdx` and `imessage-messaging.mdx`; focused guides under `imessage/` cover attachments, groups, interactions, delivery/billing, and limits/errors. Keep the compatibility anchors on `imessage-messaging.mdx` so older section links still reach the new guides.

When the API contract changes, review the task guides as well as regenerating the reference. Required-header lists and endpoint counts belong to the generated reference, not a duplicated exhaustive list in a guide. Check new request examples against the current OpenAPI schemas and the owning behavior documentation before publishing.
