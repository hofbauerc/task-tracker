from datetime import date, datetime

import pytest

from task_tracker.search import HL_END, HL_START, full_text_search, fuzzy_score, quick_switch
from task_tracker.tasks import (
    DONE,
    LATER,
    NO_DEADLINE,
    OVERDUE,
    THIS_WEEK,
    TODAY,
    WAITING,
    add_update_section,
    group_tasks,
    overdue_count,
)
from task_tracker.vault import Kind, Vault, parse_front_matter, slugify

NOW = datetime(2026, 11, 13, 14, 32)  # a Friday


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path)
    v.ensure_structure()
    return v


def test_slugify():
    assert slugify("Fix calibration export!") == "fix-calibration-export"
    assert slugify("Grüße an Müller") == "grusse-an-muller"
    assert slugify("   ") == "untitled"


def test_create_task_writes_front_matter(vault):
    t = vault.create(Kind.TASK, "Fix: calib export", now=NOW, deadline=date(2026, 11, 20))
    assert t.path == vault.root / "tasks" / "fix-calib-export.md"
    meta, body = parse_front_matter(t.path.read_text())
    assert meta["title"] == "Fix: calib export"
    assert meta["status"] == "todo"
    assert meta["deadline"] == date(2026, 11, 20)
    assert meta["created"] == "2026-11-13T14:32"
    assert "project" not in meta  # empty values are not written
    assert body == ""


def test_daily_note_path_and_collisions(vault):
    a = vault.create(Kind.DAILY, "Standup", now=NOW)
    b = vault.create(Kind.DAILY, "Standup", now=NOW)
    assert a.path == vault.root / "daily/2026/2026-11-13_1432_standup.md"
    assert b.path.name == "2026-11-13_1432_standup-2.md"


def test_scan_roundtrip(vault):
    t = vault.create(Kind.TASK, "Task A", now=NOW, project="Calib")
    t.body = "## 2026-11-13\nhello [[Standup]]\n"
    vault.save(t)
    vault.create(Kind.PAGE, "Useful commands", now=NOW)
    vault.create(Kind.DAILY, "Standup", now=NOW)

    v2 = Vault(vault.root)
    v2.scan()
    assert {i.title for i in v2.all_items()} == {"Task A", "Useful commands", "Standup"}
    task = v2.resolve("task a")
    assert task.kind is Kind.TASK and task.project == "Calib"
    assert task.links == ["Standup"]
    assert v2.projects() == ["Calib"]


def test_rename_on_title_change_fixes_image_links(vault):
    d = vault.create(Kind.DAILY, "Old", now=NOW)
    img = vault.save_attachment(b"png", "png", now=NOW)
    d.body = f"![]({Vault.relative_link(img, d.path)})\n"
    vault.save(d)
    assert "../../attachments/2026/11/2026-11-13_143200.png" in d.body

    d.meta["title"] = "New title"
    d.meta["created"] = "2025-01-02T08:00"  # moves to daily/2025/
    vault.save(d)
    assert d.path == vault.root / "daily/2025/2025-01-02_0800_new-title.md"
    assert not (vault.root / "daily/2026/2026-11-13_1432_old.md").exists()
    # same directory depth -> link unchanged and still valid
    assert (d.path.parent / "../../attachments/2026/11/2026-11-13_143200.png").resolve() == img


def test_rename_task_does_not_clobber_existing(vault):
    vault.create(Kind.TASK, "Alpha", now=NOW)
    b = vault.create(Kind.TASK, "Beta", now=NOW)
    b.meta["title"] = "Alpha"
    vault.save(b)
    assert b.path.name == "alpha-2.md"
    vault.save(b)  # saving again must not keep renaming
    assert b.path.name == "alpha-2.md"


def test_attachment_naming(vault):
    a = vault.save_attachment(b"1", "PNG", now=NOW)
    b = vault.save_attachment(b"2", "png", now=NOW)
    assert a.name == "2026-11-13_143200.png"
    assert b.name == "2026-11-13_143200_2.png"


def test_copy_attachment_keeps_format(vault, tmp_path):
    src = tmp_path / "photo.JPG"
    src.write_bytes(b"jpg")
    dest = vault.copy_attachment(src, now=NOW)
    assert dest.suffix == ".jpg" and dest.read_bytes() == b"jpg" and src.exists()


