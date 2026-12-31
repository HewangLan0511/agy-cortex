<p align="center">
  <img src="./assets/hero-banner.zh-CN.svg" alt="皮层中枢 Agy Cortex — 面向 Google Antigravity 的本地优先记忆与防僵化治理中枢" width="100%" />
</p>

<p align="center">
  <a href="./README.md">English</a> · <strong>简体中文</strong>
</p>

<h1 align="center">皮层中枢 · Agy Cortex</h1>

<p align="center">
  <em>留下模型无从得知的经验，砍掉让强模型变僵化的条条框框。</em>
</p>

<p align="center">
  面向 <strong>Google Antigravity</strong> 的本地优先 AI 记忆与防僵化治理中枢：消灭 0–24 小时新会话检索黑洞、按精确行号书签按需召回、用极简 <code>[LOCK] + [CORE]</code> 执行底线替代死板流程，并配合物理只读的周度规则减负体检。
</p>

---

| | |
| :--- | :--- |
| **原生集成** | Google Antigravity（`SessionStart` / `PreInvocation` / `Stop` 钩子与定时自动化） |
| **存储载体** | 纯本地 Markdown + Git（**原生兼容 Obsidian**，完全明文可编辑） |
| **运行依赖** | **默认仅用 Python 3.10+ 标准库** · 无后台常驻进程 · 零常驻 MCP 工具开销 *（仅可选离线语义召回需 3 个本地 Python 包）* |
| **可迁移规范** | `[LOCK] + [CORE]` 防僵化提示词模板、`rule-self-audit.md` 与 Tier 0/1/2 技能分层模板 *（可直接带去 Claude Code、Cursor、Codex）* |

> *本项目前身为 `agy-hippocampus`（v1–v2）与 `night-index`（v3.0），自 **`v4.0.0`** 起正式更名为 **Agy Cortex（皮层中枢）**，直指其真实定位（本地记忆 + 防僵化执行治理），并 **100% 向下兼容**已有 `~/NightIndex` / `~/AgyMemory` 记忆库与 `$NIGHT_INDEX_*` / `$AGY_*` 环境变量。*

---

## `v4.0.0` 修复了什么？（为什么旧版用户需要升级）

如果你之前用过 `agy-hippocampus` 或 `night-index v3.0`，`v4.0.0` 彻底根治了日常高强度使用中暴露的三大问题：

1. **彻底消灭 0–24 小时“检索黑洞”与尾截断丢线索**  
   旧版里，当天刚聊过的新会话在夜间 23:00 睡眠整理前既不被 `search` 扫到、也不进 `PreInvocation`；而且 2–24h 工作记忆会傻截最后 70 字，把刚用过的网址和实体名直接裁掉。现在：
   - `Stop` 钩子同步提取干净无 query/fragment 的公开 URL（含浏览器 `BROWSER_HOST_FACTS` 访问来源），防参数泄漏；
   - `SessionStart` 48h 工作记忆升级为 **「首句主题 + 最新进展 + 关键实体 + 干净 URL」**（960 字预算）；
   - `PreInvocation` 第一档补扫 `01-Profile/preferences.md`，第二档新增 **近 7 天 `98-Inbox/`** 即时书签线索；
   - `memory_tool.py search` 默认统一覆盖 **长期 Markdown 档案 + 近 14 天 `98-Inbox/` + 可选离线语义索引**，并显式打印 `[coverage]` 水位声明（**“未命中仅代表当前检索范围无记录，不代表不存在”**）。
2. **提示词防僵化重构：`[LOCK]` + `[CORE]` 动态五问**  
   将 [templates/GEMINI.tier0.example.md](./templates/GEMINI.tier0.example.md) 中原本叠床架屋、容易诱发“一遇阻力就把活踢回用户”的机械条款（如固定连卡 2 次即停、静态开场清单）合并精简为两段：**不可妥协的 `[LOCK]` 硬安全红线** + 唯一的 **`[CORE]` 目标负责 · 动态五问**（目标 / 平行路径与工具 / 可自查事实 vs 真意图缺口 / 成本与预期收益 / 残留与实测）。
3. **禁止技能文档越权替主控喊停**  
   明确 `SKILL.md` 只管“怎么操作某个工具”，**不得**把“工具 A 离线就停下来问用户”写死进控制流，把选路权完整还给主控；同步在 [references/rule-self-audit.md](./references/rule-self-audit.md) 增加“过早踢球 / 技能越权”诊断信号。

