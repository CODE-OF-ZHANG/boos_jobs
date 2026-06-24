<div align="center">

# 🤖 Boss Auto Greet

**Boss 直聘自动打招呼助手 — 让求职沟通不再错过机会**

[![Python](https://img.shields.io/badge/Python-3.8+-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows-green?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![ADB](https://img.shields.io/badge/ADB-Required-orange?logo=android&logoColor=white)](https://developer.android.com/tools/adb)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[English](#english) · [功能特性](#-功能特性) · [快速开始](#-快速开始) · [配置说明](#-配置说明) · [常见问题](#-常见问题)

</div>

---

## 🤔 为什么需要这个项目？

求职季每天需要向几十上百个岗位主动打招呼，手动操作既耗时又容易遗漏。**Boss Auto Greet** 通过 ADB 连接安卓手机，自动完成：

> 🔍 搜索岗位 → 📊 智能评分筛选 → 💬 自动打招呼 → ✅ 追踪已投递状态

---

## ✨ 功能特性

| | 特性 | 说明 |
|---|---|---|
| 🎯 | **智能匹配评分** | 多维度打分：关键词匹配 +25、白名单 +25、城市匹配 +15/-10、薪资匹配 +10/-20、必备词 +15/-20、黑名单 -100 |
| 🔍 | **多关键词搜索** | 支持配置多个搜索词，自动逐个搜索并滚动加载更多岗位 |
| 🛡️ | **安全优先** | 检测验证码/账号异常/操作频繁等风险页面，立即停止，不会乱点 |
| 📝 | **个性化打招呼** | 模板支持 `{name}` `{job_title}` `{company}` `{city}` `{salary}` `{keyword}` `{skills}` 变量替换 |
| 🚫 | **黑名单过滤** | 过滤销售、外包、培训贷等不想要的岗位类型 |
| 🔁 | **去重追踪** | SHA1 指纹去重，已投递岗位不会重复发送 |
| ⏱️ | **频率控制** | 可配置每日上限、单关键词上限、发送间隔（模拟真人节奏） |
| 🧪 | **安全试运行** | `--no-send` 模式只走流程不发送，确认无误后再正式运行 |
| 🌐 | **中文输入支持** | 内置 ADBKeyBoard 输入法支持，完美解决中文搜索和输入问题 |

---

## 🚀 快速开始

### 前置条件

- ✅ Python 3.8+
- ✅ Android 手机已开启 USB 调试
- ✅ ADB 已安装并可在终端使用
- ✅ Boss 直聘 App 已登录

### 1️⃣ 克隆项目

```bash
git clone https://github.com/your-username/boos_jobs.git
cd boos_jobs
```

### 2️⃣ 安装 ADBKeyBoard（中文输入必需）

Android 16 上 `adb shell cmd clipboard set` 可能不可用，本项目默认使用 ADBKeyBoard：

```powershell
# 安装
adb install path\to\ADBKeyboard.apk

# 启用
adb shell ime enable com.android.adbkeyboard/.AdbIME
adb shell ime set com.android.adbkeyboard/.AdbIME

# 验证
adb shell ime list -s
adb shell settings get secure default_input_method
```

> 💡 Android 16 建议使用 ADBKeyBoard `v2.5-dev` 版本。

**测试中文输入**（需先将手机输入框置于焦点状态）：

```powershell
adb shell am broadcast -a ADB_CLEAR_TEXT
adb shell am broadcast -a ADB_INPUT_B64 --es msg QysrIOW8gOWPug==
# QysrIOW8gOWPug== → "C++ 开发"
```

**切回原输入法**：

```powershell
adb shell ime list -s
adb shell ime set <你的原输入法ID>
```

### 3️⃣ 修改配置

复制并编辑配置文件，填入你的个人信息：

```bash
cp config/jobs.json config/my_jobs.json
# 编辑 config/my_jobs.json
```

关键需要修改的字段：

| 字段 | 说明 |
|---|---|
| `profile.name` | 你的姓名 |
| `profile.skills` | 你的技能列表 |
| `filters.cities` | 目标城市 |
| `auto_send.whitelist_title_keywords` | 白名单关键词（只有命中才自动发送） |
| `greeting.templates` | 打招呼模板 |

### 4️⃣ 试运行（推荐首次使用）

```powershell
# 先查看设备连接状态
python scripts/boss_apply.py --list-devices

# 试运行，只走流程不发送
python scripts/boss_apply.py --config config/my_jobs.json --no-send
```

### 5️⃣ 正式运行

确认试运行无误后，将 `auto_send.enabled` 改为 `true`：

```powershell
python scripts/boss_apply.py --config config/my_jobs.json
```

> ⚠️ **强烈建议**：首次使用务必先 `--no-send` 试运行，确认评分和筛选逻辑符合预期！

---

## 📖 更多用法

```powershell
# 临时搜索某个岗位（不发送）
python scripts/boss_apply.py --keyword "Java 实习" --no-send

# 多台手机时指定设备
python scripts/boss_apply.py --serial <device-serial> --config config/my_jobs.json

# 详细日志模式
python scripts/boss_apply.py --config config/my_jobs.json --verbose
```

---

## ⚙️ 配置说明

<details>
<summary><b>📋 完整配置项（点击展开）</b></summary>

### 应用配置 (`app`)

| 字段 | 默认值 | 说明 |
|---|---|---|
| `package` | `com.hpbr.bosszhipin` | Boss 直聘包名 |
| `activity` | `...WelcomeActivity` | 启动 Activity |
| `launch_wait_seconds` | `4` | 启动等待时间（秒） |

### 搜索配置 (`search`)

| 字段 | 默认值 | 说明 |
|---|---|---|
| `keywords` | 8 个搜索词 | 搜索关键词列表 |
| `max_jobs_per_keyword` | `200` | 每个搜索词最多处理岗位数 |
| `max_scrolls_per_keyword` | `20` | 每个搜索词最多下滑次数 |
| `stop_after_empty_scrolls` | `2` | 连续多少次无新岗位后停止 |
| `min_card_score` | `25` | 最低卡片评分阈值 |

### 筛选配置 (`filters`)

| 字段 | 说明 |
|---|---|
| `cities` | 目标城市列表 |
| `salary_min_k` / `salary_max_k` | 薪资范围（K），如 3-8 表示 3K~8K |
| `required_keywords_any` | 满足任一即加分的关键词 |
| `blocked_keywords` | 命中即扣 100 分的黑名单词 |
| `blocked_companies` | 屏蔽的公司名 |
| `blocked_titles` | 屏蔽的职位名 |

### 自动发送配置 (`auto_send`)

| 字段 | 默认值 | 说明 |
|---|---|---|
| `enabled` | `true` | 是否自动发送 |
| `require_whitelist` | `true` | 是否要求命中白名单才发送 |
| `whitelist_title_keywords` | 11 个关键词 | 职位标题白名单 |
| `min_match_score` | `40` | 最低匹配分 |
| `daily_limit` | `500` | 每日发送上限 |
| `per_keyword_limit` | `50` | 单搜索词发送上限 |
| `min/max_interval_seconds` | `3`~`6` | 发送后等待区间 |
| `min/max_interval_seconds_no_send` | `0.8`~`1.5` | 未发送时等待区间 |

### 打招呼模板 (`greeting`)

支持变量：`{name}` `{job_title}` `{company}` `{city}` `{salary}` `{keyword}` `{skills}`

示例模板：

```
老师您好，我是{name}，看到贵公司的{job_title}岗位后，感觉与我的技术方向比较匹配。
我熟悉{skills}，对相关开发工作很感兴趣。方便的话，烦请您查看我的简历，期待有机会进一步沟通，谢谢老师。
```

### 输入法配置 (`input`)

| 字段 | 默认值 | 说明 |
|---|---|---|
| `mode` | `adb_ime` | 输入模式（`adb_ime` 或 `adb_text`） |
| `adb_ime` | `com.android.adbkeyboard/.AdbIME` | ADBKeyBoard 输入法标识 |
| `clear_keyevents` | `20` | 清空输入框时的按键次数 |

</details>

---

## 🛑 安全停止条件

脚本遇到以下情况会**立即停止**，不会继续操作：

| 条件 | 说明 |
|---|---|
| 🔴 手机未连接 | `adb devices` 检测不到设备 |
| 🔴 验证码页面 | 检测到"验证码""安全验证"等文本 |
| 🔴 账号异常 | 检测到"账号异常""重新登录"等文本 |
| 🔴 操作频繁 | 检测到"操作频繁""请稍后再试"等文本 |
| 🔴 页面异常 | 找不到搜索框/沟通按钮/发送按钮等关键控件 |
| 🔴 黑名单命中 | 岗位标题命中黑名单关键词 |
| 🔴 达到上限 | 达到每日发送上限或单关键词上限 |

---

## 🏗️ 项目结构

```
boos_jobs/
├── scripts/
│   └── boss_apply.py          # 主脚本（ADB 自动化引擎）
├── config/
│   └── jobs.json              # 配置文件（搜索词/筛选/模板/等）
├── data/
│   └── boss_apply_state.json  # 运行状态（自动生成，已投追踪）
├── tests/
│   └── test_boss_apply.py     # 单元测试
└── README.md
```

---

## ❓ 常见问题

<details>
<summary><b>ADB 连不上手机？</b></summary>

1. 确保手机已开启 **USB 调试**（开发者选项中）
2. 确保电脑已安装 ADB 驱动
3. 运行 `adb devices`，确认设备状态为 `device`（不是 `unauthorized`）
4. 如显示 `unauthorized`，请在手机上点击"允许 USB 调试"

</details>

<details>
<summary><b>中文输入乱码或不生效？</b></summary>

- 确保已安装并启用 ADBKeyBoard 输入法
- 运行 `adb shell settings get secure default_input_method` 确认当前输入法
- 如果不需要中文输入，可将 `input.mode` 改为 `adb_text`

</details>

<details>
<summary><b>脚本运行中突然停止了？</b></summary>

- 检查终端输出，通常会显示停止原因（验证码/账号异常/操作频繁等）
- Boss 直聘可能触发了风控，建议等待一段时间后重试
- 使用 `--verbose` 参数获取更详细的日志

</details>

<details>
<summary><b>想切换回原来的输入法？</b></summary>

```powershell
adb shell ime list -s          # 查看所有可用输入法
adb shell ime set <原输入法ID>   # 切换回原输入法
```

</details>

---

## ⚠️ 免责声明

本项目仅供学习和研究用途。使用本脚本即表示你理解并同意：

- 自动化操作可能违反 Boss 直聘的用户协议
- 因使用本脚本导致的账号限制、封禁等后果由使用者自行承担
- 请合理使用，控制发送频率，避免对平台造成影响

---

## 📄 License

本项目基于 [MIT License](LICENSE) 开源。

---

<div align="center">

**如果这个项目对你有帮助，请给个 ⭐ Star 支持一下！**

</div>

<a id="english"></a>

---

## 🇬🇧 English README

**Boss Auto Greet** — An ADB-powered automation tool for Boss Zhipin (Boss 直聘), the largest job platform in China. It automatically searches positions, evaluates job matches with a multi-factor scoring engine, and sends personalized greetings — so you never miss an opportunity.

### Key Features

- 🎯 **Smart Scoring** — Multi-factor evaluation: keyword match, whitelist/blacklist, city, salary, required skills
- 🛡️ **Safety First** — Auto-detects risk pages (captcha, account warnings) and stops immediately
- 📝 **Personalized Greetings** — Template-based messages with variable substitution
- 🔁 **Dedup Tracking** — SHA1 fingerprint ensures no duplicate sends
- ⏱️ **Rate Limiting** — Configurable daily/keyword limits and random intervals
- 🧪 **Dry Run Mode** — `--no-send` flag for safe testing

### Quick Start

```bash
# 1. Clone
git clone https://github.com/your-username/boos_jobs.git
cd boos_jobs

# 2. Install ADBKeyBoard (required for Chinese input)
adb install ADBKeyboard.apk
adb shell ime enable com.android.adbkeyboard/.AdbIME
adb shell ime set com.android.adbkeyboard/.AdbIME

# 3. Edit config
cp config/jobs.json config/my_jobs.json
# Edit profile name, skills, target cities, etc.

# 4. Dry run first
python scripts/boss_apply.py --config config/my_jobs.json --no-send

# 5. Run for real
python scripts/boss_apply.py --config config/my_jobs.json
```

### Disclaimer

This project is for educational purposes only. Automated actions may violate Boss Zhipin's Terms of Service. Use responsibly and at your own risk.

---

<div align="center">

**If this project helps you, please consider giving it a ⭐ Star!**

</div>