def test_delete_moves_to_trash(vault):
    d = vault.create(Kind.DAILY, "Gone", now=NOW)
    dest = vault.delete(d)
    assert dest == vault.root / ".trash/daily/2026/2026-11-13_1432_gone.md"
    assert dest.exists() and not d.path.exists()
    assert d not in vault.all_items()


def test_backlinks_and_rename_links(vault):
    task = vault.create(Kind.TASK, "Fix export", now=NOW)
    d = vault.create(Kind.DAILY, "Standup", now=NOW)
    d.body = "Talked about [[fix export]] and [[Fix export|the export]].\n"
    vault.save(d)
    links = vault.backlinks(task)
    assert [i for i, _ in links] == [d]
    assert "Talked about" in links[0][1]
    assert vault.count_links_to("Fix export") == 1

    changed = vault.rename_links("Fix export", "Fix YAML export", exclude=task)
    assert changed == 1
    assert d.body == "Talked about [[Fix YAML export]] and [[Fix YAML export|the export]].\n"
    assert "[[Fix YAML export]]" in d.path.read_text()


def test_set_status_completed(vault):
    t = vault.create(Kind.TASK, "T", now=NOW)
    vault.set_status(t, "done", today=date(2026, 11, 13))
    assert t.completed == date(2026, 11, 13)
    vault.set_status(t, "todo")
    assert t.completed is None


def test_invalid_front_matter_is_tolerated(vault):
    p = vault.root / "notes" / "broken.md"
    p.write_text("---\ntitle: [unclosed\n---\nbody")
    item = vault.load_file(p)
    assert item.title == "broken"


# ------------------------------------------------------------------ grouping


def test_group_tasks(vault):
    today = date(2026, 11, 11)  # Wednesday; week ends Sunday 15th

    def mk(title, **meta):
        return vault.create(Kind.TASK, title, now=NOW, **meta)

    mk("over", deadline=date(2026, 11, 10))
    mk("today", deadline=today)
    mk("week", deadline=date(2026, 11, 15))
    mk("later", deadline=date(2026, 11, 16))
    mk("none")
    mk("wait", status="waiting", deadline=date(2026, 11, 1))
    mk("done-recent", status="done", completed=date(2026, 11, 1))
    mk("done-old", status="done", completed=date(2026, 9, 1))

    groups = dict(group_tasks(vault.of_kind(Kind.TASK), today))
    assert [t.title for t in groups[OVERDUE]] == ["over"]
    assert [t.title for t in groups[TODAY]] == ["today"]
    assert [t.title for t in groups[THIS_WEEK]] == ["week"]
    assert [t.title for t in groups[LATER]] == ["later"]
    assert [t.title for t in groups[NO_DEADLINE]] == ["none"]
    assert [t.title for t in groups[WAITING]] == ["wait"]
    assert [t.title for t in groups[DONE]] == ["done-recent"]
    all_done = dict(group_tasks(vault.of_kind(Kind.TASK), today, show_all_done=True))[DONE]
    assert [t.title for t in all_done] == ["done-recent", "done-old"]
    assert overdue_count(vault.of_kind(Kind.TASK), today) == 2  # incl. waiting


def test_add_update_section():
    today = date(2026, 11, 13)
    body, cur = add_update_section("", today)
    assert body == "## 2026-11-13\n" and cur == len(body)

    body, cur = add_update_section("## 2026-11-10\nold stuff\n", today)
    assert body == "## 2026-11-10\nold stuff\n\n## 2026-11-13\n"
    assert cur == len(body)

    existing = "## 2026-11-13\nfirst\n\n## 2026-11-14\nfuture\n"
    body, cur = add_update_section(existing, today)
    assert body == existing
    assert body[:cur].endswith("first")


# ------------------------------------------------------------------ search


def test_full_text_search(vault):
    a = vault.create(Kind.DAILY, "Standup", now=NOW)
    a.body = "Lidar extrinsics are blocked.\nAsk Markus.\n"
    vault.save(a)
    b = vault.create(Kind.TASK, "Lidar calibration", now=NOW)
    hits = full_text_search(vault.all_items(), "lidar markus")
    assert [h.item for h in hits] == [a]
    assert f"{HL_START}Lidar{HL_END}" in hits[0].snippet
    assert hits[0].offset == 0
    assert {h.item for h in full_text_search(vault.all_items(), "LIDAR")} == {a, b}
    assert full_text_search(vault.all_items(), "lidar", kinds={Kind.TASK})[0].item is b


