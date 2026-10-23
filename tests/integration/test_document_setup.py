"""ws.documents.setup, git's part, on real repositories with a fake mdtrack: the drivers set once, packages left out."""
import shutil
import subprocess

import pytest

from ws.documents.setup import git_setup, repositories

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='needs git')
FAKE_MDTRACK = ('#!/bin/sh\n[ "$1" = git-setup ] && git -C "$2" config merge.mdtrack.driver "mdtrack merge-driver" '
                '&& echo "*.trailer.md merge=mdtrack" >>"$2/.gitattributes"\n')


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repos(instance, tmp_path, monkeypatch):
    for root in (instance.renderer, instance.renderer / 'src' / 'pkg', instance.robots_sim):
        root.mkdir(parents=True, exist_ok=True)
        git('init', '-q', str(root))
    (instance.renderer / 'plan.trailer.md').write_text('# p\n')
    (instance.renderer / 'src' / 'pkg' / 'doc.trailer.md').write_text('# d\n')
    tools = tmp_path / 'tools'
    tools.mkdir()
    (tools / 'mdtrack').write_text(FAKE_MDTRACK)
    (tools / 'mdtrack').chmod(0o755)
    path = f'{tools}:/usr/bin:/bin'
    monkeypatch.setenv('PATH', path)
    return path


def describe_git_setup():
    def it_finds_the_repositories_holding_a_trackable_file_packages_excluded(instance, repos):
        assert repositories(instance.context(PATH=repos)) == [str(instance.renderer)]

    def it_sets_the_merge_and_diff_drivers_once(instance, repos):
        said = []
        git_setup(instance.context(PATH=repos), said.append)
        assert said == ['set ~/ws/renderer: merge driver, diff driver (mdtrack cat)']
        assert git('-C', str(instance.renderer), 'config', 'diff.mdtrailer.textconv') == 'mdtrack cat'
        assert '*.trailer.md diff=mdtrailer' in (instance.renderer / '.gitattributes').read_text().split('\n')
        said.clear()
        git_setup(instance.context(PATH=repos), said.append)
        assert said == []

    def it_says_what_is_missing_without_the_tools(instance, repos):
        said = []
        git_setup(instance.context(PATH='/usr/bin:/bin'), said.append)
        assert said[0].startswith('note: mdtrack is not installed') and said[1].startswith('note: neither mdtrailer')
