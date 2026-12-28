"""Number handling: text numbers are not guessed at, and NaN/Infinity are refused."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agentic.values import coerce_value
from packs.loader import Question
from questionnaire.validation import _validate_one

PASS, FAIL = 0, 0


def check(label, fn):
    global PASS, FAIL
    try:
        fn()
        PASS += 1
        print(f"  ok        {label}")
    except AssertionError as e:
        FAIL += 1
        print(f"  FAILED    {label}: {e}")


def num(value):
    return coerce_value("number", None, value)


def accepts(value, expected):
    ok, got, problem = num(value)
    assert ok, f"{value!r} refused: {problem}"
    assert got == expected and type(got) is type(expected), f"{value!r} gave {got!r}"


def refuses(value):
    ok, got, problem = num(value)
    assert not ok, f"{value!r} was accepted as {got!r}"
    assert problem


print("Text numbers that must keep working")
check("plain integer text", lambda: accepts("42", 42))
check("negative decimal text", lambda: accepts("-3.5", -3.5))
check("thousands separators", lambda: accepts("1,234", 1234))
check("thousands separators with decimals", lambda: accepts("1,234,567.50", 1234567.5))
check("surrounding spaces", lambda: accepts("  12 ", 12))
check("exponent form", lambda: accepts("1e3", 1000.0))
check("leading dot decimal", lambda: accepts(".5", 0.5))
check("real numbers pass through", lambda: accepts(7, 7))

print("Text numbers that used to be misread")
check("'1,5' is refused, not turned into 15", lambda: refuses("1,5"))
check("'1,2,3' is refused, not turned into 123", lambda: refuses("1,2,3"))
check("'12,34' is refused", lambda: refuses("12,34"))
check("'1_000' is refused", lambda: refuses("1_000"))
check("Arabic-Indic digits are refused", lambda: refuses("\u0663"))
check("'nan' is refused", lambda: refuses("nan"))
check("'inf' is refused", lambda: refuses("inf"))
check("a huge exponent is refused", lambda: refuses("1e999"))
check("a huge integer text is refused, not a crash", lambda: refuses("9" * 5000))
check("empty-looking text is refused", lambda: refuses("   "))
check("a number list is refused", lambda: refuses([1, 2]))

print("Questionnaire numbers")
Q = Question(id="n", label="N", type="number", settings_key="n")
check("a normal number passes", lambda: _validate_one(Q, 3.5) == [] or (_ for _ in ()).throw(AssertionError("refused")))
check("NaN is refused", lambda: (_validate_one(Q, float("nan")) or (_ for _ in ()).throw(AssertionError("accepted"))))
check("Infinity is refused", lambda: (_validate_one(Q, float("inf")) or (_ for _ in ()).throw(AssertionError("accepted"))))
check("-Infinity is refused", lambda: (_validate_one(Q, float("-inf")) or (_ for _ in ()).throw(AssertionError("accepted"))))
check("a boolean is still refused", lambda: (_validate_one(Q, True) or (_ for _ in ()).throw(AssertionError("accepted"))))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
