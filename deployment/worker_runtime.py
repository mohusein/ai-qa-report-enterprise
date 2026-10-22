"""Preserve database connectivity when replacing a processing container.

Docker's HostConfig.NetworkMode does not include secondary network attachments.
Use the verified portal API as the database/network reference, not an old worker.
This module never starts processing or changes a deployment stop gate.
"""
import argparse
import copy
import json
import subprocess
from urllib.parse import urlsplit


def database_identity(container):
    env = dict(item.split('=', 1) for item in container['Config']['Env'] if '=' in item)
    url = urlsplit(env.get('DATABASE_URL', ''))
    if url.scheme not in ('postgres', 'postgresql') or not url.hostname or not url.path.strip('/'):
        raise ValueError('An explicit PostgreSQL database is required')
    return url.hostname.lower(), url.port or 5432, url.path


def required_networks(worker, reference):
    if database_identity(worker) != database_identity(reference):
        raise ValueError('Worker and portal database targets differ; refusing network changes')
    if not reference['State']['Running']:
        raise ValueError('The portal reference must be running')
    networks = reference['NetworkSettings']['Networks']
    if not networks or any(n in ('host', 'none', 'bridge') for n in networks):
        raise ValueError('Explicit user-defined portal networks are required')
    return sorted(networks)


def release_networking(worker, reference):
    """Return Docker create fields; do not copy IPs, aliases or endpoint IDs."""
    names = required_networks(worker, reference)
    host = copy.deepcopy(worker['HostConfig'])
    host['NetworkMode'] = names[0]
    return {'HostConfig': host,
            'NetworkingConfig': {'EndpointsConfig': {name: {} for name in names}}}


def reconcile_networks(worker, reference, *, apply=False, run=subprocess.run):
    """Attach missing networks idempotently; existing names/state stay intact."""
    names = required_networks(worker, reference)
    existing = worker['NetworkSettings']['Networks']
    missing = [name for name in names if name not in existing]
    if apply:
        for name in missing:
            run(['docker', 'network', 'connect', name, worker['Id']], check=True,
                capture_output=True, text=True)
    return {'missing_networks': missing, 'applied': apply, 'processing_started': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', required=True)
    parser.add_argument('--reference-api', required=True)
    parser.add_argument('--apply', action='store_true', help='Requires deployment approval')
    args = parser.parse_args()
    objects = json.loads(subprocess.check_output(
        ['docker', 'inspect', args.worker, args.reference_api], text=True))
    try:
        print(json.dumps(reconcile_networks(*objects, apply=args.apply)))
    except (ValueError, subprocess.CalledProcessError):
        # Docker inspect and connection errors can include credential-bearing data.
        parser.exit(1, 'Worker network preflight failed; inspect database targets and network attachments.\n')


if __name__ == '__main__':
    main()
