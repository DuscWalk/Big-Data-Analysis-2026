# 迭代二：分类、聚类、降维与分析 Agent

本轮已实现六种独立算法工具、按需持久训练、同页 Agent 输入输出和版本化交接。用户提供的 `data.zip` 三表已逐项匹配原云端固定哈希，并在原清洗版本上完成计算与真实 DeepSeek Flash 调用。指定某种算法时只运行该种；选定任务但未指定算法时，Agent 自动对比同类两种算法。

需求原文见[迭代二课程要求](../../course/迭代二_分类聚类降维与分析Agent.md)，实现和验收范围见[实现与验收](实现与验收.md)。
历史开发运行见[本地开发验证](本地开发验证.md)，当前交接数据、同页交互及真实模型验证见[正式数据与 Agent 验证](正式数据与Agent验证.md)。

## 算法与输入

| 任务 | 算法 | 实现与比较口径 |
| --- | --- | --- |
| 分类 | 熵准则决策树、线性 SVM | 标签 `rating >= 4`；树深度 6/12、SVM C=0.1/1.0 在验证集按 F1 选择，固定后评价测试集 |
| 聚类 | K-Means、DBSCAN | 只用训练期用户画像；报告簇数、噪声比例、轮廓系数、DB/CH 指数及群体摘要 |
| 降维 | PCA、截断 SVD | PCA 使用中心化标准画像，SVD 使用未中心化缩放画像；记录解释方差、重构误差、时间、数组字节及聚类对照 |

分类依据用户提供的 `26Fall-008-分类1010+1014.pdf`，SHA-256 为 `97d4ac8a28bd76cccd237c3aa3d2ec574c5769cbb6e0fddb245a67f5b68dc80d`。第 14 页规定训练、验证、测试分工，第 38–59 页介绍决策树、熵、信息增益与 C4.5；SVM 出现在第 15/24/37/62 页算法列表中。这里使用 scikit-learn 的熵准则二叉阈值树，并未宣称实现完整 ID3/C4.5；线性 SVM 是为全量计算选择的工程实现。聚类与降维按用户补充要求自主选用常规算法。

## 导入正式数据

准备同一清洗版本的 `dataset-manifest.json`、`users.jsonl`、`movies.jsonl`、`ratings.jsonl`、`quality.json`。原交接引用位于 [dataset-reference.json](../01-governance/handoff/dataset-reference.json)。先安装 `requirements.lock` 和项目；当前支持 Python 3.11/3.12。

```bash
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m movielens_agent analysis-import \
  --manifest var/handoff/iteration-01/dataset-manifest.json \
  --reference docs/iterations/01-governance/handoff/dataset-reference.json \
  --quality-report var/handoff/iteration-01/quality.json
```

导入器校验固定引用、清单内容、三表哈希、完整分区计数，以及评估依据的生产任务、数据版本、配置和分区。Agent 只能引用已核验版本，不能指定任意本地路径。首页支持拖入现有清洗结果，或上传根目录含三张 JSONL、dataset-manifest.json、quality.json 的 ZIP。仅含三张 JSONL 的 ZIP 必须逐字节匹配已登记版本。

本次 `data.zip` 未包含原始 quality.json。已用 `scripts/analysis/import_handoff_zip.py` 恢复可移植清单，内容引用与原固定引用完全一致；质量依据使用仓库中同一生产任务的真实归档验收摘要，报告明确标记该范围，没有补造逐项质量明细。

固定交接期望为用户 5,895、电影 3,836、评分 935,354；训练/验证/测试分别为 746,139/100,814/88,401。原版本不随 Git 同步，缺失时页面明确显示“数据不可用”。

## 训练、查看与追问

启动独立分析 worker 和 API，分别使用两个终端：

```bash
python -m movielens_agent analysis-worker
python -m movielens_agent serve --port 8765
```

访问 `http://127.0.0.1:8765/`，在原工作台右侧直接操作：

1. 把左侧清洗数据卡拖进 Agent 框，或点击“添加清洗数据”选择 ZIP；支持从文件管理器直接拖入 ZIP。
2. 先选择分类、聚类或降维任务。方法默认“未指定 · 自动对比两种”；明确选择某种算法时只运行该种，也可手动添加同类对比。
3. 选择任务或算法后，输入框会自动填入可编辑的对应示例，点击发送运行。也可输入自然语言问题，例如“预测用户 670 对电影 11 是否会给高分”“分析用户 670、671 的群体”“降到二维并展示用户分布”。
4. Agent 调用选定方法。缺少匹配模型时自动提交训练、显示真实阶段，完成后继续回答原问题；已有模型直接查询。继续追问评价、参数或局限即可。

