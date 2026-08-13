# Research Intelligence v1.8

# Research Intelligence MVP v0.1

这是第一版可运行原型：输入科研课题后，实时调用 PubMed 与 OpenAlex 的公开数据，生成热度、创新性、应用价值、可行性、发表潜力、竞争强度、相关机构/作者和最近文献。

## Mac 最简单启动方法

1. 解压文件夹。
2. 双击 `Start Research Intelligence.command`。
3. 第一次会自动创建 Python 环境并安装依赖；随后浏览器自动打开 `http://127.0.0.1:8765`。
4. 在网页输入课题，点击 `Analyze`。

如果 macOS 阻止打开 `.command`，右键文件 → Open 即可。之后通常可直接双击。

## 当前版本的边界

- “Who may be working nearby” 只是根据公开论文、作者、机构和时间趋势推断的活动信号，不代表知道任何实验室未公开工作。
- 评分是透明启发式算法，不是模型保证。
- 第一版尚未接入 NIH RePORTER、bioRxiv、ClinicalTrials.gov、专利、会议摘要、个人 CV/ORCID、成本/时间模型和真正的 reviewer network。
- PubMed 数据通过 NCBI E-utilities 获取；OpenAlex 通过其 REST API 获取。若未来 OpenAlex 对你的访问层级要求 API key，可设置环境变量 `OPENALEX_API_KEY` 后启动。

## 开发结构

- `app.py`：FastAPI 后端、PubMed/OpenAlex 查询、评分算法
- `static/index.html`：完整网页 UI
- `requirements.txt`：依赖
- `Start Research Intelligence.command`：Mac 一键启动

## 推荐的 v0.2

下一版优先加入：NIH active grants、bioRxiv preprints、真实 Scooping Risk、直接/相邻竞争实验室分类，以及每个评分的 Evidence Drawer。

## v0.2 升级
- 更严格的课题 query decomposition，区分 strict 与 broad literature landscape。
- 接入 NIH RePORTER active grant 信号。
- 接入 bioRxiv / medRxiv 近期 preprint 信号。
- 新增 Scooping Risk 与 Competition Window。
- Publication Potential 改为 publication tier/ceiling 的决策信号，而不是“保证能发多少 IF”。
- Related Labs 的 activity 仍只基于公开数据，不代表知道任何未发表研究。


## v0.3 新增
- Abstract → Publication Impact Predictor
- 估计宽泛 IF 区间（实验性）
- P(IF>10/20/30)
- 机制深度、in vivo、人类证据、技术广度、转化价值、验证深度等可解释评分
- Publication ceiling limiters
- What raises the ceiling

注意：IF 预测是决策支持估计，不是期刊录用或影响因子的保证。


## v0.3.2 修复
- 左侧新增清晰可见的「📝 Abstract Impact」入口
- Abstract Impact 页面固定显示在主界面中
- 点击左侧入口会平滑滚动到预测模块
- 保留 Abstract → IF band / P(IF>10/20/30) / ceiling limiters / uplift 分析

## v0.3.2 关键修复
- 修复旧版后台占用 8765 导致“下载新版却看到旧网页”的问题。
- 启动器现在自动选择空闲端口。
- 页面左上角明确显示 v0.3.2。
- 左侧固定显示 📝 Abstract Impact。
- 首页增加 “Jump to Abstract Impact” 快捷按钮。

## v0.4 核心升级：Abstract Impact Predictor
第一层不再以 mouse/patient/rescue 等实验关键词作为主要评分依据，而是先评价科学 idea 本身：
- Hotness（热度）
- Timeliness（时机）
- Importance（重要性）
- Breakthrough Potential（突破性）
- Novelty（创新性）
- Originality（原创性）

第二层独立评价 Evidence Maturity：
- Mechanistic depth
- Causal evidence
- Evidence breadth
- Validation depth
- Generality
- In vivo evidence
- Human relevance
- Translational value
- Story completeness

系统现在区分：
- Conceptual Ceiling
- Current Evidence Ceiling
- Publication Ceiling

注意：当前 v0.4 仍是实验性启发式模型；下一阶段将加入 Historical Comparable Papers 与 blind calibration。

