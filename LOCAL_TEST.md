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

## 真实单节验收

1. 确认该课程允许访问、保存和处理。运行 `python3 start.py`，在学校认证页面让用户本人登录。确认平台当前学期、课程全名和教师，多个教学班无法区分时让用户选择。优先选择一节音轨、字幕和课件齐全的课。
2. 根据终端显示的 `index.html` 找到课程目录。检查录音时长、课件页数、字幕、翻页依据和缺页情况。抽查开头、中间、末尾的时间按钮及对应音频。学生发言、否定词、数字和公式需特别核实。
3. 按 SKILL.md 用当前 Codex 完成六项整理。检查例题图和步骤、口头补充的对照依据、教师原话与 AI 推测的分离。没有明确考试信息或课内例题时如实注明。
4. 选取实际讲过的概念检索并回答一个问题，附课次、页码或画面、时间段与连续转写。不能从单课检索推出整学期覆盖率。
5. 执行 build，交付本地总览、阅读器、文档、时长、对齐情况及待核对项。若获取失败，说明具体阶段并继续处理已有材料。整学期处理另需对照已发布课次、已整理片段、大纲和 `failures.json`。

真实资料、登录态、录播链接和含个人信息的日志都只保存在本机。提交改进时逐项检查暂存内容，只选择通用源代码、说明和人工构造的测试数据。
