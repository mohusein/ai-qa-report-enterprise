import copy
import json
import os
import subprocess
import uuid

import pytest

from deployment.worker_runtime import release_networking, reconcile_networks


def container(networks, database='qa_dev', host='database', running=True):
    return {'Id': 'worker-id', 'Config': {'Env': [
        f'DATABASE_URL=postgresql://private:secret@{host}:5432/{database}']},
        'HostConfig': {'NetworkMode': 'qa-report_default', 'RestartPolicy': {'Name': 'unless-stopped'}},
        'NetworkSettings': {'Networks': {n: {'IPAddress': '172.20.0.5', 'Aliases': ['old-name']} for n in networks}},
        'State': {'Running': running}}


def test_replacement_keeps_secondary_database_network_without_copying_endpoint_identity():
    worker = container(['qa-report_default'])
    api = container(['qa-transfer-dev', 'qa-report_default'])
    before = copy.deepcopy((worker, api))
    result = release_networking(worker, api)
    assert result['NetworkingConfig']['EndpointsConfig'] == {'qa-report_default': {}, 'qa-transfer-dev': {}}
    assert result['HostConfig']['RestartPolicy'] == {'Name': 'unless-stopped'}
    assert (worker, api) == before


def test_dry_run_does_not_touch_docker_or_start_processing():
    result = reconcile_networks(container(['qa-report_default']),
                                container(['qa-report_default', 'qa-transfer-dev']),
                                run=lambda *a, **k: pytest.fail('Dry run invoked Docker'))
    assert result == {'missing_networks': ['qa-transfer-dev'], 'applied': False, 'processing_started': False}


def test_repair_connects_only_missing_network_and_is_idempotent():
    worker = container(['qa-report_default'], running=False)
    api = container(['qa-report_default', 'qa-transfer-dev'])
    commands = []
    def run(command, **kwargs):
        commands.append(command)
        worker['NetworkSettings']['Networks'][command[3]] = {}
    reconcile_networks(worker, api, apply=True, run=run)
    reconcile_networks(worker, api, apply=True, run=run)
    assert commands == [['docker', 'network', 'connect', 'qa-transfer-dev', 'worker-id']]
    assert worker['State']['Running'] is False


@pytest.mark.parametrize('field,value', [('database', 'qa_reports'), ('host', 'db')])
def test_database_mismatch_fails_before_any_mutation(field, value):
    with pytest.raises(ValueError, match='targets differ'):
        reconcile_networks(container(['old'], **{field: value}), container(['qa-transfer-dev']),
                           apply=True, run=lambda *a, **k: pytest.fail('Unsafe change'))


@pytest.mark.parametrize('networks,running', [([], True), (['host'], True), (['bridge'], True), (['qa-transfer-dev'], False)])
def test_unusable_reference_fails_closed(networks, running):
    with pytest.raises(ValueError):
        release_networking(container(['old']), container(networks, running=running))


@pytest.mark.skipif(os.getenv('QA_WORKER_NETWORK_DOCKER') != '1', reason='Explicit disposable Docker test opt-in')
def test_real_docker_secondary_network_restores_database_dns():
    prefix = 'qa-worker-network-test-' + uuid.uuid4().hex[:10]
    legacy, database = prefix + '-old', prefix + '-db'
    worker, reference = prefix + '-worker', prefix + '-api'
    image = os.getenv('QA_WORKER_NETWORK_TEST_IMAGE', 'qa-ui-dev-api:latest')
    resources = []
    def docker(*args, check=True):
        return subprocess.run(['docker', *args], check=check, capture_output=True, text=True)
    try:
        for network in (legacy, database):
            docker('network', 'create', network)
            resources.append(('network', network))
        for name, network in ((worker, legacy), (reference, database)):
            aliases = ['--network-alias', 'test-database'] if name == reference else []
            docker('run', '-d', '--name', name, '--network', network, *aliases,
                   '--read-only', '--entrypoint', 'python', '-e',
                   'DATABASE_URL=postgresql://test:test@test-database/qa_test',
                   image, '-c', 'import time; time.sleep(120)')
            resources.append(('container', name))
        lookup = ('exec', worker, 'python', '-c',
                  "import socket; socket.getaddrinfo('test-database',5432)")
        assert docker(*lookup, check=False).returncode != 0
        objects = json.loads(docker('inspect', worker, reference).stdout)
        assert reconcile_networks(*objects)['missing_networks'] == [database]
        reconcile_networks(*objects, apply=True)
        assert docker(*lookup).returncode == 0
        objects = json.loads(docker('inspect', worker, reference).stdout)
        assert reconcile_networks(*objects)['missing_networks'] == []
        assert objects[0]['RestartCount'] == 0
    finally:
        for kind, name in reversed(resources):
            docker(kind, 'rm', *(['-f'] if kind == 'container' else []), name, check=False)
