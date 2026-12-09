# -*- coding: utf-8 -*-
"""资源完整性与新版答题页识别。

1) resource/font_map_table.json 必须存在 —— 2026-12-04 发现它从工作区消失过
   （git 里还有），缺了它加密字体的题干解不出来，答案会全错而且不报错。
2) 超星新版答题页（有题目 div、整页没有 form）要一眼认出来，别重试三次再说
   "未找到 form 节点"。
"""
import os

import api.cxsecret_font as font
from api.decode import decode_questions_info

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_font_map_table_exists():
    path = os.path.join(REPO, "resource", "font_map_table.json")
    assert os.path.exists(path), "resource/font_map_table.json 不见了，题干加密字会解不出来"
    assert os.path.getsize(path) > 100_000


def test_font_map_table_resolves_from_any_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = font.resource_path(os.path.join("resource", "font_map_table.json"))
    assert os.path.exists(p), p


NEW_LAYOUT = """<html><body>
<h3 class="newTestType">一. 判断题（共1题）</h3>
<div><div class="TiMu newTiMu ans-cc singleQuesId" data="405538856" id="question405538856">
  <div class="Zy_TItle clearfix">1. 判断题干</div>
</div></div>
<input type="hidden" id="x" value="y">
</body></html>"""


def test_new_quiz_layout_is_flagged_not_retried():
    data = decode_questions_info(NEW_LAYOUT)
    assert data["questions"] == []
    assert data.get("unsupported_layout") == "selectWorkQuestionYiPiYue"


def test_plain_empty_page_is_not_flagged_as_new_layout():
    data = decode_questions_info("<html><body>风控页</body></html>")
    assert data["questions"] == []
    assert not data.get("unsupported_layout")
