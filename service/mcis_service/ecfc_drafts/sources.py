"""W11 server-maintained ECFC edge -> registered original excerpt associations.

Associations live outside the graph JSON (graph format unchanged). Reads run the
existing ECFC permission snapshot, re-verify the saved graph/audit chain, the
registered intake original bytes and the current association state, and append an
existing custody Access event in the same transaction before any excerpt leaves.
Restored associations stay readable only while the restored graph revision and
registered original still match; imported save receipts are stored inert.
"""
from __future__ import annotations
import hashlib
import json
import re
import uuid
from types import SimpleNamespace
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Column, String, Integer, JSON, DDL, event, select
from ..db import Base, WRITE_LOCK, get_doc
from ..common.timeutil import iso, now_utc
from ..evidence.models import EvidenceRow, CustodyEventRow
from ..evidence import service as evidence
from . import router as ec
from .models import EcfcWorksheetRow, EcfcAuditRow

FORMAT = 'MCIS-ECFC-SOURCE-ARCHIVE-1'
PATH = 'ecfc/sources.v1.json'
MAX_ASSOC = 64
MAX_SPAN = 4000


class EcfcEdgeSourceRow(Base):
    __tablename__ = 'ecfc_edge_sources'
    association_id = Column(String(36), primary_key=True)
    case_id = Column(String(64), nullable=False, index=True)
    doc = Column(JSON, nullable=False)


class EcfcArchivedRequestRow(Base):
    __tablename__ = 'ecfc_archived_requests'
    case_id = Column(String(64), primary_key=True)
    request_id = Column(String(36), primary_key=True)
    doc = Column(JSON, nullable=False)


class EcfcSourceArchiveStateRow(Base):
    """Present only for cases restored with an ECFC source extension."""
    __tablename__ = 'ecfc_source_archive_state'
    case_id = Column(String(64), primary_key=True)
    doc = Column(JSON, nullable=False)


for model in (EcfcArchivedRequestRow, EcfcSourceArchiveStateRow):
    for operation in ('UPDATE', 'DELETE'):
        table = model.__tablename__
        event.listen(model.__table__, 'after_create', DDL(
            f"CREATE TRIGGER IF NOT EXISTS {table}_no_{operation.lower()} BEFORE {operation} ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;"
        ).execute_if(dialect='sqlite'))


router = APIRouter(prefix='/api/v1/cases/{case_id}/ecfc', tags=['ecfc-edge-sources'], route_class=ec.NoStoreRoute)


def reply(data, status=200):
    return JSONResponse(data, status_code=status, headers={'Cache-Control': 'no-store'})


def unavailable():
    ec.reject(404, 'SOURCE_UNAVAILABLE', '该连线在此图版本没有可读取的已登记原文片段')


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


ASSOC_KEYS = {'associationId', 'caseId', 'revision', 'graphDigest', 'edgeId', 'from', 'to', 'evidenceId',
              'intakeDigest', 'sourceSha256', 'startByte', 'endByte', 'excerptSha256', 'sourceRecordedTime',
              'registeredUtc', 'registeredBy', 'registeredRole', 'revoked', 'revokedUtc', 'origin'}
HEX = re.compile(r'[a-f0-9]{64}')
EID = re.compile(r'EV-[0-9]{3,}')
EDGE = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}')
INTAKE_REL = re.compile(r'raw/evidence-intakes/([a-f0-9]{64})/source\.bin')


def valid_assoc(a, case_id):
    if not isinstance(a, dict) or set(a) != ASSOC_KEYS or a['caseId'] != case_id:
        ec.integrity()
    if not isinstance(a['associationId'], str) or not re.fullmatch(r'[0-9a-f-]{36}', a['associationId']):
        ec.integrity()
    if type(a['revision']) is not int or a['revision'] < 1 or type(a['revoked']) is not bool:
        ec.integrity()
    if any(not isinstance(a[k], str) or not HEX.fullmatch(a[k]) for k in ('graphDigest', 'intakeDigest', 'sourceSha256', 'excerptSha256')):
        ec.integrity()
    if type(a['startByte']) is not int or type(a['endByte']) is not int or not 0 <= a['startByte'] < a['endByte'] or a['endByte'] - a['startByte'] > MAX_SPAN:
        ec.integrity()
    if a['origin'] not in ('registered', 'restored') or not isinstance(a['edgeId'], str) or not EDGE.fullmatch(a['edgeId']):
        ec.integrity()
    if not isinstance(a['evidenceId'], str) or not EID.fullmatch(a['evidenceId']):
        ec.integrity()
    return a


