# -*- coding: utf-8 -*-
"""视频卡片的 jobid 有两个来源，只取顶层会 403（模电整门课都踩这个）。

2026-12-11 实测：模电的视频卡片顶层没有 jobid，只有 property._jobid；
我们生成的 job 里 jobid 是空串 → 上报 URL 变成 jobid= → 超星一律回 403，
日志看起来像"风控"，其实是参数不全。同一天的物理/英语卡片有顶层 jobid，所以正常。
"""
from api.decode import _process_video_task


def _card(**over):
    base = {
        "type": "video",
        "otherInfo": "nodeId_1-cpi_2",
        "mid": "m1",
        "property": {"name": "a.mp4", "objectid": "obj-1", "_jobid": "1598518979003175"},
        "playTime": 698000,
        "aid": 1,
    }
    base.update(over)
    return base


def test_video_jobid_falls_back_to_property():
    job = _process_video_task(_card())
    assert job["jobid"] == "1598518979003175"      # 顶层没有，取 property._jobid
    assert job["objectid"] == "obj-1"
    assert job["playTime"] == 698                  # 毫秒转秒


def test_video_jobid_prefers_top_level_when_present():
    job = _process_video_task(_card(jobid="1726292077866229"))
    assert job["jobid"] == "1726292077866229"


def test_video_playtime_zero_when_missing():
    card = _card()
    card.pop("playTime")
    assert _process_video_task(card)["playTime"] == 0


def test_video_objectid_falls_back_to_property():
    job = _process_video_task(_card(objectId=None))
    assert job["objectid"] == "obj-1"


def test_video_without_mid_is_skipped():
    card = _card()
    card.pop("mid")
    assert _process_video_task(card) is None
