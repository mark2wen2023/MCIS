"""Validation of existing business members in a complete working-record archive."""
from ..common import contracts

EMPTY_SECTIONS = {
    "analysis/timeline.json": {"events": []},
    "analysis/time-alignment.json": {"conflicts": []},
    "analysis/colreg.json": {},
    "recommendations.json": [],
    "consultation/rounds.json": [],
    "agents/drafts.json": [],
}


def validate_sections(files, case_id, evidence, vessels, interviews, audit_lines, load, fail):
    def section(path):
        return load(files[path]) if path in files else EMPTY_SECTIONS[path]

    def unique(records, field):
        index = {r[field]: r for r in records}
        if len(index) != len(records):
            fail("归档业务记录标识重复")
        return index

    def index(records, schema, key):
        if not isinstance(records, list):
            fail("归档业务成员必须为数组")
        for doc in records:
            contracts.validate(schema, doc)
            if doc["caseId"] != case_id:
                fail("归档业务记录引用不同案件")
        return unique(records, key)

    def unwrap(path, field):
        record = section(path)
        if not isinstance(record, dict) or set(record) != {field}:
            fail("归档分析成员结构无效")
        return record[field]

    def vessel(ref):
        if ref is not None and ref not in vessels:
            fail("归档业务记录引用未登记船舶")

    def evidence_refs(refs):
        if any(ref not in evidence for ref in refs):
            fail("归档业务记录引用未登记证据")

    timeline = index(unwrap("analysis/timeline.json", "events"), "timeline-event", "eventId")
    for doc in timeline.values():
        vessel(doc.get("vesselId"))
        evidence_refs(doc.get("evidenceIds", []))
        if doc.get("endTimeSec") is not None and doc["endTimeSec"] < doc["timeSec"]:
            fail("归档时间线区间倒置")
    conflicts = index(unwrap("analysis/time-alignment.json", "conflicts"), "conflict", "conflictId")
    for doc in conflicts.values():
        vessel(doc.get("vesselId"))
        evidence_refs([doc[k]["evidenceId"] for k in ("a", "b") if doc[k].get("evidenceId") is not None])

    colreg = section("analysis/colreg.json")
    if colreg != {}:
        contracts.validate("colreg", colreg)
        if colreg["caseId"] != case_id:
            fail("归档避碰分析引用不同案件")
        for band in unique(colreg["bands"], "bandId").values():
            if band["endTimeSec"] < band["startTimeSec"]:
                fail("归档避碰分析区间倒置")
            for ref in [band.get("giveWayVesselId"), band.get("standOnVesselId"), *band.get("vesselStatus", {})]:
                vessel(ref)
        for check in unique(colreg["checks"], "checkId").values():
            vessel(check["vesselId"])
            evidence_refs(check.get("evidenceIds", []))

    # causeNodeIds and draftVersion are opaque historical labels, not verified joins.
    index(section("recommendations.json"), "recommendation", "id")
    rounds = index(section("consultation/rounds.json"), "consultation-round", "roundNo")
    for n, rnd in rounds.items():
        parties = unique(rnd["parties"], "partyId")
        comments = unique(rnd["comments"], "commentId")
        replies = unique(rnd["replies"], "partyId")
        waivers = unique(rnd.get("waivers", []), "partyId")
        if not replies.keys().isdisjoint(waivers):
            fail("归档征求意见同一方同时回复及放弃")
        if any(pid not in parties for pid in replies.keys() | waivers.keys()):
            fail("归档征求意见回复或放弃缺少对应方")
        if any(c["round"] != n or c["partyId"] not in parties for c in comments.values()):
            fail("归档征求意见引用错误")
        refs = [cid for reply in replies.values() for cid in reply.get("commentIds", [])]
        if len(refs) != len(set(refs)) or set(refs) != comments.keys():
            fail("归档征求意见缺少完整回复关系")
        if any(comments[cid]["partyId"] != pid for pid, reply in replies.items() for cid in reply.get("commentIds", [])):
            fail("归档征求意见引用其他方意见")

    from ..interviews.access import draft_record_ids, draft_related
    drafts = index(section("agents/drafts.json"), "agent-draft", "draftId")
    for draft in drafts.values():
        if draft_related(draft):
            ids = draft_record_ids(draft)
            if not ids or not ids <= interviews.keys():
                fail("归档智能体草稿缺少对应笔录原文")
        payload = draft["payload"]
        if "vesselId" in payload:
            ref = payload["vesselId"]
            if ref is not None and not isinstance(ref, str):
                fail("归档智能体草稿船舶引用无效")
            vessel(ref)
        if "evidenceIds" in payload:
            refs = payload["evidenceIds"]
            if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
                fail("归档智能体草稿证据引用无效")
            evidence_refs(refs)
        for cite in draft["citations"]:
            eid, rid, n = cite.get("evidenceId"), cite.get("recordId"), cite.get("round")
            if eid is not None:
                evidence_refs([eid])
            if rid is not None or n is not None:
                interview = interviews.get(rid)
                if interview is None or n is None or not 1 <= n <= len(interview.get("turns", [])):
                    fail("归档智能体草稿引文缺少原始问答")
                if eid and eid != interview.get("evidenceId"):
                    fail("归档智能体草稿引文来源不匹配")
                turn = interview["turns"][n - 1]
                if not cite["quote"] or not any(cite["quote"] in turn[k] for k in ("answer", "question")):
                    fail("归档智能体草稿引文不在原始问答中")
    agent_actions = {
        "agentDraft": ({"agent.draft", "agent.review"}, drafts),
        "interview": ({"agent.input", "agent.run.started", "agent.run.failed"}, interviews),
    }
    for line in audit_lines:
        event = load(line.encode())
        if event["category"] == "Agent" or event["action"].startswith("agent."):
            actions, entities = agent_actions.get(event.get("entity_type"), ((), {}))
            if event["category"] != "Agent" or event["action"] not in actions or event.get("entity_id") not in entities:
                fail("归档智能体审计不能绑定已校验草稿或笔录")
    return {
        "recommendation": {doc["id"] for doc in section("recommendations.json")},
        "colreg-check": {doc["checkId"] for doc in colreg.get("checks", [])},
    }
