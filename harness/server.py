"""Owned loopback service on a NEW data dir. W11ND_SEED_DEMO=1 -> repository built-in synthetic demo seed;
W11ND_SEED_DEMO=0 -> no seed (empty synthetic DB). No prior database is copied. Synthetic acceptance only."""
import os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
root = Path(os.environ['W11ND_DATA'])
app = create_app(Settings(data_dir=root, db_url=f"sqlite:///{root/'mcis.db'}", seed_demo=os.environ.get('W11ND_SEED_DEMO', '1') != '0'))
