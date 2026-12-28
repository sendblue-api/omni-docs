"""Regression tests for the automatic public reference build. No network access."""
import json
import pathlib
import re
import tempfile
import unittest
from unittest.mock import patch

import yaml

import build_reference as build
from public_copy import private_copy, validate_public
from reference_navigation import build_navigation, operations


class ReferenceTests(unittest.TestCase):
    def test_live_only_and_openapi_booleans(self):
        spec, live, total = build.build("""
info: {}
paths:
  /items:
    get:
      x-status: live
      parameters:
        - schema: {type: string, enum: [off, on, pending]}
          required: false
    post: {x-status: planned}
""")
        self.assertEqual((live, total), (1, 2))
        self.assertEqual(list(operations(spec)), ["GET /items"])
        param = spec["paths"]["/items"]["get"]["parameters"][0]
        self.assertIs(param["required"], False)
        self.assertEqual(param["schema"]["enum"], ["off", "on", "pending"])

    def test_replacements_drop_empty_groups_and_keep_new_operations_reachable(self):
        catalog = [{"group": "Old", "groups": [{"group": "Signup", "endpoints": [
            {"endpoint": "POST /old", "title": "Start"},
        ]}]}]
        spec = {"paths": {"/new": {"post": {"summary": "Connect"}}}}
        nav = build_navigation(spec, catalog)
        self.assertEqual(len(nav), 1)
        self.assertEqual(nav[0]["pages"][0]["pages"], ["POST /new"])
        with self.assertRaises(ValueError):
            build_navigation(spec, catalog * 2)

    def test_known_sensitive_samples_are_removed_individually(self):
        node = {
            "properties": {"expected_monthly_price_micro_usd": {"type": "integer", "example": 123}},
            "examples": {
                "safe": {"value": {"parts": 2}},
                "quote": {"value": {"items": [{"carrier_fee": "1.25"}]}},
                "unsafe": {"value": {"body": "Costs $4"}},
                "service": {"value": {"provider": "example-service"}},
            },
        }
        build.reword(node)
        self.assertEqual(list(node["examples"]), ["safe"])
        self.assertEqual(node["properties"]["expected_monthly_price_micro_usd"], {"type": "integer"})
        validate_public(node, {})

    def test_money_and_supplier_copy(self):
        for sample in ["tElNyX", "x-twilio-signature", "aGoRa", "deepgram", "AT&amp;T",
                       "USD 10", "$1,000.00", "8¢", "5 cents", "0.01 USD",
                       '"monthly_price_micro_usd": 123', 'carrier_fee: "0.001"']:
            with self.subTest(sample=sample):
                self.assertTrue(private_copy(sample))
        for sample in ["GET /prices", "Send up to 10 attachments", "Google Wallet", "Amounts in USD."]:
            self.assertFalse(private_copy(sample))

    def test_schema_defaults_and_navigation_are_checked(self):
        for field, schema in [("unit_price", {"default": "0.01"}),
                              ("provider", {"enum": ["unknown-supplier"]})]:
            with self.assertRaises(ValueError):
                validate_public({"properties": {field: schema}}, {})
        with self.assertRaises(ValueError):
            validate_public({}, {"navigation": ["Pay 7 cents"]})

    def test_failure_does_not_publish_or_log_contract_data(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            config = root / "docs.json"
            config.write_text('{"navigation":{"tabs":[{"tab":"API reference"}]}}')
            before = config.read_text()
            output = root / "openapi.yaml"
            report = root / "unplaced"
            payload = {"paths": {"/rcs/messages": {"post": {
                "description": "Private Twilio details",
                "requestBody": {"content": {"application/json": {}}},
            }}}}
            with patch.object(build, "ROOT", root), patch.object(build, "OUT", output), \
                    patch.object(build, "load_contract", return_value=("", "")), \
                    patch.object(build, "build", return_value=(payload, 1, 1)), \
                    patch.object(build, "rcs_examples", return_value={}), \
                    patch("sys.argv", ["build", "--report-unplaced", str(report)]):
                with self.assertRaises(ValueError) as error:
                    build.main()
            self.assertNotIn("Twilio", str(error.exception))
            self.assertEqual(config.read_text(), before)
            self.assertFalse(output.exists())
            self.assertFalse(report.exists())

    def test_campaign_guide_matches_live_contract(self):
        spec = yaml.safe_load(build.OUT.read_text())
        guide = (build.ROOT / "quickstart/register-10dlc.mdx").read_text()
        routes = operations(spec)
        for endpoint in re.findall(r"`((?:GET|PATCH|POST|PUT|DELETE) /[^`?]+)`", guide):
            self.assertIn(endpoint, routes)
        def parameters(endpoint):
            return {p.get("name") for p in routes[endpoint]["parameters"]}

        self.assertIn("submission_id", parameters("GET /campaigns"))
        for method in ("PATCH", "DELETE"):
            self.assertIn("Sendblue-Campaign-Decision", parameters(method + " /campaigns/{campaign_id}"))
        fields = spec["components"]["schemas"]["Campaign"]["properties"]
        for name in ("submission_unconfirmed", "correction_state", "correction_version",
                     "close_decision", "renewal_status", "deactivation"):
            self.assertIn(name, fields)
            self.assertIn(name, guide)
        self.assertIn("off", fields["renewal_status"]["enum"])
        self.assertTrue(all(isinstance(v, str) for v in fields["renewal_status"]["enum"]))
        for data in re.findall(r"-d '(\{.*?\})'", guide, re.S):
            json.loads(data)


if __name__ == "__main__":
    unittest.main()