---

## 与常见方案的真实工程取舍对比

| 维度 | 云端 / 向量库 MCP 记忆方案 | 单体静态规则（`GEMINI.md` / `CLAUDE.md`） | **Agy Cortex（皮层中枢 v4.0）** |
| :--- | :--- | :--- | :--- |
| **部署与运行开销** | 需向量库 + 后台常驻服务 + MCP Server | 零依赖（纯文本） | **默认 Python 标准库**、无常驻进程、零常驻 MCP 开销 |
| **常驻上下文体积** | 固定占用 MCP 工具定义 + 检索段落 | 随时间单调膨胀、越养越胖 | **上锁 `00-Core.md`（≤ 800 字）** + 脚本生成 **Top-5 `00-Radar.md`** |
| **0–24h 新记录可见性** | 依赖远端异步索引 | 手工维护 | **实时搜 `98-Inbox` + 近 7 天即时书签 + 主题/实体/URL 保留** |
| **语义召回方式** | 直接往上下文塞大段正文 | 手动搜或整篇硬读 | **1 行 `#L起-止` 书签按需展开** + 三层可逆纠错闭环 |
| **模型换代升级后** | 历史噪音持续堆叠 | 旧流程拐杖反向拖累强模型 | **`[LOCK] + [CORE]` 极简底线 + 物理只读规则体检** |
| **数据归属权** | 黑盒数据库 / 第三方云端 | 单一平面文件 | **100% 本地明文 Obsidian Markdown + Git 版本快照** |

---

## 三节拍系统架构

<p align="center">
  <img src="./assets/architecture.svg" alt="Agy Cortex 三节拍架构图：白天零进程即时记忆钩子、夜间私有真相提炼、每周写审分离只读规则体检" width="100%" />
</p>

### 核心机制一览

- **防膨胀物理双卡（`00-Core.md` + `00-Radar.md`）**：上锁核心底卡 `00-Core.md` 硬限 ≤ 800 字符，每日/每周自动化严禁改写；`00-Radar.md` 由 `memory_tool.py build-radar --top 5` 确定性生成，第 6 个及以后的项目安稳退居 `02-Projects/` 书架，聊到时自动浮出。*(100% 兼容旧版 `00-Impressions.md`。)*
- **用户审批制的底卡成长池（“AI 听语义 + 脚本做算账”）**：发现新习惯先记入 `01-Profile/core-candidates.json`（自动渲染可读版 `core-candidates.md`）；必须**跨天且跨会话 ≥ 2 次**才自动晋升 `ready`，具备 21 天单次淡忘、60 天否决冷却、呈报不搭茬自动静默 7 天以及 `core-check` 800 字强校验。
- **零黑洞分片捕获 & 48h 实时工作记忆**：按会话分片写入 `98-Inbox/YYYY-MM-DD/<convId8>.jsonl` 消除多窗口写冲突，同时抽取干净无 query URL；`SessionStart` 保留首句主题、最新进展、关键实体与干净 URL（960 字预算）；`PreInvocation` 在稳态工具循环（`invocationNum > 0`）保持 **0 注入、0 写盘** 保护 KV Cache，并自动在 `/compact` 压缩后重锚双卡、捞回压缩前最后 2 轮用户原话。
- **两档召回 + 三层可逆闭环纠错**：
  - **第一档（0ms 精准直出）**：匹配项目 YAML `aliases` / `keywords`、`03-Decisions/README.md` 与 `01-Profile/preferences.md` 条目（内置泛词防撞与单篇排斥词 `suppress_triggers`）；
  - **第二档（仅递 1 行 `#L起-止` 书签）**：近 7 天 `98-Inbox/` 实体/引号词即时线索 + 可选自备离线 ONNX 章节级语义匹配 + 纯 SQLite（<2ms）显式 `[[wikilink]]` 1-hop 邻居（严格锁定目标篇首 `sec_idx=0`）；
  - **三层闭环纠错**：① `Stop` 钩子自动结算点开/无视（连错 3 次冷却 30 天）；② 纯文本可逆显式规则存于 `01-Profile/flashback-rules.json`（`fb-mute-trigger` / `fb-mute-edge` / `fb-ban-query` / `fb-unmute`）；③ 每周 `fb-report` 除草体检。
