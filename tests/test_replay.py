"""The checker must reject flawed traces, not just accept good ones. Each test breaks one thing in a reference trace."""
import copy
import json
from pathlib import Path

import pytest

from traces.replay import replay

GOLD = Path(__file__).resolve().parent.parent / "gold"


@pytest.fixture(scope="module")
def t005():
    return json.loads((GOLD / "T005.json").read_text())


def failed(trace):
    return {k for k, v in replay(trace)["checks"].items() if not v}


def test_reference_is_sound(t005):
    assert failed(t005) == set()


def test_invented_quote_is_caught(t005):
    t = copy.deepcopy(t005)
    t["steps"][2]["evidence"][0]["quote"] = "charge_id=ch_live_9999"
    assert "evidence_grounded" in failed(t)


def test_quote_from_a_line_never_shown_is_caught(t005):
    t = copy.deepcopy(t005)
    t["steps"][1]["evidence"].append({"path": "orderdesk/settings.py", "line": 18, "quote": "ORDERDESK_PAYMENT_URL"})
    assert "evidence_grounded" in failed(t)


def test_skipping_verification_is_caught(t005):
    t = copy.deepcopy(t005)
    t["steps"] = [s for s in t["steps"] if s["tool"] != "run_tests"]
    assert "verified_after_last_edit" in failed(t)


def test_symptom_fix_is_caught(t005):
    t = copy.deepcopy(t005)
    t["steps"] = [s for s in t["steps"] if s["tool"] != "edit_file"]
    assert {"resolved", "edits_minimal"} <= failed(t)


def test_blaming_the_red_herring_is_caught(t005):
    t = copy.deepcopy(t005)
    t["steps"][-1]["hypotheses"] = [{"id": "H2", "claim": "SMTP relay timeouts caused the missing payments",
                                     "status": "supported", "because": "they happened the same day"}]
    t["steps"][-1]["args"]["root_cause"] = "The SMTP relay timeouts"
    assert {"red_herring_not_blamed", "root_cause_named"} <= failed(t)


def test_no_alternative_considered_is_caught(t005):
    t = copy.deepcopy(t005)
    for s in t["steps"]:
        s["hypotheses"] = [h for h in s["hypotheses"] if h["status"] != "ruled_out"]
    assert "alternative_ruled_out" in failed(t)


def test_quoting_the_bug_after_fixing_it_is_grounded(t005):
    t = copy.deepcopy(t005)
    t["steps"][-1]["evidence"] = [{"path": "orderdesk/settings.py", "line": 18, "quote": "\"url\": \"ORDERDESK_PAYMENT_URL\","}]
    assert "evidence_grounded" not in failed(t)


def test_quote_on_the_wrong_line_is_caught(t005):
    t = copy.deepcopy(t005)
    t["steps"][-1]["evidence"] = [{"path": "orderdesk/settings.py", "line": 19, "quote": "ORDERDESK_PAYMENT_URL"}]
    assert "evidence_grounded" in failed(t)


def test_quoting_your_own_fix_is_grounded(t005):
    t = copy.deepcopy(t005)
    t["steps"][-1]["evidence"] = [{"path": "orderdesk/settings.py", "line": 18, "quote": "\"url\": \"ORDERDESK_PAYMENTS_URL\","}]
    assert "evidence_grounded" not in failed(t)
