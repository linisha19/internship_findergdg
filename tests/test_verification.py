"""Tests for live internship verification logic (Open / Closed / Unverified)."""

from core.verification import evaluate_verification_evidence


def test_verification_states():
    # Active page + apply button -> Open
    st, _ = evaluate_verification_evidence({"page_available": True, "apply_button_present": True})
    assert st == "Open"

    # Explicit closure notice -> Closed
    st, _ = evaluate_verification_evidence(
        {"page_available": True, "apply_button_present": False, "closure_notice": "No longer accepting applications"}
    )
    assert st == "Closed"

    # Passed deadline -> Closed
    st, _ = evaluate_verification_evidence({"page_available": True, "apply_button_present": True}, deadline="2020-01-01")
    assert st == "Closed"

    # CAPTCHA / login block -> Unverified (never bypassed or falsely marked Closed)
    st, _ = evaluate_verification_evidence({"access_blocked": True})
    assert st == "Unverified"

    # Inaccessible webpage -> Unverified (not automatically Closed!)
    st, _ = evaluate_verification_evidence({"page_available": False, "notes": "Timeout"})
    assert st == "Unverified"

    # Working page without clear apply signal -> Unverified (not automatically Open!)
    st, _ = evaluate_verification_evidence({"page_available": True, "apply_button_present": None})
    assert st == "Unverified"
