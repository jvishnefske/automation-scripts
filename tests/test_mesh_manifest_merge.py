"""Protect hardening and CNPG integration across mesh manifest changes."""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / 'flux/makeict'
PREVIEW = REPO / 'flux/makeict-preview'
WORKFLOWS = REPO / '.github/workflows'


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


def _documents(directory):
    kustomization = yaml.safe_load((directory / 'kustomization.yaml').read_text())
    documents = []
    for resource in kustomization['resources']:
        if resource.endswith('.yaml'):
            documents += [doc for doc in yaml.safe_load_all((directory / resource).read_text()) if doc]
    return kustomization, documents


def _names(documents, kind):
    return {doc['metadata']['name'] for doc in documents if doc['kind'] == kind}


def _pod_specs(documents):
    return {doc['metadata']['name']: doc['spec']['template'] for doc in documents if doc['kind'] == 'Deployment'}


def _required_secrets(pod):
    """Secrets a pod cannot start without (the cause of CreateContainerConfigError when absent)."""
    needed = set()
    for container in pod['spec'].get('initContainers', []) + pod['spec']['containers']:
        for entry in container.get('env', []):
            ref = entry.get('valueFrom', {}).get('secretKeyRef')
            if ref and not ref.get('optional'):
                needed.add(ref['name'])
        for source in container.get('envFrom', []):
            ref = source.get('secretRef')
            if ref and not ref.get('optional'):
                needed.add(ref['name'])
    for volume in pod['spec'].get('volumes', []):
        if 'secret' in volume and not volume['secret'].get('optional'):
            needed.add(volume['secret']['secretName'])
    return needed


def test_every_volume_source_exists_in_the_bundle():
    """A volume naming a missing ConfigMap or Secret leaves the pod in PodInitializing for good."""
    _, documents = _documents(ROOT)
    config_maps, claims = _names(documents, 'ConfigMap'), _names(documents, 'PersistentVolumeClaim')
    for name, pod in _pod_specs(documents).items():
        for volume in pod['spec'].get('volumes', []):
            assert 'secret' not in volume, f'{name}: volume {volume["name"]} needs an out-of-band Secret'
            if 'configMap' in volume:
                assert volume['configMap']['name'] in config_maps, name
            if 'persistentVolumeClaim' in volume:
                assert volume['persistentVolumeClaim']['claimName'] in claims, name


def test_wiki_runs_on_the_postgres_schema_its_installer_creates():
    _, documents = _documents(ROOT)
    settings = next(doc for doc in documents if doc['kind'] == 'ConfigMap' and 'LocalSettings.php' in doc['data'])
    assert '$wgDBmwschema = "mediawiki";' in settings['data']['LocalSettings.php']
    init = _pod_specs(documents)['wiki']['spec']['initContainers'][0]
    # The "already installed?" query needs the real settings, away from the installer's directory.
    assert {'name': 'localsettings', 'mountPath': '/config', 'readOnly': True} in init['volumeMounts']
    assert 'MW_CONFIG_FILE=/config/LocalSettings.php' in init['args'][0]
    dockerfile = (ROOT / 'wiki-image/Dockerfile').read_text()
    assert 'docker-php-ext-install' in dockerfile
    assert 'pgsql' in dockerfile
    assert 'FROM docker.io/library/mediawiki:1.43.0@sha256:' in dockerfile


def test_wiki_serves_as_an_unprivileged_user():
    dockerfile = (ROOT / 'wiki-image/Dockerfile').read_text()
    assert dockerfile.rstrip().endswith('USER www-data')
    assert 'Listen 8080' in dockerfile
    _, documents = _documents(ROOT)
    pod = _pod_specs(documents)['wiki']['spec']
    assert pod['securityContext'] == {'fsGroup': 33}
    container = pod['containers'][0]
    assert container['ports'] == [{'name': 'http', 'containerPort': 8080}]
    assert container['readinessProbe']['httpGet']['port'] == 8080
    service = next(doc for doc in documents if doc['kind'] == 'Service' and doc['metadata']['name'] == 'wiki')
    # The mesh route keeps pointing at port 80 of the Service.
    assert service['spec']['ports'][0]['port'] == 80
    assert service['spec']['ports'][0]['targetPort'] == 8080


def test_talk_does_not_recompile_assets_at_start():
    _, documents = _documents(ROOT)
    env = _pod_specs(documents)['talk']['spec']['containers'][0]['env']
    assert {'name': 'DISCOURSE_PRECOMPILE_ASSETS', 'value': 'no'} in env


