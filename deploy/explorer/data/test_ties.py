from ties import DEPARTMENTS, SUBJECT_PARTS, top, wide


def test_the_top_of_a_line_is_its_department_even_when_the_line_loops():
    up = {
        "agency/office": "agency/bureau",
        "agency/bureau": "agency/department",
        "agency/a": "agency/b",
        "agency/b": "agency/a",
    }
    assert top("agency/office", up) == "agency/department"
    assert top("agency/alone", up) == "agency/alone"
    assert top("agency/a", up) in ("agency/a", "agency/b")


def test_a_law_is_wide_by_departments_and_not_by_parts():
    many = [[f"agency/{n}", "usc/5-552", "usc/33-1251"] for n in range(DEPARTMENTS + 1)]
    many = [part if n < DEPARTMENTS else part[:2] for n, part in enumerate(many)]
    one = [["agency/0", "usc/42-7401"]] * 50
    assert wide(many + one, {}) == {"usc/5-552"}
    # Offices of one department count once.
    assert wide(many, {f"agency/{n}": "agency/top" for n in range(DEPARTMENTS + 1)}) == set()


def test_a_subject_is_wide_by_parts_and_not_by_departments():
    many = [[f"agency/{n}", "fr-topic/oil"] for n in range(DEPARTMENTS + 1)]
    more = [["agency/0", "fr-topic/penalties"]] * (SUBJECT_PARTS + 1)
    assert wide(many + more, {}) == {"fr-topic/penalties"}
