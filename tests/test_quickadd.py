from datetime import date

from task_tracker.quickadd import parse, parse_when

TODAY = date(2026, 11, 13)  # Friday
PROJECTS = ["Calibration", "SLAM Arena", "Admin"]


def test_parse_when():
    assert parse_when("today", TODAY) == TODAY
    assert parse_when("tomorrow", TODAY) == date(2026, 11, 14)
    assert parse_when("fri", TODAY) == TODAY
    assert parse_when("mon", TODAY) == date(2026, 11, 16)
    assert parse_when("nextweek", TODAY) == date(2026, 11, 16)
    assert parse_when("+3d", TODAY) == date(2026, 11, 16)
    assert parse_when("3", TODAY) == date(2026, 11, 16)
    assert parse_when("2w", TODAY) == date(2026, 11, 27)
    assert parse_when("2026-12-01", TODAY) == date(2026, 12, 1)
    assert parse_when("20.11.", TODAY) == date(2026, 11, 20)
    assert parse_when("1.2.", TODAY) == date(2027, 2, 1)  # past -> next year
    assert parse_when("24.12.2027", TODAY) == date(2027, 12, 24)
    assert parse_when("11-20", TODAY) == date(2026, 11, 20)
    assert parse_when("31.02.", TODAY) is None
    assert parse_when("someday", TODAY) is None


def test_parse_project_and_deadline():
    p = parse("Fix export #calibration !fri", PROJECTS, TODAY)
    assert (p.title, p.project, p.deadline, p.new_project) == (
        "Fix export",
        "Calibration",
        TODAY,
        False,
    )


def test_parse_multiword_project_and_order():
    p = parse("!tomorrow #slam arena plan eval", PROJECTS, TODAY)
    assert (p.title, p.project, p.deadline) == ("plan eval", "SLAM Arena", date(2026, 11, 14))


def test_parse_new_and_quoted_project():
    p = parse("Do thing #Thesis", PROJECTS, TODAY)
    assert (p.project, p.new_project) == ("Thesis", True)
    p = parse('Do thing #"Big Project" now', PROJECTS, TODAY)
    assert (p.title, p.project, p.new_project) == ("Do thing now", "Big Project", True)


def test_parse_plain_and_bad_date():
    p = parse("  just a   title ", PROJECTS, TODAY)
    assert (p.title, p.project, p.deadline) == ("just a title", None, None)
    p = parse("Call Bob !someday", PROJECTS, TODAY)
    assert p.bad_date == "someday" and p.title == "Call Bob !someday"
    p = parse("Issue #42 tracker", [], TODAY)  # '#42' becomes a project; acceptable
    assert p.project == "42"


def test_parse_urgent():
    p = parse("Call vendor !! #admin !fri", PROJECTS, TODAY)
    assert (p.title, p.project, p.deadline, p.urgent) == ("Call vendor", "Admin", TODAY, True)
    p = parse("!! Fix build", PROJECTS, TODAY)
    assert (p.title, p.urgent, p.bad_date) == ("Fix build", True, None)
    assert not parse("Wow!! nice", PROJECTS, TODAY).urgent  # only a standalone !!
