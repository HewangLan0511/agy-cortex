<p align="center">
  <img src="./assets/hero-banner.zh-CN.svg" alt="皮层中枢 Agy Cortex — 面向 Google Antigravity 的主动检索型本地记忆与防僵化治理中枢" width="100%" />
</p>

<p align="center">
  <a href="./README.md">English</a> · <strong>简体中文</strong>
</p>

<h1 align="center">皮层中枢 · Agy Cortex</h1>

<p align="center">
  <em>需要时自己主动查，不再靠脚本每轮瞎联想；砍掉让强模型变僵化的条条框框。</em>
</p>

<p align="center">
  面向 <strong>Google Antigravity</strong> 的 <strong>Pull-First（主动检索优先）</strong> 本地记忆与防僵化治理中枢：彻底砍掉拖后腿的自动闪回噪音，内置零依赖 <strong>SQLite FTS5</strong> 全正文 + <code>98-Inbox</code> 毫秒级精准检索引擎与 <code>01-Profile/facts.md</code> 原子事实表，配合极简 <code>[LOCK] + [CORE]</code> 执行底线与物理只读周度规则减负。
</p>

---

| | |
| :--- | :--- |
| **原生集成** | Google Antigravity（`SessionStart` / `PreInvocation` / `Stop` 钩子与定时自动化） |
| **存储载体** | 纯本地 Markdown + Git（**原生兼容 Obsidian**，完全明文可编辑） |
| **运行依赖** | **100% Python 3.10+ 标准库（内置 SQLite FTS5）** · 无常驻进程 · 无需下载 ONNX/向量库 · 零常驻 MCP 开销 |
| **可迁移规范** | `[LOCK] + [CORE]` 防僵化提示词模板、`rule-self-audit.md` 与 Tier 0/1/2 技能分层模板 *（可直接带去 Claude Code、Cursor、Codex）* |

> *本项目前身为 `agy-hippocampus`（v1–v2）与 `night-index`（v3.0），现升级为 **Agy Cortex（皮层中枢 `v4.2.0`）**：**有损展示层（L1 暗号目录）+ 无损事实层（`01-Profile/facts.json` 版本账本）+ 可信检索层（标准 SQLite FTS5）**，**100% 向下兼容**已有 `~/NightIndex` / `~/AgyMemory` 记忆库与 `$NIGHT_INDEX_*` / `$AGY_*` 环境变量。*

---

## `v4.2.0` 终极闭环：有损展示层 · 无损事实层 · 可信检索层

经过跨模型独立代码与架构终审，`v4.2.0` 在不引入任何外部依赖的前提下，同时解决了“想要灵光乍现但不想臃肿”与“事实写入不丢历史、不复活过期旧账”两大工程核心：

1. **确定性 L1 脑内暗号目录（`≤ 600 字`）—— 把“灵光乍现”交给顶级大模型自己的 Attention**  
   `SessionStart` 与 `/compact` 按静态在前顺序（最大化吃满 Prompt Cache）、各自独立限额完整装入（绝不在网址或句子中间硬截断）：**`00-Core.md`（≤800）→ `Fact Cues`（≤600）→ `00-Radar.md`（≤800）→ `48h 工作记忆`（≤960）**。
   - **直读型（`direct`）**：稳定入口扫一眼即用（`Portal | https://staging.example.org | #F001`）。
   - **警报核实型（`verify`）**：易变或高危雷区提醒先查原件（`[!] CAD导出 | STEP单位陷阱 | 操作前查 #F009`）。
   - 严格按 **`pin` 置顶暗坑（超预算显式告警 `PIN_OVERFLOW`）→ 活跃雷达关联实体 → 最新事实** 装入，装不下干净标注 `(+N 条，需用时搜)`。
2. **无损 JSON 原子事实账本（`01-Profile/facts.json` → 自动渲染只读 `facts.md`）**  
   告别脆弱的 Markdown 正则标签：纯文本 `facts.json` 按 `(scope, key)` 隔离同一实体的不同属性，更新时追加新版本并标记 `supersedes`（历史永不丢失、`--history` 可查），并发文件锁 + 单次原子写，遇多属性歧义拒绝批量覆盖。**严禁每周 LLM 自动化直接合并改写原件**，仅输出合并候选交由用户拍板。