- **复用单进程的 `scratch/_disposable/` 残留哨兵**：直接复用现有 `Stop` 钩子进程（零额外进程冷启动），在捕获收件箱与推进游标后安全扫描 `<artifactDirectoryPath>/scratch/_disposable/`（严禁跟随符号链接与 Windows NTFS 联接点，空目录主动清零旧签名）；仅在正常交卷（`NO_TOOL_CALL` 且非续跑态）提醒一次移入系统回收站/废纸篓。绝不自动删除，支持 `AGY_CORTEX_DISPOSABLE_SENTINEL=0` 随时关闭。
- **写/审物理分离的周度规则体检**：周记忆复盘负责写库与生成 `04-Daily/weekly-evidence-YYYY-WXX.md` 证据摘要（**不接触 `GEMINI.md`**）；独立的周规则体检任务**仅持 `read_file` 权限**（零写文件、零改文件、零命令执行权限），只读 `GEMINI.md`、`references/rule-self-audit.md` 与 `04-Daily/`，从权限层物理锁死“只开处方、绝不越权改规矩”。

---

## 快速开始

### 1. 全新安装（Google Antigravity）

环境要求：**Python 3.10+** 与 **Google Antigravity**。

```bash
git clone https://github.com/HewangLan0511/agy-cortex.git
cd agy-cortex

# 纯拷贝安装至 ~/.gemini/config/plugins/agy-cortex
# 并自动在 ~/AgyCortex 初始化双卡 Obsidian 记忆库（不覆盖已有文件）
python scripts/install.py
```

自定义记忆库路径（可选）：

```bash
# 支持 --vault 参数或 $AGY_CORTEX_VAULT（旧版 $NIGHT_INDEX_VAULT / $AGY_MEMORY_VAULT 同样自动兼容）
python scripts/install.py --vault ~/Documents/AgyCortex
```

直接用 **Obsidian** 打开你的记忆库目录，即可像普通笔记一样查阅、编辑和双链浏览全部记忆。

### 2. 从旧版 `night-index` / `agy-hippocampus` 无痛升级（零丢记忆）

已有的 `~/NightIndex` 或 `~/AgyMemory` 记忆库，以及 `$NIGHT_INDEX_*` / `$AGY_*` 环境变量**无需移动任何文件即可继续自动生效**。直接拉新仓并加 `--cleanup-legacy` 清理旧插件目录（避免新旧钩子重复触发，绝不碰记忆库数据）：

```bash
git clone https://github.com/HewangLan0511/agy-cortex.git
cd agy-cortex
python scripts/install.py --cleanup-legacy
```

然后对照 [templates/GEMINI.tier0.example.md](./templates/GEMINI.tier0.example.md) 把你的全局 `~/.gemini/config/GEMINI.md` 更新为极简 **`[LOCK]` + `[CORE]` 动态五问**，重启或新开会话即可立刻生效。

### 3. 可选：开启离线语义召回（自选 ONNX 模型，仓库零二进制）

核心功能默认仅靠 Python 标准库开箱即用。若希望“换种说法也能通过书签捞出旧记忆 + 1-hop 关联”，可按语种自选一颗轻量 ONNX 句向量模型：

1. **安装可选本地 CPU 推理包**：
   ```bash
   pip install numpy onnxruntime tokenizers
   ```
2. **下载轻量 ONNX 模型**（包含 `model.onnx` 或 `onnx/model_quantized.onnx` + `tokenizer.json`）：
   - **中文推荐**：`Xenova/bge-small-zh-v1.5`（量化版约 24 MB）
   - **英文推荐**：`Xenova/bge-small-en-v1.5`（量化版约 33 MB）
   - **多语言推荐**：`Xenova/multilingual-e5-small`（量化版约 118 MB）
3. **放置模型**：放进 `~/.gemini/config/plugins/agy-cortex/models/`，或设置环境变量 `AGY_CORTEX_EMBED_MODEL_DIR` *（兼容旧变量 `NIGHT_INDEX_EMBED_MODEL_DIR` / `AGY_EMBED_MODEL_DIR`）*。
   - 可选微调变量：`AGY_CORTEX_EMBED_QUERY_PREFIX` 与 `AGY_CORTEX_EMBED_POOLING`（`cls` 或 `mean`，`bge`/`e5` 默认自动识别）。
