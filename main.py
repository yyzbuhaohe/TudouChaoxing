# -*- coding: utf-8 -*-
import argparse
import configparser
import json
import random
import time
import sys
import os
import traceback
from urllib3 import disable_warnings, exceptions

from api.logger import logger, PROJECT_NAME, add_file_sink
from api.base import Chaoxing, Account
from api.exceptions import LoginError, InputFormatError, MaxRollBackExceeded, AntiSpiderError
from api.answer import Tiku
from api.notification import Notification

# 关闭警告
disable_warnings(exceptions.InsecureRequestWarning)

# 每章之间的随机停顿默认区间(秒), 配置项 chapter_delay_min / chapter_delay_max 会覆盖它
DEFAULT_CHAPTER_DELAY_MIN = 3.0
DEFAULT_CHAPTER_DELAY_MAX = 9.0
# 防风控的长休息: 连刷 N 章后停一会儿，真人不会一节课接一节课秒开下一章
DEFAULT_REST_EVERY = 8
DEFAULT_REST_MIN = 120.0
DEFAULT_REST_MAX = 300.0
# 换课之间的停顿
COURSE_SWITCH_DELAY = (20.0, 60.0)


def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description="土豆刷学习通 · 超星学习通自动刷课（视频 / 文档 / 阅读 / 章节测验，不做考试）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument(
        "-c", "--config", type=str, default=None, help="使用配置文件运行程序"
    )
    parser.add_argument("-u", "--username", type=str, default=None, help="手机号账号")
    parser.add_argument("-p", "--password", type=str, default=None, help="登录密码")
    parser.add_argument(
        "-l", "--list", type=str, default=None, help="要学习的课程ID列表, 以 , 分隔"
    )
    parser.add_argument(
        "-s", "--speed", type=float, default=1.0, help="视频播放倍速 (默认1, 最大2)"
    )
    parser.add_argument(
        "-v",
        "--verbose",
        "--debug",
        action="store_true",
        help="启用调试模式, 输出DEBUG级别日志",
    )
    parser.add_argument(
        "-a", "--notopen-action", type=str, default="retry", 
        choices=["retry", "ask", "continue"],
        help="遇到关闭任务点时的行为: retry-重试, ask-询问, continue-继续"
    )
    parser.add_argument(
        "--solve-only",
        action="store_true",
        help="只做章节测验与作业, 跳过视频/文档/阅读任务 (和 --video-only 互斥, 后者优先)",
    )
    parser.add_argument(
        "--video-only",
        action="store_true",
        help="只刷视频/文档/阅读，跳过章节测验与作业（和 --solve-only 对称）",
    )
    parser.add_argument(
        "--scan-jobs",
        action="store_true",
        help="任务点巡检: 逐章列出每个任务点是否已完成, 一个学习请求都不发",
    )
    parser.add_argument(
        "--max-chapters",
        type=int,
        default=0,
        help="每门课最多处理 N 个未完成章节后停止(默认 0 = 不限制), 用于小步试跑",
    )

    # 在解析之前捕获 -h 的行为
    if len(sys.argv) == 2 and sys.argv[1] in {"-h", "--help"}:
        parser.print_help()
        sys.exit(0)

    return parser.parse_args()


