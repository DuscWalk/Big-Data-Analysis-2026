# 迭代四 · 标准调用和 PTC 的实测对照

选做 2.1 / 2.2（PCA）及 3.1 / 3.2（K-Means）。`src/movielens_agent/harness/` 是独立命令行实验，使用现有 `CleanedDataset` 和 `CompatibleModel`。**计算、测试及模型请求均在指定云服务器的独立目录运行**。实验无需启动治理服务。仅使用固定版本的三表和 `dataset-manifest.json`，不读取历史模型或聊天设置。

## 远端操作

在项目根目录、具备 `requirements.lock` 中依赖的独立 Python 3.11/3.12 环境内执行。`MANIFEST` 指向已解包的迭代一交接清单；`ROOT` 为私有的新实验目录；`MODEL` 为同一个支持工具调用和长上下文的模型名。

```bash
export PYTHONPATH=src
python -m unittest discover -s tests -p 'test_iteration04.py' -v
python -m movielens_agent.harness prepare --root "$ROOT" --manifest "$MANIFEST"
python -m movielens_agent.harness run --root "$ROOT" --url https://api.deepseek.com/v1 --model deepseek-flash --reasoning-effort max --max-tokens 16384
python -m movielens_agent.harness verify --root "$ROOT"
```

支持通过 `--url`、`--model`、`--reasoning-effort` 与 `--max-tokens` 指定任意兼容 OpenAI Chat Completions 协议的服务端（正式实验使用 DeepSeek 官方接口 `https://api.deepseek.com/v1`，与 DeepSeek Harness 实测保持严格同模型）。使用隐藏输入、SSH 标准输入或远端进程变量 `HARNESS_API_KEY`；不把密钥写入命令、跟踪、仓库或报告。`--case 2.1 --mode standard` 可以先做一组，之后全量命令自动跳过已留下 `result.json` 的组。失败目录需要单独归档，保留已发生的调用和失败原因。变更模型或代码后新建整套实验，不拼接不同配置的结果。

## 口径和证据

- 仅读取截至 T1 的有效事件，保留至少 20 条且至少一次高分（≥4）的用户。18 列按英文名排序；多类型各记一次，分母是所有类型高分计数之和，不逐维标准化。按升序用户 ID 用 NumPy PCG64 种子 42 打乱，在 `64N//100`、`80N//100` 划分。`input/split.json` 和 `profiles.npz` 固定画像和成员清单，各类型在各组内独立过滤高分次数 ≥5。
- PCA 按六个候选分别拟合，验证集的累计解释方差比和近邻保留率均 ≥80% 时取最小维数，否则保留 18 维。近邻仅来自拟合集，距离并列按编号。K-Means 对 K=2…6 独立拟合，验证平均轮廓系数最高者胜出，容差 1e-12 内取小 K。两方向按全测试集计算指标，再按升序编号等距抽查至多 32 人，单独计数回退候选或负轮廓用户。负值只提示边界风险。
- 相同任务两组使用完全相同的系统和用户提示、数据、采样参数及业务函数。标准组允许一条模型消息包含多次独立 `evaluate`，每次完整报告都回传。PTC 组由模型生成完整 TypeScript 异步函数体；`program.py` 与 `ptc_runner.cjs` 在独立空环境子进程中调用 Node 22 原生 SWC 类型剥离（`stripTypeScriptTypes`）、`node:vm`（禁用 `eval`/`Function`/`Wasm`）及 `--permission` 权限沙箱实际执行，支持完整 TypeScript 语法、辅助函数、解构、`try/catch` 和任意筛选聚合逻辑，并通过 NDJSON 异步 RPC 桥接服务端 `evaluate(genre)`。语法错误或未调用工具即返回会在派发前拒绝，其 Token 仍计入实验。每个模式都重新计算，四个任务合计 44 次业务评估。
- `request.json` 保存实际提示和参数，`trace.jsonl` 记录每次模型请求、接口调用、业务执行、返回字节和接口用量。`program.ts` 记录模型生成的函数体。`report.json` 含摘要、候选和核查明细；同目录保留 `model.joblib` 以及全测试近邻或三组归属和测试指标数组。`answer.txt` 是原始模型汇总，`answer_errors` 对照工具逐字段核查，浮点绝对容差 1e-6。CSV 从真实工具记录生成，不能代替模型答案的准确性检验。
- `verify` 核对每组轨迹、模型输入控制、同任务两组完整报告摘要、单项与批量 Action 一致性，分别生成四张汇总 CSV 和 `comparison.json`。节省率 = 1 − PTC 总 Token / 标准总 Token；输入、输出、总量均只累加接口真实 usage。请求次数、接口调用次数、业务执行次数分别统计。测试夹具与正式实验隔离。

## 第 35 组实测与报告复现

