# -*- coding: utf-8 -*-
"""「程序不处理的类型」与「真的被抽空」必须分开。

背景（2026-11 实测）：
    大学生创新基础那门课有两章永远卡住 —— 21.1 阅读（module=insertreadV2）
    和 22.1 问卷调查（module=insertvote）。旧代码把阅读任务当成"已读过"丢掉
    （因为超星用 property.read=true 标记"这是阅读任务"），问卷类型根本没分支，
    两章的任务点列表都是 0 个；上层看到 jobCount>0 就判成"软风控"，
    于是 5+16 分钟冷却、三次之后跳过，一章骗走 20 分钟，整门课 6 次就收工。
    这不是风控，也跟 IP / 登录方式无关 —— 本机同一个 cookie 一次就复现。

这些用例钉住三件事：
    1. 阅读任务要认出来（jobid 取 property._jobid）
    2. 问卷这类要有明确记录，不能静默丢掉
    3. 只有"不支持的类型"时不许抛 AntiSpiderError
"""
import json

import pytest

import api.base as base_mod
from api.decode import decode_course_card
from api.exceptions import AntiSpiderError


def _page(attachments):
    """造一个最小可用 mArg 页面（decode 会先去掉所有空格，所以别在 JSON 里留空格）"""
    payload = json.dumps({"attachments": attachments}, ensure_ascii=False, separators=(",", ":"))
    return "<html><script>mArg=" + payload + ";</script></html>"


READ_CARD = {
    "otherInfo": "nodeId_1240631309-cpi_485191116",
    "jtoken": "7f11b736f35161d52780b258cde83c68",
    "property": {
        "read": True,
        "module": "insertreadV2",
        "mid": "11958622331581598876047635",
        "id": "214424201",
        "title": "故事中的创新思维训练",
        "_jobid": "read-214424201",
    },
    "mid": "11958622331581598876047635",
    "enc": "96b620fdb88d87a0973f0e24ca66bfb4",
    "type": "read",
    "aid": 2405885927,
}

VOTE_CARD = {
    "otherInfo": "nodeId_1240631308-cpi_485191116",
    "jtoken": "caad9b562fa2f20638272ed119d21f42",
    "property": {
        "module": "insertvote",
        "mid": "1002480016321598859092089",
        "id": "292329698",
        "title": "调查问卷",
        "_jobid": "1598859092324629",
    },
    "enc": "53d9562070ed1577fbd205353585826d",
    "type": "vote",
    "aid": 2405885925,
}


# ---------------------------------------------------------------- 1. 阅读任务要认出来


def test_read_task_is_kept_even_though_property_read_is_true():
    jobs, info = decode_course_card(_page([READ_CARD]))
    assert len(jobs) == 1
    job = jobs[0]
    assert job["type"] == "read"
    assert job["jobid"] == "read-214424201"       # 来自 property._jobid
    assert job["jtitle" if False else "title"] == "故事中的创新思维训练"
    assert job["jtoken"] == "7f11b736f35161d52780b258cde83c68"


def test_read_task_falls_back_to_property_id():
    card = dict(READ_CARD)
    card["property"] = dict(READ_CARD["property"])
    card["property"].pop("_jobid")
    jobs, _ = decode_course_card(_page([card]))
    assert jobs and jobs[0]["jobid"] == "read-214424201"   # id 是 214424201


# ---------------------------------------------------------------- 2. 不处理的类型要上报


def test_vote_task_is_reported_as_unsupported():
    jobs, info = decode_course_card(_page([VOTE_CARD]))
    assert jobs == []
    assert info.get("unsupported")
    assert info["unsupported"][0]["type"] == "vote"


def test_unsupported_not_reported_when_there_is_real_work():
    """同章既有视频又有问卷时，有活可干就不该被当成"只有不支持的" """
    video = {
        "otherInfo": "nodeId_1-cpi_2",
        "property": {"module": "insertvideo", "name": "1.1.mp4"},
        "job": True,
        "jobid": "123",
        "objectId": "obj-1",
        "mid": "mid-1",
        "type": "video",
    }
    jobs, info = decode_course_card(_page([video, VOTE_CARD]))
    assert len(jobs) == 1 and jobs[0]["type"] == "video"
    assert info.get("unsupported")


# ---------------------------------------------------------------- 3. 不支持的不能当风控


class _FakeResp:
    def __init__(self, text):
        self.text = text
        self.status_code = 200
        self.url = "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"

    def json(self):
        raise ValueError


class _FakeSession:
    def __init__(self, text):
        self._text = text
        self.cookies = {"_uid": "1"}

    def get(self, *a, **k):
        return _FakeResp(self._text)


def _fetch(monkeypatch, text, job_count):
    monkeypatch.setattr(base_mod, "init_session", lambda *a, **k: _FakeSession(text))
    cx = base_mod.Chaoxing()
    return cx._fetch_job_list_once("clazz", "course", "cpi", "knowledge", include_passed=True,
                                   job_count=job_count)


def test_unsupported_only_does_not_raise_antispider(monkeypatch):
    jobs, info = _fetch(monkeypatch, _page([VOTE_CARD]), job_count=1)
    assert jobs == []
    assert info.get("unsupported")
    assert info.get("knowledgeid") == "knowledge"   # 阅读任务提交要用


def test_truly_empty_page_still_raises_antispider(monkeypatch):
    """真·软风控（页面正常、有 mArg、但一个卡片都没有）必须继续报风控"""
    with pytest.raises(AntiSpiderError):
        _fetch(monkeypatch, _page([]), job_count=1)


# ---------------------------------------------------------------- 4. 只有真干活才占名额


class _StubCX:
    StudyResult = base_mod.Chaoxing.StudyResult

    def __init__(self):
        self.video_calls = 0
        self.work_calls = 0
        self.read_calls = 0

    def study_video(self, course, job, job_info, _speed=1, _type="Video"):
        self.video_calls += 1
        return self.StudyResult.SUCCESS

    def study_work(self, course, job, job_info):
        self.work_calls += 1
        return self.StudyResult.SUCCESS

    def strdy_read(self, course, job, job_info):
        self.read_calls += 1
        return self.StudyResult.SUCCESS

    def refresh_session(self):
        return False


COURSE = {"title": "测试课", "courseId": "1", "clazzId": "2", "cpi": "3"}


def _run_job(job, **kw):
    import main as main_module

    stats = {"did_work": False}
    main_module.process_job(_StubCX(), COURSE, job, {}, 1, stats=stats, **kw)
    return stats


def test_video_job_marks_work():
    stats = _run_job({"type": "video", "jobid": "1", "name": "a.mp4"})
    assert stats["did_work"] is True


def test_skipped_video_in_solve_only_does_not_mark_work():
    """测验轮里纯视频章什么活都没干，不能占 max_chapters 的名额"""
    stats = _run_job({"type": "video", "jobid": "1", "name": "a.mp4"}, solve_only=True)
    assert stats["did_work"] is False


def test_workid_job_marks_work():
    stats = _run_job({"type": "workid", "jobid": "work-abc"})
    assert stats["did_work"] is True


def test_read_job_marks_work():
    stats = _run_job({"type": "read", "jobid": "read-1", "jtoken": "t"})
    assert stats["did_work"] is True


def test_exam_job_does_not_mark_work():
    """考试任务点是主动跳过，不算干了活"""
    stats = _run_job({"type": "workid", "jobid": "exam-abc"})
    assert stats["did_work"] is False
