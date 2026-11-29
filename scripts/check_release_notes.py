"""Refuse a pull request that writes notes into release_notes.md directly.

Notes go in ``changes/<user>_<purpose>.md`` (see ``changes/README.md``). Only a release
adds bullets or headings to ``release_notes.md``, and a release is recognisable because
it deletes the ``changes/`` files it merged and leaves none behind. Each file in
``changes/`` is checked too: its name, and that it holds bullets and no heading.

Usage: ``python scripts/check_release_notes.py <base-ref>``
"""

import re
import subprocess
import sys

NOTES = 'release_notes.md'
# A Markdown bullet (* - +) or ATX heading, indented by up to three spaces.
NOTE_LINE = re.compile(r'^ {0,3}(?:[*+-] |#{1,6}(?: |$))')
# <user>_<purpose>.md: a GitHub handle, then a lowercase, hyphenated slug.
NOTE_NAME = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?_[a-z0-9]+(?:-[a-z0-9]+)*\.md$')


def added_note_lines(diff):
    """Bullets and headings a unified diff of release_notes.md adds."""
    return [
        line[1:]
        for line in diff.splitlines()
        if line.startswith('+') and not line.startswith('+++') and NOTE_LINE.match(line[1:])
    ]


def deleted_change_files(name_status):
    """``changes/`` notes a ``git diff --name-status`` deletes, the README aside."""
    deleted = []
    for line in name_status.splitlines():
        status, _, path = line.partition('\t')
        if status == 'D' and path.startswith('changes/') and path != 'changes/README.md':
            deleted.append(path)
    return deleted


def remaining_change_files(tree_listing):
    """``changes/`` notes still present after the pull request, the README aside."""
    return [p for p in tree_listing.splitlines() if p.startswith('changes/') and p != 'changes/README.md']


def problem(diff, name_status, tree_listing=''):
    """The message to fail with, or None.

    A release deletes the notes it merged and leaves none, so deleting one unrelated
    file is not enough to pass.
    """
    added = added_note_lines(diff)
    if not added:
        return None
    if deleted_change_files(name_status) and not remaining_change_files(tree_listing):
        return None
    return (
        '%s gains %d note line(s), but this is not a release: put them in '
        'changes/<user>_<purpose>.md instead (see changes/README.md).\n  %s'
        % (NOTES, len(added), '\n  '.join(added[:5]))
    )


def note_file_problems(name, text):
    """What is wrong with one ``changes/`` file: its name, no bullet, or a heading."""
    problems = []
    if not NOTE_NAME.match(name):
        problems.append('changes/%s: name it <user>_<purpose>.md, with a lowercase, hyphenated purpose' % name)
    lines = text.splitlines()
    if not any(line.startswith('* ') for line in lines):
        problems.append("changes/%s has no '* ' bullet" % name)
    if any(re.match(r' {0,3}#', line) for line in lines):
        problems.append('changes/%s has a heading; the release decides which version it goes under' % name)
    return problems


class GitError(Exception):
    pass


def git(*args):
    try:
        result = subprocess.run(['git', *args], capture_output=True, text=True)
    except OSError as error:
        raise GitError('could not run git: %s' % error) from error
    if result.returncode:
        raise GitError('git %s failed: %s' % (' '.join(args), result.stderr.strip()))
    return result.stdout


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    span = '%s...HEAD' % argv[0]
    try:
        listing = git('ls-tree', '-r', '--name-only', 'HEAD', '--', 'changes/')
        message = problem(
            git('diff', '-U0', span, '--', NOTES),
            git('diff', '--name-status', span, '--', 'changes/'),
            listing,
        )
        problems = [message] if message else []
        for path in remaining_change_files(listing):
            problems += note_file_problems(path[len('changes/'):], git('show', 'HEAD:%s' % path))
    except GitError as error:
        print(error, file=sys.stderr)
        return 2
    if problems:
        print('\n'.join(problems), file=sys.stderr)
        return 1
    print('%s: no notes added outside a release, and every note file is well formed' % NOTES)
    return 0


if __name__ == '__main__':
    sys.exit(main())
