# -*- coding: utf-8 -*-
"""控制流审计（audit-flow）确认的几条主流程 bug，回归用。

核心结论都是同一类：**看起来跑完了，其实整门课/整轮漏刷**。
1) submit=false 或题库停用时，第一个未开放章节就结束整门课
2) 第一章未开放时 max(0, idx-1) 原地自旋，几十秒结束整门课
3) 课程列表读空仍宣布「全部完成」
4) 视频上报 200 但 body 为空 / 200 版验证码页 → 假成功或硬撞
5) cookie 被判风控时 refresh_session 反而去密码登录
6) 文档任务只看状态码、otherinfo 解析无兜底
"""
import pytest

import api.base as base_mod
import main as main_module
from api.base import Chaoxing


COURSE = {"courseId": "1", "clazzId": "2", "cpi": "3", "title": "测试课程"}


# ---------------------------------------------------------------- 1/2. 未开放章节


class _Tiku:
    SUBMIT = False          # 「只保存不提交」，云端 workflow 的默认输入
    DISABLE = False
    COVER_RATE = 0.8

    def get_submit_params(self):
        return "1"


def test_locked_chapter_does_not_abort_whole_course():
    """第 1 章未开放 + 只保存不提交 → 应当跳过这一章，而不是结束整门课。"""
    got = main_module.handle_not_open_chapter(
        "retry", {"id": "p1", "title": "1.1 锁着的章"}, _Tiku(), main_module.RollBackManager()
    )
    assert got == 1          # 1 = 继续下一章；以前是 -1（退出整门课）


class _RB:
    def __init__(self):
        self.calls = []

    def add_times(self, cid):
        self.calls.append(cid)

    def new_job(self, cid):
        pass


def test_locked_first_chapter_rolls_back_with_budget():
    """题库正常时应当回滚上一章（返回 0），由主循环判断下标。"""
    class _FullTiku(_Tiku):
        SUBMIT = True

    rb = _RB()
    got = main_module.handle_not_open_chapter("retry", {"id": "p1", "title": "x"}, _FullTiku(), rb)
    assert got == 0
    assert rb.calls == ["p1"]


# ---------------------------------------------------------------- 3. 课程列表为空


def test_empty_course_list_is_an_error_not_success(monkeypatch):
    """课程列表读空 → 必须当失败处理，不能一路宣布"全部完成"并推成功通知。"""
    from api.exceptions import LoginError

    class _Cx:
        def ensure_login(self):
            return {"status": True, "msg": "ok"}

        def get_course_list(self):
            return []

    monkeypatch.setattr(main_module, "init_chaoxing", lambda *a, **k: _Cx())
    monkeypatch.setattr(main_module, "Notification", _NoopNotification)
    # main() 会自己 init_config()（读 argv / config.ini），这里直接喂一份最小配置
    monkeypatch.setattr(
        main_module, "init_config",
        lambda: ({"username": "u", "password": "p", "course_list": ["111"]}, {}, {}),
    )

    with pytest.raises(LoginError):
        main_module.main()


class _NoopNotification:
    def config_set(self, *a, **k):
        pass

    def get_notification_from_config(self):
        return self

    def init_notification(self):
        pass

    def send(self, *a, **k):
        return True


# ---------------------------------------------------------------- 4. 视频上报


class _Resp:
    def __init__(self, status=200, text="", payload=None):
        self.status_code = status
        self.text = text
        self.url = "https://mooc1.chaoxing.com/mooc-ans/multimedia/log/a/1/t"
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def _video_reporter(monkeypatch, resp):
    cx = Chaoxing(account=None)
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(resp))
    monkeypatch.setattr(Chaoxing, "get_uid", lambda self: "1")
    monkeypatch.setattr(Chaoxing, "get_enc", lambda self, *a: "enc")
    return cx


class _Sess:
    cookies = {}
    headers = {}

    def __init__(self, resp):
        self._resp = resp
        self.headers = {}

    def get(self, *a, **k):
        return self._resp


def _report(monkeypatch, resp):
    cx = _video_reporter(monkeypatch, resp)
    body, state = cx.video_progress_log(
        _Sess(resp), COURSE,
        {"jobid": "job-1", "objectid": "obj", "otherinfo": "nodeId_1-cpi_2"},
        {}, "dtoken", 100, 10, "Video",
    )
    return body, state


def test_blocked_page_with_200_is_treated_as_forbidden(monkeypatch):
    """超星用 200 返回验证码页时，必须判成风控（403），不能当成网络抖动 502。"""
    resp = _Resp(200, text="提示页面【9010】操作异常，请输入图片中的验证码")
    body, state = _report(monkeypatch, resp)
    assert state == 403


def test_empty_json_body_is_not_a_success(monkeypatch):
    """200 + 空对象：video_progress_log 照实返回空字典，study_video 必须判失败。"""
    resp = _Resp(200, payload={})
    body, state = _report(monkeypatch, resp)
    assert body == {}