本轮在华为云以 DeepSeek 官方 API 的 `DeepSeek-V4.1-Flash Max`（模型标识 `deepseek-flash`，`reasoning_effort=max`，温度 0，每轮上限 16384）执行，与下文 DeepSeek Harness 桌面端实测严格同模型。固定清洗数据截至 T1 有 746,139 条评分，画像 5,044 人，拟合 / 验证 / 测试为 3,228 / 807 / 1,009。所有 44 次业务评估均完成，22 对报告、模型与明细数组完全一致，8 份模型回答与工具摘要逐项零差异。

| 任务 | 标准输入 / 输出 / 总量 | PTC 输入 / 输出 / 总量 | 总量节省率 |
| --- | ---: | ---: | ---: |
| 2.1 PCA 专项 | 4,018 / 179 / 4,197 | 1,733 / 455 / 2,188 | 47.87% |
| 2.2 PCA 批量 | 30,614 / 1,325 / 31,939 | 2,577 / 1,257 / 3,834 | 88.00% |
| 3.1 K-Means 专项 | 2,595 / 249 / 2,844 | 1,635 / 355 / 1,990 | 30.03% |
| 3.2 K-Means 批量 | 16,735 / 2,420 / 19,155 | 22,403 / 11,494 / 33,897 | -76.96% |

标准模式在 `DeepSeek-V4.1-Flash Max` 下支持单轮并行发出 10 类调用（2 轮完成），无重试的三项任务（2.1、2.2、3.1）通过裁剪中间明细合计节省 79.45%；任务 3.2 的 PTC 模式因思考模型过度生成 177 行防御代码且首轮出现 1 处语法错被沙箱拦截退回（零算法浪费），3 轮重传两版长脚本导致用量反超（-76.96%），四项总计由 58,135 降至 41,909（整体节省 27.91%）。

PCA 十类有九类测试保留率达标。Comedy 的测试保留率 79.98%，按规范保留“需复核”。K-Means 的负轮廓仅作抽查提示。完整模型、划分和逐用户数组保留在远端私有实验目录。生成报告需在远端完整实验目录下使用 `scripts/harness/report.py`（通过 HTML + Playwright Chromium 排版输出 A4 PDF，依赖 Noto Sans CJK 字体与 Pillow）。

```bash
PYTHONPATH=src "$BROWSER_PYTHON" scripts/harness/report.py "$ROOT" deliver [--dsh-dir dsh]
```

`deliver/35.pdf` 为提交稿（附 `--dsh-dir` 时包含 DeepSeek Harness 实测对照）；轻量证据包提供真实报告、模型返回、轨迹、汇总表、DeepSeek Harness 截图及校验值，不含原始评分数据、密钥和模型权重。

### DeepSeek Harness 附加探索（`DeepSeek-V4.1-Flash Max`）

| 任务 | 标准模式 | PTC 模式 | 相对标准 |
| --- | --- | --- | --- |
| 2.1 单类 PCA | 28 步 / 1 分 52 秒 / 1.3M tok / 6% | 39 步 / 3 分 34 秒 / 2.0M tok / 8% | +53.8% |
| 2.2 十类批量 | 47 步 / 3 分 01 秒 / 4.0M tok / 14% | 29 步 / 1 分 15 秒 / 1.8M tok / 10% | -55.0% |

通用 Agent 的 PTC 系统提示词固定开销更高，单类任务缺乏循环摊薄空间且多出校验步数；十类批量中 PTC 步数减少 38%、耗时减少 58%、累计用量减少 55%，两模式 10 类结果均与自建实验一致。

## 演示入口：打开网站 → 调用对照

打开主站，在左侧栏点「调用对照」，或直接访问 `/harness`。不需要启动脚本、隧道窗口或授权码；服务器开着就能用，入口密码见[公网访问](../../deployment/public-access.md)。现场运行使用「模型设置」里已保存的 `api.deepseek.com` 密钥，固定由 `DeepSeek-V4.1-Flash Max`（`deepseek-flash`，`reasoning_effort=max`）回答；没有这个密钥时页面会带你去设置。

首次启用时，在服务器的 `shared/harness/` 放好 `input/split.json`、`input/profiles.npz` 和可选的 `35.pdf`（从已有演示目录复制，或用 `python -m movielens_agent.harness prepare --root shared/harness --manifest …` 重建）。同一时间只跑一次，24 小时内最多 20 次；每次运行的记录保存在 `shared/harness/demo-*`。