3. **可信检索底座加固（5 项 P0 缺陷清零）**  
   - 改为标准 FTS5 表正常 `DELETE`（根治 contentless 表删除留幽灵倒排），且先解析成功再事务替换；
   - 过期过滤 `[until:]` 前置到 SQL `LIMIT` 之前，彻底移除会复活过期记录的线性扫描分支；
   - 恢复真实浮点 BM25 排序精度，区分原文连续子串 `exact` 与 `all_terms`，取消 `facts.json` 单文件 3 条上限；
   - 修复连续发相同短语（如“继续”）跳过并窗 delta 同步、14 天 Inbox 逐条时间戳校验与匹配度优先去重、裸 URL 脱敏以及跨窗历史数据防指令注入标示。

---

## 为什么 `v4.1.0` 彻底转向 **Pull-First（主动检索，告别自动递记忆）**？

旧版本试图在每轮对话里用脚本“自动猜心思”推送关键词/语义/双链闪回，高强度实测后暴露了三个根本矛盾：

- **门控放宽就乱弹噪音**：一句话里带个“记忆”，就能把毫无关系的“Win11 记忆输入法”塞进上下文，干扰注意力还烧 Token；
- **门控收紧就彻底失忆**：旧精确召回只扫 YAML 标题/别名、不扫正文；向量匹配又会把 1 个专有名词稀释在 900 字段落里，导致明明记进了笔记，用的时候就是弹不出来；
- **最致命的副作用——把模型惯出“检索懒癌”**：系统每轮自动喂饭后，模型会下意识以为“没喂给我 = 我没记过”，连主动查一下都不查，直接把问题踢回用户。

**`Agy Cortex v4.1.0` 彻底做减法，把架构翻转为「极薄目录 + 主动强检索（Pull > Push）」：**

1. **`PreInvocation` 100% 砍掉自动联想与闪回噪音**  
   彻底删除每轮自动关键词/语义/双链推送与繁琐的三层冷却纠错。`PreInvocation` 只做两件零噪音确定性小事：`/compact` 压缩自愈重锚 + 并行窗口增量工作记忆同步（稳态工具循环保持 0 注入、0 写盘）。
2. **零依赖 SQLite FTS5 全正文 + `98-Inbox` 毫秒级主动检索引擎**  
   `memory_tool.py search "<词>"` 直接用 Python 标准库自带的 **SQLite FTS5**（中英文 2/3-gram + 标识符分词，BM25 排序），覆盖 **`01-Profile/facts.md`、`preferences.md`、`02-Projects/`、`03-Decisions/`、`04-Daily/`、`99-Archive/` 全部正文 + 近 14 天 `98-Inbox/`**。每次查询毫秒级自动增量同步改过的文件，直接返回精确 `#L起-止` 行号和 `[coverage]` 水位声明——哪怕一个词埋在某篇笔记第 80 行正文里、没写进别名，照样 45ms 一把捞出。
3. **原子事实与实体索引表（`01-Profile/facts.md`）**  
   不再把新人物、协作外援、网站入口、本机路径/端口和固定坑位埋进长篇日记故事里——通过 `memory_tool.py fact-add` 一件事一行沉淀进 `facts.md`，在 FTS5 里享有最高权重，一搜即中。
4. **极薄“总目录” + 48h 实时工作记忆（`SessionStart`）**  
   开场只给 `00-Core.md`（上锁 ≤ 800 字）+ `00-Radar.md`（Top 5 活跃详情 + 其余活跃项目一行书架总目录）+ 48h 工作记忆（首句主题 + 最新进展 + 关键实体 + 干净无 query URL）。只让你知道“库里有什么、刚发生过什么”，绝不替主脑乱猜。
5. **防僵化提示词重构：`[LOCK]` + `[CORE]` 动态五问**  
   [templates/GEMINI.tier0.example.md](./templates/GEMINI.tier0.example.md) 去掉死板流程和机械“连卡 2 次即停”，收束为不可妥协的 `[LOCK]` 硬安全红线 + 唯一的 `[CORE]` 目标负责闭环（明确要求**主动调 `memory_tool.py search` 查事实、禁止技能手册越权替主控喊停**）。

---

## 与常见方案的真实工程取舍对比