## v0.5 Scientific Ecosystem Advantage
新增：
- Blind Scientific Score：只看 Abstract / scientific content，不看作者身份。
- Real-world Publication Potential：在科学内容基础上，单独考虑科研生态优势。
- Authority Lift：显示 PI/lab/collaborator context 对“实现发表潜力”的有限调整。
- Scientific Ecosystem Advantage：
  - PI field authority
  - Lab track record
  - Senior collaborator support
  - Institutional/platform advantage
  - Network position

重要：v0.5 不会因为输入一个著名 PI 名字就自动高分，也不会推断私人 reviewer/editor 关系。
目前生态评分是保守 prototype；下一版应通过 OpenAlex + NIH RePORTER 对 PI 的 topic-specific authority、近年发表、基金和合作网络做公开数据验证。

## v0.6 Project Design Impact + Lab Context
课题设计模块新增：
- Project Impact Potential
- Blind Project Impact（不考虑 PI/实验室）
- Lab / Ecosystem Advantage
- Lab / Authority Lift
- Project Impact Drivers:
  - Hotness
  - Timeliness
  - Importance
  - Breakthrough Potential
  - Novelty
  - Originality
- PI / Institution / Key collaborators 输入框

原则：实验室因素影响项目执行、可见度和发表潜力的实现概率，但不改变项目本身的科学质量。
v0.6 的实验室分数仍为保守 prototype；后续需用 OpenAlex/NIH RePORTER 自动验证 topic-specific PI authority、lab track record、active grants 和 collaboration network。

## v0.7 Smart PI / Lab Recognition
新增智能识别：
- 输入 PI 名字后，用 OpenAlex 自动解析 researcher identity。
- 自动返回机构、ORCID（如有）、works count、citation count、h-index。
- 根据当前课题计算 topic relevance 与 topic-specific authority。
- 自动填充机构字段。
- 可从课题本身自动发现相关 senior authors / potential PIs。
- Project Impact 与 Abstract Impact 都可使用已解析的 PI 公共数据。
- Scientific Ecosystem Advantage 在 PI 解析成功时改用公开数据驱动，而不是单纯依赖手填名字。

限制：
- 当前以 OpenAlex public metadata 为主要身份/影响力来源。
- Last author 仅作为 senior-author/PI proxy，不代表一定是实验室负责人。
- 不推断私人 reviewer/editor 关系。

## v0.8 Evidence-based PI Authority
PI/实验室老板的“权威度”不再只根据名字或是否有输入，而是依据公开学术指标综合评估：
- Citation strength
- h-index strength
- Publication productivity
- Citation efficiency (citations per paper)
- Topic relevance
- Topic-specific authority

权威等级：
- Field-defining / elite
- Highly authoritative
- Established authority
- Moderate authority
- Emerging / limited authority

原则：
1. 总 citation 高但与当前课题无关，不应获得很高 topic authority。
2. h-index 高但主要来自其他领域，也会被 topic relevance 降权。
3. 年轻 PI 可通过较高 citation efficiency 和 topic relevance 得到合理评价，避免单纯按职业年限/总论文数压低。
4. PI authority 只进入 Scientific Ecosystem / Authority Lift，不改变 Blind Scientific Score。
5. 不推断私人编辑、审稿人关系。

## v0.9 Researcher Intelligence Engine
重点修复 researcher identity resolution：

PI 身份不再采用 OpenAlex 第一个结果，而是综合：
- Name similarity
- Institution match
- Topic relevance
- ORCID presence
- Publication record
- Recent-work fingerprint

输出：
- Identity confidence
- Ambiguity detection
- Top candidate list
- Publication fingerprint
- Manual candidate selection when ambiguous

Related PI 排名改为：
- 50% Direct topic similarity
- 25% Recent activity
- 15% Number of relevant works
- 10% Authority signal

高 citation / 名人效应不能压过 topic relevance。

注意：
- Last author 仅作 senior-author/PI proxy。
- 不推断私人 reviewer/editor 关系。
- 如果身份置信度不足，系统不会自动认定某个候选人。

## v1.0 PI Intelligence Card
PI 一栏现在重点显示老板的科研画像，而不仅是身份：

