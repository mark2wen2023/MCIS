"""Owned loopback service on a NEW EMPTY SQLite data dir (seed_demo=False, no fixtures). The harness creates the dir itself;
no prior database is copied. Synthetic acceptance only."""
import os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
root=Path(os.environ['CE_DATA'])
app=create_app(Settings(data_dir=root,db_url=f"sqlite:///{root/'mcis.db'}",seed_demo=False))
if __name__=='__main__':
 import uvicorn
 uvicorn.run(app,host='127.0.0.1',port=int(os.environ['CE_PORT']),log_level='warning')
