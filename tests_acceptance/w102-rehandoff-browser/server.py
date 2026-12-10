"""Owned loopback service on a given SQLite data dir (seed_demo=False, no fixtures added). DB1 = byte copy of the verified c04d2ce target dir; DB2 = new EMPTY dir. Synthetic acceptance only."""
import os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
root=Path(os.environ['HO_DATA']);root.mkdir(parents=True,exist_ok=True)
app=create_app(Settings(data_dir=root,db_url=f"sqlite:///{root/'mcis.db'}",seed_demo=False))
if __name__=='__main__':
 import uvicorn
 uvicorn.run(app,host='127.0.0.1',port=int(os.environ['HO_PORT']),log_level='warning')