- Research Directions：根据近期论文概念自动归纳主要研究方向
- Total citations
- h-index
- Indexed works
- Citations per work
- Topic relevance
- Topic-specific authority
- Citation strength
- h-index strength
- Publication productivity
- Citation efficiency
- Recent relevant activity
- Representative recent publications / publication fingerprint
- Authority class

PI authority 的设计原则：
- 高总引用但与课题无关 → topic-specific authority 会下降
- 年轻 PI 总引用较低，但 citation efficiency / topic relevance 高 → 可以获得合理评价
- Lab/PI factor 影响 Real-world Publication Potential，不改变 Blind Scientific Score

## v1.1 Project Composer Layout
首页课题输入区重新排版：
- 第一行：Research question / project idea 独立占主要整行，Analyze 位于右侧。
- 第二行：PI、Institution、Key collaborators。
- PI 操作按钮集中到第二行右侧。
- PI resolution / candidates / related PI 结果显示在输入区下方。
- 增加 responsive layout，小屏幕自动改为单列。

## v1.2 Branding
首页主标题由 “Should you do this project?” 改为 “Let Your Research Take Off”。

## v1.3 Cross-source PI Verification
修复 PI identity resolution 的关键问题：
- Verify PI 前端现在真正把 Institution 发送给后端。
- Institution 从弱提示升级为强身份约束。
- 支持 substring institution matching，例如 Heidelberg → Heidelberg University / University Hospital Heidelberg。
- 新增 PubMed 独立交叉验证：Name + Affiliation + Topic。
- OpenAlex 与 PubMed 合并得到 Cross-source confidence。
- >=88 才自动 Verified；78–87 只显示 Likely match；更低显示 Ambiguous。
- Institution 明显不匹配时禁止自动确认。
- UI 默认只显示 Primary Institution，不再把历史 affiliation 全部堆在一起。

## v1.4 Impact Prediction Engine + bug fix
- 修复 PI/lab context 未传入 analyze_live 导致的 undefined/status 报错。
- 修复 project_ecosystem、project impact 字段缺失。
- 前端增加安全 fallback，单个数据源失败不再让整页崩溃。
- 新增 Publication Ceiling、Journal Tier Probability、Prediction Confidence、Input Specificity。
- 短关键词课题不再冒充高置信精确 IF 预测；输入越具体，置信度越高。

## v1.5 Stronger PI/Lab Factor + Interpretation
- PI/Lab authority lift strengthened in real-world publication potential.
- Blind Scientific/Project Impact remains independent of author identity.
- Added full result interpretation:
  - Why this score?
  - PI/Lab factor analysis
  - Main strengths
  - Main weaknesses
  - Key risks
  - What would raise the publication ceiling?
- PI/lab factor affects execution and publication realization, but does not redefine scientific quality.

## v1.6 Top-Journal Probability
新增：
- Top-journal probability：默认以 IF >40-equivalent tier 作为顶刊概率信号。
- Nature-scale probability：IF >50-equivalent tier。
- 当前 IF 分层概率：<10、10–20、20–30、30–40、40–50、>50。
- 概率模型综合 Blind Scientific Potential、Real-world Potential、PI/Lab Ecosystem、competition、scooping risk 和 prediction confidence。
- PI/Lab factor 对现实发表概率有实质影响，但不能替代科学质量。
- 所有概率明确标注为 heuristic decision-support estimate，不冒充真实期刊 acceptance rate。

## v1.7 Visual Refresh
- 深色 research-tech 渐变背景
- subtle scientific grid
- floating ambient glow
- glassmorphism cards
- sidebar blur / translucent treatment
- input focus glow
- hover micro-interactions
- 保持原有数据与功能逻辑不变

## v1.8 Aurora Research-Tech UI
进一步按认可的视觉方向升级：
- 背景从近黑色改为明显的 navy → blue → indigo → purple 深色科技渐变。
- Cyan / violet / magenta aurora glow。
- subtle constellation / particle field。
- 中部动态 neon wave ribbon。
- 标题 “Take Off” 使用 cyan→purple→magenta 渐变。
- CTA 改成 cyan-blue-purple gradient。
- cards / inputs / sidebar 改成更亮的 glassmorphism。
- score bars 改为多色 neon gradient。
- 原有功能与分析逻辑不变。
