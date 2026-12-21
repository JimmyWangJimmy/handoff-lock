# 本机工作台

上次研究停在了哪一步？关联了哪些技能？再打开时，这些依据还和当时一样吗？

工作台在已有工作区里登记项目候选、技能入口和手动写下的工作记录。它基于显式清单运行，不扫描整个主目录。年报目录等领域适配器继续使用同一套版本与快照接口。

## 运行一个小例子

从仓库根目录运行。下面只会新建 .assetspace 和一个示例目录。如果已有同名工作区，给两个命令入口传入同样的 `--root` 并使用新的目录。

```sh
python3 -m assetspace init
mkdir -p .assetspace/fixture/skills/inspect .assetspace/fixture/study
printf '%s\n' 'Check the data source.' > .assetspace/fixture/skills/inspect/SKILL.md
cat > .assetspace/desk.json <<'JSON'
{
  "projects": [
    {"path": ".assetspace/fixture/study", "group": "研究"}
  ],
  "skill_roots": {"demo": ".assetspace/fixture/skills"},
  "exclude": []
}
JSON
python3 -m assetspace.desk refresh .assetspace/desk.json
python3 -m assetspace.desk render
python3 -m assetspace.desk serve
```

服务会在默认浏览器中打开。选中项目，写下进度和下一步，选择相关技能，保存。查看记忆页，从工作记录跳回项目。使用 Control-C 停止服务。只读文件位于工作区的 desk.html。

为了测试变化，先修改刚才创建的示例技能，再执行一次 refresh 和 render。新快照有一个新的技能版本，旧记录保留原引用并提示复核。连续两次扫描相同输入不会重复生成版本。记录也支持 CLI 写入，便于受信任的本机工具集成。

```sh
python3 -m assetspace.desk list
python3 -m assetspace.desk remember .assetspace/note.json
python3 -m assetspace.desk render
```

note.json 包含 `project`、`claim`，以及可选的 `next`、`state`、`skills` 和 `evidence`。项目和技能使用 list 返回的逻辑 ID，证据使用精确版本，例如 `summary@1`。请勿把口令、密钥或无权处理的信息写入笔记。

## 清单的含义

- projects 是显式目录列表。附加字段 group 是来源提供的分组，last_signal 是可选的 YYYY-MM-DD。重复路径优先采用第一次提供的分组。路径相对于启动命令的目录。
- 项目信号取已有时间、顶层非隐藏普通文件修改日期和本地 Git HEAD 日志修改日期的最大值。不解析 Git 配置，不读取提交信息。90 天窗口是复核提示，不能证明项目已被放弃。
- 项目目录只查名称、目录结构和时间。目录包含仅表示物理嵌套。逻辑关联要通过工作记录或资产引用表达。改动子目录内源码可能无法触发复核。检查文件内容变化请使用 handoff.lock。
- 技能按每个显式根下的一级目录识别。只读取普通 SKILL.md 文件计算摘要，上限 2 MiB。相同入口可有多个别名，链接只能指向已列出的根下的非隐藏直接子目录。不会读取技能包的脚本，也不会运行技能或写回目录。
- 注册的项目与技能使用不含路径文本的局部 ID。Mac 上项目按卷、文件号和创建时间识别，其他平台退回到绝对路径。跨卷复制、技能目录改名和某些挂载变化会形成新身份。不会偷偷合并两份工作。
- 快照记录本次存在的成员与版本。移出清单不会擦除历史记录。exclude 只限制新扫描。先检查清单，尤其是之前登记过的目录。
- 身份有效性由可信的本机启动环境保障。该页面面向工作区所有者。请勿将整个桌面快照授权给普通读者，它可以包含本机路径、笔记和证据图。原先的读者授权不会自动延伸到工作台。
- 服务仅在 127.0.0.1 的临时端口监听，使用每次启动生成的会话凭据。不要转发链接。只允许读取展示数据和新增记录。网页不会执行项目命令、修改源文件或变更授权。访问数据库、导出的 HTML 和命令行都需要主机侧保护。
- 生成的 desk.html 中有完整的本地视图，刷新后重新 render。每次通过网页保存都会同步更新这份本地文件。服务停止后可直接打开上次导出。没有后台守护进程。

## 多个助手共用环境记录

把确认过的环境目录写入本机私有 JSON 数组。每一项使用完整路径，例如 `{"path":"~/Projects/demo/.venv"}`。也支持 `node_modules`。用 `assetspace env-index environments.json` 登记整个列表，随后重新生成工作台页面。登记不会启动项目代码或安装依赖。

在项目目录运行以下命令。把路径替换为自己的工作区目录。

```sh
assetspace --root /path/to/catalog env "$PWD"
assetspace --root /path/to/catalog env "$PWD" --name .venv
```

得到 `choose` 时按当前任务选择环境。出现 `changed` 或 `unavailable` 时先核对依赖声明和解释器，再决定是否修复。需要更新时提供完整清单，并用 `--expect` 指定已复核的快照。详情见[环境登记和恢复](ENVIRONMENTS.md)。

环境快照只保存路径、依赖元数据和清单摘要。它不能恢复源码和业务数据。旧项目快照的读者权限不随本机工作台更新而扩大。

## 给助手单独开放环境检查

`assetspace env-share` 可以从已复核的环境快照生成独立的只读查询配置。按版本逐个选择要开放的环境。服务只接受准确的项目目录，查询时不会打开工作台数据库。多环境目录要再指定一次名称，才会返回匹配的解释器路径。移走授权文件后，新查询立即失效。具体命令见[助手接入说明](ENVIRONMENTS.md#a-dedicated-environment-check-for-assistants)。

授权文件包含本机路径。知道或猜中已授权目录的客户端可以查到该目录的状态。这个接口无法约束助手从其他渠道获得的文件和终端权限。
