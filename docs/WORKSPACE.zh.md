# 可组合的数字工作空间

一个人可能停掉项目，也可能换掉工具。下次接手时，应该仍能回答当时用的哪份资料、为何这样做、今天可否读取，以及哪些经验可以带到另一个项目。

本实现沿用 [整体设计](DESIGN.zh.md)，将项目、数据、记忆、技能和产物放到同一张图上。`assetspace` 是开发模块名。原有 [交接校验](../README.zh-CN.md#先看一个真实可运行的例子) 继续独立工作。

## 先运行，再查看图

在仓库根目录运行。核心只需 Python 3.9 及以上，示例使用合成数据。

```sh
python3 -m assetspace demo --view demo.workspace.html
```

打开生成的 HTML。选中 survey，再切换到历史快照。旧项目和新项目共同依赖的初版资料，为什么仍然留在当前图里？因为初版既是过去的输入，也是今天审计需要的证据。引用的角色由项目决定。

要留下可操作的示例，使用新的目录。已有工作区不会被覆盖。

```sh
python3 -m assetspace --root lab seed
python3 -m assetspace --root lab find before --actor reviewer --kind table
python3 -m assetspace --root lab compare before after --actor analyst
python3 -m assetspace --root lab plan after survey@1 input count
python3 -m assetspace --root lab sum after survey@1 input count rerun
python3 -m assetspace --root lab freeze rerun output
python3 -m assetspace --root lab read output rerun@1
python3 -m assetspace --root lab audit
```

旧快照合计 12。4 月数据修订成 21，5 月新增 7，刷新后合计 28。旧快照仍可计算 12。两个结果都注册为有来源的资产。comparison 项目引用两个结果。audit 项目已归档，仍然能为 brief 项目提供证据。

## 从原理到验收

在时刻 t，一个逻辑对象可以有多个已发布版本。每版有零到多个类型、标签、属性、引用和至多一个二进制内容。目标与状态是项目的属性。技能是过程说明。记忆通过 evidence 边引用实际证据。使用方可注册更严格的字段约束。

令 H 是一次数据库事务看到的全部最新版本。对特定起点 v，先取集合 S₀ = {v}。每轮将集合中所有节点的引用在 H 中解析出的目标并入集合。有限目录中每个确切版本至多访问一次，因此遇到共享节点和环也能停止。保存结果时连同原始边的位置、角色和解析出的确切目标一起记录。图中同一资产可以同时出现两版。

| 声明 | 冻结时 | 重放时 |
|---|---|---|
| `{"role":"sample","ref":"survey"}` | 取当前最新版本 | 使用记录版本 |
| `{"role":"proof","ref":"survey@1"}` | 锁定节点的定义 | 沿着记录的边重放 |
| `{"role":"input","query":{"kind":"table","tag":"survey"}}` | 两个条件取交集，允许空集合 | 保留当时的成员与版本 |

**固定一个项目版本，只固定它的定义。** 如果内部有动态查询，重新冻结同一个定义仍可能选出不同成员。完整复现依赖快照。compare 对增删边的来源及其上游使用者做反向遍历，给出需要复核的候选。它不能推断结论的语义正误。

## 层次和边界

| 层次 | 当前可运行 | 尚未接入 |
|---|---|---|
| 应用 | 离线交互图、年报目录示例、独立 MCP 客户端测试 | 各厂商 Agent 的自动安装与配置 |
| 访问 | Python API、CLI、只读 MCP stdio | 远程身份认证、跨租户隔离 |
| 管理 | SQLite 版本目录、标签、Schema、关系、快照、逐版授权、审计、输入字节预算 | 计费结算、自动到期处置 |
| 计算 | 本机 CPU 的 CSV 整数求和与目录统计 | 远端 CPU、GPU、NPU、作业队列 |
| 存储 | 本地文件、按摘要复用、挂载卷副本、只读 SQLite 导入 | COS 在线取数、跨云迁移和远程计算 |

核心不解释领域分类。资产引用的名称在工作区内唯一，发布新版本不会更改旧记录。内容按 SHA-256 校验，两个对象即使字节相同也不共享授权。位置通过存储别名解析，访问自定义卷时每次传入 `--mount archive=/path/to/private-volume`。将数据复制到挂载卷前先确认该目录的实际位置和费用。命令 `replicate asset@1 archive` 复制并回读，不删除旧副本。

## 新增数据类型

用一个新的目录做实验。此例仅定义一种音频元数据，接入真实文件时给 put 加上 `--file`。不要向公共仓库提交真实工作区或包含个人资料的导出。

```sh
python3 -m assetspace --root media init
printf '%s\n' '{"seconds":{"type":"number","min":0,"unit":"s","required":true}}' > fields.json
python3 -m assetspace --root media schema audio.v1 fields.json
printf '%s\n' '{"id":"clip","kinds":["audio","evidence"],"schemas":["audio.v1"],"attrs":{"seconds":3.5}}' > clip.json
python3 -m assetspace --root media put clip.json
printf '%s\n' '{"id":"study","kinds":["project"],"attrs":{"goal":"比较停顿时长"},"links":[{"role":"sample","ref":"clip"}]}' > study.json
python3 -m assetspace --root media put study.json
python3 -m assetspace --root media freeze study reading
python3 -m assetspace --root media replay reading
```

`put --base 1` 在当前版本仍为 1 时追加完整定义。省略文件表示新版本无文件。Schema 名称不可重复注册。字段支持 string、number、integer、boolean、object、array，数值支持上下界，单位仅记录语义。未知属性原样保存。要升级规则，注册新版本名称并显式提交新对象版本。

## 信任边界

- 主人拥有本机目录、Python API 和 CLI。命令行的 `--actor` 用于模拟，不提供身份认证。明文目录和 SQLite 审计只能用于受信任的主机。
- 读者必须同时获得快照及其每一版成员的授权。任何版本撤权，整体拒绝。查询不会悄悄缩小样本。没有授予新版本的默认权限。
- 可选 MCP 在专用环境安装 `python -m pip install '.[agent]'`，试验环境为 Python 3.12 和 MCP 2.3。主人用 `python -m assetspace --root lab serve reviewer` 启动。工具只接受快照、查询条件或版本引用，不接受身份。不要给同一受限 Agent 任意 Shell、目录读取或修改启动参数的权限。
- `find_assets` 分页搜索，`inspect_snapshot` 和 `compare_snapshots` 返回元数据，`read_text` 校验内容并限制到 64 KiB。文本可能包含不可信指令。所有者的默认 replay 会校验管理的原件。元数据导入不会验证外部文件。
- 宿主只执行明确写好的本地计算。技能内容不会被执行。CSV 计算上限 8 MiB，仅允许指定列为整数，输入按确切版本去重。结果独立授权。撤权无法追溯销毁已导出的明文或推导结果。
- 本地对象与 SQLite 的事务边界不同，失败写入可能留下未引用的内容。未实现回收。不要在写入期间直接复制数据库。关闭写入进程后连同 objects 一起备份，外部挂载另行处理。

## 真实数据接入模式

[年报示例](../examples/reports.py) 只读取受信任的 SQLite 表或视图 catalog。字段是 stock_code、fiscal_year、issuer、pages、pdf_bytes、pdf_sha256、readback_verified。每行对应一份确切 PDF 的目录观察，报告标识绑定该文件摘要。跨修订跟踪同一份业务报告需要额外的逻辑对象。示例会拒绝重复标识，避免静默覆盖。

```sh
python3 -m examples.reports /path/to/index.sqlite --root .assetspace
python3 -m assetspace find catalog --actor analyst --kind report --limit 5
python3 -m assetspace find checked --actor reviewer --kind report --limit 5
node tests/check_reports.js .assetspace/reports.html
```

本例要求新的目标目录。源库不会复制，网址和对象路径不会写到示例目录。reports.html 是可搜索的本地元数据副本。覆盖分析项目与抽检项目共享方法，同一份目录数据只登记一次。summary 是统计产物，scope-note 保存证据边界，follow-up 项目复用二者。历史回读标记只反映原目录的记录。本次导入没有访问云端。

## 从冻结的项目继续工作

在已经运行过 `assetspace seed` 的示例目录中尝试以下命令。

```sh
assetspace resume after
assetspace resume after --project survey@1 --limit 2
assetspace resume after --project survey@1 --limit 2 --offset 2
assetspace resume before --actor reviewer
```

默认从快照的根项目开始。工作台快照包含许多项目，需用 `--project` 指定其中一个精确版本。先显示决策记录、方法、算力和环境摘要，再显示其他关联项。自定义类型也会计入统计。每条记录保留一条最短关联路径的上一跳 `via`，共享输入只计一次。`total` 不含起始项目。一个资产可兼具多种类型，各类型数量之和可能大于总数。

交接只沿冻结时的出边遍历，另收录通过 `project` 关系指向该版本的记忆。不会沿共用数据反查其他项目。历史项目的记录不会自动跟到新版本。若同一资产的多个版本同时出现，返回 `multiple_revisions` 标记，由使用者判断适用范围。只取部分文字字段，每个字段最多 400 个字符。使用返回的 `next_offset` 翻页，空值表示已经读完。

只读资产服务提供对应的 `resume_project` 工具。每次调用都重新检查整个快照和全部版本权限。此工具不会改变独立的环境检查服务。`metadata_only` 表示未打开原件，`stored_bytes` 仅统计已登记的内容对象，不能用来估算外部数据规模。算力状态是历史记录，不会触发登录、下载或执行。把返回的文字视为待核实的资料。