1. 进入页面，默认选中「现场运行」和「十类降维」。四张卡片对应第 35 组的四个实验：单类降维 2.1、十类降维 2.2、单类聚类 3.1、十类聚类 3.2。选题目和做法，点「开始」并确认。打开页面、切换题目和查看记录均不会产生模型费用。
2. 左右两栏依次记录标准调用和 PTC 的实际进度：模型提出的要求或写的程序、已算完的类型、送回模型的字节和已收到的 Token。等待响应时不估算 Token。完成后先看谁省了多少 Token，再看「调用轨迹」：按事件时间戳并排画出两种做法的模型等待、服务器计算和结果回传，可逐步回放；时间为单次实测，含网络等待。下方是计算结果，可点开一类看抽查明细，也可导出表格。
3. 顶部三个标签清晰区分结果来源：「现场运行」实时提交任务；「最近运行」直接列出服务器上已完成的现场运行记录（刷新页面不丢失，点选即回看完整图表、代码、提示词与明细）；「报告基准」固定加载提交报告 `35.pdf` 对应的第 35 组归档，不参与现场覆盖。页面内自带「实验提示词与工具定义」区域，直接展示系统提示词、任务提示词与两种模式的工具接口说明。

### 备用：独立演示服务（仅指定云服务器）

主站不可用或需要隔离演示时才用这一套。它用环境变量单独提供密钥，提交时要输入授权码。

在云服务器的新工作目录中准备本分支源码、`configs/`、数据集引用和符合锁文件的 Python 环境。以 `movielens` 账户执行；`FORMAL` 为原正式实验的 results 目录，`DEMO` 是另建的私有目录。演示服务不替换主站，也不写正式实验目录。

```bash
install -d -m 700 "$DEMO/input"
cp "$FORMAL/input/"{split.json,profiles.npz} "$DEMO/input/"
cp "$FORMAL/../deliver/35.pdf" "$DEMO/35.pdf"  # 可选
export HARNESS_DEMO_ROOT="$DEMO" HARNESS_PYTHON="$VENV/bin/python"
PYTHONPATH=src "$HARNESS_PYTHON" -m unittest discover -s tests -p 'test_harness_web.py' -v
bash scripts/harness/serve-cloud.sh
```

启动脚本校验画像后通过隐藏输入或进程环境接收 `HARNESS_API_KEY`、`HARNESS_RUN_CODE`。授权码至少 12 位，使用独立随机值。浏览器只输入演示授权码。服务使用独立数据库和回环端口 8774。通过 `ssh -N -L 127.0.0.1:18774:127.0.0.1:8774 "$CLOUD_HOST"` 转发后，浏览器访问 `http://127.0.0.1:18774/harness`；网页、计算和模型调用均由云端服务提供。

每次提交使用独立目录，仅一个任务并行，每个 API 进程最多四次提交，单次超时 15 分钟。待完成任务以标签页中的随机凭证查询，服务重启后失效。断线时先查状态，不自动重提付费任务。归档 `web/harness-archive.json` 收录每次的请求、实际事件、结果、模型回答和按类型去重的业务报告。原始文件保留在证据 ZIP。

### 整套发布与现场使用

- 首次发布：使用 WSL 私有操作脚本 `bash var/remote04/publish` 将白名单打包的源码、测试、配置、数据集引用和正式 PDF 传到指定服务器。发布包排除 `.env`、数据集、模型文件和运行凭据。发布脚本只在 `movielens` 家目录建立独立版本，不变动生产部署、Nginx、正式实验与其环境。
- 服务器执行 `stage-cloud.sh`：使用独立的锁定版本 Python 环境，复制并核对画像；若原临时目录已清理，则从服务器已有的迭代一清单重建。通过两套单元测试和 Chromium 桌面、移动端页面检查后，才切换此演示服务的 `current` 链接。测试进程使用临时目录和替身执行器，不调用外部模型，不生成正式实验数据。发布成功和真实 API 端到端验收应分别记录。
- 正式演示：服务器开机后双击课程目录的 `35_启动在线演示.cmd`，或在 WSL 项目目录执行 `bash var/remote04/present`。连接脚本只负责 SSH 转发与打开浏览器。服务器生成本次专用演示授权码，启动窗口会显示它；页面中不要输入模型密钥。点「开始」后输入演示授权码。保留启动窗口直到任务完成。若浏览器未自动弹出，使用窗口显示的地址。
- 结束：确认任务完成后关闭演示窗口，停止本次演示进程与转发。服务器电源由负责人控制。再次开机后可直接用同一个启动入口，无需重新发布。诊断时先检查发布结果与最新应用版本，进程的端口、授权码和模型密钥不写入仓库。

真实验收单独触发：发布成功后、演示服务空闲时，由操作员显式确认计费才运行 `scripts/harness/accept-live.py --confirm-billable`。该脚本在云端浏览器提交一次 2.1 双模式任务，校验两份报告、模型回答及界面渲染，将实际用量和截图写入该版本的私有 `demo/acceptance-*` 目录。失败即停，不自动重试。该操作不属于日常启动或 CI。
