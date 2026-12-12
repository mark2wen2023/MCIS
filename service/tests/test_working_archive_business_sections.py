"""Business documents, original source bytes and audit survive an empty-store handoff."""
import base64
import hashlib
import io
import uuid
import json
import zipfile

from sqlalchemy import select

from mcis_service.audit import service as audit
from mcis_service.db import get_doc, put_doc
from mcis_service.interviews.models import InterviewRow
from mcis_service.working_records_archive.service import BUSINESS_KEYS
from .test_track_history import B, CID, CSV, client, export, request, restore, setup

UTC = "2026-01-01T00:00:00Z"


def docs(c):
    with c.app.state.db.session() as s:
        return {model.__tablename__: {r.key: r.doc for r in s.scalars(
            select(model).where(model.case_id == CID))} for model, _ in BUSINESS_KEYS}


TRANSCRIPT = "合成验收笔录\n问：提问\n答：原始答复。\n".encode()


def register_transcript(c):
    intake = {"profile": "mcis-evidence-intake-v1", "fileName": "synthetic-interview.txt",
              "contentBase64": base64.b64encode(TRANSCRIPT).decode(), "title": "Synthetic transcript",
              "source": "Synthetic fixture", "extractedBy": "Synthetic", "extractedUtc": UTC,
              "category": "Testimony", "confidentiality": "Restricted", "note": ""}
    preview = request(c, "post", B + "/evidence-intakes:preview", intake).json()
    eid = request(c, "post", B + "/evidence-intakes:commit", {
        **intake, "confirmed": True, "requestDigest": preview["requestDigest"]}).json()["evidenceId"]
    created = request(c, "post", B + "/manual-interviews", {
        "requestId": str(uuid.uuid4()), "backupAcknowledged": True, "startUtc": UTC,
        "interviewee": {"intervieweeId": "P1", "name": "Synthetic", "role": "Witness", "affiliation": "Synthetic"},
        "sourceEvidenceId": eid}, 201).json()
    rid = created["receipt"]["recordId"]
    route = B + "/manual-interviews/" + rid
    digest = request(c, "get", route).json()["documentDigest"]
    request(c, "post", route + "/turns", {
        "requestId": str(uuid.uuid4()), "backupAcknowledged": True, "expectedDigest": digest,
        "question": "提问", "answer": "原始答复。", "sensitiveFragments": []}, 201)
    return eid, rid


def populate(c, eid):
    original, rid = register_transcript(c)
    examples = [
        {"eventId": "TE-01", "timeSec": 0, "utc": UTC, "title": "Synthetic",
         "kind": "Observation", "vesselId": "ship", "evidenceIds": [eid], "presumptive": True},
        {"conflictId": "C-01", "summary": "Synthetic", "status": "Open", "vesselId": "ship",
         "a": {"sourceLabel": "A", "valueText": "0", "evidenceId": eid},
         "b": {"sourceLabel": "B", "valueText": "unknown"}},
        {"checks": [{"checkId": "CK-01", "rule": "R6", "vesselId": "ship",
                     "verdict": "NeedsReview", "evidenceIds": [eid]}],
         "bands": [{"bandId": "B1", "startTimeSec": 0, "endTimeSec": 1, "situation": "Undetermined",
                    "vesselStatus": {"ship": "Unknown"}}]},
        {"id": "SR-2026-01", "title": "Synthetic", "addressee": "Synthetic",
         "causeNodeIds": ["ECFC-historical-label"], "dueUtc": UTC, "status": "Draft", "createdUtc": UTC},
        {"roundNo": 1, "draftVersion": "Synthetic draft label", "openedUtc": UTC,
         "deadlineUtc": "2026-01-31T00:00:00Z", "isAgreedDeadline": False,
         "parties": [{"partyId": "P-1", "name": "Synthetic"}],
         "replies": [{"partyId": "P-1", "utc": UTC, "text": "Synthetic reply", "commentIds": ["R1-C01"]}],
         "comments": [{"round": 1, "commentId": "R1-C01", "partyId": "P-1",
                       "text": "Synthetic suggestion", "decision": "Pending"}]},
        {"draftId": "AD-001", "agent": "timeline", "kind": "timeline_anchor",
         "targetEntityType": "timelineEvent", "targetEntityId": None,
         "payload": {"vesselId": "ship", "evidenceIds": [eid]},
         "citations": [{"evidenceId": original, "recordId": rid, "round": 1, "quote": "原始答复"}],
         "status": "PendingReview"},
    ]
    with c.app.state.db.session() as s:
        for (model, field), doc in zip(BUSINESS_KEYS, examples, strict=True):
            put_doc(s, model, CID, str(doc[field]) if field else "current", {"caseId": CID, **doc})
        audit.append(s, case_id=CID, operator="Synthetic", role="LeadInvestigator",
                     action="agent.draft", category="Agent", command="Synthetic",
                     entity_type="agentDraft", entity_id="AD-001")

    return original, rid


