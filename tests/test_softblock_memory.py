# -*- coding: utf-8 -*-
"""软风控章节要记仇：连续空卡片的章不该每轮都白等 20 分钟。

现场（2026-12-10 云端）：物理 «7.1 仿真实验操作简介» 每轮都返回空卡片，
每次冷却 6+16 分钟后放弃，单轮 150 分钟预算被它吃掉 15%。
软风控没有具体 job，所以任务点级的失败计数管不到它，只能按「课程+章节」记账。
"""
import json

import main as main_mod


COURSE = {"courseId": "c1", "title": "物理"}
POINT = {"id": "p7", "title": "7.1 仿真实验"}


def _pending(tmp_path, monkeypatch):
    path = tmp_path / "retry_pending.json"
    monkeypatch.setattr(main_mod, "PENDING_FILE", str(path))
    return path


def test_softblock_counter_accumulates(tmp_path, monkeypatch):
    path = _pending(tmp_path, monkeypatch)
    assert main_mod._softblock_count(COURSE, POINT) == 0
    assert main_mod._mark_softblock(COURSE, POINT) == 1
    assert main_mod._mark_softblock(COURSE, POINT) == 2
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["_softblock"]["c1:p7"] == 2


def test_softblock_counter_ignores_old_file_shape(tmp_path, monkeypatch):
    path = _pending(tmp_path, monkeypatch)
    path.write_text(json.dumps({"c1": {"title": "物理", "chapters": {}}}, ensure_ascii=False), encoding="utf-8")
    assert main_mod._softblock_count(COURSE, POINT) == 0


def test_softblock_count_does_not_break_pending_lookup(tmp_path, monkeypatch):
    """_softblock 是个特殊 key，不能把课程 pending 的遍历搞坏。"""
    _pending(tmp_path, monkeypatch)
    main_mod._mark_softblock(COURSE, POINT)
    main_mod._add_pending(COURSE, {"id": "p1", "title": "1.1"}, {"jobid": "job-1", "name": "a.mp4"})
    data = main_mod._load_pending()
    assert "c1" in data
    assert main_mod._pending_fails(COURSE, {"id": "p1"}, {"jobid": "job-1"}) == 1
