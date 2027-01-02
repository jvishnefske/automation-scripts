"""The screenshot workflow brings its own cluster (capture.sh itself: ci/test-screenshots.sh)."""

from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github/workflows'


def _jobs(workflow):
    return yaml.safe_load((WORKFLOWS / workflow).read_text())['jobs']


def _preview(steps):
    return next(step for step in steps if step.get('with', {}).get('command') == 'preview')


def test_workflow_boots_the_cluster_it_screenshots():
    """The self-hosted runner it used to run on has no cluster, so no ingress to browse through."""
    jobs = _jobs('screenshots.yml')
    assert jobs['capture']['runs-on'] == 'ubuntu-latest'
    steps = jobs['capture']['steps']
    preview = _preview(steps)
    assert preview['with']['keep-cluster'] == 'true'
    assert preview['with']['fail-on-error'] == 'true'
    shoot = next(step for step in steps if 'screenshots/capture.sh' in step.get('run', ''))
    assert steps.index(preview) < steps.index(shoot)
    outputs = f"steps.{preview['id']}.outputs"
    assert shoot['env'] == {
        'SCREENSHOT_INGRESS_ADDR': '${{ ' + outputs + '.ingress-address }}',
        'SCREENSHOT_INGRESS_PORT': '${{ ' + outputs + '.ingress-port }}',
    }
    # Screenshots are still taken when a workload is not Ready, and only master publishes them.
    assert shoot['if'] == '${{ !cancelled() }}'
    assert "github.ref == 'refs/heads/master'" in jobs['deploy']['if']


def test_workflow_previews_what_the_pre_merge_check_previews():
    ours = _jobs('screenshots.yml')['capture']['steps']
    theirs = _jobs('ci.yml')['cloud-status']['steps']
    differ = {'comment-title', 'comment-on-pr'}
    mine, merged = _preview(ours), _preview(theirs)
    assert mine['uses'] == merged['uses']
    assert {key: value for key, value in mine['with'].items() if key not in differ} == {
        key: value for key, value in merged['with'].items() if key not in differ
    }
    assert mine['with']['comment-on-pr'] == 'false'
    before = [step['run'] for step in ours[: ours.index(mine)] if 'run' in step]
    assert before == [step['run'] for step in theirs[: theirs.index(merged)] if 'run' in step]


def test_capture_script_is_tested_and_linted_before_merge():
    jobs = _jobs('ci.yml')
    runs = [step.get('run', '') for job in ('test', 'deploy-lint') for step in jobs[job]['steps']]
    assert any('sh ci/test-screenshots.sh' in run for run in runs)
    shellcheck = next(run for run in runs if run.startswith('shellcheck '))
    for script in ('screenshots/capture.sh', 'screenshots/gallery.sh', 'ci/test-screenshots.sh'):
        assert script in shellcheck.split()