def test_fuzzy():
    assert fuzzy_score("calib exp", "Fix calibration export") is not None
    assert fuzzy_score("xyz", "Fix calibration export") is None
    assert fuzzy_score("fix", "Fix it") > fuzzy_score("fix", "Prefix something long")


def test_quick_switch_order(vault):
    vault.create(Kind.TASK, "Fix calibration export", now=NOW)
    vault.create(Kind.PAGE, "Calendar ideas", now=NOW)
    res = quick_switch(vault.all_items(), "calib")
    assert res[0].title == "Fix calibration export"


# ------------------------------------------------------------------ projects


def test_projects_create_list_and_scope(vault):
    assert vault.create_project("Calibration") == "Calibration"
    assert vault.create_project("calibration") == "Calibration"  # no duplicates
    assert (vault.root / "projects/calibration.md").exists()
    a = vault.create(Kind.TASK, "A", now=NOW, project="Calibration")
    b = vault.create(Kind.TASK, "B", now=NOW, project="Admin")  # project without a file
    c = vault.create(Kind.TASK, "C", now=NOW)
    assert vault.projects() == ["Admin", "Calibration"]
    assert vault.tasks_in("Calibration") == [a]
    assert vault.tasks_in("") == [c]
    assert set(vault.tasks_in(None)) == {a, b, c}

    v2 = Vault(vault.root)
    v2.scan()
    assert v2.projects() == ["Admin", "Calibration"]


def test_rename_project_moves_tasks(vault):
    vault.create_project("Calib")
    t = vault.create(Kind.TASK, "A", now=NOW, project="Calib")
    assert vault.rename_project("Calib", "Calibration") == 1
    assert t.project == "Calibration"
    assert "project: Calibration" in t.path.read_text()
    assert vault.projects() == ["Calibration"]
    assert not (vault.root / "projects/calib.md").exists()
    assert (vault.root / "projects/calibration.md").exists()


def test_notes_belong_to_projects(vault):
    note = vault.create(Kind.PAGE, "Sensor specs", now=NOW, project="Calibration")
    vault.create(Kind.PAGE, "Loose idea", now=NOW)
    assert vault.projects() == ["Calibration"]  # a note alone makes the project known
    assert vault.notes_in("Calibration") == [note]
    assert vault.tasks_in("Calibration") == []

    assert vault.rename_project("Calibration", "Calib") == 1
    assert note.project == "Calib" and "project: Calib" in note.path.read_text()

    assert vault.delete_project("Calib") == 1
    assert note.project == "" and "project:" not in note.path.read_text()
    assert note.path.exists()


def test_rename_project_merge(vault):
    vault.create_project("A")
    vault.create_project("B")
    vault.create(Kind.TASK, "t", now=NOW, project="A")
    vault.rename_project("A", "b")
    assert vault.projects() == ["B"]
    assert len(list((vault.root / "projects").glob("*.md"))) == 1


def test_delete_project_moves_tasks_to_inbox(vault):
    vault.create_project("Old")
    t = vault.create(Kind.TASK, "A", now=NOW, project="Old")
    assert vault.delete_project("Old") == 1
    assert t.project == "" and "project:" not in t.path.read_text()
    assert vault.projects() == []
    assert (vault.root / ".trash/projects/old.md").exists()


def test_front_matter_body_roundtrip(vault):
    from task_tracker.vault import dump_front_matter

    for body in ("", "x", "x\n", "\nstarts blank\n", "\n\ntwo blanks"):
        assert parse_front_matter(dump_front_matter({"title": "t"}, body)) == ({"title": "t"}, body)


def test_checklist_progress(vault):
    t = vault.create(Kind.TASK, "T", now=NOW)
    assert t.checklist == (0, 0)
    t.body = "- [x] a\n- [ ] b\n  * [X] nested\n1. [ ] numbered\nnot - [ ] inline\n"
    assert t.checklist == (2, 4)


# ------------------------------------------------------------------ templates


def test_starter_templates_and_exclusion(vault):
    from task_tracker.vault import render_template

    titles = [t.title for t in (vault.scan() or vault.templates())]
    assert titles == ["Meeting", "Standup"]
    assert all(t.kind is Kind.TEMPLATE for t in vault.templates())
    assert vault.all_items() == []  # templates are not regular items
    assert vault.resolve("Standup") is None
    text, cursor = render_template("{{weekday}} {{date}}\n- {{cursor}}x", NOW)
    assert text == "Friday 2026-11-13\n- x" and text[cursor] == "x"
    vault.set_default_template(vault.templates()[1])
    assert vault.default_template().title == "Standup"
    assert "default: true" in vault.templates()[1].path.read_text()