def parse_bool(value, default=False) -> bool:
    """把配置里的布尔字符串解析成 bool, 无法识别时用默认值"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return default
    return text in ("1", "true", "yes", "on", "y", "t")


def load_config_from_file(config_path):
    """从配置文件加载设置"""
    config = configparser.ConfigParser()
    config.read(config_path, encoding="utf8")
    
    common_config = {}
    tiku_config = {}
    notification_config = {}
    
    # 检查并读取common节
    if config.has_section("common"):
        common_config = dict(config.items("common"))
        # 处理course_list，将字符串转换为列表
        if "course_list" in common_config and common_config["course_list"]:
            common_config["course_list"] = common_config["course_list"].split(",")
        # 处理speed，将字符串转换为浮点数（填错了不能让人启动就崩）
        if "speed" in common_config:
            try:
                common_config["speed"] = min(2.0, max(1.0, float(common_config["speed"])))
            except (TypeError, ValueError):
                logger.warning("配置项 speed 非法, 已按 1.0 处理")
                common_config["speed"] = 1.0
        # 处理notopen_action，设置默认值为retry
        if "notopen_action" not in common_config:
            common_config["notopen_action"] = "retry"
        # 处理布尔开关: solve_only 默认 false
        common_config["solve_only"] = parse_bool(common_config.get("solve_only"), False)
        # 只刷视频/文档/阅读，跳过章节测验与作业（和 solve_only 对称，用于分两轮刷）
        common_config["video_only"] = parse_bool(common_config.get("video_only"), False)
        # 任务点巡检开关(命令行 --scan-jobs 或配置项 scan_jobs)
        common_config["scan_jobs"] = parse_bool(common_config.get("scan_jobs"), False)
        # 每门课最多处理多少个未完成章节, 0 = 不限制
        try:
            common_config["max_chapters"] = int(common_config.get("max_chapters", 0) or 0)
        except (TypeError, ValueError):
            logger.warning("配置项 max_chapters 非法, 已按 0(不限制) 处理")
            common_config["max_chapters"] = 0
        # 每章之间的随机停顿(秒): 填错或 min>max 都退回 3~9, 不能让配置把程序卡死
        try:
            delay_min = float(common_config.get("chapter_delay_min", DEFAULT_CHAPTER_DELAY_MIN) or DEFAULT_CHAPTER_DELAY_MIN)
            delay_max = float(common_config.get("chapter_delay_max", DEFAULT_CHAPTER_DELAY_MAX) or DEFAULT_CHAPTER_DELAY_MAX)
        except (TypeError, ValueError):
            logger.warning("配置项 chapter_delay_min/chapter_delay_max 非法, 已按 3~9 秒处理")
            delay_min, delay_max = DEFAULT_CHAPTER_DELAY_MIN, DEFAULT_CHAPTER_DELAY_MAX
        if delay_min < 0 or delay_max < 0 or delay_min > delay_max:
            logger.warning(
                f"配置项 chapter_delay_min({delay_min}) / chapter_delay_max({delay_max}) 不合理"
                "(要求 0 <= min <= max), 已按 3~9 秒处理"
            )
            delay_min, delay_max = DEFAULT_CHAPTER_DELAY_MIN, DEFAULT_CHAPTER_DELAY_MAX
        common_config["chapter_delay_min"] = delay_min
        common_config["chapter_delay_max"] = delay_max
        # 长休息: 连刷 N 章后停 rest_min~rest_max 秒。填错就按默认 8 章 / 2~5 分钟
        try:
            rest_every = int(common_config.get("rest_every", DEFAULT_REST_EVERY) or DEFAULT_REST_EVERY)
            rest_min = float(common_config.get("rest_min", DEFAULT_REST_MIN) or DEFAULT_REST_MIN)
            rest_max = float(common_config.get("rest_max", DEFAULT_REST_MAX) or DEFAULT_REST_MAX)
        except (TypeError, ValueError):
            logger.warning("配置项 rest_every/rest_min/rest_max 非法, 已按 8 章 / 2~5 分钟处理")
            rest_every, rest_min, rest_max = DEFAULT_REST_EVERY, DEFAULT_REST_MIN, DEFAULT_REST_MAX
        if rest_every < 0 or rest_min < 0 or rest_max < rest_min:
            logger.warning("配置项 rest_every/rest_min/rest_max 不合理, 已按默认值处理")
            rest_every, rest_min, rest_max = DEFAULT_REST_EVERY, DEFAULT_REST_MIN, DEFAULT_REST_MAX
        common_config["rest_every"] = rest_every
        common_config["rest_min"] = rest_min
        common_config["rest_max"] = rest_max
    
    # 检查并读取tiku节
    if config.has_section("tiku"):
        tiku_config = dict(config.items("tiku"))
        # 处理数值类型转换（同样是填错也不许崩）
        for key in ["delay", "cover_rate"]:
            if key in tiku_config:
                try:
                    tiku_config[key] = float(tiku_config[key])
                except (TypeError, ValueError):
                    logger.warning(f"配置项 {key} 非法, 已忽略该值")
                    tiku_config.pop(key, None)

    # 检查并读取notification节
    if config.has_section("notification"):
        notification_config = dict(config.items("notification"))
    
    return common_config, tiku_config, notification_config


def build_config_from_args(args):
    """从命令行参数构建配置

    两个模式开关互斥: 同时给出 --video-only 与 --solve-only 时以 video_only 优先,
    用来保证"先刷视频、再做测验"的两轮跑法不会被一次误敲打乱。
    """
    solve_only = bool(getattr(args, "solve_only", False))
    video_only = bool(getattr(args, "video_only", False))
    if video_only and solve_only:
        solve_only = False
    common_config = {
        "username": args.username,
        "password": args.password,
        "course_list": args.list.split(",") if args.list else None,
        "speed": args.speed if args.speed else 1.0,
        "notopen_action": args.notopen_action if args.notopen_action else "retry",
        "solve_only": solve_only,
        "video_only": video_only,
        "max_chapters": int(getattr(args, "max_chapters", 0) or 0),
        "scan_jobs": bool(getattr(args, "scan_jobs", False)),
        "chapter_delay_min": DEFAULT_CHAPTER_DELAY_MIN,
        "chapter_delay_max": DEFAULT_CHAPTER_DELAY_MAX,
    }
    return common_config, {}, {}


def init_config():
    """初始化配置

    注意：用 -c 读配置文件时，命令行上**显式给出**的开关仍然生效（覆盖配置文件），
    否则 "python main.py -c config.ini --scan-jobs" 这种组合会静默失效、直接开始刷课。
    """
    args = parse_args()

    if args.config:
        common_config, tiku_config, notification_config = load_config_from_file(args.config)
        if getattr(args, "scan_jobs", False):
            common_config["scan_jobs"] = True
        if getattr(args, "solve_only", False):
            # 命令行显式说"只做测验"，就要盖掉配置文件里的 video_only，
            # 否则 main() 里 video_only 优先，这一轮又变成刷视频了（静默跑错模式）
            common_config["solve_only"] = True
            common_config["video_only"] = False
        if getattr(args, "video_only", False):
            # 只刷视频与只做测验互斥, 命令行给了 --video-only 就把 solve_only 压掉
            common_config["video_only"] = True
            common_config["solve_only"] = False
        if getattr(args, "max_chapters", 0):
            common_config["max_chapters"] = int(args.max_chapters)
        if getattr(args, "verbose", False):
            from api.logger import logger as _logger
            _logger.remove()
            add_file_sink("TRACE")
        return common_config, tiku_config, notification_config

    return build_config_from_args(args)


class RollBackManager:
    """课程回滚管理器，避免无限回滚。

    这里踩过一个真·死循环：原来 new_job() 只要"换章"就把 rollback_times 清零，
    而回滚的定义就是"退回上一章、处理完、再回到这一章" —— 于是每次回到卡住的那章
    计数都已经被清零，永远到不了 3 次上限，两章之间无限来回。
    未开放章节（notopen_action=retry 是云端默认值）一撞上就是这个局面。

    改法：按章节 id 分别计数，换章只更新"当前在哪"，绝不清零。
    """

    LIMIT = 3

    def __init__(self):
        self.rollback_times = 0          # 当前章节累计回滚次数
        self.rollback_id = ""
        self._counts: dict = {}

    def add_times(self, id: str):
        """记一次回滚。同一章累计到 3 次就抛异常，让上层停掉这门课。"""
        key = str(id)
        self._counts[key] = self._counts.get(key, 0) + 1
        self.rollback_id = key
        self.rollback_times = self._counts[key]
        logger.warning(
            "章节 %s 第 %d 次回滚（上限 %d）" % (key, self.rollback_times, self.LIMIT)
        )
        if self.rollback_times >= self.LIMIT:
            raise MaxRollBackExceeded(
                "章节 %s 已回滚 %d 次仍未通过，请手动检查该章任务点（可能是上一章的测验没提交）"
                % (key, self.rollback_times)
            )

    def new_job(self, id: str):
        """更新"当前在哪一章"。**不清零计数** —— 清零就是那个死循环的来源。"""
        key = str(id)
        if key != self.rollback_id:
            self.rollback_id = key
            self.rollback_times = self._counts.get(key, 0)


def init_chaoxing(common_config, tiku_config):
    """初始化超星实例"""
    username = common_config.get("username", "")
    password = common_config.get("password", "")
    
    # 如果没有提供用户名密码，从命令行获取
    if not username or not password:
        if not sys.stdin or not sys.stdin.isatty():
            raise InputFormatError(
                "config.ini 里的 username / password 是空的，而当前环境没法交互输入"
                "（云端 Actions 就是这样，会一直卡在 input()）。"
                "请检查 config.ini 或仓库 Secrets 里的 CHX_USERNAME / CHX_PASSWORD。"
            )
        username = input("请输入你的手机号, 按回车确认\n手机号:")
        password = input("请输入你的密码, 按回车确认\n密码:")
    
    account = Account(username, password)
    
    # 设置题库
    tiku = Tiku()
    tiku.config_set(tiku_config)  # 载入配置
    try:
        tiku = tiku.get_tiku_from_config()  # 载入题库
        tiku.init_tiku()  # 初始化题库
    except Exception as exc:  # noqa: BLE001
        # 以前 provider 写错或配置缺项是 KeyError 直接冒出去，用户只看到一行 KeyError: 'endpoint'。
        raise InputFormatError(
            "题库初始化失败：%s\n"
            "  检查 config.ini 的 [tiku] 段：provider 要写对（TikuLLM / TikuYanxi / "
            "TikuLike / TikuAdapter / AI / SiliconFlow），选中的那家需要的字段要填全。"
            % exc
        ) from exc
    
    # 获取查询延迟设置
    query_delay = tiku_config.get("delay", 0)

    # 实例化超星API
    chaoxing = Chaoxing(
        account=account,
        tiku=tiku,
        query_delay=query_delay,
    )
    
    return chaoxing


def handle_not_open_chapter(notopen_action, point, tiku, RB, auto_skip_notopen=False):
    """处理未开放章节"""
    if notopen_action == "retry":
        # 默认处理方式：重试上一章
        # 针对题库启用情况
        if not tiku or tiku.DISABLE or not tiku.SUBMIT:
            # 题库没启用 / 只保存不提交时，上一章的测验永远不会被提交，这一章就永远锁着。
            # 以前这里 return -1 直接结束整门课：云端 workflow 的 submit 默认输入就是
            # false（文档写的是"只保存，你自己去提交"），于是第一次撞上未开放章节，
            # 这本课剩下的章节一节都不跑了 —— 静默漏刷一整门课。
            # 现在只跳过这一章，后面的章节继续试（万一有已开放的）。
            logger.warning(
                "章节「%s」未开放，而当前是「只保存不提交」或题库未启用（上一章测验不会自动提交），"
                "跳过这一章继续往后跑；要连测验一起提交请把 tiku.submit 设为 true"
                % point.get("title", "")
            )
            return 1  # 跳过本章，继续下一章
        RB.add_times(point["id"])
        return 0  # 重试上一章节
        
    elif notopen_action == "ask":
        # 询问模式 - 判断是否需要询问
        if not auto_skip_notopen:
            user_choice = input(f"章节 {point['title']} 未开放，是否继续检查后续章节？(y/n): ")
            if user_choice.lower() != 'y':
                # 用户选择停止
                logger.info("根据用户选择停止检查后续章节")
                return -1  # 退出标记
            # 用户选择继续，设置自动跳过标志
            logger.info("用户选择继续检查后续章节，将自动跳过连续的未开放章节")
            return 1, True  # 继续下一章节, 设置自动跳过
        else:
            logger.info(f"章节 {point['title']} 未开放，自动跳过")
            return 1, auto_skip_notopen  # 继续下一章节, 保持自动跳过状态
            
    else:  # notopen_action == "continue"
        # 继续模式，直接跳过当前章节
        logger.info(f"章节 {point['title']} 未开放，根据配置跳过此章节")
        return 1  # 继续下一章节


_JOB_TYPE_LABELS = {
    "video": "视频",
    "document": "文档",
    "workid": "测验/作业",
    "read": "阅读",
    "unknown": "未知",
}


def _job_label(item: dict) -> str:
    """任务点类型的中文标签"""
    return _JOB_TYPE_LABELS.get(str(item.get("type", "")), str(item.get("type", "")))


def _job_name(item: dict) -> str:
    """任务点的显示名：视频用文件名，其它用 jobid 兜底"""
    return str(item.get("name") or item.get("jobid") or "")


def scan_jobs(chaoxing, course_task):
    """任务点巡检：逐章列出每个任务点的完成状态。

    只读接口，不发任何视频进度上报或答题请求。用来回答"我到底还剩哪些没做"。
    """
    total_all = 0
    passed_all = 0
    pending_all = 0
    for course in course_task:
        print(f"\n==== 课程《{course['title']}》（{course['courseId']}） ====")
        point_list = chaoxing.get_course_point(
            course["courseId"], course["clazzId"], course["cpi"]
        )
        points = point_list.get("points", [])
        finished = sum(1 for p in points if p.get("has_finished"))
        print(f"      章节 {len(points)} 个, 章节级已完成 {finished} 个")
        for point in points:
            time.sleep(0.3)
            jobs, job_info = chaoxing.get_job_list(
                course["clazzId"], course["courseId"], course["cpi"], point["id"],
                include_passed=True,
            )
            if job_info.get("notOpen"):
                print(f"  · {point['title'][:34]:<36} [未开放]")
                continue
            passed = job_info.get("passed_jobs", []) or []
            passed_all += len(passed)
            pending_all += len(jobs)
            total_all += len(passed) + len(jobs)
            flag = "已完成" if point.get("has_finished") else "未完成"
            print(
                f"  · {point['title'][:34]:<36} [{flag}] "
                f"待办 {len(jobs)} / 已通过 {len(passed)}"
            )
            for item in passed:
                print(f"      ✅ {_job_label(item):<8} {_job_name(item)[:46]}")
            for job in jobs:
                print(f"      ⬜ {_job_label(job):<8} {_job_name(job)[:46]}")
    print(
        f"\n[巡检汇总] 任务点 {total_all} 个: 已通过 {passed_all}, 待办 {pending_all}"
    )
    print("[巡检汇总] 本次巡检未发送任何学习或提交请求")


# 重试清单跟脚本放一起。用相对路径的话，换个工作目录启动就"读不到上一轮"，
# 云端 workflow 的 cache 也会白恢复。
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PENDING_FILE = os.path.join(BASE_DIR, "retry_pending.json")


def _load_pending() -> dict:
    """读取上一轮被 403 挡下、没能刷完的任务点。"""
    try:
        with open(PENDING_FILE, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_pending(data: dict) -> None:
    try:
        with open(PENDING_FILE, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=1)
    except OSError as exc:
        logger.warning(f"写 {PENDING_FILE} 失败: {exc}")


def _add_pending(course: dict, point: dict, job: dict) -> None:
    """把被跳过的任务点记下来，下一轮优先重试。"""
    data = _load_pending()
    cid = str(course.get("courseId", ""))
    entry = data.setdefault(cid, {"title": course.get("title", ""), "chapters": {}})
    ch = entry["chapters"].setdefault(str(point.get("id", "")), {
        "title": point.get("title", ""),
        "jobs": [],
    })
    jid = str(job.get("jobid", ""))
    if jid and jid not in ch["jobs"]:
        ch["jobs"].append(jid)
    if jid:
        # 记下这个任务点失败了几轮。永远失败的视频（比如那个上报必 403 的）
        # 不然会每轮都重播一遍，白烧一整段播放时间。
        fails = ch.setdefault("fails", {})
        fails[jid] = int(fails.get(jid, 0)) + 1
        if fails[jid] >= GIVE_UP_AFTER:
            logger.error(
                f"该任务点已连续 {fails[jid]} 轮失败，本轮起不再尝试（需要人工看一眼）: "
                f"{point.get('title', '')} / {job.get('name', '')[:40]}"
            )
    _save_pending(data)
    logger.warning(f"已记入重试清单(下一轮优先): {point.get('title', '')} / {job.get('name', '')[:40]}")


def _softblock_key(course: dict, point: dict) -> str:
    return "%s:%s" % (course.get("courseId", ""), point.get("id", ""))


def _softblock_count(course: dict, point: dict) -> int:
    data = _load_pending()
    return int((data.get("_softblock") or {}).get(_softblock_key(course, point), 0) or 0)


def _mark_softblock(course: dict, point: dict) -> int:
    """记一次"这章又空卡片了"，返回累计轮数。

    软风控不吃任务点级的失败计数（没有具体 job），所以以前每轮都在这章白等
    6+16 分钟。实测 7.1 仿真实验 每轮吃掉 22 分钟，就是单轮 150 分钟预算的 15%。
    """
    data = _load_pending()
    marks = data.setdefault("_softblock", {})
    key = _softblock_key(course, point)
    marks[key] = int(marks.get(key, 0) or 0) + 1
    _save_pending(data)
    return marks[key]


def _pending_fails(course: dict, point, job: dict) -> int:
    """这个任务点已经连续失败过几轮了。"""
    if point is None:
        return 0
    data = _load_pending()
    cid = str(course.get("courseId", ""))
    ch = (data.get(cid) or {}).get("chapters", {}).get(str(point.get("id", "")))
    if not isinstance(ch, dict):
        return 0
    fails = ch.get("fails")
    if not isinstance(fails, dict):
        return 0
    return int(fails.get(str(job.get("jobid", "")), 0) or 0)


def _drop_pending(course: dict, point: dict, job: dict) -> None:
    data = _load_pending()
    cid = str(course.get("courseId", ""))
    ch = (data.get(cid) or {}).get("chapters", {}).get(str(point.get("id", "")))
    if not ch:
        return
    jid = str(job.get("jobid", ""))
    if jid in ch["jobs"]:
        ch["jobs"].remove(jid)
    fails = ch.get("fails")
    if isinstance(fails, dict):
        fails.pop(jid, None)
    if not ch["jobs"]:
        data[cid]["chapters"].pop(str(point.get("id", "")), None)
    if not data.get(cid, {}).get("chapters"):
        data.pop(cid, None)
    _save_pending(data)


# 本轮里"上报反复被拒(403)"的视频计数：同一个视频不许重播第二遍。
# 实测代价：Unit2KeySentenceStructures.mp4 每播完 7:25 就被 403 拒一次，
# 外层冷却 6 分钟后整章重试 → 又从头播一遍，3.5 小时里 43 次 403、只完成 7 个视频。
_VIDEO_FORBIDDEN: dict = {}

# 本次运行里因为「章节未开放」被跳过的章（每门课开始时清零）
_LOCKED_SKIPPED: dict = {"n": 0, "titles": []}

# 同一个任务点连续失败这么多轮就不再尝试（记录在 retry_pending.json 里）
GIVE_UP_AFTER = 3


def _mark_work(stats):
    """标记"这一章真的动手做了任务"，供 --max-chapters 计数。

    以前是"没标 has_finished 就算处理过一章"，于是测验轮把名额全花在
    "打开看了 3 个纯视频章、什么都没做"上，一道题都没轮上。
    """
    if isinstance(stats, dict):
        stats["did_work"] = True


def process_job(chaoxing, course, job, job_info, speed, solve_only=False, point=None, video_only=False,
                stats: dict = None):
    """处理单个任务点

    stats 用来给上层记账：只有真的动手做了任务才置 did_work，
    否则"打开看了 3 章、什么都没做"也会占掉 --max-chapters 的名额
    （测验轮就是这么被截断在 3 个纯视频章里的，一道题都没做到）。
    """
    job_type = job.get("type", "")
    job_id = str(job.get("jobid", ""))
    # 只做测验模式: 视频/文档/阅读跳过, 章节测验与作业照常处理
    if solve_only and job_type not in ("workid",):
        logger.info(f"已开启只做测验模式, 跳过 {job_type} 任务: {course['title']} 任务ID: {job_id}")
        return
    # 只刷视频模式：测验/作业全部跳过，留给第二轮单独刷
    if video_only and job_type == "workid":
        logger.info(f"已开启只刷视频模式, 跳过测验任务: {course['title']} 任务ID: {job_id}")
        return
    # 视频任务
    if job["type"] == "video":
        if _VIDEO_FORBIDDEN.get(job_id, 0) >= 1:
            # 已经撞过 403 了，重播一遍还是同样结局，直接跳过。
            # 注意：这里**不能** _add_pending —— 章节级冷却会反复重试同一章，
            # 每次都 +1 的话同一轮就能把这个视频的失败计数顶到 3，永久拉黑，
            # 而 fails 只有成功时才清，等于这个任务点再也刷不了。
            logger.warning(
                f"该视频上报已被拒过(403)，本轮不再重播: {job.get('name', '')[:40]}"
            )
            return
        _fails = _pending_fails(course, point, job)
        if _fails >= GIVE_UP_AFTER:
            logger.error(
                f"该视频已连续 {_fails} 轮刷失败，不再重试（要人工看一眼）: "
                f"{job.get('name', '')[:40]}"
            )
            return
        _mark_work(stats)
        logger.trace(f"识别到视频任务, 任务章节: {course['title']} 任务ID: {job['jobid']}")
        # 超星的接口没有返回当前任务是否为Audio音频任务
        video_result = chaoxing.study_video(
            course, job, job_info, _speed=speed, _type="Video"
        )
        # 这里原来会「换会话后把同一个视频从头再播一遍」，而 cookie 活着时
        # refresh_session() 什么都没换（study_video 每次自己建 session），纯空转；
        # 再叠上后面的 Audio 兜底，一个任务点能被完整播 3 遍。
        #
        # 注意：音频任务第一次按 Video 播，服务端会回 403 —— 和真风控同一个返回值，
        # 所以**不能**因为 403 就跳过音频兜底，否则所有 mp3 任务全部失败。
        # 折中：最多两遍（Video → Audio），两遍都不成才判风控。
        if chaoxing.StudyResult.is_failure(video_result):
            logger.warning("按视频播放未成功，尝试按音频再播一遍: %s" % job.get("name", "")[:40])
            _audio_result = chaoxing.study_video(
                course, job, job_info, _speed=speed, _type="Audio")
            if not chaoxing.StudyResult.is_failure(_audio_result):
                video_result = _audio_result
            elif _audio_result == chaoxing.StudyResult.FORBIDDEN:
                # 两遍都是 403：这才是真的风控
                video_result = _audio_result
        if chaoxing.StudyResult.is_failure(video_result):
            # 视频上报反复被拒（403）几乎都是风控，继续一个个试只会让风控更严
            if video_result == chaoxing.StudyResult.FORBIDDEN:
                _VIDEO_FORBIDDEN[job_id] = _VIDEO_FORBIDDEN.get(job_id, 0) + 1
                raise AntiSpiderError("视频上报连续被拒(403)，疑似风控")
            logger.warning(
                f"出现异常任务 -> 任务章节: {course['title']} 任务ID: {job['jobid']}, 已跳过"
            )
            if point is not None:
                _add_pending(course, point, job)
        elif point is not None:
            _drop_pending(course, point, job)
    # 文档任务
    elif job["type"] == "document":
        _mark_work(stats)
        logger.trace(f"识别到文档任务, 任务章节: {course['title']} 任务ID: {job['jobid']}")
        # 返回值以前直接丢掉：文档刷失败既不打日志也不进重试清单，
        # 章节照样往下走，最后显示"已完成"，属于最隐蔽的漏刷。
        _result = chaoxing.study_document(course, job)
        if chaoxing.StudyResult.is_failure(_result):
            logger.warning(f"文档任务未完成, 已记入下一轮: {job.get('jobid', '')}")
            if point is not None:
                _add_pending(course, point, job)
        elif point is not None:
            _drop_pending(course, point, job)
    # 章节测验 / 作业任务
    elif job["type"] == "workid":
        # 考试任务点(带 exam- 前缀)不做: 取卷/交卷接口未验证, 而且交卷不可逆
        if job_id.startswith("exam-"):
            logger.info(f"跳过考试任务点(本程序只做章节测验与作业) -> {job_id}")
            return
        _mark_work(stats)
        logger.trace(f"识别到章节测验/作业任务, 任务章节: {course['title']} 任务ID: {job_id}")
        _result = chaoxing.study_work(course, job, job_info)
        if chaoxing.StudyResult.is_failure(_result):
            # 提交失败（网络 5xx、风控、页面改版）以前没人管，这一题就这么丢了
            logger.warning(f"章节测验/作业未完成, 已记入下一轮: {job_id}")
            if point is not None:
                _add_pending(course, point, job)
        elif point is not None:
            _drop_pending(course, point, job)
    # 阅读任务
    elif job["type"] == "read":
        _mark_work(stats)
        logger.trace(f"识别到阅读任务, 任务章节: {course['title']}")
        _result = chaoxing.strdy_read(course, job, job_info)
        if chaoxing.StudyResult.is_failure(_result):
            logger.warning(
                "阅读任务未完成（超星 readv2 接口有时直接回「无效的请求参数」），"
                f"需要手动点开读一下: {job.get('title', '')[:30]}"
            )
            if point is not None:
                _add_pending(course, point, job)
        elif point is not None:
            _drop_pending(course, point, job)


def process_chapter(chaoxing, course, point, RB, notopen_action, speed, auto_skip_notopen=False,
                    solve_only=False, video_only=False,
                    chapter_delay_min=DEFAULT_CHAPTER_DELAY_MIN,
                    chapter_delay_max=DEFAULT_CHAPTER_DELAY_MAX,
                    stats: dict = None):
    """处理单个章节"""
    logger.info(f'当前章节: {point["title"]}')
    
    if point["has_finished"]:
        logger.info(f'章节：{point["title"]} 已完成所有任务点')
        return 1, auto_skip_notopen  # 继续下一章节
    
    # 随机等待，避免请求过快（云端 IP 更需要拉开节奏，防风控）
    # 区间来自配置 chapter_delay_min / chapter_delay_max，测验轮可以调大
    sleep_duration = random.uniform(chapter_delay_min, chapter_delay_max)
    logger.debug(f"本次随机等待时间: {sleep_duration:.3f}s")
    time.sleep(sleep_duration)
    
    # 获取当前章节的所有任务点
    jobs = []
    job_info = None
    jobs, job_info = chaoxing.get_job_list(
        course["clazzId"], course["courseId"], course["cpi"], point["id"],
        include_passed=True,
        job_count=int(point.get("jobCount") or 0),
    )
    # 已完成的任务点不再执行，但要明确告诉用户"这个已经做过了"
    for _passed in job_info.get("passed_jobs", []) or []:
        logger.info(
            f'任务点已完成, 跳过: [{_job_label(_passed)}] {_job_name(_passed)[:40]}'
        )

    # 任务点页面连续异常（登录态抖动/风控）时，不能当成"这章没任务"——那会让整章被静默跳过
    if job_info.get("invalid"):
        logger.error(
            f"任务点页面异常（重试后仍失败），本章本次跳过且不当作已完成: {point.get('title', '')}"
        )
        return 1, auto_skip_notopen

    # 发现未开放章节, 根据配置处理
    try:
        if job_info.get("notOpen", False):
            # 先记一笔：这门课有几章因为「锁着」被跳过。
            # 只保存不提交（submit=false）时这是常态，收尾再喊「全部完成」就骗人了。
            _LOCKED_SKIPPED["n"] += 1
            _LOCKED_SKIPPED["titles"].append(str(point.get("title", ""))[:24])
            result = handle_not_open_chapter(
                notopen_action, point, chaoxing.tiku, RB, auto_skip_notopen
            )
            
            if isinstance(result, tuple):
                return result  # 返回继续标志和更新后的auto_skip_notopen
            else:
                return result, auto_skip_notopen
        
        # 遇到开放的章节，重置自动跳过状态
        auto_skip_notopen = False
        RB.new_job(point["id"])

    except MaxRollBackExceeded:
        logger.error("回滚次数已达3次, 请手动检查学习通任务点完成情况")
        # 跳过该课程
        return -1, auto_skip_notopen  # 退出标记
    
    chaoxing.rollback_times = RB.rollback_times
    
    # 可能存在章节无任何内容的情况
    if not jobs:
        _unsupported = job_info.get("unsupported") or []
        if _unsupported:
            # 问卷调查 / 直播 / 讨论 这类，程序不做。明说一句，别让人以为是失败
            kinds = "、".join(sorted({u.get("type") or "未知" for u in _unsupported}))
            logger.info(
                f"本章只有程序不处理的类型（{kinds}），跳过 -> {point.get('title', '')[:30]}"
            )
            return 1, auto_skip_notopen
        if RB.rollback_times > 0:
            logger.trace(f"回滚中 尝试空页面任务, 任务章节: {course['title']}")
            # 返回值以前直接丢：空页面任务失败完全无感知，回滚要的"解锁动作"没做成也没人知道
            if chaoxing.StudyResult.is_failure(chaoxing.study_emptypage(course, point)):
                logger.warning(f"空页面任务未完成: {point.get('title', '')[:30]}")
        return 1, auto_skip_notopen  # 继续下一章节
    
    # 遍历所有任务点
    for job in jobs:
        process_job(chaoxing, course, job, job_info, speed, solve_only=solve_only, point=point,
                    video_only=video_only, stats=stats)
    
    return 1, auto_skip_notopen  # 继续下一章节


def process_course(chaoxing, course, notopen_action, speed, solve_only=False, max_chapters=0, video_only=False,
                   chapter_delay_min=DEFAULT_CHAPTER_DELAY_MIN,
                   chapter_delay_max=DEFAULT_CHAPTER_DELAY_MAX,
                   rest_every=DEFAULT_REST_EVERY,
                   rest_min=DEFAULT_REST_MIN,
                   rest_max=DEFAULT_REST_MAX):
    """处理单个课程"""
    logger.info(f"开始学习课程: {course['title']}")
    
    # 获取当前课程的所有章节
    point_list = chaoxing.get_course_point(
        course["courseId"], course["clazzId"], course["cpi"]
    )
    points = point_list.get("points") if isinstance(point_list, dict) else None
    if not points:
        # 章节页被风控 / 改版时解码结果是空的。不报警的话，这门课会被静默算成
        # "没有要做的章节"，看起来像已经刷完了。
        logger.warning(
            f"课程《{course.get('title', '?')}》章节列表为空（可能被风控或页面改版），"
            "本门课跳过，下一轮再试"
        )
        return

    # 上一轮被 403 挡下的章节排到最前面, 趁登录态新鲜先啃硬骨头
    _pend = _load_pending().get(str(course["courseId"]), {}).get("chapters", {})
    if _pend:
        _points = point_list["points"]
        _points.sort(key=lambda p: 0 if str(p["id"]) in _pend else 1)
        logger.info(f"本轮优先重试 {len(_pend)} 个上次失败章节")

    # 为了支持课程任务回滚, 采用下标方式遍历任务点
    __point_index = 0
    # 记录用户是否选择继续跳过连续的未开放任务点
    auto_skip_notopen = False
    # 初始化回滚管理器
    RB = RollBackManager()
    
    handled_chapters = 0
    _LOCKED_SKIPPED["n"] = 0
    _LOCKED_SKIPPED["titles"] = []
    anti_spider_hits = 0      # 本章连续被拦次数
    anti_spider_total = 0     # 整门课累计被拦次数（用于判断是不是账号级封锁）
    rest_done = 0

    def maybe_rest():
        """连刷 N 章就长休息一次。风控是按"持续活跃时长"累积的，光靠几秒间隔挡不住。"""
        nonlocal rest_done
        if not rest_every:
            return
        if handled_chapters and handled_chapters % rest_every == 0 and handled_chapters != rest_done:
            rest_done = handled_chapters
            seconds = random.uniform(rest_min, rest_max)
            logger.info(
                f"已连续处理 {handled_chapters} 章, 按防风控策略休息 {seconds / 60:.1f} 分钟"
            )
            time.sleep(seconds)

    while __point_index < len(point_list["points"]):
        point = point_list["points"][__point_index]
        logger.debug(f"当前章节 __point_index: {__point_index}")

        if max_chapters and handled_chapters >= max_chapters:
            logger.info(f"已达到本次试跑上限({max_chapters} 章), 停止处理课程: {course['title']}")
            break

        was_finished = point.get("has_finished", False)
        chapter_stats = {"did_work": False}

        def _count_work():
            """只给"真的做了事"的章节记账，打开看一眼不算"""
            nonlocal handled_chapters
            if was_finished or not chapter_stats.get("did_work"):
                return
            handled_chapters += 1
            maybe_rest()

        try:
            result, auto_skip_notopen = process_chapter(
                chaoxing, course, point, RB, notopen_action, speed, auto_skip_notopen,
                solve_only=solve_only, video_only=video_only,
                chapter_delay_min=chapter_delay_min, chapter_delay_max=chapter_delay_max,
                stats=chapter_stats,
            )
        except AntiSpiderError as exc:
            # 风控要分两种：**某一章**抽不出数据，还是**整个账号**被拦。
            # 之前的逻辑是"连着撞 3 次就放弃整门课"，实测代价太大：
            # 2026-11 的 6 轮云端运行，每轮都在同一章（21.1 阅读）被抽空页面，
            # 冷却 5+16+30=51 分钟后放弃整门课，后面的课一节没跑，6 轮 372 分钟零成果。
            # 现在的策略：本章救不回来就跳过它，继续下一章；整门课撞太多次才真停。
            anti_spider_hits += 1
            anti_spider_total += 1

            # 这一章上一轮也空卡片？那就不值得再等 6+16 分钟，一次探不通就走
            _hist = _softblock_count(course, point)
            if _hist >= 2 and anti_spider_hits >= 1:
                logger.error(
                    "该章已连续 %d 轮返回空卡片（软风控），本轮只探一次就跳过：%s"
                    % (_hist, str(point.get("title", ""))[:26])
                )
                anti_spider_hits = 0
                _count_work()
                __point_index += 1
                continue

            if anti_spider_hits > 2:
                # 这一章连撞 3 次（已等 5+15=20 分钟），基本可以确定是这章的问题，跳过
                logger.error(
                    "本章连续 %d 次被风控拦截，跳过该章继续下一章：%s"
                    % (anti_spider_hits, str(point.get("title", ""))[:26])
                )
                anti_spider_hits = 0
                _n = _mark_softblock(course, point)
                if _n >= 2:
                    logger.error(
                        "下一轮起该章只探一次就跳过（已连续 %d 轮空卡片）" % _n
                    )
                _count_work()
                if anti_spider_total >= 6:
                    logger.error(
                        "整门课累计 %d 次风控拦截，停止处理课程: %s\n"
                        "  多半是账号需要人工解锁：浏览器登录学习通，随便打开一节课，"
                        "把弹出的验证码输进去，再跑一次即可。" % (anti_spider_total, course["title"])
                    )
                    return
                __point_index += 1
                continue

            # 5 / 15 分钟阶梯 + 抖动；风控按时间窗口算，等太短等于没等
            wait_min = {1: 5}.get(anti_spider_hits, 15) + random.uniform(0, 2)
            logger.warning(
                "被超星风控拦截（%s），冷却 %.0f 分钟后重试本章（第 %d/2 次）：%s"
                % (str(exc)[:60], wait_min, anti_spider_hits, point.get("title", "")[:20])
            )
            time.sleep(wait_min * 60)
            continue
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - 单章故障不能拖垮整门课
            # 通宵跑时, 单个章节的网络抖动/页面改版不该让整门课停下来
            logger.error(
                "章节处理异常, 跳过该章继续: "
                + str(point.get("title", ""))[:30]
                + " -> "
                + type(exc).__name__
                + ": "
                + str(exc)
            )
            logger.debug(traceback.format_exc())
            # 只有真正动手做过的章节才计入上限
            _count_work()
            __point_index += 1
            continue
        # 这一章跑完了，说明风控没在拦，连击计数清零；
        # 以前是整门课累计，几个小时里零散撞两次就误判成"连续 3 次"提前收工
        anti_spider_hits = 0
        _count_work()

        if result == -1:  # 退出当前课程
            break
        elif result == 0:  # 重试前一章节
            # 以前直接 __point_index -= 1，第一章回滚时会变成 -1，
            # 取到 points[-1] 也就是"跳去最后一章"，整门课就乱序了。
            # 但也别用 max(0, idx-1) 兜底：idx 本来就是 0 时它会原地自旋，
            # 三次回滚后 MaxRollBackExceeded，几十秒就把整门课结束了。
            if __point_index == 0:
                logger.warning(
                    "第一章未开放且没有上一章可回滚，跳过本章继续往后: %s"
                    % str(point.get("title", ""))[:30]
                )
                __point_index += 1
            else:
                __point_index -= 1
        else:  # 继续下一章节
            __point_index += 1

    if _LOCKED_SKIPPED["n"]:
        # 以前这些章被悄悄跳过，最后还打印「全部完成」，用户以为刷完了。
        logger.warning(
            "本门课有 %d 章因为「章节未开放」被跳过（多半是上一章的测验只保存没提交）：%s"
            % (_LOCKED_SKIPPED["n"], "、".join(_LOCKED_SKIPPED["titles"][:6]))
        )


def filter_courses(all_course, course_list):
    """过滤要学习的课程"""
    if not course_list:
        # 手动输入要学习的课程ID列表
        print("*" * 10 + "课程列表" + "*" * 10)
        for course in all_course:
            print(f"ID: {course['courseId']} 课程名: {course['title']}")
        print("*" * 28)
        # 云端（Actions）没有终端，input() 要么 EOF 要么直接挂住。
        # 与其让它卡到 150 分钟超时，不如当场报一句人话。
        if not sys.stdin or not sys.stdin.isatty():
            raise InputFormatError(
                "没有配置课程 ID，而当前环境不能交互输入（云端 Actions 就是这样）。"
                "请把课程 ID 填进 config.ini 的 course_list，或仓库 Secret 的 CHX_COURSE。"
                "上面已经列出了所有课程的 ID，复制过来即可。"
            )
        try:
            course_list = input(
                "请输入想要学习的课程列表,以逗号分隔,例: 2151141,189191,198198\n"
            ).split(",")
        except Exception as e:
            raise InputFormatError("输入格式错误") from e

    # 课程 ID 里带空格是常见的复制粘贴事故：config 里写 "266887717, 265891345"
    # 以前会因为 " 265891345" 匹配不上而静默变成"刷全部课程"
    wanted = [str(c).strip() for c in course_list if str(c).strip()]
    # 筛选需要学习的课程
    course_task = []
    matched = set()
    for course in all_course:
        cid = str(course["courseId"]).strip()
        if cid in wanted:
            course_task.append(course)
            matched.add(cid)

    missing = [c for c in wanted if c not in matched]
    if missing:
        logger.warning(f"这些课程 ID 没在账号的课程列表里找到: {', '.join(missing)}")

    # 没有指定课程，或者一个都没匹配上（多半是 ID 抄错了），才退回"刷全部"
    if not course_task:
        if wanted:
            logger.warning("配置的课程 ID 一个都没匹配上, 本次改为处理全部课程（建议核对 ID）")
        course_task = all_course

    # 去重：账号课程列表里确实有重复项（实测 266051815 乒乓球 出现过两次），
    # 不去重就是整门课白刷第二遍。两条分支都要过这一关。
    unique, seen = [], set()
    for course in course_task:
        cid = str(course.get("courseId", "")).strip()
        if cid in seen:
            logger.info(f"课程列表里有重复项，已跳过重复的: {course.get('title', cid)}")
            continue
        seen.add(cid)
        unique.append(course)
    return unique


def print_tiku_report(chaoxing):
    """程序收尾时打印题库统计(大模型解题调用次数/失败数/token/缓存命中)"""
    report = getattr(getattr(chaoxing, "tiku", None), "report", None)
    if not callable(report):
        return
    try:
        report()
    except Exception as e:
        logger.warning(f"输出题库统计失败: {type(e).__name__}: {e}")


def main():
    """主程序入口"""
    chaoxing = None
    try:
        # 初始化配置
        common_config, tiku_config, notification_config = init_config()
        
        # 规范化播放速度
        speed = min(2.0, max(1.0, common_config.get("speed", 1.0)))
        notopen_action = common_config.get("notopen_action", "retry")
        solve_only = parse_bool(common_config.get("solve_only"), False)
        video_only = parse_bool(common_config.get("video_only"), False)
        max_chapters = int(common_config.get("max_chapters", 0) or 0)
        # 章节间隔（load_config_from_file 已经做过校验，这里再兜一次底）
        chapter_delay_min = float(common_config.get("chapter_delay_min", DEFAULT_CHAPTER_DELAY_MIN) or DEFAULT_CHAPTER_DELAY_MIN)
        chapter_delay_max = float(common_config.get("chapter_delay_max", DEFAULT_CHAPTER_DELAY_MAX) or DEFAULT_CHAPTER_DELAY_MAX)
        if chapter_delay_min < 0 or chapter_delay_max < 0 or chapter_delay_min > chapter_delay_max:
            chapter_delay_min, chapter_delay_max = DEFAULT_CHAPTER_DELAY_MIN, DEFAULT_CHAPTER_DELAY_MAX
        logger.info(f"本次章节间隔: {chapter_delay_min:.1f}~{chapter_delay_max:.1f} 秒")
        rest_every = int(common_config.get("rest_every", DEFAULT_REST_EVERY) or 0)
        rest_min = float(common_config.get("rest_min", DEFAULT_REST_MIN) or DEFAULT_REST_MIN)
        rest_max = float(common_config.get("rest_max", DEFAULT_REST_MAX) or DEFAULT_REST_MAX)
        if rest_every:
            logger.info(
                f"长休息: 每处理 {rest_every} 章停 {rest_min / 60:.1f}~{rest_max / 60:.1f} 分钟"
            )
        else:
            logger.info("长休息: 已关闭（rest_every=0）")
        # 两个模式开关互斥：都开着时以 video_only 优先，把测验留给下一轮
        if video_only and solve_only:
            logger.warning(
                "video_only 与 solve_only 同时为真, 本次以只刷视频优先; "
                "测验请用下一轮 --solve-only 单独跑"
            )
            solve_only = False
        if video_only:
            logger.info("本次模式: 只刷视频（测验留给下一轮）")
        elif solve_only:
            logger.info("本次模式: 只做测验（视频跳过）")
        else:
            logger.info("本次模式: 视频 + 测验一起刷")
        if solve_only:
            logger.info("已开启只做测验模式, 将跳过视频/文档/阅读任务")
        if max_chapters:
            logger.info(f"本次试跑上限: 每门课最多处理 {max_chapters} 个未完成章节")
        
        # 初始化超星实例
        chaoxing = init_chaoxing(common_config, tiku_config)
        
        # 设置外部通知
        notification = Notification()
        notification.config_set(notification_config)
        notification = notification.get_notification_from_config()
        notification.init_notification()
        
        # 检查当前登录状态：有活着的 cookie 就跳过密码登录。
        # 云端每一轮都是全新机房 IP，密码登录在超星看来就是"异地新设备"，
        # 这是风控的主因；复用 cookie 等于把登录这一步整个省掉。
        _login_state = chaoxing.ensure_login()
        if not _login_state["status"]:
            raise LoginError(_login_state["msg"])
        if getattr(chaoxing, "login_mode", None) == "cookie":
            logger.info("本轮登录方式: 复用 cookie（未触发密码登录）")
        else:
            logger.info("本轮登录方式: 密码登录（建议在本机导出 cookie 传上云端，可少撞风控）")
        
        # 获取所有的课程列表
        all_course = chaoxing.get_course_list()

        # 课程列表读空 = cookie 失效 / 课程页被风控换成空壳 / 页面改版。
        # 以前这里不管，filter_courses 返回空列表，最后照样打印「所有课程学习任务已完成」并推送成功通知，
        # 整轮静默漏刷。现在先自救一次（cookie 被判 alive 其实已经死了），再按失败处理。
        if not all_course and getattr(chaoxing, "login_mode", None) == "cookie":
            logger.warning(
                "复用 cookie 却读不到课程列表 —— cookie 多半已经失效（探测判 alive 也可能误判）。"
                "改用密码登录再试一次。"
            )
            _state = chaoxing.login()
            chaoxing.login_mode = "password"
            if _state.get("status"):
                all_course = chaoxing.get_course_list()
            else:
                logger.error(f"密码登录也失败: {_state.get('msg')}")

        if not all_course:
            raise LoginError(
                "课程列表是空的：多半是 cookie 失效或课程页被风控。"
                "回配置工具的「⑦ 登录态」重新点一次「一键：登录 + 传云端」，再跑一轮。"
            )

        # 过滤要学习的课程
        course_task = filter_courses(all_course, common_config.get("course_list"))
        
        # 任务点巡检模式：只看不动
        if parse_bool(common_config.get("scan_jobs"), False):
            logger.info("已开启任务点巡检模式, 只读不写")
            scan_jobs(chaoxing, course_task)
            return

        # 开始学习
        logger.info(f"课程列表过滤完毕, 当前课程任务数量: {len(course_task)}")
        for _idx, course in enumerate(course_task):
            if _idx:
                # 换课之间也停一下：连续刷三门课在服务端看来就是"机器在跑"
                pause = random.uniform(*COURSE_SWITCH_DELAY)
                logger.info(f"切换到下一门课, 先休息 {pause:.0f} 秒")
                time.sleep(pause)
            # 单门课出问题（章节页被风控、结构改版、解码炸了）不能拖垮整轮：
            # 以前这里直接裸调，一门课抛异常整轮就结束了，后面几门课一节都不跑。
            try:
                process_course(
                    chaoxing, course, notopen_action, speed,
                    solve_only=solve_only, max_chapters=max_chapters, video_only=video_only,
                    chapter_delay_min=chapter_delay_min, chapter_delay_max=chapter_delay_max,
                    rest_every=rest_every, rest_min=rest_min, rest_max=rest_max,
                )
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as exc:  # noqa: BLE001
                logger.error(
                    f"课程《{course.get('title', '?')}》处理失败, 跳过这门课继续下一门: "
                    f"{type(exc).__name__}: {exc}"
                )
                logger.debug(traceback.format_exc())
        
        if _LOCKED_SKIPPED["n"]:
            logger.warning(
                "本轮结束，但有 %d 章因为「章节未开放」没能处理 —— 不是全刷完了。"
                "要连章节测验一起提交，请把 config.ini 的 tiku.submit 设为 true。"
                % _LOCKED_SKIPPED["n"]
            )
            logger.info("所有课程已走完一遍（含跳过的锁章）")
        else:
            logger.info("所有课程学习任务已完成")
        print_tiku_report(chaoxing)
        notification.send(
            f"{PROJECT_NAME} : 所有课程学习任务已完成"
            + ("（有 %d 章因未开放被跳过）" % _LOCKED_SKIPPED["n"] if _LOCKED_SKIPPED["n"] else "")
        )
        
    except SystemExit as e:
        if e.code != 0:
            logger.error(f"错误: 程序异常退出, 返回码: {e.code}")
        sys.exit(e.code)
    except KeyboardInterrupt as e:
        logger.error(f"错误: 程序被用户手动中断, {e}")
        if chaoxing is not None:
            # 中断时也把题库统计打出来, 方便判断大模型调用是否正常
            print_tiku_report(chaoxing)
    except BaseException as e:
        logger.error(f"错误: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        try:
            notification.send(f"{PROJECT_NAME} : 出现错误 {type(e).__name__}: {e}\n{traceback.format_exc()}")
        except Exception:
            pass  # 如果通知发送失败，忽略异常
        raise e


if __name__ == "__main__":
    main()