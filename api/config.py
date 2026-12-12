# -*- coding: utf-8 -*-
import os

# cookies.txt 固定在项目根目录。以前是相对路径，从别的目录启动程序就会
# 在 cwd 里另建一份 cookie，看起来像"登录态莫名失效"。
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class GlobalConst:
    AESKey = "u2oh6Vu^HWe4_AES"
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        "Sec-Ch-Ua": '"Chromium";v="118", "Google Chrome";v="118", "Not=A?Brand";v="99"',
    }
    COOKIES_PATH = os.path.join(_BASE_DIR, "cookies.txt")
    # 已经过期/截止的作业记在这里，别每轮都白做一遍（复变那个 25 题的测验就是这么被反复刷的）
    EXPIRED_PATH = os.path.join(_BASE_DIR, "expired_works.json")
    # 已经提交成功的作业记在这里。超星提交完并不会马上把任务点标成"已完成"，
    # 章节列表里它还挂在待办上，下一轮就会把同一份卷重答一遍（白烧 token，
    # 还可能用新答案覆盖旧答案）。记一份名单挡住重复提交。
    SUBMITTED_PATH = os.path.join(_BASE_DIR, "submitted_works.json")
    # 交过就不许再答题的作业。超星默认一份章节测验只让作答一次，交完再打开是
    # "查看已批阅作业"页：没有题目节点、没有 form。以前每轮都会拿这种页面重试 3 次
    # 再记进 retry_pending，等于每轮白打几十个请求，还会被当成"没做完"无限循环。
    NO_RETAKE_PATH = os.path.join(_BASE_DIR, "no_retake_works.json")
    VIDEO_HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        "Referer": "https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2023-1110-1610",
        "Host": "mooc1.chaoxing.com",
    }
    AUDIO_HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        "Referer": "https://mooc1.chaoxing.com/ananas/modules/audio/index_new.html?v=2023-0428-1705",
        "Host": "mooc1.chaoxing.com",
    }
    THRESHOLD = 3