def test_six_sections_preserved_through_handoff(tmp_path):
    with client(tmp_path / "source") as a:
        track = request(a, "post", B + "/track-imports:commit", setup(a)).json()
        original, rid = populate(a, track["sourceEvidenceId"])
        expected = docs(a)
        raw = export(a)
    with client(tmp_path / "destination") as b:
        restore(b, raw)
        assert docs(b) == expected
        response = request(b, "get", B + "/archive-history/evidence/" + original + "/content")
        assert response.content == TRANSCRIPT
        assert response.headers["x-sha256"] == hashlib.sha256(TRANSCRIPT).hexdigest()
        assert request(b, "get", B + "/archive-history/provenance/interview/" + rid).json()["provenance"]["changedSinceImport"] is False
        assert request(b, "get", B + "/audit:verify").json()["valid"] is True
        hp = B + "/archive-history/track-imports/" + track["previewDigest"]
        assert request(b, "get", hp + "/source").content == CSV.encode()
        raw2 = export(b)
        with zipfile.ZipFile(io.BytesIO(raw)) as before, zipfile.ZipFile(io.BytesIO(raw2)) as after:
            from mcis_service.working_records_archive.sections import EMPTY_SECTIONS
            assert all(json.loads(before.read(name)) == json.loads(after.read(name)) for name in EMPTY_SECTIONS)
            assert after.read("audit/agent.jsonl") == before.read("audit/agent.jsonl")


def test_draft_with_no_original_is_not_exported(tmp_path):
    with client(tmp_path / "source") as a:
        track = request(a, "post", B + "/track-imports:commit", setup(a)).json()
        populate(a, track["sourceEvidenceId"])
        draft_model = BUSINESS_KEYS[-1][0]
        with a.app.state.db.session() as s:
            draft = get_doc(s, draft_model, CID, "AD-001")
            draft["citations"][0].update(quote="不在原文")
            put_doc(s, draft_model, CID, "AD-001", draft)
        response = a.get(B + "/export", headers={"X-MCIS-Role": "LeadInvestigator", "X-MCIS-Operator": "Synthetic"})
        assert response.status_code == 409, response.text
        assert response.headers.get("content-type", "").startswith("application/")
        assert response.json()["code"] == "ARCHIVE_RESTORE_UNSUPPORTED"


def test_linked_interview_without_digest_keeps_existing_archive_block(tmp_path):
    with client(tmp_path / "source") as c:
        track = request(c, "post", B + "/track-imports:commit", setup(c)).json()
        _, rid = populate(c, track["sourceEvidenceId"])
        with c.app.state.db.session() as s:
            interview = get_doc(s, InterviewRow, CID, rid)
            interview["sourceSha256"] = ""
            put_doc(s, InterviewRow, CID, rid, interview)
            before = audit.all_lines(s, CID)
        response = request(c, "get", B + "/export", status=409)
        assert response.json()["code"] == "ARCHIVE_RESTORE_UNSUPPORTED"
        assert "content-disposition" not in response.headers
        with c.app.state.db.session() as s:
            assert audit.all_lines(s, CID) == before