def associations(s, case_id):
    out = []
    for row in s.scalars(select(EcfcEdgeSourceRow).where(EcfcEdgeSourceRow.case_id == case_id)):
        a = valid_assoc(row.doc, case_id)
        if a['associationId'] != row.association_id:
            ec.integrity()
        out.append(a)
    return sorted(out, key=lambda a: (a['registeredUtc'], a['associationId']))


def current_graph(s, case_id):
    row = s.get(EcfcWorksheetRow, case_id)
    if row is None:
        return None
    graph = ec.validate_document(row.doc, case_id)
    latest = s.scalars(select(EcfcAuditRow).where(EcfcAuditRow.case_id == case_id)
                       .order_by(EcfcAuditRow.revision.desc()).limit(1)).first()
    if latest is None or ec.validate_event(latest.doc, case_id, latest.revision)['after'] != graph:
        ec.integrity()
    return graph


def intake_for_evidence(s, case_id, evidence_id):
    """Return (intakeDigest, relativePath, historical) of the registered original."""
    from ..working_records_archive.service import archived_evidence
    from ..evidence_intake.parser import PREFIX
    item = get_doc(s, EvidenceRow, case_id, evidence_id)
    if not isinstance(item, dict) or item.get('evidenceId') != evidence_id:
        return None
    hist = archived_evidence(s, case_id, evidence_id=evidence_id)
    if hist is not None:
        m = hist.doc['metadata']
        return m['requestDigest'], m['relativePath'], True
    rel = item.get('relativePath') or ''
    m = INTAKE_REL.fullmatch(rel)
    if not m:
        return None
    digest = m.group(1)
    regs = s.scalars(select(CustodyEventRow).where(CustodyEventRow.case_id == case_id, CustodyEventRow.evidence_id == evidence_id,
                                                   CustodyEventRow.kind == 'Register', CustodyEventRow.detail.startswith(PREFIX))).all()
    if len(regs) != 1:
        return None
    try:
        saved = json.loads(regs[0].detail[len(PREFIX):])
    except ValueError:
        return None
    if saved.get('requestDigest') != digest:
        return None
    return digest, rel, False


def original_bytes(ctx, s, case_id, evidence_id):
    found = intake_for_evidence(s, case_id, evidence_id)
    if found is None:
        return None
    digest, rel, historical = found
    item = get_doc(s, EvidenceRow, case_id, evidence_id)
    try:
        if not historical:
            from ..evidence_intake.router import load_receipt
            receipt, raw = load_receipt(SimpleNamespace(settings=ctx.settings, role=ctx.role, operator=ctx.operator), s, case_id, digest)
            if receipt is None or receipt['evidenceId'] != evidence_id:
                return None
        else:
            # Restored original: read the archived bytes; the historical intake receipt stays inert.
            from ..working_records_archive.service import read_blob
            raw = read_blob(ctx.settings.blob_dir, case_id, rel)
    except Exception:
        return None
    if sha(raw) != item.get('sha256'):
        return None
    return digest, raw, historical


def edge_of(graph, edge_id):
    for e in graph['draft']['edges']:
        if e['id'] == edge_id:
            return e
    return None


def source_linked(graph, edge, evidence_id):
    return any(n['id'] in (edge['from'], edge['to']) and evidence_id in n['evidenceIds'] for n in graph['draft']['nodes'])


def audit(s, ctx, case_id, action, a):
    from ..audit import service as audit_service
    audit_service.append(s, case_id=case_id, operator=ctx.operator, role=ctx.role, action=action, category='Evidence',
                         command=f"ECFC 连线原文关联 {a['edgeId']} 版本 {a['revision']}",
                         after=a['excerptSha256'], entity_type='ecfcEdgeSource', entity_id=a['associationId'])


async def json_body(request: Request, limit=16 * 1024):
    if request.headers.get('content-type', '').lower().replace(' ', '') not in ('application/json', 'application/json;charset=utf-8'):
        ec.reject(415, 'ECFC_CONTENT_TYPE', '仅接受application/json')
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            ec.reject(413, 'ECFC_INPUT_TOO_LARGE', '输入超过预算')
        raw.extend(chunk)
    return ec.strict_json(bytes(raw))


def public(a):
    return {k: a[k] for k in ('associationId', 'revision', 'graphDigest', 'edgeId', 'from', 'to', 'evidenceId', 'sourceSha256',
                              'startByte', 'endByte', 'excerptSha256', 'sourceRecordedTime', 'registeredUtc', 'revoked', 'origin')}


