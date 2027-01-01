import pytest

from verification.claim_checker import reports_only_a_gap


@pytest.mark.parametrize(
    "claim",
    [
        # The first two were written by a real model and accepted as supported.
        "The number of currently registered users is not specified in the evidence.",
        "The number of currently registered users is not specified in the provided evidence.",
        "The evidence does not state the number of registered users.",
        "The sources do not explicitly mention a price.",
    ],
)
def test_claims_about_the_evidence_are_gaps(claim):
    assert reports_only_a_gap(claim)


@pytest.mark.parametrize(
    "claim",
    [
        "There is no second machine to take over.",
        "QuickBite has not passed an independent security audit.",
        "Customers cannot currently pay with PayPal.",
        "The code does not specify an expiry time for the login token.",
        "The source code is not included in the release.",
        "The evidence does not support a link between coffee and height.",
        "Version 1 did not include customer accounts.",
    ],
)
def test_negative_findings_are_not_gaps(claim):
    assert not reports_only_a_gap(claim)
