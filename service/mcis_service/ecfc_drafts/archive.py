"""Bounded ECFC graph + edge-source association archive extension (ecfc/sources.v1.json).

Supported state (anything else is explicitly refused, never silently dropped):
- one current graph whose audit chain is complete and whose sources are unchanged;
- zero or more edge-source associations, each bound to a registered intake original
  that the working-record archive already carries;
- save receipts, which are exported as history only.
Restored receipts go to an inert table; restored associations are marked 'restored'.
"""
from __future__ import annotations
import hashlib
import json
from sqlalchemy import select
from ..common.context import problem
from . import router as ec
from .models import EcfcWorksheetRow, EcfcAuditRow, EcfcRequestRow
from .sources import (FORMAT, PATH, EcfcEdgeSourceRow, EcfcArchivedRequestRow, EcfcSourceArchiveStateRow,
                     associations, valid_assoc, intake_for_evidence)

KEYS = {'format', 'version', 'caseId', 'graph', 'revisions', 'requests', 'associations'}


def fail(message='ECFC 原文关联归档结构、版本或完整性无效，未导出或恢复', code='ECFC_ARCHIVE_UNSUPPORTED', status=409):
    raise problem(status, code, message)


def canonical(v):
    return ec.canonical(v)


def has_ecfc(s, case_id):
    from sqlalchemy import inspect
    names = set(inspect(s.connection()).get_table_names())
    for model in (EcfcWorksheetRow, EcfcAuditRow, EcfcRequestRow, EcfcEdgeSourceRow, EcfcArchivedRequestRow, EcfcSourceArchiveStateRow):
        if model.__tablename__ in names and s.scalars(select(model.case_id).where(model.case_id == case_id).limit(1)).first() is not None:
            return True
    return False


def receipts(s, case_id):
    out = {}
    for r in s.scalars(select(EcfcRequestRow).where(EcfcRequestRow.case_id == case_id)):
        out[r.request_id] = {'case_id': r.case_id, 'request_id': r.request_id, 'request_digest': r.request_digest,
                             'operator': r.operator, 'role': r.role, 'response': r.response}
    for r in s.scalars(select(EcfcArchivedRequestRow).where(EcfcArchivedRequestRow.case_id == case_id)):
        if r.request_id in out:
            fail('ECFC 当前与历史保存回执标识冲突，不能完整归档')
        out[r.request_id] = r.doc
    return [out[k] for k in sorted(out)]


def check_chain(case_id, graph, revisions, reqs):
    if not revisions:
        fail('ECFC 修订历史缺失，不能完整归档')
    prev = None
    prev_hash = '0' * 64
    for i, e in enumerate(revisions, 1):
        try:
            ec.validate_event(e, case_id, i)
        except ec.PreviewError:
            fail('ECFC 修订历史校验失败，不能完整归档')
        if e['before'] != prev or e['prevHash'] != prev_hash:
            fail('ECFC 修订链不连续，不能完整归档')
        prev, prev_hash = e['after'], e['hash']
    if graph is None or revisions[-1]['after'] != graph:
        fail('ECFC 当前图与最新修订不一致，不能完整归档')
    by_rev = {e['revision']: e for e in revisions}
    seen = set()
    for r in reqs:
        if not isinstance(r, dict) or set(r) != {'case_id', 'request_id', 'request_digest', 'operator', 'role', 'response'} or r['case_id'] != case_id:
            fail('ECFC 保存回执结构无效')
        if r['request_id'] in seen:
            fail('ECFC 保存回执重复')
        seen.add(r['request_id'])
        resp = r['response']
        doc = resp.get('document') if isinstance(resp, dict) else None
        e = by_rev.get(doc.get('revision')) if isinstance(doc, dict) else None
        if e is None or e['after'] != doc or e['requestId'] != r['request_id'] or e['operator'] != r['operator'] or e['role'] != r['role']:
            fail('ECFC 保存回执与修订历史不一致，不能完整归档')
    if len(reqs) != len(revisions):
        fail('ECFC 保存回执与修订数量不一致，不能完整归档')


