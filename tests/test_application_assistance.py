from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch

from project.application_assistance import CONTROL_KEY, check_application_assistance
from tools import anissa_cli


def address(local):
    return local + "@" + "example.invalid"


EMAIL = address("candidate")
PROFILE = {"emailAddress": EMAIL}
POLICY = {
    "version": "fixture-v1",
    "source": "Fixture user authorization",
    "administrative_application_email": {"allowed": ["Administrative drafts"], "send_permission": False},
    "application_computer_use": {"allowed": ["Factual fields"], "final_submit_permission": False},
}


class ApplicationAssistanceTests(unittest.TestCase):
    def control(self, policy=POLICY):
        return {"canonical_application_email": EMAIL, CONTROL_KEY: json.dumps(policy)}

    def test_narrow_actions_with_matching_identities(self):
        for action in ("admin-email-text", "admin-email-draft", "factual-field", "verified-option",
                       "designated-attachment", "save-reversible-draft"):
            with self.subTest(action=action):
                result = check_application_assistance(self.control(), PROFILE, action=action, portal_email=EMAIL)
                self.assertTrue(result["ok"])
                self.assertEqual(result["policy_version"], "fixture-v1")
                self.assertNotIn(EMAIL, json.dumps(result))

    def test_prose_and_consequential_actions_always_block(self):
        for action in ("essay", "professor-pitch", "send", "invite-referee", "certify", "pay", "submit", "confirm"):
            with self.subTest(action=action):
                self.assertTrue(check_application_assistance(
                    self.control(), PROFILE, action=action, portal_email=EMAIL,
                )["blocked"])

    def test_missing_or_permissive_override_blocks(self):
        permissive = {**POLICY, "administrative_application_email": {
            "allowed": ["Send"], "send_permission": True,
        }}
        for control in ({"canonical_application_email": EMAIL}, self.control(None), self.control(permissive)):
            with self.subTest(control=control):
                self.assertTrue(check_application_assistance(control, PROFILE, action="admin-email-draft")["blocked"])

    def test_no_gmail_fallback_and_portal_requires_independent_match(self):
        for profile, portal_email in ((None, EMAIL), ({"emailAddress": address("other")}, EMAIL),
                                      (PROFILE, None), (PROFILE, address("other"))):
            with self.subTest(profile=profile, portal_email=portal_email):
                self.assertTrue(check_application_assistance(
                    self.control(), profile, action="factual-field", portal_email=portal_email,
                )["blocked"])

    def test_cli_observes_live_gate_and_returns_action_verdict(self):
        core = Mock()
        core.open_agenda.return_value.control.return_value = self.control()
        for mode, expected in (("SETUP", 1), ("LIVE", 0)):
            with self.subTest(mode=mode):
                core.effective_gate.return_value = {"effective_mode": mode}
                output = StringIO()
                with patch.object(anissa_cli, "_new_gateway"), patch.object(anissa_cli, "_core", return_value=core), redirect_stdout(output):
                    code = anissa_cli.main(["application-assistance-preflight", "--action", "admin-email-draft",
                                            "--profile-json", json.dumps(PROFILE)])
                self.assertEqual(code, expected)
                self.assertEqual(json.loads(output.getvalue())["ok"], expected == 0)