def register_sync(ctx, case_id, body):
    keys = {'revision', 'digest', 'edgeId', 'evidenceId', 'startByte', 'endByte', 'sourceRecordedTime'}
    if not isinstance(body, dict) or set(body) != keys:
        ec.reject()
    if type(body['revision']) is not int or not isinstance(body['digest'], str) or not HEX.fullmatch(body['digest']):
        ec.reject()
    if not isinstance(body['edgeId'], str) or not EDGE.fullmatch(body['edgeId']) or not isinstance(body['evidenceId'], str) or not EID.fullmatch(body['evidenceId']):
        ec.reject()
    if type(body['startByte']) is not int or type(body['endByte']) is not int or not 0 <= body['startByte'] < body['endByte'] or body['endByte'] - body['startByte'] > MAX_SPAN:
        ec.reject()
    t = body['sourceRecordedTime']
    if not (t is None or isinstance(t, str) and 1 <= len(t) <= 64):
        ec.reject()
    with WRITE_LOCK, ctx.db.session() as s:
        ec.begin(s, write=True)
        ec.snapshot(s, ctx, case_id, [], write=True)
        graph = current_graph(s, case_id)
        if graph is None or (graph['revision'], graph['digest']) != (body['revision'], body['digest']):
            ec.reject(409, 'ECFC_VERSION_CHANGED', '图版本已变化，请重新打开')
        if ec.check_document_sources(s, ctx, case_id, graph, write=True) != 'unchanged':
            ec.reject(409, 'SOURCE_CHANGED', '来源已变化，请重新选择')
        edge = edge_of(graph, body['edgeId'])
        if edge is None or not source_linked(graph, edge, body['evidenceId']):
            ec.reject(422, 'EDGE_SOURCE_NOT_LINKED', '该连线端点节点未绑定此登记来源')
        got = original_bytes(ctx, s, case_id, body['evidenceId'])
        if got is None:
            ec.reject(409, 'SOURCE_NOT_REGISTERED', '该来源不是可核对的登记原件')
        intake_digest, raw, historical = got
        if historical:
            ec.reject(409, 'ARCHIVE_HISTORY_ONLY', '恢复后的历史原件登记不能用于新建关联')
        if body['endByte'] > len(raw):
            ec.reject(422, 'SPAN_OUT_OF_RANGE', '片段范围超出原文实际长度，未登记')
        try:
            span = raw[body['startByte']:body['endByte']].decode('utf-8', errors='strict')
        except UnicodeError:
            ec.reject(422, 'SPAN_NOT_UTF8', '片段边界不是完整 UTF-8 字符')
        if not span.strip():
            ec.reject(422, 'SPAN_EMPTY', '片段为空')
        existing = associations(s, case_id)
        if len(existing) >= MAX_ASSOC:
            ec.reject(409, 'ASSOCIATION_LIMIT', '关联数量超过预算')
        if any(not a['revoked'] and (a['revision'], a['edgeId']) == (graph['revision'], edge['id']) for a in existing):
            ec.reject(409, 'ASSOCIATION_EXISTS', '该图版本的此连线已有有效关联；请先撤销')
        a = {'associationId': str(uuid.uuid4()), 'caseId': case_id, 'revision': graph['revision'], 'graphDigest': graph['digest'],
             'edgeId': edge['id'], 'from': edge['from'], 'to': edge['to'], 'evidenceId': body['evidenceId'],
             'intakeDigest': intake_digest, 'sourceSha256': sha(raw), 'startByte': body['startByte'], 'endByte': body['endByte'],
             'excerptSha256': sha(span.encode('utf-8')), 'sourceRecordedTime': t, 'registeredUtc': iso(now_utc()),
             'registeredBy': ctx.operator, 'registeredRole': ctx.role, 'revoked': False, 'revokedUtc': None, 'origin': 'registered'}
        s.add(EcfcEdgeSourceRow(association_id=a['associationId'], case_id=case_id, doc=a))
        audit(s, ctx, case_id, 'ecfc.edge_source.register', a)
        s.flush()
        return {'caseId': case_id, 'association': public(a)}


def revoke_sync(ctx, case_id, association_id):
    with WRITE_LOCK, ctx.db.session() as s:
        ec.begin(s, write=True)
        ec.snapshot(s, ctx, case_id, [], write=True)
        row = s.get(EcfcEdgeSourceRow, association_id)
        if row is None or row.case_id != case_id:
            unavailable()
        a = valid_assoc(row.doc, case_id)
        if a['revoked']:
            ec.reject(409, 'ASSOCIATION_REVOKED', '该关联已撤销')
        a = {**a, 'revoked': True, 'revokedUtc': iso(now_utc())}
        row.doc = a
        audit(s, ctx, case_id, 'ecfc.edge_source.revoke', a)
        s.flush()
        return {'caseId': case_id, 'association': public(a)}


