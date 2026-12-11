"""Owned loopback service on a NEW data dir, seeded ONLY by the repository's built-in synthetic demo seed (seed_demo=True:
service/mcis_service/seed/lily_mary.py etc.). No prior database is copied. Synthetic acceptance only."""
import os
from pathlib import Path
from mcis_service.main import create_app
from mcis_service.config import Settings
root = Path(os.environ['W16_DATA'])
app = create_app(Settings(data_dir=root, db_url=f"sqlite:///{root/'mcis.db'}", seed_demo=True))
