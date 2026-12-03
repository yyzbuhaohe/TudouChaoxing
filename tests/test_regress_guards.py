# -*- coding: utf-8 -*-
"""回归审计（audit-regress）确认的 4 条，都是我自己改出来的。

R-1 视频 403 跳过路径也 _add_pending：章节级冷却会反复重试同一章，同一轮就能把
    失败计数顶到 GIVE_UP_AFTER=3，而 fails 只有成功时才清 → 这个任务点永久拉黑。
R-2 check_cookie 拿 "mooc2-ans" in url 当存活判据，而探测 URL 本身就含这段 →
    恒真，cookie 失效也判 alive，于是不重新登录、整轮死在空课程列表上。
R-3 cookies.txt 非原子写：一边刷课一边在 GUI 重新登录，会读到半截 JSON →
    当成"没有 cookie" → 触发一次密码登录（正是要避免的动作）。
R-4 浏览器导出的 Netscape 文件里 HttpOnly cookie 带 "#HttpOnly_" 前缀，
    以前被当注释整行丢掉，_uid/_d 全丢 → has_cookie() False。
"""
import json

import pytest

import api.base as base_mod
import api.cookies as cookies
import api.config as config_mod
import main as main_mod
from api.base import Chaoxing


# ---------------------------------------------------------------- R-1


def test_403_skip_path_does_not_add_pending(tmp_path, monkeypatch):
    """撞过 403 的视频再被遇到时，只能跳过，不能再记一次失败。"""
    monkeypatch.setattr(main_mod, "PENDING_FILE", str(tmp_path / "retry_pending.json"))
    main_mod._VIDEO_FORBIDDEN.clear()
    main_mod._VIDEO_FORBIDDEN["job-1"] = 1

    class _Cx:
        StudyResult = Chaoxing.StudyResult

    course = {"courseId": "c1", "clazzId": "2", "cpi": "3", "title": "课"}
    point = {"id": "p1", "title": "1.1"}
    job = {"type": "video", "jobid": "job-1", "name": "a.mp4"}

    main_mod.process_job(_Cx(), course, job, {}, 1.0, point=point)
    assert main_mod._pending_fails(course, point, job) == 0
    main_mod._VIDEO_FORBIDDEN.clear()


# ---------------------------------------------------------------- R-2


class _Sess:
    def __init__(self, resp):
        self._resp = resp
        self.cookies = {"_uid": "1"}

    def get(self, *a, **k):
        return self._resp


class _Resp:
    def __init__(self, url, text="", status=200):
        self.url = url
        self.text = text
        self.status_code = status


def test_empty_shell_page_is_not_judged_alive(monkeypatch):
    """200 + 空壳页（既没有课程也没跳登录页）不能被判成 alive。"""
    monkeypatch.setattr(base_mod, "has_cookie", lambda: True)
    url = "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/interaction"
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(_Resp(url, text="<html></html>")))
    assert Chaoxing().check_cookie() != Chaoxing.COOKIE_ALIVE


def test_real_course_page_is_alive(monkeypatch):
    monkeypatch.setattr(base_mod, "has_cookie", lambda: True)
    url = "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/interaction"
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(_Resp(url, text="<title>我的课程</title>")))
    assert Chaoxing().check_cookie() == Chaoxing.COOKIE_ALIVE


# ---------------------------------------------------------------- R-3


def test_cookie_write_is_atomic_and_leaves_no_tmp(tmp_path, monkeypatch):
    path = tmp_path / "cookies.txt"
    monkeypatch.setattr(config_mod.GlobalConst, "COOKIES_PATH", str(path))
    assert cookies.save_cookie_dict({"_uid": "1", "_d": "2"})
    assert path.exists()
    assert not (tmp_path / "cookies.txt.tmp").exists()
    assert json.loads(path.read_text(encoding="utf-8")) == {"_uid": "1", "_d": "2"}


# ---------------------------------------------------------------- R-4


def test_netscape_httponly_lines_are_imported(tmp_path, monkeypatch):
    path = tmp_path / "cookies.txt"
    monkeypatch.setattr(config_mod.GlobalConst, "COOKIES_PATH", str(path))
    text = (
        "# Netscape HTTP Cookie File\n"
        "#HttpOnly_.chaoxing.com\tTRUE\t/\tFALSE\t1794741415\t_uid\t404579532\n"
        "#HttpOnly_.chaoxing.com\tTRUE\t/\tFALSE\t1794741415\t_d\t1794741415835\n"
        ".chaoxing.com\tTRUE\t/\tFALSE\t1794741415\tfid\t2237\n"
    )
    jar = cookies.write_cookie_text(text)
    assert jar.get("_uid") == "404579532"
    assert jar.get("_d") == "1794741415835"
    assert cookies.has_cookie() is True