def test_study_video_treats_empty_report_as_error(monkeypatch):
    cx = Chaoxing(account=None)
    monkeypatch.setattr(Chaoxing, "video_progress_log", lambda self, *a, **k: ({}, 200))
    monkeypatch.setattr(Chaoxing, "get_fid", lambda self: "1")
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(_Resp(200, payload={"dtoken": "d", "duration": 10})))
    result = cx.study_video(COURSE, {"jobid": "j", "objectid": "o", "otherinfo": "nodeId_1-cpi_2", "name": "a.mp4"}, {})
    assert result == Chaoxing.StudyResult.ERROR


# ---------------------------------------------------------------- 5. 被风控时不登录


def test_refresh_session_does_not_login_when_blocked(monkeypatch):
    cx = Chaoxing(account=None)
    calls = []
    monkeypatch.setattr(Chaoxing, "check_cookie", lambda self: Chaoxing.COOKIE_BLOCKED)
    monkeypatch.setattr(Chaoxing, "login", lambda self: calls.append("login") or {"status": True})
    assert cx.refresh_session() is False
    assert calls == []          # 一次密码登录都不许发


# ---------------------------------------------------------------- 6. 文档任务


class _DocResp(_Resp):
    pass


def test_document_rejected_body_is_error(monkeypatch):
    resp = _Resp(200, payload={"status": False, "msg": "无效的请求参数"})
    cx = Chaoxing(account=None)
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(resp))
    result = cx.study_document(COURSE, {"jobid": "doc-1", "jtoken": "t", "otherinfo": "nodeId_1-cpi_2"})
    assert result == Chaoxing.StudyResult.ERROR


def test_document_without_nodeid_returns_error_not_indexerror(monkeypatch):
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(_Resp(200, payload={"status": True})))
    cx = Chaoxing(account=None)
    result = cx.study_document(COURSE, {"jobid": "doc-1", "jtoken": "t", "otherinfo": "junk"})
    assert result == Chaoxing.StudyResult.ERROR


# ---------------------------------------------------------------- 6. cookie 失效自救


def test_stale_cookie_falls_back_to_password_login(monkeypatch):
    """cookie 被判 alive 但其实已经死了：读不到课程列表时应自动改用密码登录再试一次，
    而不是直接让整轮失败（那样 cookie 一过期，云端就再也不跑了）。"""
    calls = {"login": 0, "lists": 0}

    class _Cx:
        login_mode = "cookie"

        def ensure_login(self):
            return {"status": True, "msg": "复用 cookie"}

        def get_course_list(self):
            calls["lists"] += 1
            if calls["lists"] == 1:
                return []                      # 第一次：cookie 死了，读空
            return [{"courseId": "111", "title": "课"}]

        def login(self):
            calls["login"] += 1
            self.login_mode = "password"
            return {"status": True, "msg": "ok"}

    seen = {}

    def _fake_scan(cx, tasks):
        seen["tasks"] = [c["courseId"] for c in tasks]

    monkeypatch.setattr(main_module, "init_chaoxing", lambda *a, **k: _Cx())
    monkeypatch.setattr(main_module, "Notification", _NoopNotification)
    monkeypatch.setattr(main_module, "scan_jobs", _fake_scan)
    monkeypatch.setattr(
        main_module, "init_config",
        lambda: ({"username": "u", "password": "p", "course_list": ["111"],
                  "scan_jobs": "true"}, {}, {}),
    )

    main_module.main()
    assert calls["login"] == 1               # 自救了一次
    assert calls["lists"] == 2               # 登录后又拉了一次列表
    assert seen["tasks"] == ["111"]          # 正常走到巡检流程


def test_audio_task_survives_video_403(monkeypatch):
    """音频任务按 Video 播会被 403 拒（超星不告诉类型），必须还能退回 Audio 播成功。

    这条是回归审计之后我自己引入的：一度改成「403 就跳过音频兜底」，
    结果所有 mp3 任务都会判成风控、整章冷却。
    """
    calls = []

    class _Cx:
        StudyResult = Chaoxing.StudyResult

        def study_video(self, course, job, job_info, _speed=1, _type="Video"):
            calls.append(_type)
            if _type == "Video":
                return self.StudyResult.FORBIDDEN
            return self.StudyResult.SUCCESS

    course = {"courseId": "1", "clazzId": "2", "cpi": "3", "title": "课"}
    job = {"type": "video", "jobid": "job-audio", "name": "a.mp3"}
    main_module._VIDEO_FORBIDDEN.clear()
    main_module.process_job(_Cx(), course, job, {}, 1.0)
    assert calls == ["Video", "Audio"]        # 两遍，不是三遍
    assert main_module._VIDEO_FORBIDDEN == {}  # 没被当成风控