def read_sync(ctx, case_id, body):
    keys = {'revision', 'digest', 'edgeId', 'from', 'to'}
    if not isinstance(body, dict) or set(body) != keys:
        ec.reject()
    if type(body['revision']) is not int or not isinstance(body['digest'], str) or not HEX.fullmatch(body['digest']):
        ec.reject()
    with WRITE_LOCK, ctx.db.session() as s:
        ec.begin(s, write=True)
        ec.snapshot(s, ctx, case_id, [])  # existing ECFC permission / policy gate
        graph = current_graph(s, case_id)
        if graph is None or (graph['revision'], graph['digest']) != (body['revision'], body['digest']):
            unavailable()
        edge = edge_of(graph, body['edgeId'])
        if edge is None or (edge['from'], edge['to']) != (body['from'], body['to']):
            unavailable()
        matches = [a for a in associations(s, case_id) if (a['revision'], a['graphDigest'], a['edgeId'], a['from'], a['to'])
                   == (graph['revision'], graph['digest'], edge['id'], edge['from'], edge['to'])]
        active = [a for a in matches if not a['revoked']]
        if len(active) != 1:
            unavailable()
        a = active[0]
        if not source_linked(graph, edge, a['evidenceId']) or ec.check_document_sources(s, ctx, case_id, graph) != 'unchanged':
            unavailable()
        got = original_bytes(ctx, s, case_id, a['evidenceId'])
        if got is None:
            unavailable()
        intake_digest, raw, historical = got
        if intake_digest != a['intakeDigest'] or sha(raw) != a['sourceSha256'] or a['endByte'] > len(raw):
            unavailable()
        span_bytes = raw[a['startByte']:a['endByte']]
        try:
            span = span_bytes.decode('utf-8', errors='strict')
        except UnicodeError:
            unavailable()
        if sha(span_bytes) != a['excerptSha256']:
            unavailable()
        # Existing custody audit: released only after this Access commits with the transaction.
        evidence.append_custody(s, case_id=case_id, evidence_id=a['evidenceId'], kind='Access', operator=ctx.operator, role=ctx.role,
                                sha256=a['sourceSha256'],
                                detail=f"ECFC 连线 {a['edgeId']} 版本 {a['revision']} 读取已登记原文片段 /sourceBytes/{a['startByte']}/{a['endByte']}"
                                       + ('（恢复后的归档原件）' if historical else ''))
        result = {
            'context': {'caseId': case_id, 'revision': graph['revision'], 'digest': graph['digest'], 'edgeId': edge['id'],
                        'from': edge['from'], 'to': edge['to']},
            'locator': f"/sourceBytes/{a['startByte']}/{a['endByte']}",
            'sourceUtc': None,
            'excerpt': span,
            'excerptSha256': a['excerptSha256'],
            'excerptByteLength': len(span_bytes),
            'sourceRecordedTime': a['sourceRecordedTime'],
            'seekAvailable': False,
            'provenance': {'associationId': a['associationId'], 'evidenceId': a['evidenceId'], 'sourceSha256': a['sourceSha256'],
                           'graphRevision': a['revision'], 'graphDigest': a['graphDigest'], 'registeredUtc': a['registeredUtc'],
                           'origin': a['origin'], 'restoredFromArchive': historical},
            'status': 'Draft', 'strength': 'ToBeVerified',
        }
    return result


def guard(fn):
    try:
        return reply(fn())
    except ec.PreviewError as exc:
        return ec.failure(exc)


@router.post('/edge-sources')
async def register(case_id: str, request: Request, ctx: ec.Ctx = ec.CtxDep):
    try:
        body = await json_body(request)
    except ec.PreviewError as exc:
        return ec.failure(exc)
    return guard(lambda: register_sync(ctx, case_id, body))


@router.post('/edge-sources/{association_id}/revoke')
def revoke(case_id: str, association_id: str, ctx: ec.Ctx = ec.CtxDep):
    return guard(lambda: revoke_sync(ctx, case_id, association_id))


@router.post('/edge-excerpts:read')
async def read(case_id: str, request: Request, ctx: ec.Ctx = ec.CtxDep):
    try:
        body = await json_body(request)
    except ec.PreviewError as exc:
        return ec.failure(exc)
    return guard(lambda: read_sync(ctx, case_id, body))


@router.get('/edge-sources')
def listing(case_id: str, ctx: ec.Ctx = ec.CtxDep):
    def run():
        with ctx.db.session() as s:
            ec.begin(s)
            ec.snapshot(s, ctx, case_id, [])
            return {'caseId': case_id, 'associations': [public(a) for a in associations(s, case_id)]}
    return guard(run)
