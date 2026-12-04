"""Salary display and conversion (review issue 5, 2026-12-05).

latch.bio roles showed "₹106–106L": a posting that states one figure ("$120K") is stored min ==
max. The page now shows one value; "up to" / "from" when only one bound is known; and both bounds of
a range are converted at the same rate, never swapped or duplicated.
"""

from __future__ import annotations

import pytest

from jobhunter import normalize as norm


@pytest.mark.parametrize("lo,hi,label", [
    (105.6, 105.6, "₹106L"),
    (105.6, 158.4, "₹106–158L"),
    (None, 132.0, "up to ₹132L"),
    (88.0, None, "from ₹88L"),
    (158.4, 105.6, "₹106–158L"),        # a swapped pair is shown in order
    (None, None, None),
])
def test_pay_label(lo, hi, label):
    assert norm.pay_label(lo, hi) == label


@pytest.mark.parametrize("text,lo,hi", [
    ("$120K–$180K", 105.6, 158.4),       # both bounds converted at ₹88/$ — the page's ₹158.4 top is right
    ("$140K – $180K", 123.2, 158.4),
    ("220-300k USD", 193.6, 264.0),
    ("$120K", 105.6, 105.6),
    ("up to $150K", None, 132.0),
    ("from $100,000", 88.0, None),
    ("$100K+", 88.0, None),
    ("Salary: upto 30 LPA", None, 30.0),
    ("₹12 - 18 LPA", 12.0, 18.0),
])
def test_parse_keeps_each_bound_where_it_belongs(text, lo, hi):
    s = norm.parse_salary(text)
    assert (s.min_lpa, s.max_lpa) == (lo, hi)
    if lo is not None and hi is not None:
        assert lo <= hi
