"""Read a QA snapshot over existing SSH authentication into ignored local storage."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1] / 'artifacts' / 'local-dev'
ROOT.mkdir(parents=True, exist_ok=True)
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'itadmin@192.168.10.185']

def download(command, destination):
    partial = destination.with_suffix(destination.suffix + '.partial')
    with partial.open('wb') as target:
        subprocess.run(SSH + [command], stdout=target, check=True)
    partial.replace(destination)
    print(destination.name, destination.stat().st_size, 'bytes', flush=True)

if not (ROOT / 'api.env').exists():
    raw = subprocess.check_output(SSH + ["sudo -n docker inspect qa-web --format '{{json .Config.Env}}'"])
    env = dict(item.split('=', 1) for item in json.loads(raw))
    for key in ('DATABASE_URL', 'PGHOST', 'PGPASSWORD', 'POSTGRES_PASSWORD', 'PGOPTIONS'):
        env.pop(key, None)
    env.update(ENABLE_VICIDIAL_FTP_RECORDINGS='false', SPEAKER_PREVIEW_BACKGROUND_PROCESS='false')
    (ROOT / 'api.env').write_text(''.join(k + '=' + v + '\n' for k, v in env.items() if '\n' not in v), encoding='utf-8')
if not (ROOT / 'production.dump').exists():
    download('sudo -n docker exec qa-report-internal-db sh -c \'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-acl\'', ROOT / 'production.dump')
if not (ROOT / 'audio.tar').exists():
    download('sudo -n tar -C /home/itadmin/qa-report/ingested_audio -cf - .', ROOT / 'audio.tar')
audio = ROOT / 'audio'
audio.mkdir(exist_ok=True)
subprocess.run(['tar', '-xf', str(ROOT / 'audio.tar'), '-C', str(audio)], check=True)
print('Local private snapshot ready.', flush=True)