def build(s, ctx, case_id, files):
    """Return extension bytes or None. Raises problem for unsupported ECFC state."""
    if not has_ecfc(s, case_id):
        return None
    try:
        ec.snapshot(s, ctx, case_id, [])
    except ec.PreviewError as exc:
        raise problem(exc.status, exc.code, exc.message)
    row = s.get(EcfcWorksheetRow, case_id)
    if row is None:
        fail('ECFC 只有历史记录而没有当前图，不能完整归档')
    try:
        graph = ec.validate_document(row.doc, case_id)
        revisions = [r.doc for r in s.scalars(select(EcfcAuditRow).where(EcfcAuditRow.case_id == case_id).order_by(EcfcAuditRow.revision))]
        reqs = receipts(s, case_id)
        assoc = associations(s, case_id)
        check_chain(case_id, graph, revisions, reqs)
        if ec.check_document_sources(s, ctx, case_id, graph) != 'unchanged':
            fail('ECFC 来源已变化，不能完整归档')
    except ec.PreviewError as exc:
        if exc.code in ('FORBIDDEN',):
            raise problem(exc.status, exc.code, exc.message)
        fail('ECFC 保存状态未通过完整性校验，不能完整归档')
    for a in assoc:
        found = intake_for_evidence(s, case_id, a['evidenceId'])
        if found is None or found[0] != a['intakeDigest']:
            fail('ECFC 关联引用的登记原件不可核对，不能完整归档')
        rel = found[1]
        raw = files.get(rel)
        if raw is None or hashlib.sha256(raw).hexdigest() != a['sourceSha256'] or a['endByte'] > len(raw):
            fail('ECFC 关联引用的原件字节缺失或不一致，不能完整归档')
        if hashlib.sha256(raw[a['startByte']:a['endByte']]).hexdigest() != a['excerptSha256']:
            fail('ECFC 关联片段与原件字节不一致，不能完整归档')
    data = {'format': FORMAT, 'version': 1, 'caseId': case_id, 'graph': graph, 'revisions': revisions,
            'requests': reqs, 'associations': assoc}
    return canonical(data)


class Validated:
    def __init__(self, raw, data):
        self.raw, self.data = raw, data


def validate(raw, case_id, files):
    from ..package_intake.parser import strict_json
    try:
        data = strict_json(raw)
    except Exception:
        fail('ECFC 归档扩展不是严格 JSON', status=422)
    if not isinstance(data, dict) or set(data) != KEYS or data['format'] != FORMAT or data['version'] != 1 or data['caseId'] != case_id:
        fail('ECFC 归档扩展格式或案件不一致', status=422)
    if canonical(data) != raw:
        fail('ECFC 归档扩展不是规范编码', status=422)
    graph, revisions, reqs, assoc = data['graph'], data['revisions'], data['requests'], data['associations']
    if not isinstance(revisions, list) or not isinstance(reqs, list) or not isinstance(assoc, list) or len(assoc) > 64 or len(revisions) > 1000:
        fail('ECFC 归档扩展结构无效', status=422)
    try:
        ec.validate_document(graph, case_id)
        check_chain(case_id, graph, revisions, reqs)
    except ec.PreviewError:
        fail('ECFC 归档图或修订历史校验失败', status=422)
    ids = set()
    digests = {graph['digest']: graph}
    for e in revisions:
        digests[e['after']['digest']] = e['after']
        if e['before'] is not None:
            digests[e['before']['digest']] = e['before']
    for a in assoc:
        try:
            valid_assoc(a, case_id)
        except ec.PreviewError:
            fail('ECFC 归档关联结构无效', status=422)
        if a['associationId'] in ids:
            fail('ECFC 归档关联重复', status=422)
        ids.add(a['associationId'])
        g = digests.get(a['graphDigest'])
        if g is None or g['revision'] != a['revision']:
            fail('ECFC 归档关联引用未知图版本', status=422)
        edge = next((e for e in g['draft']['edges'] if e['id'] == a['edgeId']), None)
        if edge is None or (edge['from'], edge['to']) != (a['from'], a['to']):
            fail('ECFC 归档关联引用的连线不在该图版本', status=422)
        src = next((x for x in g['sources'] if x['evidenceId'] == a['evidenceId']), None)
        if src is None or src['sha256'] != a['sourceSha256']:
            fail('ECFC 归档关联来源与图版本来源不一致', status=422)
        rel = 'raw/evidence-intakes/' + a['intakeDigest'] + '/source.bin'
        raw_src = files.get(rel)
        if raw_src is None or hashlib.sha256(raw_src).hexdigest() != a['sourceSha256'] or a['endByte'] > len(raw_src):
            fail('ECFC 归档关联的登记原件缺失或不一致', status=422)
        if hashlib.sha256(raw_src[a['startByte']:a['endByte']]).hexdigest() != a['excerptSha256']:
            fail('ECFC 归档关联片段与原件不一致', status=422)
    return Validated(raw, data)


def restore(s, validated):
    d = validated.data
    cid = d['caseId']
    s.add(EcfcWorksheetRow(case_id=cid, doc=d['graph']))
    for e in d['revisions']:
        s.add(EcfcAuditRow(case_id=cid, revision=e['revision'], doc=e))
    for r in d['requests']:
        # Inert history: never consulted as a successful current save receipt.
        s.add(EcfcArchivedRequestRow(case_id=cid, request_id=r['request_id'], doc=r))
    for a in d['associations']:
        s.add(EcfcEdgeSourceRow(association_id=a['associationId'], case_id=cid, doc={**a, 'origin': 'restored'}))
    s.add(EcfcSourceArchiveStateRow(case_id=cid, doc={'format': FORMAT, 'extensionSha256': hashlib.sha256(validated.raw).hexdigest(),
                                                     'graphRevision': d['graph']['revision'], 'graphDigest': d['graph']['digest']}))
    s.flush()


def archived_request(s, case_id, request_id):
    return s.get(EcfcArchivedRequestRow, (case_id, request_id))
