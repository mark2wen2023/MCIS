"""Owned synthetic-only loopback service: two fictional cases, seeded once into a temporary SQLite."""
import os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
from mcis_service.db import get_doc, put_doc
from mcis_service.cases.models import CaseRow
from mcis_service.evidence.models import EvidenceRow
root=Path(os.environ['W11_CTX_DATA'])
app=create_app(Settings(data_dir=root,db_url=f"sqlite:///{root / 'mcis.db'}",seed_demo=False))
with app.state.db.session() as s:
 for cid,title,h in (('W11-CTX-A','W11 fictional context case A','b'*64),('W11-CTX-B','W11 fictional context case B','c'*64)):
  if get_doc(s,CaseRow,cid,cid) is None:
   put_doc(s,CaseRow,cid,cid,{'caseId':cid,'title':title,'schemaVersion':'1.0.0','accidentType':'Collision','isFictionalDemo':True,'caseEpochUtc':'2026-01-01T00:00:00Z','incidentTimeUtc':'2026-01-01T00:00:00Z','incidentLocation':{'lonDeg':121,'latDeg':31},'displayTimeZoneOffsetMinutes':0})
   put_doc(s,EvidenceRow,cid,'EV-901',{'caseId':cid,'evidenceId':'EV-901','title':f'Fictional synthetic source for {cid}','sha256':h,'confidentiality':'Restricted'})
if __name__=='__main__':
 import uvicorn
 uvicorn.run(app,fd=int(os.environ['W11_CTX_FD']),log_level='warning')
