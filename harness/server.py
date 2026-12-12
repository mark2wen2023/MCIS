"""Owned loopback service on a NEW temporary data dir. Pure-synthetic fixture only.
create_app with seed_demo=False -> built-in seed block (lily_mary + haili5 + yangze22) does NOT run.
Fixture: mcis_service.seed.lily_mary.seed -> CASE-2026-DEMO-LILY-MARY (repository sample, 全部虚构, isFictionalDemo=true).
The third vessel (registered, no track points) is added later through the real UI by the browser harness."""
import json, os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
from mcis_service.seed import lily_mary
from mcis_service.cases.models import CaseRow

root = Path(os.environ['IH_DATA'])
app = create_app(Settings(data_dir=root, db_url=f"sqlite:///{root/'mcis.db'}", seed_demo=False))
with app.state.db.session() as s:
    lily_mary.seed(s, root / 'blobs')
with app.state.db.session() as s:
    rows = [{'caseId': r.case_id, 'title': r.doc.get('title'), 'isFictionalDemo': r.doc.get('isFictionalDemo')} for r in s.query(CaseRow).all()]
manifest = {'seedDemo': False, 'fixture': ['lily_mary.seed (CASE-2026-DEMO-LILY-MARY)'],
            'casesInDbAfterFixture': sorted(rows, key=lambda x: x['caseId']),
            'allFictional': all(x['isFictionalDemo'] is True for x in rows)}
Path(os.environ['IH_MANIFEST']).write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
