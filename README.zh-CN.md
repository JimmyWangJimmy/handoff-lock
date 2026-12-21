# 可组合的个人数字工作空间

[本机项目工作台](docs/DESK.zh.md) 可以登记已有项目和技能，记录下一步，在相关信息发生变化时提示复核。支持本机交互页面和只读快照。

[项目环境登记](docs/DESK.zh.md#多个助手共用环境记录)支持在安装前检查现有 Python 和 Node 环境，识别解释器断链、清单变化和多个候选环境。

**项目结束后，数据、技能和经验如何留给下一个项目？**

项目本身也是资产。一个项目可以引用另一个项目，审计和分析也能共享同一份资料，同时保留各自使用的版本。

[模型、架构、试点和使用说明](docs/WORKSPACE.zh.md) · [可执行示例](assetspace/example.py) · [年报目录适配器](examples/reports.py)

```sh
python3 -m assetspace demo --view demo.workspace.html
```

打开生成的页面，切换两次快照，查看同一份资料如何作为计算输入和历史证据。开发预览在本机运行。下面的文件交接工具依然可以独立使用。

---

# handoff.lock

[![Test](https://github.com/JimmyWangJimmy/handoff-lock/actions/workflows/test.yml/badge.svg)](https://github.com/JimmyWangJimmy/handoff-lock/actions/workflows/test.yml)

**换一个 AI 助手接着做，上次的结论还能用吗？**

一条命令检查上次任务依赖的文件。它会列出发生变化的输入、受影响的后续任务，以及仍可复用的工作。

[English](README.md) · [整体设计](docs/DESIGN.zh.md) · [设计哲学](docs/PHILOSOPHY.zh.md) · [实验](research/README.md) · [MIT](LICENSE)

## 先看一个真实可运行的例子

```sh
git clone https://github.com/JimmyWangJimmy/handoff-lock.git
cd handoff-lock
python3 handoff.py demo
```

演示在临时目录中把 CSV 里的 12 改为 21。文件名、长度都一样，但内容变了。

```text
STALE    analyze  changed sample.csv
OK       design
BLOCKED  publish  review analyze
```

分析需要复核，依赖它的发布任务先暂停，独立的设计任务可以继续。演示不会碰你的项目文件。

## 用到自己的项目

Python 3.9 及以上版本即可。把仓库里的 handoff.py 复制到工作目录，或者在克隆目录使用 `pipx install .` 安装命令。以下示例假设项目里有两个输入文件和一份已经写好的迁移指南。

```sh
python3 handoff.py pin review api/schema.json fixtures/sample.json
python3 handoff.py pin guide docs/migration.md --after review
python3 handoff.py check guide
python3 handoff.py check --json
```

第一次执行 pin 会在当前目录生成 handoff.lock。只记录明确列出的相对路径、文件摘要、任务名和依赖关系。换工具、搬到另一个工作目录后，把交接单和对应的文件一起带过去即可。

- **OK** 表示已声明的文件和依赖一致。它无法判断分析本身是否正确。
- **STALE** 表示输入发生变化、缺失、不可读，或上游的确认记录改变了。
- **BLOCKED** 表示依赖的任务还需要复核，应先处理上游。

复核后，使用完整输入列表加 `--replace` 更新指定任务。即使重新确认了上游，依赖旧版结论的下游仍需复核。检查命令不会自行重写交接单。

## 交给其他 Agent

将下方几句话放到自己维护的项目说明里，或在需要接手时发给助手。

> 继续工作前先在项目根目录运行 python3 handoff.py check --json。退出码为 1 时，按依赖顺序说明变动，重读相关文件。退出码为 2 时，先报告检查失败的原因。不能为了让检查通过就擅自覆盖上次的记录。

不扫描全盘，不上传内容，不要求共享聊天记录。只检查显式列出的文件，不会发现新加入但未登记的文件，也不提供版本恢复或访问控制。交接单包含路径和摘要，分享前请审查。只在可信工作区使用。

[设计草案](docs/DESIGN.zh.md) 描述了长期方向。[StillRef](research/README.md) 保存了最初的研究原型。二者讨论的存储迁移、分类与授权机制不属于当前命令行工具。
