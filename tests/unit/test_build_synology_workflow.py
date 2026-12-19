"""Structural checks for the Synology build and release workflow."""

from pathlib import Path

import yaml


WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/build.yml"


def _synology_steps():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return workflow["jobs"]["build-synology"]["steps"]


def test_build_synology_job_exists():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert "build-synology" in workflow["jobs"]


def test_build_synology_calls_packaging_script():
    assert any("synology/build_spk.sh" in step.get("run", "") for step in _synology_steps())


def test_build_synology_audits_strictly():
    assert any(
        "python scripts/audit_spk_artifact.py" in step.get("run", "")
        and "--strict" in step["run"]
        and "--max-mb" in step["run"]
        for step in _synology_steps()
    )


def test_release_asset_name_has_no_build_number():
    copy_commands = [
        line.strip()
        for step in _synology_steps()
        for line in step.get("run", "").splitlines()
        if line.strip().startswith("cp synology/out/OpenAver-")
    ]
    assert copy_commands == [
        "cp synology/out/OpenAver-${{ steps.ver.outputs.spk_version }}-fat.spk "
        "OpenAver-v${{ steps.ver.outputs.app_version }}-Synology-beta.spk"
    ]


def test_release_upload_is_tag_only():
    assert any(
        step.get("uses") == "softprops/action-gh-release@v2"
        and step.get("if") == "startsWith(github.ref, 'refs/tags/')"
        for step in _synology_steps()
    )


def test_release_builds_fetch_vendor_before_packaging():
    def valid(steps, command):
        builds = [i for i, s in enumerate(steps) if command in s.get('run', '')]
        fetches = [i for i, s in enumerate(steps) if 'if' not in s and 'continue-on-error' not in s and any('scripts/fetch_vendor.py' in line and '--check' not in line and '||' not in line and not line.lstrip().startswith('#') for line in s.get('run', '').splitlines())]
        return bool(builds and fetches and fetches[0] < builds[0])

    fetch = {'run': 'python scripts/fetch_vendor.py'}
    build = {'run': 'python build.py'}
    assert not valid([build], 'python build.py')
    assert not valid([build, fetch], 'python build.py')
    assert not valid([{'run': 'python scripts/fetch_vendor.py --check'}, {'run': '# python scripts/fetch_vendor.py'}, {'run': 'python scripts/fetch_vendor.py', 'continue-on-error': True}, build], 'python build.py')
    assert not valid([{'run': 'python scripts/fetch_vendor.py || true'}, {'run': 'python scripts/fetch_vendor.py', 'if': 'false'}, build], 'python build.py')
    assert not valid([fetch], 'python build.py')
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    for job, command in [('build-windows-x64', 'python build.py'), ('build-macos-arm64', 'python build_macos.py'), ('build-synology', 'synology/build_spk.sh')]:
        assert valid(workflow['jobs'][job]['steps'], command)
    for job in workflow['jobs'].values():
        for step in job.get('steps', []):
            run = step.get('run', '')
            assert '--no-vendor-check' not in run
            if str(step.get('uses', '')).startswith('softprops/action-gh-release@') or 'gh release' in run:
                assert step.get('if') == "startsWith(github.ref, 'refs/tags/')"
