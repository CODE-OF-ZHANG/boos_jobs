import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from boss_apply import (  # noqa: E402
    StateStore,
    build_fingerprint,
    evaluate_job,
    is_whitelisted,
    parse_bounds,
    parse_salary_range,
    parse_ui_xml,
    render_template,
)


class BossApplyTests(unittest.TestCase):
    def sample_config(self):
        return {
            "profile": {
                "name": "你的姓名",
                "target_titles": ["Java 实习"],
                "skills": ["Java", "Spring Boot"],
            },
            "filters": {
                "cities": ["目标城市"],
                "salary_min_k": 3,
                "salary_max_k": 8,
                "required_keywords_any": ["Java", "Spring"],
                "blocked_keywords": ["销售"],
                "blocked_companies": [],
                "blocked_titles": [],
            },
            "auto_send": {
                "require_whitelist": True,
                "whitelist_title_keywords": ["Java"],
                "whitelist_company_keywords": [],
                "min_match_score": 60,
                "daily_limit": 2,
                "per_keyword_limit": 1,
            },
            "selectors": {
                "navigation_texts": ["首页", "消息"],
                "search_texts": ["搜索"],
            },
        }

    def test_parse_bounds(self):
        bounds = parse_bounds("[10,20][110,220]")
        self.assertEqual(bounds.center, (60, 120))
        self.assertEqual(bounds.width, 100)
        self.assertIsNone(parse_bounds("[10,20][10,220]"))

    def test_parse_ui_xml_reads_clickable_text(self):
        xml = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
        <hierarchy>
          <node text="" class="android.widget.FrameLayout" clickable="false" enabled="true" bounds="[0,0][1080,1920]">
            <node text="搜索" class="android.widget.TextView" clickable="true" enabled="true" bounds="[20,40][400,120]" />
          </node>
        </hierarchy>"""
        root = parse_ui_xml(xml)
        nodes = [node for node in root.walk() if node.clickable]
        self.assertEqual(nodes[0].text, "搜索")
        self.assertEqual(nodes[0].bounds.center, (210, 80))

    def test_evaluate_job_scores_whitelisted_match(self):
        snapshot = evaluate_job(
            ["Java开发实习生", "某科技公司", "长沙", "4-6K", "Spring Boot", "MySQL"],
            "Java 实习",
            self.sample_config(),
        )
        allowed, reason = is_whitelisted(snapshot, self.sample_config())
        self.assertGreaterEqual(snapshot.score, 60)
        self.assertTrue(allowed, reason)

    def test_evaluate_job_blocks_blacklisted_text(self):
        snapshot = evaluate_job(
            ["Java销售顾问", "长沙", "4-6K"],
            "Java 实习",
            self.sample_config(),
        )
        allowed, reason = is_whitelisted(snapshot, self.sample_config())
        self.assertFalse(allowed)
        self.assertIn("黑名单", reason)

    def test_salary_parser(self):
        self.assertEqual(parse_salary_range("4-6K"), (4.0, 6.0))
        self.assertEqual(parse_salary_range("6至4千"), (4.0, 6.0))
        self.assertIsNone(parse_salary_range("薪资面议"))

    def test_render_template(self):
        config = self.sample_config()
        snapshot = evaluate_job(["Java开发实习生", "长沙", "4-6K"], "Java", config)
        message = render_template(
            "您好，我是{name}，想了解{job_title}，我熟悉{skills}。",
            snapshot,
            "Java",
            config,
        )
        self.assertIn("你的姓名", message)
        self.assertIn("Java", message)
        self.assertIn("Spring Boot", message)

    def test_state_limits_and_sent_tracking(self):
        config = self.sample_config()
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(Path(tmp) / "state.json")
            snapshot = evaluate_job(["Java开发实习生", "长沙", "4-6K", "Spring"], "Java", config)
            self.assertTrue(state.can_send("Java", config)[0])
            state.mark_sent(snapshot, "Java", "hello")
            self.assertTrue(state.was_sent(snapshot.fingerprint))
            self.assertFalse(state.can_send("Java", config)[0])

    def test_fingerprint_fallback_is_stable(self):
        one = build_fingerprint("", "", "", "", ["A", "B", "C"])
        two = build_fingerprint("", "", "", "", ["A", "B", "C"])
        self.assertEqual(one, two)


if __name__ == "__main__":
    unittest.main()