| 维度 | 云端 / 向量库 / 自动 Push-RAG | 单体静态规则（`GEMINI.md` / `CLAUDE.md`） | **Agy Cortex（皮层中枢 v4.1 · Pull-First）** |
| :--- | :--- | :--- | :--- |
| **部署与运行开销** | 向量库 / ONNX + 常驻服务 / MCP | 零依赖（纯文本） | **100% Python 标准库（SQLite FTS5）**，无常驻进程、零 MCP 开销 |
| **常驻上下文体积** | 固定占用 MCP 工具定义 + 噪音段落 | 随时间单调膨胀、越养越胖 | **上锁 `00-Core.md`（≤ 800 字）** + **Top-5 & 书架目录 `00-Radar.md`** |
| **每轮 Hook 噪音** | 频繁误触弹出无关记忆 | 无 | **0 推送噪音**（主脑按需主动检索） |
| **全正文与 0–24h 召回** | 常漏掉新会话或正文里的细节 | 手工翻文件 | **毫秒级 FTS5 扫全库正文 + `facts.md` + 近 14 天 `98-Inbox/`** |
| **模型换代升级后** | 旧联想逻辑持续拖累推理 | 旧流程拐杖导致僵化踢球 | **`[LOCK] + [CORE]` 极简底线 + 物理只读规则体检** |
| **数据归属权** | 黑盒数据库 / 第三方云端 | 单一平面文件 | **100% 本地明文 Obsidian Markdown + Git 版本快照** |

---

## 三节拍系统架构

<p align="center">
  <img src="./assets/architecture.svg" alt="Agy Cortex Pull-First 三节拍架构图" width="100%" />
</p>

---

## 快速开始

### 1. 全新安装（Google Antigravity）

环境要求：**Python 3.10+** 与 **Google Antigravity**（无需 `pip install` 任何第三方包）。

```bash
git clone https://github.com/HewangLan0511/agy-cortex.git
cd agy-cortex

# 纯拷贝安装至 ~/.gemini/config/plugins/agy-cortex
# 并自动在 ~/AgyCortex 初始化 Obsidian 记忆库（含 01-Profile/facts.md，不覆盖已有文件）
python scripts/install.py
```

自定义记忆库路径（可选）：

```bash
# 支持 --vault 参数或 $AGY_CORTEX_VAULT（旧版 $NIGHT_INDEX_VAULT / $AGY_MEMORY_VAULT 同样自动兼容）
python scripts/install.py --vault ~/Documents/AgyCortex
```

### 2. 从旧版 `night-index` / `agy-hippocampus` 无痛升级（零丢记忆）

已有的 `~/NightIndex` 或 `~/AgyMemory` 记忆库，以及 `$NIGHT_INDEX_*` / `$AGY_*` 环境变量**无需移动任何文件即可继续生效**。执行下面 3 条命令无痛替换旧插件（自动清理旧插件目录，绝不碰记忆库数据）：

```bash
git clone https://github.com/HewangLan0511/agy-cortex.git
cd agy-cortex
python scripts/install.py --cleanup-legacy
```

然后对照 [templates/GEMINI.tier0.example.md](./templates/GEMINI.tier0.example.md) 把你的全局 `~/.gemini/config/GEMINI.md` 更新为极简 **`[LOCK]` + `[CORE]` 动态五问**，新开会话即可立刻生效。

### 3. 卸载

```bash
python scripts/install.py --uninstall
```

> 卸载仅移除 `~/.gemini/config/plugins/agy-cortex`，**绝不删除**你的 Obsidian 记忆库数据。

---

## 推荐配合 Antigravity 定时自动化（写/审权限物理分离）

所有示例配置模板均位于 `templates/`：

1. **每日睡眠整理（每天 23:00）**
   > 激活 `agy-cortex` 技能：运行 `memory_tool.py inbox-dump`，将新出现的人物/外援/网址/本机路径/坑位通过 `fact-add` 记入 `01-Profile/facts.md`，按语义主题更新 `02-Projects/` 与 `03-Decisions/`（严禁修改 `00-Core.md`）；新习惯经 `candidate-record` 记入观察池；运行 `candidate-gc`、`build-radar --top 5`、写 `04-Daily/YYYY-MM-DD.md`，最后 `inbox-clear`、`commit`、`pack-backup`。
2. **任务 A · 每周记忆复盘（`templates/weekly-memory-review-sidecar.example.json`，周日 23:20）** — *仅持记忆库写权限，**不接触 `GEMINI.md`**。*
3. **任务 B · 每周规则体检（`templates/weekly-rule-audit-sidecar.example.json`，周日 23:40）** — ***100% 物理只读**：零 `write_file`、零 `edit_file`、零命令权限。*

