"""Full portal development entry point, restricted to the isolated Docker DB."""
import os
from pathlib import Path
import sys
from urllib.parse import urlparse

if urlparse(os.environ.get('DATABASE_URL', '')).hostname != 'database':
    raise RuntimeError('Local development requires the isolated Compose database.')

from api.main import app, require_dashboard_access, review_access
from db import get_connection

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deployment/dashboard-speed-20261019'))
from transfer_qa.router import create_router
from transfer_qa.approved_contract import APPROVED_CONTRACT

# Insert before the static frontend mount, which otherwise consumes API paths.
static = [route for route in app.router.routes if getattr(route, 'name', '') == 'frontend']
for route in static:
    app.router.routes.remove(route)
from api.score_review import router as score_review_router, initialize as initialize_score_review
app.on_event('startup')(initialize_score_review)
app.include_router(score_review_router)
app.include_router(create_router(get_connection, require_dashboard_access, review_access,
                                 contract=APPROVED_CONTRACT, enable_writes=False, allowed_ids=[]))
app.router.routes.extend(static)
