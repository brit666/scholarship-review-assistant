"""Checks that the synthetic fixtures (CLAUDE.md section 14) exist and are well-formed."""

import json
import re
import struct
from collections import Counter
from decimal import Decimal
from pathlib import Path

import generate

FIXTURES = Path(__file__).parents[1] / "fixtures"


def test_committed_fixtures_match_generator():
    ds = generate.build_dataset()
    for key, value in ds.items():
        on_disk = json.loads((FIXTURES / "data" / f"{key}.json").read_text(encoding="utf-8"))
        assert on_disk == value, key
    for name, blob in generate.build_files().items():
        assert (FIXTURES / "files" / name).read_bytes() == blob, name


def test_population_counts(data):
    roles = Counter(u["role"] for u in data["users"])
    assert roles == {"admin": 1, "committee": 3, "reviewer": 8, "applicant": 40}
    assert len(data["tenants"]) == 2  # 1 main tenant + 1 for cross-tenant tests
    assert len(data["scholarships"]) == 3
    assert len(data["applications"]) == 40
    assert len({s["budget"] for s in data["scholarships"]}) == 3


def test_all_data_is_synthetic(data):
    for u in data["users"]:
        assert u["email"].endswith("@example.test")
    for a in data["applications"]:
        assert a["evidence"]["email"].endswith("@example.test")
        assert a["evidence"]["phone"].startswith("+000-555-")


def test_every_scholarship_marked_placeholder(data):
    for s in data["scholarships"]:
        assert s["rule_version"].startswith("PLACEHOLDER-NOT-APPROVED")


def test_mixed_bangla_english_text(data):
    texts = "".join(a["evidence"]["statement"] for a in data["applications"])
    assert re.search(r"[ঀ-৿]", texts)
    assert re.search(r"[A-Za-z]", texts)


def test_conflict_fixtures(data):
    by_reviewer = Counter(c["reviewer_id"] for c in data["conflicts"])
    assert max(by_reviewer.values()) >= 5  # one reviewer conflicted against several applicants
    app_id = data["infeasible_assignment_application_id"]
    blocked = {c["reviewer_id"] for c in data["conflicts"] if c["application_id"] == app_id}
    reviewers = [u for u in data["users"] if u["role"] == "reviewer"]
    assert len(reviewers) - len(blocked) < 2  # fewer than N=2 non-conflicted reviewers


def test_allocation_edge_case_fixtures(data):
    cases = data["allocation_cases"]
    exact = cases["budget_fits_exactly"]
    assert sum(Decimal(c["requested"]) for c in exact["candidates"]) == Decimal(exact["budget"])
    almost = cases["budget_fits_all_but_one"]
    total = sum(Decimal(c["requested"]) for c in almost["candidates"])
    assert total > Decimal(almost["budget"])
    assert total - Decimal(almost["candidates"][-1]["requested"]) <= Decimal(almost["budget"])
    ties = cases["score_ties_earlier_submission_then_id"]
    assert len({c["mean_score"] for c in ties["candidates"]}) == 1
    for case in cases.values():
        assert Decimal(case["expected_total"]) <= Decimal(case["budget"])


def test_acceptance_scenarios_have_success_and_failure(data):
    assert len(data["acceptance_scenarios"]) == 3
    for sc in data["acceptance_scenarios"].values():
        assert {"success", "failure"} <= set(sc)


def test_rejected_then_appealed_case(data):
    case = data["rejected_appeal_case"]
    assert case["decision"]["decision"] == "rejected"
    assert case["appeal"]["evidence"] and len(case["reviews"]) >= 2


def test_file_fixtures_valid_and_hostile():
    d = FIXTURES / "files"
    for name in d.glob("valid_*.pdf"):
        b = name.read_bytes()
        assert b.startswith(b"%PDF-") and b.rstrip().endswith(b"%%EOF")
    png = (d / "valid_scan.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", png[16:24])
    assert w * h < 25_000_000
    bomb = (d / "hostile_bomb.png").read_bytes()
    bw, bh = struct.unpack(">II", bomb[16:24])
    assert bw * bh > 25_000_000 and len(bomb) < 1_000_000
    assert not (d / "hostile_wrong_magic.pdf").read_bytes().startswith(b"%PDF")
    assert (d / "hostile_excessive_pages.pdf").read_bytes().count(b"/Type /Page ") == 30
    assert b"%%EOF" not in (d / "hostile_malformed.pdf").read_bytes()


def test_oversized_generator_exceeds_limit():
    assert len(generate.oversized_bytes(5_242_881)) == 5_242_881
    assert generate.oversized_bytes(5_242_881).startswith(b"%PDF-")


def test_hostile_text_and_redaction_samples(data):
    assert any("ignore previous instructions" in t.lower() for t in data["hostile_texts"])
    assert any(re.search(r"[ঀ-৿]", t) for t in data["hostile_texts"])
    for s in data["redaction_samples"]:
        for needle in s["must_not_contain"]:
            assert needle in s["text"]
