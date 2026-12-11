# -*- coding: utf-8 -*-
"""契约测试：**"服务器回 200"绝不等于"这件事做成了"**。

为什么单独立一份：这个项目连续三轮审计、每轮都挖出同一类 bug ——
某个分支把失败吞掉、返回 SUCCESS，日志看着全绿、章节继续往后走，
结果整章/整门课静默漏刷。根因不是某一行写错，而是**没有把"成功"的定义
集中成一条可测的规矩**：每个 handler 各写各的，谁想到检查 body 谁就检查。

这份文件就是不变量：对每个面向超星写操作的方法，喂它一份
「HTTP 200 + 明确的失败体」，它必须返回 ERROR（或抛 AntiSpiderError），
不能返回 SUCCESS。以后新增 handler 也应该往这张表里加一行。
"""
import pytest

import api.base as base_mod
from api.base import Chaoxing
from api.exceptions import AntiSpiderError

COURSE = {"courseId": "1", "clazzId": "2", "cpi": "3", "title": "测试课程"}
JOB_INFO = {"knowledgeid": "9", "ktoken": "k", "cpi": "3"}
VIDEO_JOB = {"jobid": "job-1", "objectid": "obj-1", "otherinfo": "nodeId_1-cpi_2", "name": "a.mp4"}
DOC_JOB = {"jobid": "doc-1", "jtoken": "t", "otherinfo": "nodeId_1-cpi_2"}
READ_JOB = {"jobid": "read-1", "jtoken": "t", "title": "阅读", "otherinfo": "nodeId_1-cpi_2"}


class _Resp:
    def __init__(self, status=200, text="", payload=None):
        self.status_code = status
        self.text = text
        self.url = "https://mooc1.chaoxing.com/mooc-ans/x"
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _Sess:
    cookies = {}
    headers = {}

    def __init__(self, resp):
        self._resp = resp
        self.headers = {}

    def get(self, *a, **k):
        return self._resp

    def post(self, *a, **k):
        return self._resp


class _Tiku:
    DISABLE = False
    SUBMIT = True
    COVER_RATE = 0.8
    # 真 provider 都有名字；_tiku_ready() 用 name 判"题库到底初始化了没"，
    # 空 name 会被当成接口壳直接跳过测验。
    name = "测试题库"

    def get_submit_params(self):
        return ""

    def query(self, q):
        return None

    def judgement_select(self, answer):
        return True


def _cx(monkeypatch, resp):
    cx = Chaoxing(account=None, tiku=_Tiku())
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _Sess(resp))
    monkeypatch.setattr(base_mod, "_load_expired", lambda: set())
    return cx


def test_document_200_with_failure_body_is_error(monkeypatch):
    cx = _cx(monkeypatch, _Resp(200, payload={"status": False, "msg": "无效的请求参数"}))
    assert cx.study_document(COURSE, DOC_JOB) == Chaoxing.StudyResult.ERROR


def test_read_200_with_failure_body_is_error(monkeypatch):
    cx = _cx(monkeypatch, _Resp(200, payload={"status": False, "msg": "无效的请求参数"}))
    assert cx.strdy_read(COURSE, READ_JOB, JOB_INFO) == Chaoxing.StudyResult.ERROR


def test_emptypage_200_with_failure_body_is_error(monkeypatch):
    cx = _cx(monkeypatch, _Resp(200, payload={"status": False, "msg": "x"}))
    assert cx.study_emptypage(COURSE, {"id": "9", "title": "空页章"}) == Chaoxing.StudyResult.ERROR


def test_document_200_with_html_is_error(monkeypatch):
    """200 但不是 JSON（风控壳页）——不能当成功。"""
    cx = _cx(monkeypatch, _Resp(200, text="<html>请输入验证码</html>"))
    assert cx.study_document(COURSE, DOC_JOB) == Chaoxing.StudyResult.ERROR


def _report_with(monkeypatch, resp):
    cx = Chaoxing(account=None)
    monkeypatch.setattr(Chaoxing, "get_uid", lambda self: "1")
    monkeypatch.setattr(Chaoxing, "get_enc", lambda self, *a: "enc")
    return cx.video_progress_log(_Sess(resp), COURSE, VIDEO_JOB, {}, "dtoken", 100, 10, "Video")


def test_video_report_200_captcha_page_is_forbidden(monkeypatch):
    """超星用 200 返回验证码页时，必须判风控（403），不能当网络抖动。"""
    resp = _Resp(200, text="提示页面【9010】操作异常，请输入图片中的验证码")
    body, state = _report_with(monkeypatch, resp)
    assert state == 403
    assert body.get("isPassed") is False


def test_video_report_200_empty_body_is_not_success(monkeypatch):
    """200 + 空对象：上层 study_video 必须判失败（这里先确认底层不谎报 isPassed）。"""
    body, _ = _report_with(monkeypatch, _Resp(200, payload={}))
    assert not body.get("isPassed")


def test_work_submit_200_with_failure_body_is_error(monkeypatch, questions_html):
    """测验提交回 200 + status:false（比如已过期）→ 必须 ERROR。"""
    cx = _cx(monkeypatch, _Resp(200, text=questions_html))
    # 抓题目 → 200 + fixture；提交 → 200 + status:false
    class _Jar:
        def get_dict(self):
            return {}

    class _TwoWay(_Sess):
        def __init__(self):
            self.headers = {}
            self.cookies = _Jar()

        def get(self, *a, **k):
            return _Resp(200, text=questions_html, payload=None)

        def post(self, *a, **k):
            return _Resp(200, payload={"status": False, "msg": "此作业已过期！"})

    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _TwoWay())
    monkeypatch.setattr(Chaoxing, "_solve_one_question", lambda self, q, **k: ("A", "llm"))
    assert cx.study_work(COURSE, {"jobid": "work-x", "type": "workid"}, JOB_INFO) == Chaoxing.StudyResult.ERROR