---

## 目录结构与常用 CLI 速查

<details>
<summary><strong>Obsidian 记忆库目录结构</strong>（点击展开）</summary>

```text
~/AgyCortex/ (或 $AGY_CORTEX_VAULT / 兼容旧 ~/NightIndex 与 ~/AgyMemory)
├── 00-Core.md                         # 上锁核心底卡（≤ 800 字符，仅用户确认后修订）
├── 00-Radar.md                        # 自动生成的 Top-5 详情 + 其余活跃项目总目录
├── 01-Profile/
│   ├── facts.json                     # 唯一权威无损 JSON 原子事实账本（FTS5 最高权重，无 3 条上限）
│   ├── facts.md                       # 脚本自动渲染的只读视图（供 Obsidian / 肉眼查阅）
│   ├── preferences.md                 # 详细环境与开发习惯（默认 pinned 免衰减）
│   ├── core-candidates.json           # 底卡成长观察池权威账本
│   └── core-candidates.md             # 脚本自动渲染的可读观察本
├── 02-Projects/                       # 活跃项目档案（全正文进入 FTS5 索引）
├── 03-Decisions/
│   └── README.md                      # 跨项目决策与避坑备忘（默认 pinned 免衰减）
├── 04-Daily/                          # 每日整理日志与周证据摘要（全正文进入 FTS5 索引）
├── 98-Inbox/                          # Stop Hook 按会话分片捕获（含干净 URL）+ 运行态
│   ├── YYYY-MM-DD/<convId8>.jsonl
│   ├── runtime/
│   │   ├── <convId>.json
│   │   └── fts_index.sqlite           # 派生 FTS5 全文缓存（排除出 Git 与备份，随时可重建）
│   └── processed/
└── 99-Archive/                        # 经用户确认沉降的冷记忆（FTS5 可搜，唤醒 2 次自动复活）
```

</details>

<details>
<summary><strong>常用命令（<code>scripts/memory_tool.py</code>）</strong>（点击展开）</summary>

```bash
python scripts/memory_tool.py init                          # 初始化记忆库模板（含 facts.md）
python scripts/memory_tool.py search "实体或关键词"          # Pull-First FTS5 全正文 + 近 14 天 98-Inbox 联合检索（--no-inbox / --inbox-days N）
python scripts/memory_tool.py fts-build [--force]           # 手动同步/重建 SQLite FTS5 全文索引
python scripts/memory_tool.py fact-add "Gateway" "8317" --key gateway.port --scope dev --pin
python scripts/memory_tool.py fact-add "Gateway" "8443" --key gateway.port --scope dev --supersedes F001
python scripts/memory_tool.py fact-list [过滤词] [--history]  # 查看有效事实（加 --history 看全部历史版本）
python scripts/memory_tool.py fact-cues [--max-chars 600]     # 预览确定性 L1 脑内暗号目录
python scripts/memory_tool.py build-radar --top 5           # 重建 00-Radar.md（含书架总目录）并同步 FTS5
python scripts/memory_tool.py core-check                    # 校验 00-Core.md 800 字红线
python scripts/memory_tool.py candidate-list                # 查看观察中/待转正候选条款
python scripts/memory_tool.py candidate-record \
  --category engineering --scope global --action add \
  --rule "新建 Python 项目默认使用 uv" \
  --evidence "以后默认都用 uv" --session a1b2c3d4           # 记录或合并观察到的习惯
python scripts/memory_tool.py candidate-decide \
  --id engr-123456 --decision promote                       # promote / dismiss / snooze
python scripts/memory_tool.py candidate-gc                  # 清理超期单次观察与到期冷却
python scripts/memory_tool.py rank                          # 查看全库有效热度排行
python scripts/memory_tool.py touch "99-Archive/foo.md"     # 刷新热度（冷归档唤醒 2 次自动复活）
python scripts/memory_tool.py decay                         # 预览半衰期衰减候选（默认 dry-run）
python scripts/memory_tool.py inbox-dump                    # 查看待整理的 98-Inbox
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

Hook 状态机中的只读 SQLite 子代理/压缩点检测及分片 Fail-Open 隔离思路参考了 [SparkBubble/agy-soul](https://github.com/SparkBubble/agy-soul)。

本项目基于 [MIT License](./LICENSE) 开源。
