"""Copy production data into ignored local files; never writes to production."""
import os
import pathlib
import tarfile
import paramiko

root = pathlib.Path(__file__).resolve().parents[1] / 'artifacts/local-dev'
root.mkdir(parents=True, exist_ok=True)
client = paramiko.SSHClient()
client.load_host_keys(os.path.expanduser('~/.ssh/known_hosts'))
client.set_missing_host_key_policy(paramiko.RejectPolicy())
client.connect('192.168.10.185', username='itadmin', password=os.environ.pop('QA_PREVIEW_SSH_PASSWORD'), look_for_keys=False, allow_agent=False, timeout=15)
client.get_transport().set_keepalive(30)
try:
    dump = root / 'production.dump'
    if not dump.exists():
        print('Creating consistent remote database snapshot...', flush=True)
        _, stdout, stderr = client.exec_command('sudo -n docker exec qa-report-internal-db sh -c \'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-acl\'')
        temporary = dump.with_suffix('.partial')
        with temporary.open('wb') as target:
            while block := stdout.read(1024 * 1024):
                target.write(block)
        if stdout.channel.recv_exit_status():
            raise RuntimeError('Remote database snapshot failed: ' + stderr.read().decode()[:300])
        temporary.replace(dump)
        print(f'Database snapshot saved ({dump.stat().st_size // 1048576} MB).', flush=True)
    audio = root / 'audio'
    if not (root / 'audio.complete').exists():
        audio.mkdir(exist_ok=True)
        print('Copying recording files...', flush=True)
        _, stdout, stderr = client.exec_command('sudo -n tar -C /home/itadmin/qa-report/ingested_audio -cf - .')
        with tarfile.open(fileobj=stdout, mode='r|') as archive:
            archive.extractall(audio, filter='data')
        if stdout.channel.recv_exit_status():
            raise RuntimeError('Remote audio copy failed')
        (root / 'audio.complete').write_text('complete\n')
        print('Audio copy complete.', flush=True)
finally:
    client.close()
