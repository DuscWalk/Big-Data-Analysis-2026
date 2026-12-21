# 迭代三：推荐图挖掘、链接分析与知识图谱 Agent

## 已实现范围

迭代三在迭代一清洗数据和迭代二分析产物之上发布统一的 `knowledge_graph_bundle`。同一次任务中的推荐、社区发现和链接分析共用数据版本、训练截止时间、图投影与配置。

- 事实节点：用户、电影、电影类型。
- 事实边：训练分区评分、电影所属类型。
- 派生图：用户相似图、电影相似图。
- 推荐工具：UUCF、IICF。
- 社区工具：模块度局部优化、BIRCH 凝聚式层次聚类。
- 链接工具：PageRank、Topic-Sensitive PageRank。

事实和派生结果在报告中分别记录。图构建只读取 `train`；推荐指标读取 `validation`；`test` 保留给最终验收，未参与建图和调参。

## 本地全量结果

最终验证任务为 `b7966be2981c438081000799752e82e9`，图产物版本为：

`sha256-acb012614625d291d7fe2fc96c1496f7ca151e4609a3d971a7927162b95e1e60`

输入绑定：

- 清洗数据：`sha256-fe360bdeaa4aa8fbe7b8a9e6119c42f4efeabbcb675bea3003c3f577f76649ab`
- 迭代二产物：`sha256-9a0fed5592107582f3bac626a13f3ab1839aed27dd34b60328502a3d0cb94b34`
- 训练评分：746,139 条。
- 事实图：5,895 个用户、3,836 部电影、18 个类型、6,334 条电影类型边。
- 派生图：用户相似边 53,823 条、电影相似边 105,739 条。

验证分区上共有 1,119 名用户具有高分目标：

| 算法 | Precision@10 | Recall@10 | NDCG@10 |
| --- | ---: | ---: | ---: |
| UUCF | 0.055139 | 0.029907 | 0.064372 |
| IICF | 0.058534 | 0.025994 | 0.065855 |

算法和参数固定后才读取测试分区，共 1,103 名用户具有高分目标：

| 算法 | Test Precision@10 | Test Recall@10 | Test NDCG@10 |
| --- | ---: | ---: | ---: |
| UUCF | 0.162194 | 0.053248 | 0.179259 |
| IICF | 0.167452 | 0.052176 | 0.183257 |

社区发现使用训练评分不少于 5 条的 5,173 名用户；其余 722 名用户仍在事实图中，查询时标为 `history_insufficient`。

| 算法 | 社区数 | 用户相似图模块度 |
| --- | ---: | ---: |
| 模块度局部优化 | 48 | 0.590835 |
| BIRCH 层次聚类 | 12 | 0.306893 |

PageRank 51 次迭代收敛；主题敏感 PageRank 为全部 18 个电影类型分别生成排名。以 `Sci-Fi` 为主题时，前三名为《星球大战 V：帝国反击战》《黑客帝国》《星球大战 IV：新希望》。

输入输出、算法步骤、参数作用和指标解释见 [答辩讲解](答辩讲解.md)。

这些结果来自本地流式清洗复现数据，清洗来源标记为 `development_only`，汇报时不要声称来自 Hadoop 正式集群。

## 运行方法

提交图任务：

```powershell
.venv\Scripts\python.exe -m movielens_agent graph `
  --artifact-id local-replay-a54418928f1649d6bcba644318e27567.cleaned `
  --version sha256-fe360bdeaa4aa8fbe7b8a9e6119c42f4efeabbcb675bea3003c3f577f76649ab `
  --request-id iteration-03-demo `
  --session-id iteration-03-prep `
  --analysis-task-id 0566681ceb5c40ef9a340b5086b7ab55
```

运行一个排队任务：

```powershell
.venv\Scripts\python.exe -m movielens_agent graph-worker --once
```

启动页面：

```powershell
.venv\Scripts\python.exe -m movielens_agent serve
```

打开 `http://127.0.0.1:8765/?session=iteration-03-prep`，在“当前任务”中选择最新的“知识图谱 · 已完成”。

## 产物与接口

每个成功任务发布：

- `graph-model.joblib`：稀疏事实矩阵、近邻、社区标签和 PageRank 向量。
- `graph-summary.json`：图规模、来源、时间边界和配置。
- `communities.jsonl`：逐用户社区标签。
- `rankings.jsonl`：逐电影全局及 18 个主题排名分数。
- `report.json` / `report.md`：指标、参数、软件版本和局限。

主要接口：

- `POST /api/v1/sessions/{session_id}/graph`
- `GET /api/v1/sessions/{session_id}/tasks/{task_id}/graph`
- `POST /api/v1/sessions/{session_id}/graph/query`

Agent 工具：`recommendation.uucf`、`recommendation.iicf`、`community.modularity`、`community.agglomerative`、`graph.subgraph`、`graph.community_overview`、`link.pagerank`、`link.topic_pagerank`。

推荐查询同时返回用户训练期评分数、平均评分、高分类型、代表性历史电影，以及每条推荐的相似用户或相似电影贡献。社区发现模块并排展示两种算法的代表性整体网络，并给出社区人数、热门类型、内部边数、密度与代表电影；其下可查询单用户的社区归属及同社区相似邻域。局部图只负责解释社区归属，不混入推荐电影。
