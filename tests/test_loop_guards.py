# -*- coding: utf-8 -*-
"""第三轮审计加的两道闸。

1) 课程去重：账号课程列表里真的有重复项（实测 266051815 乒乓球 出现两次），
   不去重就是整门课刷第二遍。
2) 失败轮数上限：永远失败的任务点（那个上报必 403 的视频）以前每轮都重播一遍，
   白烧一整段播放时间。现在连续 3 轮失败就不再尝试，日志里直接点出来。
"""
import json

import main as main_mod


# ---------------------------------------------------------------- 课程去重


def test_filter_courses_dedupes_same_course_id():
    courses = [
        {"courseId": "111", "title": "A"},
        {"courseId": "222", "title": "B"},
        {"courseId": "111", "title": "A"},          # 重复项
    ]
    picked = main_mod.filter_courses(courses, ["111", "222"])
    assert [c["courseId"] for c in picked] == ["111", "222"]


def test_filter_courses_dedupes_when_falling_back_to_all():
    courses = [
        {"courseId": "111", "title": "A"},
        {"courseId": "111", "title": "A"},
    ]
    picked = main_mod.filter_courses(courses, ["999"])   # 一个都没匹配上 → 退回全部
    assert len(picked) == 1


# ---------------------------------------------------------------- 失败轮数上限


COURSE = {"courseId": "c1", "title": "测试课"}
POINT = {"id": "p1", "title": "1.1 章节"}
JOB = {"jobid": "job-1", "name": "a.mp4"}


def _pending_file(tmp_path, monkeypatch):
    path = tmp_path / "retry_pending.json"
    monkeypatch.setattr(main_mod, "PENDING_FILE", str(path))
    return path


def test_pending_fails_counts_up_across_rounds(tmp_path, monkeypatch):
    _pending_file(tmp_path, monkeypatch)
    assert main_mod._pending_fails(COURSE, POINT, JOB) == 0
    main_mod._add_pending(COURSE, POINT, JOB)
    assert main_mod._pending_fails(COURSE, POINT, JOB) == 1
    main_mod._add_pending(COURSE, POINT, JOB)
    assert main_mod._pending_fails(COURSE, POINT, JOB) == 2


def test_pending_fails_reaches_give_up_threshold(tmp_path, monkeypatch):
    _pending_file(tmp_path, monkeypatch)
    for _ in range(main_mod.GIVE_UP_AFTER):
        main_mod._add_pending(COURSE, POINT, JOB)
    assert main_mod._pending_fails(COURSE, POINT, JOB) >= main_mod.GIVE_UP_AFTER


def test_drop_pending_clears_fail_counter(tmp_path, monkeypatch):
    path = _pending_file(tmp_path, monkeypatch)
    main_mod._add_pending(COURSE, POINT, JOB)
    main_mod._drop_pending(COURSE, POINT, JOB)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "c1" not in data                      # 整条记录被清掉
    assert main_mod._pending_fails(COURSE, POINT, JOB) == 0


def test_pending_fails_handles_old_file_format(tmp_path, monkeypatch):
    """老的 retry_pending.json 没有 fails 字段，不能因此报错。"""
    path = _pending_file(tmp_path, monkeypatch)
    path.write_text(json.dumps({
        "c1": {"title": "测试课", "chapters": {"p1": {"title": "1.1", "jobs": ["job-1"]}}}
    }, ensure_ascii=False), encoding="utf-8")
    assert main_mod._pending_fails(COURSE, POINT, JOB) == 0


def test_pending_fails_without_point():
    assert main_mod._pending_fails(COURSE, None, JOB) == 0
