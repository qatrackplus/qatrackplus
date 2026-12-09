"""A Boolean test must never show "Yes" for a value that is not Yes (#680).

`set_value()` in `qa/js/qa.js` used to check "No" only for the number 0 and
check "Yes" for everything else. A default of `False` reached the page as JSON
`false`, so the test opened showing "Yes", and someone who did not notice would
submit it.

The server now sends Boolean defaults as 0 or 1 (see
`test_views.TestComposite.test_boolean_default_false_is_sent_as_0`). The widget
still turns a JS boolean into 1/0, because autosaves made before the fix hold
one. Only exactly 0 or 1 then selects a radio, chosen by its `value` attribute;
anything else selects nothing.

There is no JavaScript test runner in this project, so, like
`test_wraparound_formatting.py`, this pins the JavaScript from Python. Any such
pin has to look at the source text. Each assertion below names one mechanism
rather than a particular way of writing the branch, so the code can be
reworded without breaking them, as long as it keeps working the same way.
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


def boolean_code():
    """The Boolean arm without its // comments, so a comment can neither satisfy a pin nor break one."""
    return re.sub(r'//[^\n]*', '', boolean_arm())


class TestBooleanSetValue:

    def test_js_booleans_are_converted(self):
        """`false` from an older autosave must count as No, not fall through to nothing or Yes."""
        assert re.search(r'typeof value === ["\']boolean["\']', boolean_arm())

    def test_radio_is_chosen_by_its_value(self):
        """Select the radio whose value matches, not one picked by its position."""
        arm = boolean_arm()
        assert '[value=' in arm
        assert not re.search(r'self\.inputs\[[^\]]*\]', arm), 'a radio is still picked by its index'

    def test_yes_is_not_the_fallback(self):
        """The old code checked Yes for anything that was not exactly 0."""
        assert '!self.inputs[0].checked' not in boolean_arm()

    def test_only_exactly_0_or_1_is_accepted(self):
        """`2` and `"1"` are not Yes: 0 and 1 are each compared strictly, and nothing is compared loosely."""
        code = boolean_code()
        assert re.search(r'value === 0\b', code), '0 is not compared strictly'
        assert re.search(r'value === 1\b', code), '1 is not compared strictly'
        assert not re.search(r'(?<![=!])[=!]=(?!=)', code), 'a loose == or != lets "1" and "" through'

    def test_any_other_value_becomes_null(self):
        """What is left over is stored as no answer, never as Yes."""
        assert re.search(r'self\.value = [^;]*\bnull\s*;', boolean_code())

    def test_radios_are_cleared_before_one_is_selected(self):
        """A value that selects nothing must not leave an earlier Yes on the page."""
        code = boolean_code()
        clear = re.search(r'self\.inputs\.prop\(\s*["\']checked["\']\s*,\s*false\s*\)', code)
        assert clear, 'the radios are never cleared'
        assert clear.start() < code.index('[value='), 'the radios are cleared only after one is selected'