def test_preview_supplies_what_the_bundle_expects_from_the_cluster():
    _, documents = _documents(ROOT)
    out_of_band = set()
    for pod in _pod_specs(documents).values():
        out_of_band |= _required_secrets(pod) - _names(documents, 'Secret')
    assert out_of_band == {'talk-pg-app', 'wiki-pg-app'}

    preview, preview_documents = _documents(PREVIEW)
    assert '../makeict' in preview['resources']
    assert preview['namespace'] == 'makeict'
    assert preview['generatorOptions'] == {'disableNameSuffixHash': True}
    generated = {entry['name']: entry for entry in preview['secretGenerator']}
    assert out_of_band <= set(generated)
    # Generated from files written per run: no password literal may sit in the repo.
    for entry in generated.values():
        assert set(entry) == {'name', 'envs'}

    database = _pod_specs(preview_documents)['preview-pg']
    assert _required_secrets(database) <= set(generated)
    # Like the CloudNativePG pods, outside the mesh: the apps reach 5432 around their sidecars.
    assert database['metadata']['annotations']['sidecar.istio.io/inject'] == 'false'
    assert database['spec']['automountServiceAccountToken'] is False
    assert 'volumes' in database['spec']
    assert all('persistentVolumeClaim' not in volume for volume in database['spec']['volumes'])
    assert '@sha256:' in database['spec']['containers'][0]['image']
    services = {doc['metadata']['name']: doc for doc in preview_documents if doc['kind'] == 'Service'}
    # The hosts gen-preview-secrets.sh writes, as CloudNativePG names its read-write Service.
    assert set(services) == {'talk-pg-rw', 'wiki-pg-rw'}
    for service in services.values():
        assert service['spec']['selector'] == database['metadata']['labels']
        assert service['spec']['ports'][0]['name'].startswith('tcp-')
    script = (PREVIEW / 'gen-preview-secrets.sh').read_text()
    assert 'app_secret talk-pg discourse' in script
    assert 'app_secret wiki-pg wiki' in script
    assert '/dev/urandom' in script
    assert 'flux/makeict-preview/*.env' in (REPO / '.gitignore').read_text().splitlines()


def test_not_ready_preview_fails_the_check():
    job = yaml.safe_load((WORKFLOWS / 'ci.yml').read_text())['jobs']['cloud-status']
    preview = next(step for step in job['steps'] if step.get('with', {}).get('command') == 'preview')
    assert preview['uses'].startswith('jvishnefske/minimal-viable-cloud@')
    options = preview['with']
    assert options['fail-on-error'] == 'true'
    assert options['manifests-path'] == 'flux/makeict-preview'
    assert options['probe-file'] == 'screenshots/sites.tsv'
    assert 'continue-on-error' not in preview
    assert 'continue-on-error' not in job

    runs = [step.get('run', '') for step in job['steps']]
    before = runs[: job['steps'].index(preview)]
    assert any('flux/makeict-preview/gen-preview-secrets.sh' in run for run in before)
    # The image the overlay swaps in is the one this job builds and loads into the cluster.
    overlay, _ = _documents(PREVIEW)
    wiki = next(image for image in overlay['images'] if image['newName'].endswith('makeict-wiki'))
    local_image = f"{wiki['newName']}:{wiki['newTag']}"
    assert options['load-images'] == local_image
    assert any(f'docker build --tag {local_image} flux/makeict/wiki-image' in run for run in before)
    base, _ = _documents(ROOT)
    published = next(image for image in base['images'] if image['name'] == 'makeict-wiki')
    assert wiki['name'] == published['newName']


def test_publish_pins_the_wiki_image_it_built():
    base, _ = _documents(ROOT)
    published = next(image for image in base['images'] if image['name'] == 'makeict-wiki')
    assert published['newName'] == 'ghcr.io/jvishnefske/automation-scripts-wiki'
    assert published['digest'] == 'sha256:' + '0' * 64
    assert 'newTag' not in published

    jobs = yaml.safe_load((WORKFLOWS / 'publish.yml').read_text())['jobs']
    assert 'wiki-image' in jobs['flux-artifact']['needs']
    assert jobs['wiki-image']['outputs']['digest'] == '${{ steps.digest.outputs.digest }}'
    build = next(step for step in jobs['wiki-image']['steps'] if step.get('id') == 'build')
    assert build['with']['context'] == 'flux/makeict/wiki-image'
    pin = next(step for step in jobs['flux-artifact']['steps'] if 'wiki image digest' in step.get('name', ''))
    assert pin['env'] == {'DIGEST': '${{ needs.wiki-image.outputs.digest }}'}
    assert 's/digest: sha256:0{64}/digest: ${DIGEST}/' in pin['run']
    assert 'flux/makeict/kustomization.yaml' in pin['run']
    # Exactly one placeholder for that substitution to replace.
    assert (ROOT / 'kustomization.yaml').read_text().count('digest: sha256:' + '0' * 64) == 1