4. **构建派生索引**（存于 `98-Inbox/runtime/semantic_index.sqlite`，自动排除出 Git 与备份，随 `build-radar` 增量刷新）：
   ```bash
   python ~/.gemini/config/plugins/agy-cortex/scripts/memory_tool.py index-build
   python ~/.gemini/config/plugins/agy-cortex/scripts/memory_tool.py index-status
   ```
   若移除模型目录或未装依赖，自动静默回退至标准库关键词/别名 + `98-Inbox` 实时检索模式，零报错、零阻塞。

### 4. 卸载

```bash
python scripts/install.py --uninstall
```

> 卸载仅移除 `~/.gemini/config/plugins/agy-cortex`，**绝不删除**你的 Obsidian 记忆库数据。

---

## 推荐配合 Antigravity 定时自动化（写/审权限物理分离）

所有示例配置模板均位于 `templates/`（安装时会自动拷贝至插件目录）：

1. **每日睡眠整理（每天 23:00）**
   > 激活 `agy-cortex` 技能：运行 `memory_tool.py inbox-dump`，聚焦沉淀**模型光靠预训练猜不到的本地私有真相**（环境/工具暗坑、协作网址、个人偏好与纠偏、项目进展，跳过通用编程套话），按语义主题更新 `01-Profile/`、`02-Projects/`（补齐 `summary` 与 `aliases`）与 `03-Decisions/`，严禁修改 `00-Core.md`；新习惯经 `candidate-record` 记入观察池；随后运行 `candidate-gc`、`build-radar --top 5`、写 `04-Daily/YYYY-MM-DD.md`，最后执行 `inbox-clear`、`commit` 和 `pack-backup`。
2. **任务 A · 每周记忆复盘（`templates/weekly-memory-review-sidecar.example.json`，周日 23:20）** — *仅持记忆库写权限，**不接触 `GEMINI.md`**。*  
   运行 `decay`（仅 dry-run 报告，未经确认绝不冷归档）、`candidate-gc`、`candidate-list --status ready` 与 `fb-report --days 7`；将本周工作流摩擦、过早踢球、规则/技能冲突、用户纠偏与召回统计写入 `04-Daily/weekly-evidence-YYYY-WXX.md` 证据摘要；最后刷新 `build-radar --top 5`、`core-check` 并 `commit`。
3. **任务 B · 每周规则体检（`templates/weekly-rule-audit-sidecar.example.json`，周日 23:40）** — ***100% 物理只读**：零 `write_file`、零 `edit_file`、零命令权限。*  
   仅授权读取 `~/.gemini/config/GEMINI.md`、`references/rule-self-audit.md` 与 `04-Daily/`（过去 7～30 天日志与周证据摘要），严格执行 `LOCK / CORE / PACT / FLEX` 保护锁、防僵化诊断与消防栓铁律；无硬证据则保持静默，有证据则输出 ≤ 3 条精简处方交由用户逐条拍板。

---

## 迁移设计到 Claude Code、Cursor 或 Codex

Agy Cortex 的运行时钩子（`SessionStart` / `PreInvocation` / `Stop`）、SQLite 子代理/压缩点探针与定时任务配置为 **Google Antigravity 原生实现**；但整套记忆目录范式、命令行工具与防僵化提示词模板均可直接带去其他编程 Agent 使用：

- **无需改代码即可直接复用**：
  - Obsidian 双卡记忆库模板（`vault-template/`）与独立 CLI `scripts/memory_tool.py`
  - `templates/GEMINI.tier0.example.md` — 极简 `[LOCK] + [CORE]` 动态五问与技能编写边界模板（直接适用于 `CLAUDE.md`、`.cursor/rules`、`AGENTS.md`）
  - `references/rule-self-audit.md` — 完整的防僵化规则自我体检规范
  - `templates/skills-index.example.md` — Tier 2 冷书架技能目录分层模板
- **需按目标宿主适配的部分**：
  - 将 `session_start.py` / `pre_invocation.py` / `stop_capture.py` 的 stdin/stdout 协议与对话日志路径对接到目标客户端的 Hook 机制。

---

## 目录结构与常用 CLI 速查

<details>
<summary><strong>Obsidian 记忆库目录结构</strong>（点击展开）</summary>

