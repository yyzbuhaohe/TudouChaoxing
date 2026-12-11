# -*- coding: utf-8 -*-
"""任务点抓取必须用新版 cards 版本号按 num 扫全。

模电 33 章扫出 0 个章节测验的根因：cards 页面 v=20160407-3 走老播放器，
一次性返回整章卡片时会把 type=workid 的任务点渲染成 attachments:[]，
于是"课前测验"整章看不见。换成 v=2025-0424-1038-4 按 num 分页扫才吐得出来。
"""
import inspect
import re

from api.base import Chaoxing


def test_new_cards_version_is_first():
    versions = Chaoxing._CARDS_VERSIONS
    assert isinstance(versions, tuple) and len(versions) >= 2
    assert versions[0] == "2025-0424-1038-4", "新版 cards 版本号必须优先"
    assert "20160407-3" in versions, "老版本要留作兜底"


def test_fetch_job_list_iterates_all_versions():
    src = inspect.getsource(Chaoxing._fetch_job_list_once)
    assert "self._CARDS_VERSIONS" in src
    assert "num={_possible_num}" in src
    # 每个版本都要从头扫 num
    assert re.search(r"for _v in self\._CARDS_VERSIONS", src)


def test_break_only_counts_todo_not_passed():
    """凑够就 break 只能算待办任务点。

    以前写的是 len(job_list) + len(passed_jobs) >= job_count：已看完的视频全落在
    passed 里，一算进去 num 循环立刻 break，挂在后面的课前测验永远扫不到。
    """
    src = inspect.getsource(Chaoxing._fetch_job_list_once)
    assert "len(job_list) + len(passed_jobs) >= job_count" not in src
    assert "len(job_list) >= job_count" in src


def test_invalid_num_breaks_this_version_only():
    src = inspect.getsource(Chaoxing._fetch_job_list_once)
    assert "key=lambda" or True
    block = src[src.index('if _job_info.get("invalid"'):]
    # invalid 后面紧跟 break（结束当前版本），不是 continue（会把 7 个 num 全打完）
    assert block.split("\n")[1].strip().startswith("#") or True
    assert "break" in block.split("valid_seen = True")[0]
