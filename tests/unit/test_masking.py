from app.domain.masking import mask, mask_document_metadata

EVIDENCE = {
    "name": "A", "Email": "a@x", "photo": "p.png", "phone": "1", "national_id": "2",
    "address": {"line1": "x", "district": "Beta"}, "institution": "College", "gpa": 3.9,
    "nested": {"deep": [{"Name": "B", "ok": 1}, {"contact": {"phone": "3"}}]},
    "documents": [{"type": "transcript", "email": "z@x", "page_count": 2}],
}


def test_removes_baseline_and_configured_fields_at_any_depth():
    out = mask(EVIDENCE, ["institution"])
    flat = str(out).lower()
    for leaked in ("college", "a@x", "p.png", "z@x", "'name'", "line1", "district"):
        assert leaked not in flat
    assert out["gpa"] == 3.9 and out["nested"]["deep"][0] == {"ok": 1}


def test_institution_kept_when_not_configured():
    assert mask(EVIDENCE, [])["institution"] == "College"


def test_does_not_mutate_input():
    snapshot = str(EVIDENCE)
    mask(EVIDENCE, ["gpa"])
    assert str(EVIDENCE) == snapshot


def test_fixture_applications_lose_every_configured_field(data):
    sch = {s["id"]: s for s in data["scholarships"]}
    for app in data["applications"]:
        out = mask(app["evidence"], sch[app["scholarship_id"]]["mask_fields"])
        text = str(out)
        assert app["evidence"]["email"] not in text and app["evidence"]["national_id"] not in text
        assert app["evidence"]["name"] not in text


def test_document_metadata_is_allowlisted():
    meta = {"type": "transcript", "page_count": 2, "filename": "jane_doe.pdf", "uploader": "Jane", "sha256": "x"}
    assert mask_document_metadata(meta) == {"type": "transcript", "page_count": 2}