# ------------------------------------------------------------------ file attachments


def test_file_and_video_attachments(vault, tmp_path):
    note = vault.create(Kind.TASK, "T", now=NOW)
    pdf = tmp_path / "Quarterly report.pdf"
    pdf.write_bytes(b"%PDF")
    a = vault.copy_attachment(pdf, now=NOW)
    b = vault.copy_attachment(pdf, now=NOW)
    assert a.name == "Quarterly report.pdf" and b.name == "Quarterly report_2.pdf"
    assert Vault.attachment_snippet(a, note.path) == (
        "[Quarterly report.pdf](../attachments/2026/11/Quarterly%20report.pdf)"
    )
    vid = tmp_path / "Screencast from 2026-11-13.webm"
    vid.write_bytes(b"\x1a\x45")
    v = vault.copy_attachment(vid, now=NOW)
    assert Vault.attachment_snippet(v, note.path).startswith(
        "![](../attachments/2026/11/Screencast%20from"
    )


def test_encoded_links_survive_moves(vault, tmp_path):
    d = vault.create(Kind.DAILY, "Old", now=NOW)
    pdf = tmp_path / "a b.pdf"
    pdf.write_bytes(b"x")
    att = vault.copy_attachment(pdf, now=NOW)
    d.body = Vault.attachment_snippet(att, d.path) + "\n"
    vault._fix_relative_links(d, d.path.parent, vault.root / "tasks")
    assert d.body == "[a b.pdf](../attachments/2026/11/a%20b.pdf)\n"


# ------------------------------------------------------------------ archive


def test_archive_projects_and_tasks(vault):
    from task_tracker.tasks import group_tasks, is_overdue

    vault.create_project("Old")
    vault.create_project("Live")
    old_task = vault.create(Kind.TASK, "old", now=NOW, project="Old")
    live = vault.create(Kind.TASK, "live", now=NOW, project="Live", deadline=date(2026, 11, 1))
    vault.set_project_archived("Old", True)
    assert vault.archived_projects() == ["Old"] and vault.active_projects() == ["Live"]
    assert "archived: true" in (vault.root / "projects/old.md").read_text()
    assert vault.visible_tasks(None) == [live]
    assert vault.visible_tasks("Old") == [old_task]  # still visible inside the project

    v2 = Vault(vault.root)
    v2.scan()
    assert v2.archived_projects() == ["Old"]

    live.meta["archived"] = True
    assert not is_overdue(live, date(2026, 11, 13))
    assert group_tasks([live], date(2026, 11, 13)) == []

    vault.rename_project("Old", "Older")
    assert vault.archived_projects() == ["Older"]
    vault.set_project_archived("Older", False)
    assert vault.archived_projects() == []


def test_urgent_tasks_group_on_top(vault):
    from task_tracker.tasks import OVERDUE, URGENT, WAITING, is_urgent

    today = date(2026, 11, 13)
    vault.create(Kind.TASK, "late", deadline=date(2026, 11, 1))
    u1 = vault.create(Kind.TASK, "urgent later", urgent=True, deadline=date(2026, 12, 1))
    u2 = vault.create(Kind.TASK, "urgent no date", urgent=True)
    u3 = vault.create(Kind.TASK, "urgent soon", urgent=True, deadline=date(2026, 11, 10))
    vault.create(Kind.TASK, "urgent done", urgent=True, status="done", completed=today)
    w1 = vault.create(Kind.TASK, "blocked", status="waiting")
    w2 = vault.create(Kind.TASK, "blocked urgent", status="waiting", urgent=True)
    vault.create(Kind.TASK, "urgent archived", urgent=True, archived=True)

    groups = group_tasks(vault.of_kind(Kind.TASK), today)
    assert groups[0][0] == URGENT
    assert [t.title for t in groups[0][1]] == [u3.title, u1.title, u2.title]  # by deadline
    by_name = dict(groups)
    assert [t.title for t in by_name[OVERDUE]] == ["late"]  # urgent overdue only once
    assert by_name[WAITING] == [w2, w1]  # waiting stays waiting, urgent first
    assert not is_urgent(w2)
    assert "urgent: true" in u1.path.read_text()
