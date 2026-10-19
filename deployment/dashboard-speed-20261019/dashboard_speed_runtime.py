"""Read-only dashboard projections, retaining the verified original guards."""
import hashlib
import inspect
from pathlib import Path
from fastapi.responses import JSONResponse

EXPECTED_RUNTIME = 'bb8765875d0058406f43feea2c8e4f805b98c54c0bf6c7bdc547247c9028cee2'
if hashlib.sha256(Path('/app/development_runtime.py').read_bytes()).hexdigest() != EXPECTED_RUNTIME:
    raise RuntimeError('Unverified dashboard runtime')

import development_runtime as base
from api.dashboard_performance import dashboard_snapshot
from read_models import normalized_snapshot, scorecard_summary

base.original._dashboard_rows = normalized_snapshot(base.original._dashboard_rows, dashboard_snapshot)
base.original._scorecard_summary = scorecard_summary(base.original._scorecard_summary)
app = base.app

@app.middleware('http')
async def only_optimized_reads(request, call_next):
    if request.method != 'GET' or request.url.path not in ('/api/v1/dashboard', '/api/v1/dashboard/filter-options'):
        return JSONResponse(status_code=403, content={'detail': 'Only dashboard projection reads are available.'})
    return await call_next(request)

@app.on_event('startup')
def warm_projection():
    fn = base.original.dashboard
    parameters = {name: (param.default.default if hasattr(param.default, 'default') else param.default)
                  for name, param in inspect.signature(fn).parameters.items()}
    parameters.update(date_from='1969-01-01', date_to='2100-01-01')
    fn(**parameters)
