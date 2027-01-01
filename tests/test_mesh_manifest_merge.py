"""Protect hardening and CNPG integration across mesh manifest changes."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1] / 'flux/makeict'


def test_mesh_keeps_hardening_and_database_wiring():
    deployments = {}
    for name in ('www', 'talk', 'wiki'):
        documents = yaml.safe_load_all((ROOT / f'{name}.yaml').read_text())
        deployments[name] = next(doc for doc in documents if doc.get('kind') == 'Deployment')
        pod = deployments[name]['spec']['template']['spec']
        assert pod['automountServiceAccountToken'] is False
        assert 'cpu' in pod['containers'][0]['resources']['limits']
    images = yaml.safe_load((ROOT / 'kustomization.yaml').read_text())['images']
    assert {image['name'] for image in images} >= {'makeict-www', 'makeict-talk', 'makeict-wiki'}
    talk = deployments['talk']['spec']['template']['spec']['containers'][0]
    assert any(entry.get('valueFrom', {}).get('secretKeyRef', {}).get('name') == 'talk-pg-app' for entry in talk['env'])
    wiki = deployments['wiki']['spec']['template']['spec']
    assert wiki['initContainers'][0]['name'] == 'install-schema'
    assert any(
        entry.get('valueFrom', {}).get('secretKeyRef', {}).get('name') == 'wiki-pg-app'
        for entry in wiki['containers'][0]['env']
    )
