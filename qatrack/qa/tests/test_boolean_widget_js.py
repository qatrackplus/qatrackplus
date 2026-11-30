"""A Boolean test must never show "Yes" for a value that is not Yes (#680).

`set_value()` in `qa/js/qa.js` used to check "No" only for the number 0 and
check "Yes" for everything else. A default of `False` reached the page as JSON
`false`, so the test opened showing "Yes", and someone who did not notice would
submit it.

The server now sends Boolean defaults as 0 or 1 (see
`test_views.TestComposite.test_boolean_default_false_is_sent_as_0`), and the
widget accepts `true`/`false` as well as 1/0 and selects nothing for anything
else. There is no JavaScript test runner in this project, so, like
`test_wraparound_formatting.py`, this pins the JavaScript from Python.
"""

import os
import re

from django.conf import settings

QA_JS = os.path.join(settings.PROJECT_ROOT, 'qa', 'static', 'qa', 'js', 'qa.js')

# From the start of set_value() to the next test type's arm.
BOOLEAN_ARM = re.compile(
    r'this\.set_value = function.*?if \(tt === QAUtils\.BOOLEAN\)\{(?P<arm>.*?)\}else if \(\s*tt === QAUtils\.STRING',
    re.DOTALL,
)


def boolean_arm():
    with open(QA_JS, encoding='utf8') as f:
        match = BOOLEAN_ARM.search(f.read())
    assert match, "could not find the Boolean arm of set_value() in qa.js; this test is checking the wrong thing"
    return match.group('arm')


class TestBooleanSetValue:

    def test_false_is_no(self):
        assert 'value === false' in boolean_arm()

    def test_true_is_yes(self):
        assert 'value === true' in boolean_arm()

    def test_yes_is_not_the_fallback(self):
        """The old code checked Yes for anything that was not exactly 0."""
        assert '!self.inputs[0].checked' not in boolean_arm()
