"""Owned loopback service on a NEW temporary data dir. Pure-synthetic fixture only (Dot #106 7640486768).
Startup: create_app with seed_demo=False  -> the built-in seed block (lily_mary + haili5 + yangze22) does NOT run,
so the non-fictional built-in cases CASE-2025-HAILI5-WANA17 and CJK-2024-1230-YangZe22-VegaDream are never created.
Fixture (before serving, in-process, no prior DB copied):
  1. mcis_service.seed.lily_mary.seed  -> CASE-2026-DEMO-LILY-MARY (repository sample, header: 全部人物、船名…均为虚构, isFictionalDemo=true)
  2. second fictional case CASE-2026-SYNTH-LILY-MARY-B = copy of lily_mary.case_doc() with new id/title, isFictionalDemo=True
     (case row only; used to distinguish the chosen case from the default demo case).
Writes fixture-manifest.json (case rows as stored) next to the data dir for evidence. No SQLite is exported."""
import json, os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
from mcis_service.seed import lily_mary
from mcis_service.cases.models import CaseRow
from mcis_service.db import put_doc

root = Path(os.environ['W11ND_DATA'])
app = create_app(Settings(data_dir=root, db_url=f"sqlite:///{root/'mcis.db'}", seed_demo=False))
SECOND = 'CASE-2026-SYNTH-LILY-MARY-B'
with app.state.db.session() as s:
    lily_mary.seed(s, root / 'blobs')
    doc = dict(lily_mary.case_doc())
    doc['caseId'] = SECOND
    doc['title'] = '【虚构演示】合成对照案 B（Lily/Mary 虚构样本字段复制，仅用于区分选案）'
    doc['accidentCode'] = 'SYNTH-B-2026'
    doc['isFictionalDemo'] = True
    if not s.query(CaseRow).filter_by(case_id=SECOND).first():
        put_doc(s, CaseRow, SECOND, SECOND, doc)
with app.state.db.session() as s:
    rows = [{'caseId': r.case_id, 'title': r.doc.get('title'), 'isFictionalDemo': r.doc.get('isFictionalDemo')} for r in s.query(CaseRow).all()]
manifest = {'seedDemo': False, 'fixture': ['lily_mary.seed (CASE-2026-DEMO-LILY-MARY)', 'case row copy of lily_mary.case_doc() -> ' + SECOND],
            'casesInDbAfterFixture': sorted(rows, key=lambda x: x['caseId']),
            'allFictional': all(x['isFictionalDemo'] is True for x in rows)}
Path(os.environ['W11SYN_MANIFEST']).write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
