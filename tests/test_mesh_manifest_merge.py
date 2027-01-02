"""Protect hardening and CNPG integration across mesh manifest changes."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1] / 'flux/makeict'

MEDIAWIKI_DEFAULT_SKIN = 'vector-2022'
# MediaWiki skin key -> directory/package name passed to wfLoadSkin() / wfLoadSkins().
SKIN_PACKAGES = {
    'vector-2022': 'Vector',
    'vector': 'Vector',
    'minerva': 'MinervaNeue',
    'minervaneue': 'MinervaNeue',
    'monobook': 'MonoBook',
    'timeless': 'Timeless',
}


def _strip_php_comments(php_source):
    without_blocks = re.sub(r'/\*.*?\*/', '', php_source, flags=re.DOTALL)
    lines = []
    for line in without_blocks.splitlines():
        if line.lstrip().startswith(('#', '//')):
            continue
        lines.append(line)
    return '\n'.join(lines)


def _wiki_skin_config(php_source):
    active = _strip_php_comments(php_source)
    default_matches = re.findall(r"""^\s*\$wgDefaultSkin\s*=\s*['"]([^'"]+)['"]\s*;""", active, flags=re.MULTILINE)
    default_skin = default_matches[-1] if default_matches else MEDIAWIKI_DEFAULT_SKIN

    loaded = set(re.findall(r"""^\s*wfLoadSkin\(\s*['"]([^'"]+)['"]\s*\)\s*;""", active, flags=re.MULTILINE))
    for group in re.findall(r"""^\s*wfLoadSkins\(\s*\[([^\]]*)\]\s*\)\s*;""", active, flags=re.MULTILINE):
        loaded.update(re.findall(r"""['"]([^'"]+)['"]""", group))
    return default_skin, loaded


def _default_skin_is_loaded(php_source):
    default_skin, loaded = _wiki_skin_config(php_source)
    expected = SKIN_PACKAGES.get(default_skin.lower(), default_skin)
    return expected in loaded or expected.lower() in {skin.lower() for skin in loaded}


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


def test_wiki_loads_its_default_skin():
    documents = [doc for doc in yaml.safe_load_all((ROOT / 'wiki.yaml').read_text()) if doc]
    settings = next(
        doc for doc in documents if doc.get('kind') == 'ConfigMap' and 'LocalSettings.php' in doc.get('data', {})
    )['data']['LocalSettings.php']
    default_skin, loaded = _wiki_skin_config(settings)
    expected = SKIN_PACKAGES.get(default_skin.lower(), default_skin)
    assert _default_skin_is_loaded(settings), (
        f'LocalSettings.php uses default skin {default_skin!r} (package {expected!r}) but only loads {sorted(loaded)!r}'
    )


def test_wiki_skin_check_catches_unloaded_and_commented_skins():
    assert not _default_skin_is_loaded('<?php\n$wgSitename = "MakeICT Wiki";\n')
    assert not _default_skin_is_loaded("<?php\n# wfLoadSkin( 'Vector' );\n// wfLoadSkin( 'Vector' );\n")
    assert not _default_skin_is_loaded("<?php\n/* wfLoadSkin( 'Vector' ); */\n")
    assert _default_skin_is_loaded("<?php\nwfLoadSkin( 'Vector' );\n")
    assert _default_skin_is_loaded("<?php\nwfLoadSkins( [ 'Vector', 'MinervaNeue' ] );\n$wgDefaultSkin = 'minerva';\n")
    assert not _default_skin_is_loaded("<?php\nwfLoadSkin( 'Vector' );\n$wgDefaultSkin = 'timeless';\n")