```text
~/AgyCortex/ (或 $AGY_CORTEX_VAULT / 兼容旧 ~/NightIndex 与 ~/AgyMemory)
├── 00-Core.md                         # 上锁核心底卡（≤ 800 字符，仅用户确认后修订）
├── 00-Radar.md                        # 脚本自动生成的 Top-5 动态近况雷达
├── 01-Profile/
│   ├── preferences.md                 # 详细环境、协作地址与开发习惯（默认 pinned，Tier 1 直扫）
│   ├── core-candidates.json           # 底卡成长观察池权威账本
│   ├── core-candidates.md             # 脚本自动渲染的可读观察本
│   └── flashback-rules.json           # 纯文本可逆显式召回纠错规则
├── 02-Projects/                       # 活跃项目档案（含 summary 与口语 aliases）
├── 03-Decisions/
│   └── README.md                      # 跨项目决策与避坑备忘（默认 pinned 免衰减）
├── 04-Daily/                          # 每日整理日志与 weekly-evidence-YYYY-WXX.md 证据摘要
├── 98-Inbox/                          # Stop Hook 按会话分片捕获（含干净 URL）+ 运行态分片
│   ├── YYYY-MM-DD/<convId8>.jsonl
│   ├── runtime/<convId>.json
│   └── processed/
└── 99-Archive/                        # 经用户确认沉降的冷记忆（只归不删，唤醒 2 次自动复活）
```

</details>

<details>
<summary><strong>常用命令（<code>scripts/memory_tool.py</code>）</strong>（点击展开）</summary>

```bash
python scripts/memory_tool.py init                          # 初始化双卡记忆库模板
python scripts/memory_tool.py build-radar --top 5           # 确定性重建 00-Radar.md
python scripts/memory_tool.py core-check                    # 校验 00-Core.md 800 字红线
python scripts/memory_tool.py candidate-list                # 查看观察中/待转正候选条款
python scripts/memory_tool.py candidate-record \
  --category engineering --scope global --action add \
  --rule "新建 Python 项目默认使用 uv" \
  --evidence "以后默认都用 uv" --session a1b2c3d4           # 记录或合并观察到的习惯
python scripts/memory_tool.py candidate-decide \
  --id engr-123456 --decision promote                       # promote / dismiss / snooze
python scripts/memory_tool.py candidate-gc                  # 清理超期单次观察与到期冷却
python scripts/memory_tool.py search "关键词或自然语言"        # 统一检索：长期档案 + 近 14 天 98-Inbox + 可选语义（支持 --no-inbox / --inbox-days / --lexical）
python scripts/memory_tool.py recall "模糊自然语言线索"        # 语义回想 + 1-hop 联想关联
python scripts/memory_tool.py index-build [--force]         # 构建/增量刷新可选离线 ONNX 语义索引
python scripts/memory_tool.py index-status                  # 查看可选模型与索引缓存状态
python scripts/memory_tool.py fb-mute-trigger <路径> <词>    # 屏蔽某篇笔记的误触词
python scripts/memory_tool.py fb-mute-edge <源> <目标>       # 单边静音双链 1-hop 联想（不改正文）
python scripts/memory_tool.py fb-ban-query <路径> "<原句>"   # 添加语义排雷负锚点
python scripts/memory_tool.py fb-rules                       # 查看全部显式召回纠错规则与 ID
python scripts/memory_tool.py fb-unmute <rule_id>            # 一键撤销屏蔽规则（100% 可逆）
python scripts/memory_tool.py fb-report --days 7             # 每周召回除草体检报告
python scripts/memory_tool.py fb-reset-stats                 # 重置隐式冷却与统计
python scripts/memory_tool.py rank                          # 查看全库有效热度排行
python scripts/memory_tool.py touch "99-Archive/foo.md"     # 刷新热度（冷归档唤醒 2 次自动复活）
python scripts/memory_tool.py decay                         # 预览半衰期衰减候选（默认 dry-run）
python scripts/memory_tool.py inbox-dump                    # 查看待整理的 98-Inbox（兼容平铺与分片）
python scripts/memory_tool.py inbox-clear                   # 归档已消费的收件箱
python scripts/memory_tool.py commit "memo: sync"           # 提交本地 Git 版本快照
python scripts/memory_tool.py pack-backup                   # 打包备份（默认附带 GEMINI.md 规则）
```

</details>

---

## 运行测试

```bash
python -m unittest discover -s tests -v
```

---

## 致谢与协议

Hook 状态机中的只读 SQLite 子代理/压缩点检测、单次召回去重及分片 Fail-Open 隔离思路参考了 [SparkBubble/agy-soul](https://github.com/SparkBubble/agy-soul)。

本项目基于 [MIT License](./LICENSE) 开源。
