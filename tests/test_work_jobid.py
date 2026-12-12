# -*- coding: utf-8 -*-
"""测验卡片的 jobid 可能只写在 property 里（和视频同一个坑）。"""
from api.decode import _process_work_task


def test_jobid_from_property_underscore():
    card = {
        "type": "workid", "enc": "e", "mid": "m",
        "property": {
            "module": "work", "worktype": "workA",
            "title": "课前预习测验2：LC正弦波振荡电路",
            "workid": "f8531de020014ee8bf71bf8362ef1378",
            "_jobid": "work-f8531de020014ee8bf71bf8362ef1378",
        },
    }
    job = _process_work_task(card)
    assert job["jobid"] == "work-f8531de020014ee8bf71bf8362ef1378"


def test_jobid_from_property_workid_only():
    card = {"type": "workid", "property": {"workid": "abc123"}}
    assert _process_work_task(card)["jobid"] == "work-abc123"


def test_top_level_jobid_still_wins():
    card = {"type": "workid", "jobid": "work-real", "property": {"_jobid": "work-other"}}
    assert _process_work_task(card)["jobid"] == "work-real"


def test_no_jobid_stays_empty():
    assert _process_work_task({"type": "workid", "property": {}})["jobid"] == ""
