"""Release-note files in ``changes/``: the names and contents a release can merge.

The rules are in ``changes/README.md``. ``scripts/check_release_notes.py`` applies them to
the files themselves, in the *Release notes* workflow, so a misnamed file fails that one
job rather than stopping every ``pytest -x`` run.
"""

from pathlib import Path

import pytest

from scripts.check_release_notes import NOTE_NAME, note_file_problems

NOTES_DIR = Path(__file__).resolve().parents[3] / 'changes'
BULLET = '* **QA**: Corrected a display.\n'


def test_the_folder_and_its_readme_exist():
    assert (NOTES_DIR / 'README.md').is_file()


@pytest.mark.parametrize(
    'text, ok',
    [
        ('* **QA**: Corrected a display.\n', True),
        ('* **QA**: Corrected a display.\n  A second paragraph.\n', True),
        ('* **QA**: Corrected a display.\n## 9.0\n', False),
        ('* **QA**: Corrected a display.\n   ## 9.0\n', False),
        ('No bullet at all.\n', False),
    ],
)
def test_the_content_rule(text, ok):
    assert (note_file_problems('nsmela_docker-port.md', text) == []) is ok


@pytest.mark.parametrize(
    'name, ok',
    [
        ('nsmela_docker-port.md', True),
        ('crcrewso_tz-rules-2026f.md', True),
        ('some-user_x.md', True),
        ('nsmela_docker_port.md', False),
        ('nsmela_Docker-Port.md', False),
        ('nsmela_docker-port.txt', False),
        ('docker-port.md', False),
        ('-nsmela_docker-port.md', False),
        ('README.md', False),
        ('sub/nsmela_docker-port.md', False),
    ],
)
def test_the_name_rule(name, ok):
    assert bool(NOTE_NAME.match(name)) is ok
    assert (note_file_problems(name, BULLET) == []) is ok
