"""Check the recorded exceptions and reuse the campaign mail identity gate."""

import json

from logic.mail_identity import check_mail_identity


CONTROL_KEY = "application_assistance_policy_override"
_ADMINISTRATIVE = "administrative_application_email"
_PORTAL = "application_computer_use"
_ACTIONS = {
    "admin-email-text": "gmail",
    "admin-email-draft": "gmail",
    "factual-field": "portal",
    "verified-option": "portal",
    "designated-attachment": "portal",
    "save-reversible-draft": "portal",
}


def assistance_policy_version(control: dict) -> str | None:
    """Recognize an explicit opt-in without exposing its private contents."""
    if CONTROL_KEY not in control:
        return None
    try:
        policy = json.loads(control[CONTROL_KEY])
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid application assistance policy record") from exc
    if not isinstance(policy, dict) or any(
        not isinstance(policy.get(key), str) or not policy[key].strip()
        for key in ("version", "source")
    ):
        raise ValueError("Application assistance requires a policy version and authority")
    for section, forbidden in ((_ADMINISTRATIVE, "send_permission"), (_PORTAL, "final_submit_permission")):
        entry = policy.get(section)
        if (not isinstance(entry, dict) or entry.get(forbidden) is not False
                or not isinstance(entry.get("allowed"), list) or not entry["allowed"]
                or any(not isinstance(item, str) or not item.strip() for item in entry["allowed"])):
            raise ValueError("Application assistance policy lacks an explicit bounded exception")
    return policy["version"].strip()


def check_application_assistance(
    control: dict, profile: dict | None, *, action: str, portal_email: str | None = None,
) -> dict:
    """Evaluate a requested action category; chat still verifies the request and content."""
    operation = _ACTIONS.get(action)
    if operation is None:
        return {"ok": False, "blocked": True, "reason": "Action is outside application assistance"}
    try:
        version = assistance_policy_version(control)
    except ValueError as exc:
        return {"ok": False, "blocked": True, "reason": str(exc)}
    if version is None:
        return {"ok": False, "blocked": True, "reason": "No application assistance exception recorded"}
    identity = check_mail_identity(
        control.get("canonical_application_email"), profile,
        operation=operation, portal_email=portal_email,
    )
    if not identity["ok"]:
        return identity
    return {
        "ok": True, "blocked": False, "action": action, "policy_version": version,
        "reason": "Policy and supplied identity match. Verify the user's specific request and the content before acting.",
    }
