# 课堂手记 · seu-study

输入课程名和教师姓名，直接从东南大学云课堂获取本人获准保存的回放音轨、字幕和可导出课件，再整理成能检索、回听和自学的课程笔记。也支持导入自己的文件。

**作者　罗丽（东南大学）**　·　[MIT 许可证](LICENSE)　·　个人开发，未经校方背书

**[下载离线演示](https://github.com/zongmoseu/seu-study-skill/releases/latest/download/seu-study-demo.html)**　·　[给 Codex 的操作指南](SKILL.md)　·　[单节测试](单节测试说明.md)　·　[本地验收](LOCAL_TEST.md)

## Windows 快速开始

安装 64 位 Python 3.12 或 3.11 和 Git，解压项目到可写目录。校内直接使用，校外先连接[学校官方 aTrust](https://vpn.seu.edu.cn)。双击 `start.cmd`，输入课程和教师，按提示在学校网页完成认证并选择一节课。启动器会选择兼容的 Python、创建环境并安装依赖，无需手动激活。详情见 [Windows 安装与排障](WINDOWS.md)。

在 PowerShell 或 CMD 中可先检查网络，再查询当前学期。诊断不读取学校登录态。结果只说明入口连通性，课程、字幕、媒体与 PDF 权限分别以接口返回为准。

~~~powershell
.\start.cmd --doctor
.\start.cmd "课程全名" "教师姓名" --list
~~~

连接中断时重跑原命令。普通下载会尝试续传具有强 ETag 且支持分段的回放。用 `--root "课程目录"` 可把单节或整学期资料放到独立短路径，首次获取会记录目录用途。单节目录只允许续传同一课次，学期目录即使只有一节也须单独使用。

## 直接从东大云课堂获取课程

准备 Python 3.11 或 3.12、Git 和能访问学校平台的网络。克隆仓库后运行以下命令，将课程和教师换成平台上的全名。Windows 可用 `py -3.12` 代替 `python3`。

~~~bash
git clone https://github.com/zongmoseu/seu-study-skill.git seu-study
cd seu-study
python3 start.py "课程全名" "教师姓名" --list
~~~

首次启动会准备环境。需要认证时，仅在弹出的学校官方页面亲自登录。`--list` 只列出当前学期的课次。课次出现在目录时，回放可能还无法播放。程序会把空回放记为 ReplayUnavailable，重新运行整学期命令时会重试。确认教学班后，选择以下一种方式。

| 想做什么 | 从仓库根目录运行 |
| --- | --- |
| 选择一节课 | `python3 start.py "课程全名" "教师姓名"` |
| 获取整学期已发布课次 | `python3 start.py "课程全名" "教师姓名" --semester` |
| 指定学期或同名教学班 | 在命令后加 `--term "学期名称"` 或 `--class-id 教学班编号` |

整学期模式按课程、教师、学期和教学班分目录保存到 `data/`，重复运行跳过已处理的课次。获取后打开 `overview.html`，再让 Codex 按 [SKILL.md](SKILL.md) 整理讲义和教材。无需事先手动下载回放。平台限制课件导出时只能取得允许的资料。

**磁盘空间较少时**　可加 `--stream-audio`。该模式通过分段请求读取支持 HTTP Range 的授权 MP4，只保存提取的音频、可用字幕和允许导出的 PDF，跳过录屏匹配。它节省临时磁盘空间，仍可能传输完整视频数据。转写模型需要另备空间。

**macOS 多网卡连接**　如果已接入校园网而云课堂连接失败，可在命令末尾加 `--campus-interface en0`。用 `networksetup -listallhardwareports` 核实 Wi-Fi 网卡名。该参数仅为本次命令中的学校 HTTPS 请求指定网卡和该网卡的 DNS，不修改系统网络设置。默认使用系统网络。可用 `python3 start.py --doctor --campus-interface en0` 依次检查指定网卡的 DNS、Python 和浏览器连接。

## 离线演示

下载演示 HTML，用浏览器打开。搜索“卷积”，展开第二讲的转写，点击时间回听。再看“考试原话”和“AI 考点预测”如何区分。演示含两节自编短课、合成语音以及按讲稿准备的字幕和笔记，无需登录或安装软件。

## 一道题怎么讲清楚

第二讲中，输入 [2, 4] 与卷积核 [1/2, 1/2] 做完整线性卷积。把下标之和相同的乘积相加，得到 [1, 3, 2]。右下角 4 × 1/2 单独贡献最后一项。打开演示的“例题册”，可以对照配图回听第 6.21 秒的讲解，再试试权重不相等的变式。

![自编例题的卷积配对图，相同颜色表示乘积属于同一输出项](示例课程/lessons/第02讲/conv-grid.png)

## 能得到什么

| 学习任务 | 生成的成果 |
| --- | --- |
| 对照图文听讲 | [逐页讲义](示例课程/逐页讲义.md)，按课次、时间和可用页码定位 |
| 找老师多讲的内容 | [口头补充](示例课程/口头补充.md)，附连续转写与回听位置 |
| 从头自学 | [自学教材](示例课程/自学教材.md)，按先修关系组织，包含定义、推导、例子与易错点 |
| 跨课检索和提问 | 阅读器全文检索和[复习问答](示例课程/复习问答.md)，可追溯到多个片段 |
| 练习解题 | [例题册](示例课程/例题册.md)，保留原题、配图、步骤、理由和 AI 变式 |
| 核实考试要求 | [考试原话](示例课程/考试原话.md)、[AI 考点预测](示例课程/AI考点预测.md)和[待核对清单](示例课程/待核对.md)分开呈现 |

`overview.html` 是学期入口，`index.html` 是本地阅读器。`pack` 生成内嵌音频、图片和可用 PDF 的独立阅读版，适合短课。整学期优先使用目录版，避免大文件占用过多内存。GitHub 文件页只显示 HTML 源码，需下载后在本机打开。

## 从东大云课堂的录音转写找考点

只告诉 Codex 课程名时，它会先问想查哪位老师，还是汇总这门课所有老师的提示。已经指定范围就直接查。所有老师的结果按班级标明出处，分别列共同考点和不同要求。可用 `python3 start.py "课程全名" --teachers` 先看当前学期这门课的教师与教学班，命令只查目录。

有了本地录音转写就能查。用仓库自编示例试跑，或把 `示例课程` 换成一个教学班的手记目录。

~~~bash
python3 scripts/study.py --root 示例课程 exam-clues
~~~

打开该目录的 `考点线索.html`，按课次和提示类型筛选，点击时间听原声。自编示例能查到 3 处，第二讲 00:26 能听出“不考”的是证明。只查录音转写，不重复统计课件和整理笔记。加 `--term "卷子" --term "换个条件"` 可补查老师的口头用语。

[考点整理指南](考点整理.md)讲解整学期检索、跨字幕断句、核实转折与否定、按班级区分考核范围，以及怎样用大纲和历年题安排练习。生成的线索与音频仅供本地核对。

### 找考点会交付什么

| 已提供的材料 | 本次成果 |
| --- | --- |
| 有可定位的录音转写 | `考试原话与录音定位.html` 按课次列出考试相关摘句、时间、回听按钮与核对状态。自动命中单列，保留范围限制和缺课说明。 |
| 同时提供本课课件和历年真题 | 加做 `考点复习文档.html`。按题对照课件、真题与可核对的老师原话，展开看步骤、易错点和自测答案。 |

对 Codex 说“帮我找本班的考点，我已给你课件和真题，请把题图、解法和回听位置放在一起”。已有附件和指定目录可复用，不需要重新上传。缺一类材料就先交原话页。只要原话时加 `--quotes-only`，不会打开任何自备课件、试卷或复习编排。

~~~bash
python3 scripts/study.py --root 示例课程 exam-clues --slides 示例课程/考点演示/模拟课件.md --papers 示例课程/考点演示/模拟试题.md
~~~

单独运行命令先得到按共同词语配对的本地速查版。Codex 按 [SKILL.md](SKILL.md) 逐条核实录音、编写题解，再用相同命令生成复习版。参见[模拟核对和编排](示例课程/考点演示)与[完整试跑说明](考点整理.md)。脚本自身不调用外部模型。日常用 `考点线索.html` 调查前后文，复习用上面两份材料。网页支持离线筛选和打印。编排后点“闭卷自测”可以隐藏课堂提示和答案，只打印当前筛选出的题目及变式。题目要求画图时，可将自绘解题图放在解法里。点击配图可以放大，闭卷模式仅保留原题图片。保留课程目录结构才能回听。

## 用示例试跑

准备 Python 3.11 或 3.12 和 Git。以下命令从项目根目录运行。只读示例、检索和重建已整理的资料不需要第三方 Python 包。

~~~bash
python3 scripts/study.py --root 示例课程 search "卷积" --limit 0
python3 scripts/study.py --root 示例课程 pack
~~~

默认匹配完整词组，搜索范围包含转写、课件文字和整理内容。加 `--fuzzy` 可补充包含相同字对的片段。默认显示六段，`--limit 0` 显示全部。关键词命中和考试范围需要分别判断。

## 配合 Codex

直接在项目中告诉 Codex

> 请读 SKILL.md，把我提供的本地录音、字幕和课件整理成六项复习资料。先处理一节，用当前 Codex 整理，生成总览并抽查回听。没有证据的内容请标为待核对。

也可以把仓库克隆到个人[技能目录](https://developers.openai.com/codex/skills/)，之后在其他工作区用 `$seu-study` 调用。把真实资料放在学习工作区的 `data/` 下，和技能安装目录分开。

~~~bash
git clone https://github.com/zongmoseu/seu-study-skill.git "$HOME/.agents/skills/seu-study"
~~~

**脚本负责采集、转写、定位、核验和导出。** 讲解、例题、问答和章节编排需要 Codex 或人工阅读材料后提供。单独执行 `ingest` 或 `fetch` 会先生成可检索的转写和待整理片段。仅运行脚本不会自动获得一套写好的教材。

## 导入自己的文件

有录音和时间字幕时安装本地依赖即可。Windows 将下文的 `python3` 换为 `py -3.12`，将 `.venv/bin/python` 换为 `.venv\Scripts\python.exe`。

~~~bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-local.txt
.venv/bin/python scripts/study.py --root data/demo ingest "演示课" "模拟教师" 第01讲 --audio 示例课程/lessons/第01讲/audio.m4a --subtitles 示例课程/lessons/第01讲/segments.json --slides 示例课程/lessons/第01讲/slides.pdf --timing 示例课程/lessons/第01讲/timing.json
~~~

- `--audio` 可传录音或含音轨的视频。`--subtitles` 支持 SRT、VTT、[转写 JSON](示例课程/lessons/第01讲/segments.json)。`--slides` 支持 PDF。没有字幕或需匹配同步录屏时请用完整版依赖。
- `--screen` 接收与录音同步开始、允许处理的课件录屏。画面匹配约每 2 秒一次。无 PDF 时可从自行提供的录屏提取关键帧。仅靠文字推测的页码需要校对。
- 已核实的翻页时间可存入课次目录 `timing.json`，例如 `[[0,1],[15.02,2]]`，每项为起始秒数和从 1 开始的页码。允许回翻，未知页码用 `null`。然后执行 `.venv/bin/python scripts/study.py --root data/demo realign 第01讲`。修改转写、时间或原图后，来源变化的笔记会标记为待重新整理。

## 高级用法 · 指定云课堂输出目录

初次测试可直接运行 `python3 start.py`，按提示输入课程和教师。它会准备独立环境、打开必要的登录页面，让你选一节课。详见[单节测试说明](单节测试说明.md)。

手动接入或需本地语音识别、录屏匹配时，在前面的虚拟环境中执行以下命令。请将演示名称替换为真实的课程全名与教师姓名。

~~~bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/study.py --root data/my-term fetch "课程全名" "教师姓名" --login --list
~~~

确认学期、教学班和权限后，去掉 `--list` 获取已发布的全部课次。登录有效时可省略 `--login`。`--date YYYY-MM-DD` 只取指定日期，`--term` 指定学期，`--class-id` 区分同名教学班。重新运行会跳过已完成课次。

学期下载开始前会先把待获取课次记入 `failures.json`。断网或认证失效时命令以非零状态退出。恢复后用 `fetch --retry` 重试清单中的课次，包括尚未开始的 `NotStarted`。如需包含新发布的课次，或接续旧版中断的任务，请重跑原命令并省略 `--retry`。若屏幕流返回 401 或 403，课次会标记为 `MediaDenied`。确认授权后重跑可复用已有音频。

校园功能依赖学校网络、本人账号权限和平台接口。没有可用字幕时会用 faster-whisper 在本机转写，首次需下载模型，可用 `--model` 指向本地模型目录。转写可能误识别公式、数字和否定词。平台未授权导出课件时，工具只使用可获取的时间定位，不会复刻受限课件。可补充本人获准使用的独立资料。

## 保存整理结果

旧笔记中仅凭平台时间标记判定的口头补充会在重建时列入《待核对》，仍可检索，原笔记文件保持不变。新增口头补充需有可靠课件对照。

1. 查看课程目录中的 `prompt.txt`、`schema.json` 和 `index.json`。按 [SKILL.md](SKILL.md) 整理每个片段。单段可使用 `analyze --id 片段编号 --answer 答案.json`，答案为 schema 对应对象。
2. 批量时将每份草稿放入 `drafts/片段编号.json`，内容格式与[示例笔记](示例课程/notes/第01讲-001.json)一致。`source` 使用当前索引中的片段标记，`answer` 保存整理内容。`analyze --drafts` 在整批内容校验通过后写入 `notes/`。导入后移走已处理草稿，避免覆盖后续人工修订。
3. 补充[章节大纲](示例课程/syllabus.json)和[问答依据](示例课程/questions.json)，再执行 `build`。核验只确认引文出现在同一条转写内，无法证明识别准确、说话者身份或结论正确。重要信息仍需回听。若一条字幕过长，可在回听核实后给对应引文或问答来源增加 `cueTime` 秒数。未指定时从该条字幕开头播放。

~~~bash
.venv/bin/python scripts/study.py --root data/demo analyze --drafts
.venv/bin/python scripts/study.py --root data/demo build
~~~

## 隐私与许可

- 课程材料、转写、生成文档、独立阅读版和单节压缩包都可能包含个人或课程信息。请保存在本地 `data/`，不要上传到 GitHub 或发到 Issue。学校会话保存在用户目录的 `.seu-study/cookies.json`，只在学校官方页面认证。
- 本地整理脚本默认不调用外部生成模型。Codex 会按你使用的产品和数据设置处理提交给它的内容。若要求全程离线，请使用本地文件、预装模型及人工整理。使用校园接口、安装依赖或下载模型需要联网。
- 可选的 `analyze --endpoint` 会向指定的兼容服务发送课件图片、转写、片段信息和大纲所需标题。仅在获得许可且明确选择服务后使用。通过环境变量 `STUDY_MODEL` 和可选的 `STUDY_API_KEY` 配置，不要把密钥写进命令、代码或文档。
- 本项目原创代码与说明按 [MIT](LICENSE) 发布。课程内容的使用权限由各自权利人决定。第三方依赖保留各自许可证，包括 [SEUdaily](https://github.com/miunerofrade/SEUdaily)、[faster-whisper](https://github.com/SYSTRAN/faster-whisper) 和 [pypdfium2](https://github.com/pypdfium2-team/pypdfium2)。演示语音用 [Piper huayan medium](https://huggingface.co/rhasspy/piper-voices/blob/main/zh/zh_CN/huayan/medium/MODEL_CARD) 合成，未附模型或训练数据。

欢迎用自编或公开许可的最小示例复现问题。提交前请参照[本地验收步骤](LOCAL_TEST.md)运行测试。