结果和二维图直接出现在当前页面，评价报告按需展开。页面不暴露内部任务编号、版本哈希、JSON 或手动训练表单。旧 `/analysis` 地址跳回同一工作台，保留会话参数。

原通用 `worker` 已注册 `analysis.v2`；`analysis-worker` 只领取分析任务，不需要 Hadoop，不会消耗治理队列。`configs/analysis/default.json` 只运行决策树，显式批量基准使用 `configs/analysis/benchmark.json`。降维只追加所选 `comparison_clusterer`，用于必要的降维前后评价。

也可通过 CLI 提交，引用使用导入命令返回的**实际值**：

```bash
python -m movielens_agent session --session-id analysis-demo --title '迭代二'
python -m movielens_agent analyze \
  --session-id analysis-demo --request-id analysis-001 \
  --artifact-id CLEANED_ARTIFACT_ID --version CLEANED_VERSION \
  --config configs/analysis/default.json
python -m movielens_agent analysis-worker --once
python -m movielens_agent task --session-id analysis-demo --task-id TASK_ID
```

自然语言问题通过原 Agent 模型适配和工具循环处理，首页“模型设置”配置连接。已实际验证 DeepSeek 官方 `/models` 返回的 `deepseek-flash` 及工具调用。密钥仅保存在被 Git 忽略的本地模型设置中。分析请求强制取证：模型解析问题并选择工具，实际数值从工具结果渲染；后端同时校验所选数据和方法，不接受模型擅自添加算法。缺少必要 ID 时澄清，未知 ID 明确拒绝。

## 版本化产物与第三轮交接

每个成功任务只发布所选方法及必要依赖的文件，形成一个 `analysis_bundle`，精确引用保存在任务记录和 `var/runs/TASK_ID/analysis-manifest.json` 中；所有文件都有 SHA-256 和大小。

| 文件 | 内容 |
| --- | --- |
| `report.json` / `report.md` | 数据、split、质量报告摘要、代码版本、软件版本、配置、候选参数、选型、实际指标与局限 |
| `decision_tree.joblib` / `svm.joblib` | 两个训练好的分类器；SVM 包含只在训练期拟合的标准化器 |
| `features.joblib` | 分类词表、用户/电影元数据和冻结于 T1 的历史统计 |
| `profile-scaler.joblib` / `profiles.npz` | 用户 ID、训练画像、标准化数据、两种降维输入与坐标 |
| `original-*.joblib` / `pca-*.joblib` / `svd-*.joblib` | 所选表示空间上指定聚类方法的模型 |
| `pca.joblib` / `svd.joblib` | 训练好的降维变换 |
| `users.jsonl` | 每名合格用户的训练历史量、原始画像、群体、全部降维坐标及降维后群体 |
| `pca.svg` / `svd.svg` | 全体合格用户二维图，颜色为指定原始聚类方法的归属 |

下游从已成功任务取得 `analysis_bundle` 的精确引用，再通过登记清单读取文件并校验摘要，禁止用“最新目录”猜版本。模型文件仅能来自本项目可信发布任务，不能加载不可信 joblib 文件。第三轮应保留报告中的 `dataset_ref`、`config_refs.split` 和训练截止时间，不能把测试期信息回填到训练画像。

返回[文档导航](../../README.md)。

## 失败数据 Demo

在已启动 API 时执行 `python scripts/analysis/failure_demo.py`。脚本从现有 data.zip 复制用户和电影两表，故意不带 ratings.jsonl，然后向新会话上传这个真实不完整 ZIP，打印演示 URL。源 data.zip 不变。生成后，首页左侧清洗数据列表会在正常数据下方显示“失败示例：缺少评分数据”，支持拖到 Agent 或点击“使用示例”，复用真实 ZIP 上传校验。

接口返回 HTTP 422、DATA_MISSING；当前会话保存失败原因，刷新后仍显示“数据缺失，无法开始分析”。发送按钮禁用，直接调用训练/查询/消息接口也返回前置条件失败。任务数为 0，不生成预测、分群或坐标。换成完整同版本的数据或移除无效附件后可以恢复。

版本不匹配返回 DATA_VERSION_MISMATCH；同样不会沿用此前附件或创建计算任务。对应自动回归同时验证失败状态、无新任务、接口拒绝和替换有效数据后的恢复。
