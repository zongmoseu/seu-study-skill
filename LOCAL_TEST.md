# 本地验收

先读 [README](README.md)、[SKILL.md](SKILL.md) 和[单节测试说明](单节测试说明.md)。先用自编材料验证安装，再根据用户授权测试一节真实课程。示例通过只能证明离线流程正常。

## 离线检查

从项目目录执行。完整版单元测试使用已安装的依赖和模拟校园接口，不访问校园账号。浏览器测试另需本地支持 AAC 的 Chrome，可把 `--channel chrome` 换成可用的兼容浏览器通道。Windows 的解释器路径见 README。

~~~bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -S scripts/study.py --root 示例课程 pack
.venv/bin/python -S scripts/study.py --root 示例课程 search "卷积" --limit 0
.venv/bin/python tests/browser_smoke.py --channel chrome
~~~

- 示例应有 2 讲、4 个已整理片段、3 个“卷积”命中、2 道例题、2 道问答和 3 条考试引文。演示字幕来自讲稿，无法据此评估语音识别准确率。
- 将独立阅读版单独移到空目录，断网后在宽屏和窄屏上打开。测试检索、选课次、七个视图、课件图片、问答回跳和两节课的音频切换。`tests/browser_smoke.py` 自动做这些检查。
- 参照 README 的 ingest 命令导入第一讲。已知翻页点为 15.02 秒，带 `--timing` 时应分为两段。重新导入时使用新的目录或课次编号。未经 AI 或人整理的课程应显示未整理。

### 验证考点线索

只说课程名请 Codex 找考点，应先询问指定教师或所有老师。指定一位教师后不扩大检索，选择所有老师后应按教学班去重，并单列不同考核要求。启动器的 `--teachers` 只查询教师和教学班，不请求课次或媒体。

用 Python 3.11 或 3.12 执行 `python3 scripts/study.py --root 示例课程 exam-clues`。打开 `示例课程/考点线索.html`，应有两节课、三处命中。查“不考”应只见第二讲一处。点击“听命中行”核对 26.86 秒，再点“从前文听”核对开头。清空筛选，切换到第一讲验证音轨也跟着切换。原有笔记和考试原话应保持不变。

在临时副本中移走一节录音再运行，确认保留转写和缺音轨提示。新生成的 HTML 和 JSON 含转写行，须排除在公开提交之外。

### 验收两份考点成果

按[考点整理指南](考点整理.md)在临时副本中试跑两节模拟课。

- 缺少课件、缺少真题、两类都缺、两个参数指向同一个文件，以及只给平台采集的课件时，只更新原话页。已有复习文档保留并标明未更新。加 `--quotes-only` 时不读用户材料或复习编排。
- 复制两份模拟 JSON 并指定模拟课件和模拟试题。应得到 3 组练习，能从“课堂依据”跳回原话，能回听到 26.86 秒，展开能看到末项为 1 的变式答案。人工篡改引文或课件摘句后，失效的对应关系不能继续生成新复习版。
- 在宽屏和手机宽度下验证搜索、清除、离线回听、目录和折叠答案。普通打印预览仍显示时间。“闭卷自测”只留题目和变式，退出后答案仍保持折叠。将每道题图和所选 PDF 页与原件逐一对照，留意同一文件内的多张图。
- 自动测试运行 `python3 -m unittest discover -s tests -p "test_exam*.py" -v`。可选插图测试需安装 `requirements-local.txt`。浏览器测试见 `tests/browser_smoke.py`，需 Playwright 与支持 AAC 的浏览器。

## Windows 回归

在 PowerShell 或 CMD 中执行。首次诊断会准备环境且访问学校公开入口。断网测试时可直接使用准备好的虚拟环境运行以下其余命令。

~~~powershell
.\start.cmd --doctor
.\.sample-venv\Scripts\python.exe -m pip check
.\.sample-venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
.\.sample-venv\Scripts\python.exe -X utf8=0 -m unittest discover -s tests -v
.\.sample-venv\Scripts\python.exe -X utf8 tests\browser_smoke.py --channel msedge
~~~

- 在中文与空格路径下试双击及两个终端入口，检查 `--help` 不安装环境，带参数时不会因 pause 挂住脚本。多版本并存时检查 `.sample-venv\Scripts\python.exe --version`。
- 仅有平台翻页标记时，逐页讲义、口头补充、总览和阅读器都应注明定位局限。检查未授权课件不会生成 PDF 链接或截帧。
- 模拟测试包括服务状态、DNS 故障、证书错误、会话过期、断线、分段校验、文件占用和目录联接。真实测试另记操作系统、是否校外、浏览器与 HTTP 各自结果。未经允许不要主动断开 VPN 复现故障。
- 真实采集前使用 `--list`，记录可用课次数及选择理由。记录课件导出是否获准。不要把诊断通过写成课程获取成功，也不要把 Windows 上模拟的 macOS 路由测试写成真机验收。

## 真实单节验收

1. 确认该课程允许访问、保存和处理。运行 `python3 start.py`，在学校认证页面让用户本人登录。确认平台当前学期、课程全名和教师，多个教学班无法区分时让用户选择。优先选择一节音轨、字幕和课件齐全的课。
2. 根据终端显示的 `index.html` 找到课程目录。检查录音时长、课件页数、字幕、翻页依据和缺页情况。抽查开头、中间、末尾的时间按钮及对应音频。学生发言、否定词、数字和公式需特别核实。
3. 按 SKILL.md 用当前 Codex 完成六项整理。检查例题图和步骤、口头补充的对照依据、教师原话与 AI 推测的分离。没有明确考试信息或课内例题时如实注明。
4. 选取实际讲过的概念检索并回答一个问题，附课次、页码或画面、时间段与连续转写。不能从单课检索推出整学期覆盖率。
5. 执行 build，交付本地总览、阅读器、文档、时长、对齐情况及待核对项。若获取失败，说明具体阶段并继续处理已有材料。整学期处理另需对照已发布课次、已整理片段、大纲和 `failures.json`。

真实资料、登录态、录播链接和含个人信息的日志都只保存在本机。提交改进时逐项检查暂存内容，只选择通用源代码、说明和人工构造的测试数据。
