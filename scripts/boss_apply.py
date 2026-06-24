#!/usr/bin/env python3
"""ADB driven Boss job greeting helper.

The script intentionally uses Android's public ADB/uiautomator interfaces and
stops when it cannot identify the expected UI. It does not attempt to bypass
captcha, rate limits, or account restrictions.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT_DIR / "config" / "jobs.json"
DEFAULT_STATE = ROOT_DIR / "data" / "boss_apply_state.json"
DEFAULT_ADB_IME = "com.android.adbkeyboard/.AdbIME"
DEFAULT_SEARCH_QUERY_ALIASES: Dict[str, List[str]] = {
    "C++ 开发": ["C++"],
    "C/C++ 开发": ["C++"],
    "Python 开发": ["Python"],
    "后端开发": ["backend"],
    "软件开发": ["software"],
    "测试开发": ["test"],
    "软件测试": ["test"],
    "AI 开发": ["AI"],
    "人工智能": ["AI"],
}
ADB_TEXT_SAFE_RE = re.compile(r"^[A-Za-z0-9_@#%+=:,./-]+(?:\s+[A-Za-z0-9_@#%+=:,./-]+)*$")


class StopAutomation(RuntimeError):
    """Raised when the script must pause instead of guessing."""


class KeywordLimitReached(RuntimeError):
    """Raised when the current search keyword is done but the task can continue."""


class AdbError(RuntimeError):
    """Raised when an adb command fails."""


def configure_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    enable_ansi_colors_on_windows()


def enable_ansi_colors_on_windows() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


ANSI_RESET = "\033[0m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_RED = "\033[31m"
ANSI_BLUE = "\033[34m"
ANSI_MAGENTA = "\033[35m"
ANSI_CYAN = "\033[36m"
ANSI_GRAY = "\033[90m"


def color_enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


def colorize(text: str, color: str) -> str:
    if not color_enabled():
        return text
    return f"{color}{text}{ANSI_RESET}"


def decorate_log_message(message: str) -> str:
    emoji_rules = [
        ("已连接设备", "📱"),
        ("已打开 Boss App", "🚀"),
        ("开始搜索岗位", "🔎"),
        ("已点击搜索入口", "🖱️"),
        ("已输入岗位", "⌨️"),
        ("已输入搜索查询", "⌨️"),
        ("已点击搜索按钮", "🔍"),
        ("已选择岗位", "🎯"),
        ("已点击岗位卡片", "👆"),
        ("已进入岗位详情", "📄"),
        ("已点击立即沟通", "💬"),
        ("已输入打招呼内容", "✍️"),
        ("已点击发送按钮", "📨"),
        ("已发送", "✅"),
        ("发送后输入框仍保留草稿", "❌"),
        ("点击发送按钮后输入框仍保留草稿", "⚠️"),
        ("未自动发送", "⏭️"),
        ("未通过控件找到发送按钮", "🧭"),
        ("已返回岗位列表", "↩️"),
        ("继续下滑加载更多", "📜"),
        ("等待下一次操作", "⏳"),
        ("全部任务完成", "🎉"),
        ("检测到风险", "⚠️"),
        ("找不到", "❌"),
        ("搜索词已达到发送上限", "➡️"),
        ("当前搜索词", "📌"),
    ]
    for prefix, emoji in emoji_rules:
        if message.startswith(prefix) and not message.startswith(emoji):
            return f"{emoji} {message}"
    return message


def color_for_log_message(message: str) -> str:
    rules = [
        ("✅", ANSI_GREEN),
        ("🎉", ANSI_GREEN),
        ("❌", ANSI_RED),
        ("⚠️", ANSI_YELLOW),
        ("⏭️", ANSI_YELLOW),
        ("➡️", ANSI_YELLOW),
        ("🎯", ANSI_CYAN),
        ("🔎", ANSI_CYAN),
        ("🔍", ANSI_CYAN),
        ("📄", ANSI_BLUE),
        ("💬", ANSI_MAGENTA),
        ("✍️", ANSI_MAGENTA),
        ("📨", ANSI_MAGENTA),
        ("⏳", ANSI_GRAY),
        ("📜", ANSI_GRAY),
        ("📌", ANSI_GRAY),
    ]
    for prefix, color in rules:
        if message.startswith(prefix):
            return color
    if message.startswith("[debug]"):
        return ANSI_GRAY
    return ""


def log(message: str) -> None:
    message = decorate_log_message(message)
    timestamp = colorize(f"[{datetime.now().strftime('%H:%M:%S')}]", ANSI_GRAY)
    color = color_for_log_message(message)
    if color:
        message = colorize(message, color)
    print(f"{timestamp} {message}", flush=True)


def log_separator(title: str = "") -> None:
    line = "=" * 18
    if title:
        text = f"{line} {title} {line}"
    else:
        text = line * 2
    if color_enabled():
        print(f"\n{ANSI_CYAN}{ANSI_BOLD}{text}{ANSI_RESET}", flush=True)
    else:
        print(f"\n{text}", flush=True)


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as fp:
        return json.load(fp)


def save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    tmp.replace(path)


def as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if str(value).strip():
        return [str(value)]
    return []


def contains_any(haystack: str, needles: Iterable[str]) -> Optional[str]:
    for needle in needles:
        if needle and needle in haystack:
            return needle
    return None


def sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


@dataclass(frozen=True)
class Bounds:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def center(self) -> Tuple[int, int]:
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)

    def contains(self, other: "Bounds") -> bool:
        return (
            self.left <= other.left
            and self.top <= other.top
            and self.right >= other.right
            and self.bottom >= other.bottom
        )


BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
SALARY_RE = re.compile(
    r"(?P<low>\d+(?:\.\d+)?)\s*[-~至]\s*(?P<high>\d+(?:\.\d+)?)\s*(?:[kK]|千)"
)


def parse_bounds(raw: str) -> Optional[Bounds]:
    match = BOUNDS_RE.search(raw or "")
    if not match:
        return None
    left, top, right, bottom = [int(part) for part in match.groups()]
    if right <= left or bottom <= top:
        return None
    return Bounds(left, top, right, bottom)


def parse_bool(raw: str) -> bool:
    return str(raw).lower() == "true"


@dataclass
class UiNode:
    text: str = ""
    content_desc: str = ""
    resource_id: str = ""
    class_name: str = ""
    package: str = ""
    clickable: bool = False
    enabled: bool = True
    focused: bool = False
    bounds: Optional[Bounds] = None
    children: List["UiNode"] = field(default_factory=list)

    def walk(self) -> Iterable["UiNode"]:
        yield self
        for child in self.children:
            yield from child.walk()

    def own_text(self) -> str:
        parts = [self.text, self.content_desc]
        return " ".join(part for part in parts if part).strip()

    def visible_texts(self) -> List[str]:
        texts: List[str] = []
        for node in self.walk():
            text = node.own_text()
            if text:
                texts.append(text)
        return unique_keep_order(texts)

    def joined_text(self) -> str:
        return " ".join(self.visible_texts())


def unique_keep_order(values: Iterable[str]) -> List[str]:
    seen = set()
    out = []
    for value in values:
        normalized = value.strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            out.append(normalized)
    return out


def unique_nodes(values: Iterable[UiNode]) -> List[UiNode]:
    seen = set()
    out: List[UiNode] = []
    for value in values:
        key = id(value)
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def normalize_ui_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def clean_ui_field(value: str) -> str:
    normalized = normalize_ui_text(value)
    if not normalized:
        return ""
    normalized = normalized.replace("\uFFFD", "")
    tokens = [
        token
        for token in normalized.split()
        if re.search(r"[0-9A-Za-z_\u4e00-\u9fff]", token)
    ]
    cleaned = " ".join(tokens) if tokens else normalized
    cleaned = re.sub(r"[\s@%&*=|<>~`^]+$", "", cleaned)
    cleaned = re.sub(r"^[\s@%&*=|<>~`^]+", "", cleaned)
    return normalize_ui_text(cleaned)


def looks_like_job_description(value: str) -> bool:
    normalized = normalize_ui_text(value)
    if len(normalized) > 60:
        return True
    return contains_any(normalized, ("岗位职责", "任职要求", "职位描述", "工作内容", "查看更多")) is not None


def choose_title(primary: str, fallback: str) -> str:
    primary = clean_ui_field(primary)
    fallback = clean_ui_field(fallback)
    if primary and not looks_like_job_description(primary):
        return primary
    if fallback and not looks_like_job_description(fallback):
        return fallback
    return primary or fallback


def keyword_match(text: str, keyword: str) -> Tuple[int, Optional[str]]:
    if not keyword:
        return 0, None
    if keyword in text:
        return 35, f"包含搜索词：{keyword}"
    terms = [term for term in re.split(r"\s+", keyword) if term]
    hits = [term for term in terms if term in text]
    if not hits:
        return 0, None
    if len(hits) == len(terms):
        return 25, f"完整命中搜索词分词：{'、'.join(hits)}"
    return 15, f"部分命中搜索词：{'、'.join(hits)}"


def parse_ui_xml(xml_text: str) -> UiNode:
    start = xml_text.find("<?xml")
    if start > 0:
        xml_text = xml_text[start:]
    root_elem = ET.fromstring(xml_text)

    def convert(elem: ET.Element) -> UiNode:
        attrs = elem.attrib
        return UiNode(
            text=attrs.get("text", ""),
            content_desc=attrs.get("content-desc", ""),
            resource_id=attrs.get("resource-id", ""),
            class_name=attrs.get("class", ""),
            package=attrs.get("package", ""),
            clickable=parse_bool(attrs.get("clickable", "")),
            enabled=not attrs.get("enabled") or parse_bool(attrs.get("enabled", "true")),
            focused=parse_bool(attrs.get("focused", "")),
            bounds=parse_bounds(attrs.get("bounds", "")),
            children=[convert(child) for child in elem if child.tag == "node"],
        )

    if root_elem.tag == "node":
        return convert(root_elem)
    return UiNode(children=[convert(child) for child in root_elem if child.tag == "node"])


@dataclass
class JobSnapshot:
    title: str
    company: str
    city: str
    salary: str
    texts: List[str]
    score: int
    reasons: List[str]
    fingerprint: str

    @property
    def summary(self) -> str:
        parts = [
            clean_ui_field(self.title) or "未知岗位",
            clean_ui_field(self.company),
            clean_ui_field(self.city),
            clean_ui_field(self.salary),
        ]
        return " / ".join(part for part in parts if part)


def parse_salary_range(text: str) -> Optional[Tuple[float, float]]:
    match = SALARY_RE.search(text)
    if not match:
        return None
    low = float(match.group("low"))
    high = float(match.group("high"))
    if high < low:
        low, high = high, low
    return low, high


def salary_overlaps(job_salary: str, min_k: Optional[float], max_k: Optional[float]) -> bool:
    if min_k is None and max_k is None:
        return True
    parsed = parse_salary_range(job_salary)
    if not parsed:
        return True
    low, high = parsed
    if min_k is not None and high < min_k:
        return False
    if max_k is not None and low > max_k:
        return False
    return True


def guess_job_info(texts: Sequence[str], keyword: str, config: Dict[str, Any]) -> Tuple[str, str, str, str]:
    filters = config.get("filters", {})
    whitelist_titles = as_list(config.get("auto_send", {}).get("whitelist_title_keywords"))
    preferred_titles = as_list(config.get("profile", {}).get("target_titles"))
    city_filters = as_list(filters.get("cities"))
    all_title_hints = unique_keep_order([keyword] + whitelist_titles + preferred_titles)
    salary = ""
    city = ""
    title = ""
    company = ""

    ignored = set(as_list(config.get("selectors", {}).get("navigation_texts")))
    ignored.update(as_list(config.get("selectors", {}).get("search_texts")))
    ignored.update({"搜索", "筛选", "推荐", "消息", "我的", "职位", "公司", "附近"})

    for text in texts:
        if looks_like_job_description(text):
            continue
        if not salary and parse_salary_range(text):
            salary = text
        if not city:
            for city_name in city_filters:
                if city_name in text:
                    city = city_name
                    break
        if not title and text not in ignored:
            if contains_any(text, all_title_hints):
                title = text

    if not title:
        for text in texts:
            if text not in ignored and not parse_salary_range(text) and not looks_like_job_description(text) and len(text) <= 40:
                title = text
                break

    for text in texts:
        if text and text not in {title, salary, city} and text not in ignored:
            if not contains_any(text, all_title_hints) and not parse_salary_range(text):
                company = text
                break

    return title, company, city, salary


def build_fingerprint(title: str, company: str, city: str, salary: str, texts: Sequence[str]) -> str:
    basis = "|".join([title, company, city, salary])
    if not basis.replace("|", "").strip():
        basis = "|".join(texts[:8])
    normalized = re.sub(r"\s+", " ", basis).strip().lower()
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def evaluate_job(texts: Sequence[str], keyword: str, config: Dict[str, Any]) -> JobSnapshot:
    filters = config.get("filters", {})
    auto_send = config.get("auto_send", {})
    joined = " ".join(texts)
    title, company, city, salary = guess_job_info(texts, keyword, config)
    score = 0
    reasons: List[str] = []

    blocked = (
        as_list(filters.get("blocked_keywords"))
        + as_list(filters.get("blocked_companies"))
        + as_list(filters.get("blocked_titles"))
    )
    hit_blocked = contains_any(joined, blocked)
    if hit_blocked:
        reasons.append(f"命中黑名单：{hit_blocked}")
        score -= 100

    keyword_score, keyword_reason = keyword_match(joined, keyword)
    if keyword_score:
        score += keyword_score
        if keyword_reason:
            reasons.append(keyword_reason)

    for title_keyword in as_list(auto_send.get("whitelist_title_keywords")):
        if title_keyword in joined:
            score += 25
            reasons.append(f"命中岗位白名单：{title_keyword}")
            break

    city_filters = as_list(filters.get("cities"))
    if not city_filters:
        score += 5
    elif contains_any(joined, city_filters):
        score += 15
        reasons.append("城市匹配")
    else:
        reasons.append("城市不匹配")
        score -= 10

    min_salary = filters.get("salary_min_k")
    max_salary = filters.get("salary_max_k")
    if salary_overlaps(salary, min_salary, max_salary):
        score += 10
        if salary:
            reasons.append("薪资范围匹配")
    else:
        reasons.append("薪资范围不匹配")
        score -= 20

    required_any = as_list(filters.get("required_keywords_any"))
    if required_any:
        hit = contains_any(joined, required_any)
        if hit:
            score += 15
            reasons.append(f"命中必备关键词：{hit}")
        else:
            score -= 20
            reasons.append("未命中必备关键词")

    fingerprint = build_fingerprint(title, company, city, salary, texts)
    return JobSnapshot(title, company, city, salary, list(texts), score, reasons, fingerprint)


def is_whitelisted(snapshot: JobSnapshot, config: Dict[str, Any]) -> Tuple[bool, str]:
    joined = " ".join(snapshot.texts)
    auto_send = config.get("auto_send", {})
    filters = config.get("filters", {})

    blocked = (
        as_list(filters.get("blocked_keywords"))
        + as_list(filters.get("blocked_companies"))
        + as_list(filters.get("blocked_titles"))
    )
    hit_blocked = contains_any(joined, blocked)
    if hit_blocked:
        return False, f"命中黑名单：{hit_blocked}"

    title_whitelist = as_list(auto_send.get("whitelist_title_keywords"))
    if auto_send.get("require_whitelist", True) and title_whitelist:
        hit_title = contains_any(joined, title_whitelist)
        if not hit_title:
            return False, "未命中岗位白名单"

    company_whitelist = as_list(auto_send.get("whitelist_company_keywords"))
    if company_whitelist:
        hit_company = contains_any(joined, company_whitelist)
        if not hit_company:
            return False, "未命中公司白名单"

    min_score = int(auto_send.get("min_match_score", 60))
    if snapshot.score < min_score:
        return False, f"匹配分不足：{snapshot.score} < {min_score}"

    return True, "命中白名单规则"


def render_template(template: str, snapshot: JobSnapshot, keyword: str, config: Dict[str, Any]) -> str:
    profile = config.get("profile", {})
    values = {
        "name": profile.get("name", ""),
        "job_title": choose_title(snapshot.title, keyword),
        "company": clean_ui_field(snapshot.company),
        "city": clean_ui_field(snapshot.city),
        "salary": clean_ui_field(snapshot.salary),
        "keyword": keyword,
        "skills": "、".join(as_list(profile.get("skills"))),
    }
    return template.format(**values)


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: Dict[str, Any] = {"sent": {}, "skipped": {}, "daily": {}}
        if path.exists():
            self.data.update(load_json(path))

    def save(self) -> None:
        save_json(self.path, self.data)

    @property
    def today_key(self) -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def was_sent(self, fingerprint: str) -> bool:
        return fingerprint in self.data.get("sent", {})

    def was_processed(self, fingerprint: str) -> bool:
        return fingerprint in self.data.get("sent", {}) or fingerprint in self.data.get("skipped", {})

    def sent_count_today(self) -> int:
        today = self.data.setdefault("daily", {}).setdefault(self.today_key, {})
        return int(today.get("sent", 0))

    def sent_count_for_keyword(self, keyword: str) -> int:
        today = self.data.setdefault("daily", {}).setdefault(self.today_key, {})
        by_keyword = today.setdefault("by_keyword", {})
        return int(by_keyword.get(keyword, 0))

    def can_send(self, keyword: str, config: Dict[str, Any]) -> Tuple[bool, str]:
        auto_send = config.get("auto_send", {})
        daily_limit = int(auto_send.get("daily_limit", 10))
        per_keyword_limit = int(auto_send.get("per_keyword_limit", 3))
        if self.sent_count_today() >= daily_limit:
            return False, f"已达到每日上限：{daily_limit}"
        if self.sent_count_for_keyword(keyword) >= per_keyword_limit:
            return False, f"搜索词已达到上限：{keyword} / {per_keyword_limit}"
        return True, "未达到限额"

    def mark_sent(self, snapshot: JobSnapshot, keyword: str, message: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.data.setdefault("sent", {})[snapshot.fingerprint] = {
            "time": now,
            "keyword": keyword,
            "summary": snapshot.summary,
            "message": message,
            "score": snapshot.score,
        }
        today = self.data.setdefault("daily", {}).setdefault(self.today_key, {})
        today["sent"] = int(today.get("sent", 0)) + 1
        by_keyword = today.setdefault("by_keyword", {})
        by_keyword[keyword] = int(by_keyword.get(keyword, 0)) + 1
        self.save()

    def mark_skipped(self, snapshot: JobSnapshot, keyword: str, reason: str) -> None:
        self.data.setdefault("skipped", {})[snapshot.fingerprint] = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "keyword": keyword,
            "summary": snapshot.summary,
            "reason": reason,
            "score": snapshot.score,
        }
        self.save()

    def mark_processing(self, snapshot: JobSnapshot, keyword: str) -> None:
        self.data.setdefault("skipped", {})[snapshot.fingerprint] = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "keyword": keyword,
            "summary": snapshot.summary,
            "reason": "已点击处理中，防止重复点击",
            "score": snapshot.score,
        }
        self.save()


class AdbClient:
    def __init__(self, adb_path: str = "adb", serial: Optional[str] = None, dry_run: bool = False) -> None:
        self.adb_path = adb_path
        self.serial = serial
        self.dry_run = dry_run

    def _adb_args(self, args: Sequence[str]) -> List[str]:
        base = [self.adb_path]
        if self.serial:
            base += ["-s", self.serial]
        return base + list(args)

    def run(self, args: Sequence[str], timeout: int = 30, check: bool = True) -> str:
        cmd = self._adb_args(args)
        if self.dry_run and args[:1] in (["shell"], ["exec-out"]):
            log(f"[dry-run] adb {' '.join(args)}")
            return ""
        try:
            completed = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise AdbError("找不到 adb，请确认 Android SDK platform-tools 已加入 PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"adb 命令超时：{' '.join(args)}") from exc
        output = (completed.stdout or "").strip()
        error = (completed.stderr or "").strip()
        if check and completed.returncode != 0:
            raise AdbError(error or output or f"adb 命令失败：{' '.join(args)}")
        return output

    def devices(self) -> List[str]:
        output = self.run(["devices"], check=True)
        devices = []
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        return devices

    def ensure_device(self) -> str:
        if self.serial:
            return self.serial
        devices = self.devices()
        if not devices:
            raise StopAutomation("未检测到手机。请连接手机、开启 USB 调试，并确认 adb devices 显示 device。")
        if len(devices) > 1:
            raise StopAutomation(f"检测到多台设备：{', '.join(devices)}。请使用 --serial 指定。")
        self.serial = devices[0]
        return devices[0]

    def shell(self, command: str, timeout: int = 30, check: bool = True) -> str:
        return self.run(["shell", command], timeout=timeout, check=check)

    def tap(self, x: int, y: int) -> None:
        self.shell(f"input tap {x} {y}")

    def keyevent(self, keycode: int) -> None:
        self.shell(f"input keyevent {keycode}")

    def current_ime(self) -> str:
        return self.shell("settings get secure default_input_method", check=False).strip()

    def set_ime(self, ime_id: str) -> bool:
        output = self.shell(f"ime set {sh_quote(ime_id)}", check=False)
        return "Error" not in output and "Unknown" not in output and "not found" not in output

    def ensure_adb_ime(self, ime_id: str = DEFAULT_ADB_IME) -> None:
        enabled = self.shell("ime list -s", check=False)
        if ime_id not in enabled:
            raise StopAutomation(
                f"未检测到 ADB 输入法：{ime_id}。请先安装并启用 ADBKeyBoard，再运行脚本。"
            )
        if self.current_ime() != ime_id and not self.set_ime(ime_id):
            raise StopAutomation(f"无法切换到 ADB 输入法：{ime_id}")

    def adb_ime_clear_text(self) -> None:
        self.shell("am broadcast -a ADB_CLEAR_TEXT", check=False)

    def adb_ime_input_text(self, text: str) -> None:
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        self.shell(f"am broadcast -a ADB_INPUT_B64 --es msg {sh_quote(encoded)}", check=False)

    def launch_app(self, package_name: str, wait_seconds: float) -> None:
        self.start_package(package_name)
        time.sleep(wait_seconds)

    def start_package(self, package_name: str, activity_name: Optional[str] = None) -> None:
        if activity_name:
            output = self.shell(f"am start -n {sh_quote(activity_name)}", timeout=20, check=False)
            if "Error" not in output and "Exception" not in output:
                return
        output = self.shell(
            f"monkey -p {sh_quote(package_name)} -c android.intent.category.LAUNCHER 1",
            timeout=20,
            check=False,
        )
        if "No activities found" in output or "Error" in output or "Exception" in output:
            raise StopAutomation(f"无法打开 Boss App，包名可能不正确：{package_name}")

    def dump_ui(self) -> UiNode:
        self.shell("uiautomator dump /sdcard/window_dump.xml", timeout=20)
        xml_text = self.run(["exec-out", "cat", "/sdcard/window_dump.xml"], timeout=20)
        if not xml_text:
            raise StopAutomation("无法读取当前页面 XML。")
        try:
            return parse_ui_xml(xml_text)
        except ET.ParseError as exc:
            raise StopAutomation(f"页面 XML 解析失败：{exc}") from exc

    def text_input(self, text: str, mode: str = "clipboard", adb_ime_id: str = DEFAULT_ADB_IME) -> bool:
        if not text:
            return True
        if mode == "adb_text":
            self.shell(f"input text {sh_quote(adb_input_escape(text))}")
            return True
        if mode == "adb_ime":
            self.ensure_adb_ime(adb_ime_id)
            self.adb_ime_input_text(text)
            return True
        if mode == "clipboard":
            # KEYCODE_PASTE works on most modern Android builds after clipboard set.
            output = self.shell(f"cmd clipboard set boss_apply {sh_quote(text)}", check=False)
            if "No shell command implementation" in output:
                return False
            self.keyevent(279)
            return True
        raise StopAutomation(f"未知输入模式：{mode}")


def adb_input_escape(text: str) -> str:
    # Android's input text command treats %s as space and does not reliably
    # support CJK. Prefer clipboard mode for Chinese text.
    escaped = text.replace("%", "%25").replace(" ", "%s")
    escaped = escaped.replace("&", "\\&").replace("<", "\\<").replace(">", "\\>")
    return escaped


class BossAutomation:
    def __init__(
        self,
        config: Dict[str, Any],
        adb: AdbClient,
        state: StateStore,
        no_send: bool = False,
        verbose: bool = False,
    ) -> None:
        self.config = config
        self.adb = adb
        self.state = state
        self.no_send = no_send
        self.verbose = verbose
        self.clicked_fingerprints: set[str] = set()
        self.clicked_card_keys: set[str] = set()

    def run(self, keywords: Optional[List[str]] = None) -> None:
        device = self.adb.ensure_device()
        log(f"已连接设备：{device}")
        app = self.config.get("app", {})
        package_name = app.get("package", "com.hpbr.bosszhipin")
        activity_name = app.get("activity")
        wait_seconds = float(app.get("launch_wait_seconds", 4))
        self.adb.start_package(package_name, activity_name)
        time.sleep(wait_seconds)
        log(f"已打开 Boss App：{package_name}")
        self.assert_no_risk(self.adb.dump_ui())

        search_keywords = keywords or as_list(self.config.get("search", {}).get("keywords"))
        if not search_keywords:
            raise StopAutomation("配置里没有 search.keywords，也没有通过 --keyword 指定搜索词。")
        for index, keyword in enumerate(search_keywords):
            try:
                self.run_keyword(keyword)
            except KeywordLimitReached as exc:
                log(str(exc))
            if index < len(search_keywords) - 1:
                self.prepare_next_search()

    def input_mode(self) -> str:
        return self.config.get("input", {}).get("mode", "clipboard")

    def adb_ime_id(self) -> str:
        return self.config.get("input", {}).get("adb_ime", DEFAULT_ADB_IME)

    def keyword_send_limit_reached(self, keyword: str) -> bool:
        auto_send = self.config.get("auto_send", {})
        daily_limit = int(auto_send.get("daily_limit", 10))
        per_keyword_limit = int(auto_send.get("per_keyword_limit", 3))
        return (
            self.state.sent_count_today() < daily_limit
            and self.state.sent_count_for_keyword(keyword) >= per_keyword_limit
        )

    def keyword_limit_message(self, keyword: str) -> str:
        per_keyword_limit = int(self.config.get("auto_send", {}).get("per_keyword_limit", 3))
        return f"搜索词已达到发送上限，切换到下一个关键词：{keyword} / {per_keyword_limit}"

    def run_keyword(self, keyword: str) -> None:
        log(f"开始搜索岗位：{keyword}")
        if self.keyword_send_limit_reached(keyword):
            raise KeywordLimitReached(self.keyword_limit_message(keyword))
        self.open_search()
        self.input_search_keyword(keyword)
        self.submit_search()
        self.random_wait("search_result_wait_seconds", default=3)
        max_jobs = int(self.config.get("search", {}).get("max_jobs_per_keyword", 3))
        processed = 0
        scrolls = 0
        empty_rounds = 0
        max_scrolls = int(self.config.get("search", {}).get("max_scrolls_per_keyword", 8))
        stop_after_empty = int(self.config.get("search", {}).get("stop_after_empty_scrolls", 2))
        seen_pages = set()

        while processed < max_jobs:
            root = self.adb.dump_ui()
            self.assert_no_risk(root)
            candidates = self.find_job_cards(root, keyword)
            if not candidates:
                empty_rounds += 1
                if not self.scroll_results(root) or empty_rounds >= stop_after_empty or scrolls >= max_scrolls:
                    log(f"当前搜索词已无更多可处理岗位，已处理 {processed} 个。")
                    return
                scrolls += 1
                self.random_wait("after_scroll_wait_seconds", default=1)
                continue
            candidate = self.first_unseen_candidate(candidates)
            if candidate is None:
                page_key = self.result_page_key(root)
                if page_key in seen_pages:
                    empty_rounds += 1
                else:
                    seen_pages.add(page_key)
                    empty_rounds = 0
                if not self.scroll_results(root) or empty_rounds >= stop_after_empty or scrolls >= max_scrolls:
                    log(f"当前搜索词可见岗位都已处理完，已处理 {processed} 个。")
                    return
                scrolls += 1
                log(f"当前屏岗位已处理，继续下滑加载更多（{scrolls}/{max_scrolls}）。")
                self.random_wait("after_scroll_wait_seconds", default=1)
                continue
            if self.keyword_send_limit_reached(keyword):
                raise KeywordLimitReached(self.keyword_limit_message(keyword))
            node, snapshot = candidate
            empty_rounds = 0
            self.clicked_card_keys.add(self.card_runtime_key(node, snapshot))
            self.clicked_fingerprints.add(snapshot.fingerprint)
            self.state.mark_processing(snapshot, keyword)
            x, y = node.bounds.center  # type: ignore[union-attr]
            log_separator(f"岗位 {processed + 1}/{max_jobs}")
            log(f"已选择岗位：{snapshot.summary}，匹配分 {snapshot.score}")
            self.adb.tap(x, y)
            log(f"已点击岗位卡片：({x}, {y})")
            self.random_wait("detail_wait_seconds", default=2)
            processed += self.handle_detail(keyword, snapshot)

        log(f"当前搜索词达到处理上限：{processed}/{max_jobs}")

    def open_search(self) -> None:
        for attempt in range(1, 4):
            root = self.adb.dump_ui()
            self.assert_no_risk(root)
            if self.find_search_edit_text(root):
                log("已在搜索输入页。")
                return

            search_node = self.find_search_entry(root)
            if not search_node or not search_node.bounds:
                raise StopAutomation("找不到搜索入口。请确认 Boss App 已登录并在首页/职位页。")
            x, y = self.search_entry_tap_point(search_node, root)
            self.adb.tap(x, y)
            log(f"已点击搜索入口：({x}, {y})")
            self.random_wait("after_tap_wait_seconds", default=1)

            root_after_tap = self.adb.dump_ui()
            self.assert_no_risk(root_after_tap)
            if self.find_search_edit_text(root_after_tap):
                return
            if attempt == 1:
                self.adb.keyevent(4)
                self.random_wait("after_back_wait_seconds", default=1)
                root_after_back = self.adb.dump_ui()
                self.assert_no_risk(root_after_back)
                if self.find_search_edit_text(root_after_back):
                    log("已返回搜索输入页。")
                    return

        raise StopAutomation("点击搜索入口后未出现搜索输入框。")

    def prepare_next_search(self) -> None:
        for _ in range(3):
            root = self.adb.dump_ui()
            self.assert_no_risk(root)
            if self.find_search_edit_text(root):
                return
            self.adb.keyevent(4)
            self.random_wait("after_back_wait_seconds", default=1)

    def input_search_keyword(self, keyword: str) -> None:
        max_attempts = max(1, int(self.config.get("input", {}).get("search_input_retries", 3)))
        last_input_text = ""
        query_candidates = self.search_query_candidates(keyword)
        total_attempts = max_attempts * len(query_candidates)
        attempt_number = 0
        for query in query_candidates:
            input_mode = self.input_mode()
            if query != keyword and not self.can_adb_text_input(query):
                continue
            if query != keyword:
                input_mode = "adb_text"
                log(f"原搜索词可能无法通过当前设备输入，改用查询词：{query}")
            for attempt in range(1, max_attempts + 1):
                attempt_number += 1
                root = self.adb.dump_ui()
                self.assert_no_risk(root)
                edit_node = self.find_search_edit_text(root) or self.find_node(
                    root,
                    as_list(self.config.get("selectors", {}).get("search_entry_texts")),
                    clickable=True,
                )
                if not edit_node or not edit_node.bounds:
                    raise StopAutomation("找不到搜索输入框。")
                x, y = edit_node.bounds.center
                self.adb.tap(x, y)
                time.sleep(0.2)
                self.clear_focused_text(input_mode)
                time.sleep(0.1)
                input_started = self.adb.text_input(query, input_mode, self.adb_ime_id())
                if not input_started:
                    last_input_text = self.describe_search_input(self.adb.dump_ui())
                    log(f"当前设备不支持剪贴板输入，无法直接输入“{query}”。")
                    break
                self.random_wait("after_input_wait_seconds", default=1)

                verify_root = self.adb.dump_ui()
                self.assert_no_risk(verify_root)
                if self.search_input_matches(verify_root, query):
                    if query == keyword:
                        log(f"已输入岗位：{keyword}")
                    else:
                        log(f"已输入搜索查询：{query}（原岗位词：{keyword}）")
                    return

                last_input_text = self.describe_search_input(verify_root)
                if input_mode == "clipboard" and not self.can_adb_text_input(query):
                    log(f"当前设备可能无法通过剪贴板输入“{query}”，准备尝试下一个查询词。")
                    break
                if attempt_number < total_attempts:
                    log(f"搜索框输入未确认，准备重试 {attempt_number + 1}/{total_attempts}。当前输入：{last_input_text or '空'}")

        raise StopAutomation(
            f"搜索框未成功输入“{keyword}”，当前输入为“{last_input_text or '空/默认推荐词'}”。已暂停，避免使用 Boss 默认词搜索。"
        )

    def submit_search(self) -> None:
        root = self.adb.dump_ui()
        self.assert_no_risk(root)
        search_button = self.find_node(root, as_list(self.config.get("selectors", {}).get("search_button_texts")) or ["搜索"], clickable=True)
        if search_button and search_button.bounds:
            x, y = search_button.bounds.center
            self.adb.tap(x, y)
            log(f"已点击搜索按钮：({x}, {y})")
        else:
            self.adb.keyevent(66)
            log("未找到搜索按钮，已发送回车键执行搜索。")

    def handle_detail(self, keyword: str, list_snapshot: JobSnapshot) -> int:
        root = self.adb.dump_ui()
        self.assert_no_risk(root)
        detail_snapshot = evaluate_job(root.visible_texts(), keyword, self.config)
        snapshot = self.merge_snapshots(list_snapshot, detail_snapshot)
        log(f"已进入岗位详情：{snapshot.summary}，匹配分 {snapshot.score}")
        if self.state.was_sent(snapshot.fingerprint):
            log("该岗位已发送过，跳过。")
            if list_snapshot.fingerprint != snapshot.fingerprint:
                self.state.mark_skipped(list_snapshot, keyword, "详情岗位已发送过")
            self.go_back_to_results()
            return 1
        allowed, reason = is_whitelisted(snapshot, self.config)
        if not allowed:
            log(f"未自动发送：{reason}")
            self.state.mark_skipped(snapshot, keyword, reason)
            if list_snapshot.fingerprint != snapshot.fingerprint:
                self.state.mark_skipped(list_snapshot, keyword, reason)
            self.go_back_to_results()
            return 1
        can_send, limit_reason = self.state.can_send(keyword, self.config)
        if not can_send:
            if self.keyword_send_limit_reached(keyword):
                self.go_back_to_results()
                raise KeywordLimitReached(self.keyword_limit_message(keyword))
            raise StopAutomation(limit_reason)

        action_node = self.find_node(root, as_list(self.config.get("selectors", {}).get("communicate_button_texts")), clickable=True)
        if not action_node or not action_node.bounds:
            raise StopAutomation("找不到立即沟通/打招呼按钮。")
        x, y = action_node.bounds.center
        self.adb.tap(x, y)
        log(f"已点击立即沟通/打招呼：({x}, {y})")
        self.random_wait("chat_wait_seconds", default=2)
        message = self.input_greeting(keyword, snapshot)
        sent = self.send_message(snapshot, keyword, message)
        self.go_back_to_results(from_chat=True, message_sent=sent, keyword=keyword)
        self.delay_between_actions(sent)
        return 1

    def input_greeting(self, keyword: str, snapshot: JobSnapshot) -> str:
        root = self.adb.dump_ui()
        self.assert_no_risk(root)
        edit_node = self.find_edit_text(root) or self.find_node(root, as_list(self.config.get("selectors", {}).get("chat_input_texts")), clickable=True)
        if not edit_node or not edit_node.bounds:
            raise StopAutomation("找不到聊天输入框。")
        templates = as_list(self.config.get("greeting", {}).get("templates"))
        if not templates:
            raise StopAutomation("配置里没有 greeting.templates。")
        message = render_template(random.choice(templates), snapshot, keyword, self.config)
        x, y = edit_node.bounds.center
        self.adb.tap(x, y)
        mode = self.input_mode()
        self.clear_focused_text(mode)
        self.adb.text_input(message, mode, self.adb_ime_id())
        log(f"已输入打招呼内容：{message}")
        self.random_wait("after_input_wait_seconds", default=1)
        return message

    def send_message(self, snapshot: JobSnapshot, keyword: str, message: str) -> bool:
        if self.no_send or not self.config.get("auto_send", {}).get("enabled", False):
            log("已输入消息，但当前配置未开启自动发送。")
            return False
        send_node = self.wait_for_send_button()
        if send_node and send_node.bounds:
            x, y = send_node.bounds.center
            log(f"已点击发送按钮：({x}, {y})")
            self.adb.tap(x, y)
            if self.confirm_message_sent(message):
                self.state.mark_sent(snapshot, keyword, message)
                log(f"已发送：{snapshot.summary}")
                return True
            log("点击发送按钮后输入框仍保留草稿，继续尝试兜底发送。")
        fallback = self.config.get("selectors", {}).get("send_button_fallback_tap", {})
        if fallback.get("enabled", False):
            x, y = self.fallback_send_button_point()
            log(f"未通过控件找到发送按钮，尝试点击右下角发送区域：({x}, {y})")
            self.adb.tap(x, y)
            if self.confirm_message_sent(message):
                self.state.mark_sent(snapshot, keyword, message)
                log(f"已发送：{snapshot.summary}")
                return True
        raise StopAutomation("发送后输入框仍保留草稿，未确认真正发送。已暂停，避免误记为已发送。")

    def wait_for_send_button(self) -> Optional[UiNode]:
        for _ in range(3):
            root = self.adb.dump_ui()
            self.assert_no_risk(root)
            send_node = self.find_send_button(root)
            if send_node and send_node.bounds:
                return send_node
            self.random_wait("after_input_wait_seconds", default=0.8)
        return None

    def find_send_button(self, root: UiNode) -> Optional[UiNode]:
        selectors = self.config.get("selectors", {})
        send_node = self.find_node_by_resource_id(root, as_list(selectors.get("send_button_resource_ids")))
        if send_node and send_node.bounds:
            return send_node
        send_node = self.find_node(root, as_list(selectors.get("send_button_texts")) or ["发送"], clickable=True)
        if send_node and send_node.bounds:
            return send_node
        return self.find_send_button_by_chat_row(root)

    def fallback_send_button_point(self) -> Tuple[int, int]:
        fallback = self.config.get("selectors", {}).get("send_button_fallback_tap", {})
        root = self.adb.dump_ui()
        screen = self.screen_bounds(root)
        edit_node = self.find_chat_edit_text(root)
        if fallback.get("prefer_input_row", True) and edit_node and edit_node.bounds:
            y = edit_node.bounds.center[1]
            x = int(screen.right - screen.width * float(fallback.get("right_margin_ratio", 0.06)))
            if edit_node.bounds.right < screen.right - screen.width * 0.08:
                x = max(x, (edit_node.bounds.right + screen.right) // 2)
            return self.clamp_point_to_screen(x, y, screen)
        x_ratio = float(fallback.get("x_ratio", 0.9))
        y_ratio = float(fallback.get("y_ratio", 0.94))
        x = int(screen.left + screen.width * x_ratio)
        y = int(screen.top + screen.height * y_ratio)
        return self.clamp_point_to_screen(x, y, screen)

    def confirm_message_sent(self, message: str) -> bool:
        for _ in range(3):
            self.random_wait("send_confirm_wait_seconds", default=0.8)
            root = self.adb.dump_ui()
            self.assert_no_risk(root)
            if not self.find_chat_edit_text(root):
                continue
            if not self.chat_input_contains_message(root, message):
                return True
        return False

    def chat_input_contains_message(self, root: UiNode, message: str) -> bool:
        edit_node = self.find_chat_edit_text(root)
        if not edit_node:
            return False
        candidates = [edit_node.own_text(), edit_node.joined_text()]
        return any(self.text_looks_like_message(candidate, message) for candidate in candidates)

    def text_looks_like_message(self, candidate: str, message: str) -> bool:
        candidate_norm = normalize_ui_text(candidate)
        message_norm = normalize_ui_text(message)
        if not candidate_norm or not message_norm:
            return False
        if candidate_norm in as_list(self.config.get("selectors", {}).get("chat_input_texts")):
            return False
        if candidate_norm == message_norm:
            return True
        if len(candidate_norm) >= 12 and candidate_norm in message_norm:
            return True
        if len(message_norm) >= 12 and message_norm in candidate_norm:
            return True
        return candidate_norm[:16] == message_norm[:16]

    def go_back_to_results(self, from_chat: bool = False, message_sent: bool = True, keyword: str = "") -> None:
        times = int(self.config.get("navigation", {}).get("back_steps_from_chat" if from_chat else "back_steps_from_detail", 1))
        if from_chat and not message_sent:
            times += int(self.config.get("navigation", {}).get("extra_back_steps_when_not_sent", 1))
        for _ in range(max(1, times)):
            self.adb.keyevent(4)
            self.random_wait("after_back_wait_seconds", default=1)
            if from_chat and keyword:
                root = self.adb.dump_ui()
                self.assert_no_risk(root)
                if self.is_results_page(root, keyword):
                    break
        log("已返回岗位列表。")

    def is_results_page(self, root: UiNode, keyword: str) -> bool:
        detail_action = self.find_node(
            root,
            as_list(self.config.get("selectors", {}).get("communicate_button_texts")),
            clickable=True,
        )
        if detail_action and detail_action.bounds:
            return False
        return bool(self.find_job_cards(root, keyword))

    def scroll_results(self, root: UiNode) -> bool:
        screen = self.screen_bounds(root)
        scrollable = self.find_scrollable_node(root)
        bounds = scrollable.bounds if scrollable and scrollable.bounds else screen
        start_x = bounds.center[0]
        start_y = int(bounds.top + bounds.height * 0.78)
        end_y = int(bounds.top + bounds.height * 0.32)
        if start_y <= end_y or bounds.height < 200:
            return False
        self.adb.shell(f"input swipe {start_x} {start_y} {start_x} {end_y} 500")
        return True

    def find_scrollable_node(self, root: UiNode) -> Optional[UiNode]:
        candidates = [
            node
            for node in root.walk()
            if node.enabled
            and node.bounds
            and ("RecyclerView" in node.class_name or "ScrollView" in node.class_name or node.resource_id.endswith("rv_list"))
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda node: -(node.bounds.area if node.bounds else 0))
        return candidates[0]

    def result_page_key(self, root: UiNode) -> str:
        texts = [
            text
            for text in root.visible_texts()
            if text not in set(as_list(self.config.get("selectors", {}).get("navigation_texts")))
        ]
        return hashlib.sha1("|".join(texts[:30]).encode("utf-8")).hexdigest()

    def find_job_cards(self, root: UiNode, keyword: str) -> List[Tuple[UiNode, JobSnapshot]]:
        min_score = int(self.config.get("search", {}).get("min_card_score", 40))
        root_bounds = self.screen_bounds(root)
        candidates: List[Tuple[UiNode, JobSnapshot]] = []
        for node in root.walk():
            if not node.clickable or not node.enabled or not node.bounds:
                continue
            if not self.is_reasonable_card_bounds(node.bounds, root_bounds):
                continue
            texts = node.visible_texts()
            if len(texts) < 2:
                continue
            joined = " ".join(texts)
            if contains_any(joined, as_list(self.config.get("selectors", {}).get("navigation_texts"))):
                continue
            snapshot = evaluate_job(texts, keyword, self.config)
            if snapshot.score >= min_score:
                candidates.append((node, snapshot))
        candidates.sort(key=lambda item: (-item[1].score, item[0].bounds.top if item[0].bounds else 99999))
        if self.verbose:
            for _, snapshot in candidates[:5]:
                log(f"[debug] 候选岗位：{snapshot.summary} / score={snapshot.score} / {snapshot.reasons}")
        return candidates

    def first_unseen_candidate(self, candidates: List[Tuple[UiNode, JobSnapshot]]) -> Optional[Tuple[UiNode, JobSnapshot]]:
        for item in candidates:
            if self.card_runtime_key(item[0], item[1]) in self.clicked_card_keys:
                continue
            if item[1].fingerprint in self.clicked_fingerprints:
                continue
            if not self.state.was_processed(item[1].fingerprint):
                return item
        return None

    @staticmethod
    def card_runtime_key(node: UiNode, snapshot: JobSnapshot) -> str:
        bounds = node.bounds
        bounds_key = ""
        if bounds:
            bounds_key = f"{bounds.left},{bounds.top},{bounds.right},{bounds.bottom}"
        text_key = "|".join(snapshot.texts[:8])
        return hashlib.sha1(f"{bounds_key}|{snapshot.fingerprint}|{text_key}".encode("utf-8")).hexdigest()

    def find_node(self, root: UiNode, text_options: Sequence[str], clickable: Optional[bool] = None) -> Optional[UiNode]:
        text_options = [text for text in text_options if text]
        if not text_options:
            return None
        matches = []
        for node in root.walk():
            if not node.enabled or not node.bounds:
                continue
            if clickable is not None and node.clickable != clickable:
                continue
            haystack = node.own_text() or node.joined_text()
            if contains_any(haystack, text_options):
                matches.append(node)
        if not matches and clickable is True:
            return self.find_node(root, text_options, clickable=None)
        matches.sort(key=lambda node: (node.bounds.area if node.bounds else 999999999))
        return matches[0] if matches else None

    def find_node_by_resource_id(self, root: UiNode, resource_ids: Sequence[str]) -> Optional[UiNode]:
        for resource_id in [item for item in resource_ids if item]:
            matches = [
                node
                for node in root.walk()
                if node.enabled
                and node.bounds
                and (node.resource_id == resource_id or node.resource_id.endswith(resource_id))
            ]
            if matches:
                matches.sort(key=lambda node: (0 if node.clickable else 1, node.bounds.area if node.bounds else 999999999))
                match = matches[0]
                return self.clickable_container_for(root, match) or match
        return None

    def find_search_entry(self, root: UiNode) -> Optional[UiNode]:
        selectors = self.config.get("selectors", {})
        search_texts = as_list(selectors.get("search_entry_texts")) or ["搜索"]
        root_bounds = self.screen_bounds(root)
        candidates: List[UiNode] = []
        for node in root.walk():
            if not node.enabled or not node.bounds:
                continue
            text = node.own_text() or node.joined_text()
            resource_id = node.resource_id.lower()
            looks_like_search = (
                contains_any(text, search_texts)
                or any(part in resource_id for part in ("search", "query", "keyword"))
                or node.resource_id in as_list(selectors.get("search_entry_resource_ids"))
            )
            if looks_like_search:
                candidates.append(self.clickable_container_for(root, node) or node)
        candidates = unique_nodes(candidates)
        if not candidates:
            return self.find_edit_text(root)

        def score(node: UiNode) -> Tuple[int, int, int, int]:
            bounds = node.bounds or Bounds(0, 0, 0, 0)
            resource_id = node.resource_id.lower()
            search_id = 0 if any(part in resource_id for part in ("search", "query", "keyword")) else 1
            top_band = 0 if bounds.top <= root_bounds.height * 0.3 else 1
            wide = 0 if bounds.width >= root_bounds.width * 0.35 else 1
            right_edge = 1 if bounds.center[0] > root_bounds.width * 0.8 and bounds.width < root_bounds.width * 0.25 else 0
            return (right_edge, top_band, search_id, wide)

        candidates.sort(key=score)
        return candidates[0]

    @staticmethod
    def search_entry_tap_point(node: UiNode, root: UiNode) -> Tuple[int, int]:
        if not node.bounds:
            return (0, 0)
        bounds = node.bounds
        root_bounds = BossAutomation.screen_bounds(root)
        if bounds.width > root_bounds.width * 0.7:
            return (bounds.left + min(bounds.width // 2, int(root_bounds.width * 0.45)), bounds.center[1])
        return bounds.center

    def clickable_container_for(self, root: UiNode, target: UiNode) -> Optional[UiNode]:
        if target.clickable:
            return target
        if not target.bounds:
            return None
        containers = [
            node
            for node in root.walk()
            if node.enabled
            and node.clickable
            and node.bounds
            and node.bounds.contains(target.bounds)
        ]
        containers.sort(key=lambda node: node.bounds.area if node.bounds else 999999999)
        return containers[0] if containers else None

    def find_edit_text(self, root: UiNode) -> Optional[UiNode]:
        edits = [
            node
            for node in root.walk()
            if node.enabled and node.bounds and ("EditText" in node.class_name or "edit" in node.class_name.lower())
        ]
        if not edits:
            return None
        edits.sort(key=lambda node: (0 if node.focused else 1, node.bounds.area if node.bounds else 999999999))
        return edits[0]

    def find_chat_edit_text(self, root: UiNode) -> Optional[UiNode]:
        edits = [
            node
            for node in root.walk()
            if node.enabled
            and node.bounds
            and ("EditText" in node.class_name or "edit" in node.class_name.lower())
        ]
        if not edits:
            return None
        screen = self.screen_bounds(root)

        def score(node: UiNode) -> Tuple[int, int, int, int]:
            bounds = node.bounds or Bounds(0, 0, 0, 0)
            resource_id = node.resource_id.lower()
            chat_id = 0 if any(part in resource_id for part in ("message", "msg", "chat", "input", "edit")) else 1
            bottom_band = 0 if bounds.center[1] >= screen.top + screen.height * 0.55 else 1
            focus = 0 if node.focused else 1
            return (bottom_band, chat_id, focus, bounds.area)

        edits.sort(key=score)
        return edits[0]

    def find_send_button_by_chat_row(self, root: UiNode) -> Optional[UiNode]:
        edit_node = self.find_chat_edit_text(root)
        if not edit_node or not edit_node.bounds:
            return None
        screen = self.screen_bounds(root)
        row_top = edit_node.bounds.top - max(24, int(edit_node.bounds.height * 0.7))
        row_bottom = edit_node.bounds.bottom + max(24, int(edit_node.bounds.height * 0.7))
        candidates = [
            node
            for node in root.walk()
            if node.enabled
            and node.clickable
            and node.bounds
            and node.bounds.center[0] > edit_node.bounds.right
            and row_top <= node.bounds.center[1] <= row_bottom
            and node.bounds.right <= screen.right
            and node.bounds.area <= screen.area * 0.08
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda node: (abs((node.bounds.center[1] if node.bounds else 0) - edit_node.bounds.center[1]), -(node.bounds.center[0] if node.bounds else 0)))
        return candidates[0]

    def find_search_edit_text(self, root: UiNode) -> Optional[UiNode]:
        edits = [
            node
            for node in root.walk()
            if node.enabled
            and node.bounds
            and ("EditText" in node.class_name or "edit" in node.class_name.lower())
        ]
        if not edits:
            return None
        root_bounds = self.screen_bounds(root)

        def score(node: UiNode) -> Tuple[int, int, int]:
            resource_id = node.resource_id.lower()
            bounds = node.bounds or Bounds(0, 0, 0, 0)
            search_id = 0 if any(part in resource_id for part in ("et_search", "search", "input")) else 1
            top_band = 0 if bounds.top <= root_bounds.height * 0.25 else 1
            focus = 0 if node.focused else 1
            return (search_id, top_band, focus)

        edits.sort(key=score)
        return edits[0]

    def search_query_candidates(self, keyword: str) -> List[str]:
        aliases = dict(DEFAULT_SEARCH_QUERY_ALIASES)
        aliases.update(self.config.get("search", {}).get("query_aliases", {}))
        candidates = [keyword] + as_list(aliases.get(keyword))
        return unique_keep_order(candidates)

    @staticmethod
    def can_adb_text_input(text: str) -> bool:
        return bool(ADB_TEXT_SAFE_RE.match(text))

    def search_input_matches(self, root: UiNode, keyword: str) -> bool:
        expected = normalize_ui_text(keyword)
        if not expected:
            return True
        edit_node = self.find_search_edit_text(root)
        candidates: List[str] = []
        if edit_node:
            candidates.append(edit_node.own_text())
            candidates.append(edit_node.joined_text())
        candidates.extend(
            node.own_text()
            for node in root.walk()
            if node.enabled
            and node.bounds
            and ("EditText" in node.class_name or "edit" in node.class_name.lower())
        )
        return any(expected.lower() == normalize_ui_text(candidate).lower() for candidate in candidates)

    def describe_search_input(self, root: UiNode) -> str:
        edit_node = self.find_search_edit_text(root)
        if edit_node:
            return normalize_ui_text(edit_node.own_text() or edit_node.joined_text())
        return ""

    def clear_focused_text(self, mode: Optional[str] = None) -> None:
        if mode == "adb_ime":
            self.adb.ensure_adb_ime(self.adb_ime_id())
            self.adb.adb_ime_clear_text()
            time.sleep(0.2)
            return
        clear_count = int(self.config.get("input", {}).get("clear_keyevents", 20))
        # Move to the end first; some search inputs keep the cursor at the front
        # after focus, so plain backspace leaves the default text in place.
        self.adb.keyevent(123)
        for _ in range(max(0, clear_count)):
            self.adb.keyevent(67)
        self.adb.keyevent(122)
        for _ in range(max(0, clear_count)):
            self.adb.keyevent(112)

    def assert_no_risk(self, root: UiNode) -> None:
        joined = " ".join(root.visible_texts())
        risk_texts = as_list(self.config.get("risk_stop_texts"))
        hit = contains_any(joined, risk_texts)
        if hit:
            raise StopAutomation(f"检测到风险页面/提示：{hit}。已暂停。")

    def random_wait(self, key: str, default: float) -> None:
        waits = self.config.get("waits", {})
        value = waits.get(key, default)
        if isinstance(value, list) and len(value) == 2:
            seconds = random.uniform(float(value[0]), float(value[1]))
        else:
            seconds = float(value)
        time.sleep(max(0, seconds))

    def delay_between_actions(self, message_sent: bool = True) -> None:
        auto_send = self.config.get("auto_send", {})
        if message_sent:
            low = float(auto_send.get("min_interval_seconds", 3))
            high = float(auto_send.get("max_interval_seconds", 6))
        else:
            low = float(auto_send.get("min_interval_seconds_no_send", 0.8))
            high = float(auto_send.get("max_interval_seconds_no_send", 1.5))
        seconds = random.uniform(min(low, high), max(low, high))
        log(f"等待下一次操作：{seconds:.1f}s")
        time.sleep(seconds)

    @staticmethod
    def merge_snapshots(list_snapshot: JobSnapshot, detail_snapshot: JobSnapshot) -> JobSnapshot:
        title = choose_title(detail_snapshot.title, list_snapshot.title)
        company = detail_snapshot.company or list_snapshot.company
        city = detail_snapshot.city or list_snapshot.city
        salary = detail_snapshot.salary or list_snapshot.salary
        texts = unique_keep_order(detail_snapshot.texts + list_snapshot.texts)
        score = max(detail_snapshot.score, list_snapshot.score)
        reasons = unique_keep_order(detail_snapshot.reasons + list_snapshot.reasons)
        fingerprint = build_fingerprint(title, company, city, salary, texts)
        return JobSnapshot(title, company, city, salary, texts, score, reasons, fingerprint)

    @staticmethod
    def screen_bounds(root: UiNode) -> Bounds:
        bounds = [node.bounds for node in root.walk() if node.bounds]
        if not bounds:
            return Bounds(0, 0, 1080, 1920)
        return Bounds(
            min(bound.left for bound in bounds),
            min(bound.top for bound in bounds),
            max(bound.right for bound in bounds),
            max(bound.bottom for bound in bounds),
        )

    @staticmethod
    def clamp_point_to_screen(x: int, y: int, screen: Bounds) -> Tuple[int, int]:
        margin = 4
        return (
            min(max(x, screen.left + margin), screen.right - margin),
            min(max(y, screen.top + margin), screen.bottom - margin),
        )

    @staticmethod
    def is_reasonable_card_bounds(bounds: Bounds, screen: Bounds) -> bool:
        if bounds.width < screen.width * 0.35:
            return False
        if bounds.height < 50:
            return False
        if bounds.height > screen.height * 0.45:
            return False
        if bounds.area < 5000:
            return False
        return True


def state_path_from_config(config: Dict[str, Any]) -> Path:
    raw = config.get("state", {}).get("path")
    if not raw:
        return DEFAULT_STATE
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT_DIR / path
    return path


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="通过 ADB 控制 Boss App 搜索岗位并打招呼")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="配置文件路径，默认 config/jobs.json")
    parser.add_argument("--adb", default=os.environ.get("ADB", "adb"), help="adb 可执行文件路径")
    parser.add_argument("--serial", help="多设备连接时指定设备 serial")
    parser.add_argument("--keyword", action="append", help="覆盖配置中的搜索词，可传多次")
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的 adb shell 操作，不实际点击")
    parser.add_argument("--no-send", action="store_true", help="输入消息但不点击发送")
    parser.add_argument("--list-devices", action="store_true", help="列出 adb devices 后退出")
    parser.add_argument("--verbose", action="store_true", help="输出候选岗位调试信息")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_stdout()
    args = parse_args(argv)
    adb = AdbClient(args.adb, serial=args.serial, dry_run=args.dry_run)
    try:
        if args.list_devices:
            for device in adb.devices():
                print(device)
            return 0
        config_path = Path(args.config)
        if not config_path.is_absolute():
            config_path = ROOT_DIR / config_path
        if not config_path.exists():
            raise StopAutomation(f"找不到配置文件：{config_path}")
        config = load_json(config_path)
        state = StateStore(state_path_from_config(config))
        BossAutomation(config, adb, state, no_send=args.no_send, verbose=args.verbose).run(args.keyword)
        log("全部任务完成。")
        return 0
    except StopAutomation as exc:
        log(str(exc))
        return 2
    except AdbError as exc:
        log(f"ADB 错误：{exc}")
        return 3
    except KeyboardInterrupt:
        log("收到中断，已停止。")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
