"""Portable, readable analysis report built only from verified published files.

The published JSON keeps every identifier; this page is for people, so it says what things mean instead.
"""
import base64
from datetime import datetime, timezone
from html import escape


NAMES = {"decision_tree": "决策树", "svm": "SVM", "kmeans": "K-Means",
         "dbscan": "DBSCAN", "pca": "PCA", "svd": "截断 SVD"}
GENRES = {"Action": "动作", "Adventure": "冒险", "Animation": "动画", "Children's": "儿童", "Comedy": "喜剧", "Crime": "犯罪",
          "Documentary": "纪录", "Drama": "剧情", "Fantasy": "奇幻", "Film-Noir": "黑色电影", "Horror": "恐怖", "Musical": "歌舞",
          "Mystery": "悬疑", "Romance": "爱情", "Sci-Fi": "科幻", "Thriller": "惊悚", "War": "战争", "Western": "西部"}
PARAMETERS = {"max_depth": "最大深度", "min_samples_leaf": "每片叶子最少样本", "C": "惩罚强度", "n_clusters": "分成几群",
              "n_init": "重复尝试次数", "eps": "邻域半径", "min_samples": "成群最少邻居", "n_components": "压缩到几维"}
# Same order and steps as the charts on the page; people outside every group stay grey.
COLORS = ["#007c9e", "#c94c12", "#5b5fc7", "#a87c00", "#b5427f", "#3c8f3c", "#8a63d2"]
STYLE = """
:root{color-scheme:light}*{box-sizing:border-box}
body{max-width:920px;margin:0 auto;padding:56px 28px 80px;color:#1a1820;background:#fff;font:15px/1.75 "PingFang SC","Microsoft YaHei UI","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
h1{margin:0;font-size:40px;line-height:1.2}h2{margin:64px 0 0;padding:14px 20px;border-radius:14px;font-size:22px;line-height:1.3}
h3{margin:32px 0 10px;font-size:17px}p{margin:10px 0}ul{padding-left:1.3em}li{margin-bottom:8px}
.predict{background:#2a4bd7;color:#fff}.cluster{background:#ffc02e}.reduce{background:#0b6b57;color:#fff}.plain{padding:0}
.words td:first-child{white-space:nowrap}.note{color:#65626e}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:10px 12px;border-bottom:1px solid #e3e1e9;text-align:right;vertical-align:top}th{color:#65626e;font-weight:400}
.words th,.words td,th:first-child,td:first-child{padding-left:0;text-align:left}img{display:block;width:100%;height:auto;margin:12px 0}
.legend{display:flex;flex-wrap:wrap;gap:4px 18px}.legend i{display:inline-block;width:10px;height:10px;margin-right:6px;border-radius:50%}
@media print{body{padding:0;font-size:11px}h1{font-size:26px}h2{margin-top:28px;-webkit-print-color-adjust:exact;print-color-adjust:exact}h2,h3{break-after:avoid}tr,figure,img{break-inside:avoid}@page{size:A4;margin:15mm}}
"""
LIMITS = {
    "预测对象为已发生评分条件下 rating>=4，不是观影概率，也不证明推荐效果。": "预测的是“看过并打分时，会不会给 4 分以上”，不是会不会去看，也不证明推荐有效。",
    "历史特征只使用严格更早的训练期事件；同秒评分互不可见。验证和测试历史均冻结于 T1。": "每次预测只用更早的评分，不会偷看之后的数据。",
    "标准化和画像仅在训练期拟合；分类参数按验证 F1 选择，测试只在选定后评价。": "参数按验证集的 F1 选出，测试集只在选定之后用一次。",
    "决策树概率未校准；线性 SVM 返回决策分数，不解释为概率。": "决策树给的概率没有校准过；SVM 给的是决策分数，不是概率。",
    "聚类与降维描述训练期用户，不使用测试标签；内部指标不能证明真实群体或业务效果。": "分群和降维只描述训练期的用户，指标好看也不证明真有这样的人群。",
    "PCA 使用中心化标准画像，截断 SVD 使用未中心化的缩放画像；保留方差衡量线性投影信息，不能理解为业务信息保留。":
        "PCA 先减去平均值，截断 SVD 不减；“保留了多少差异”只是数学上的说法，不等于业务信息。",
    "DBSCAN 噪声点不纳入簇质量指标；噪声率单独报告。不同表示的距离空间不同，指标不可直接判定算法优劣。":
        "DBSCAN 没归进群的用户不计入分群指标。两种方法的距离算法不同，不能只看指标判高下。",
    "资源开销为本机实测用时、数组字节及文件大小；不是进程峰值内存。": "用时和大小是当时实际测到的，不是内存峰值。",
}


def text(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.3f}".rstrip("0").rstrip(".") if abs(value) < 100 else f"{value:,.1f}"
    return escape(str(value))


def percent(value):
    return "—" if value is None else f"{value:.1%}"


def table(headers, rows, words=False):
    return ("<div class='scroll'><table" + (" class='words'" if words else "") + "><thead><tr>" + "".join("<th>" + text(h) + "</th>" for h in headers)
            + "</tr></thead><tbody>" + "".join("<tr>" + "".join("<td>" + text(v) + "</td>" for v in row) + "</tr>" for row in rows) + "</tbody></table></div>")


def measures(entries, rows):
    """One row per measure, one column per method."""
    return table([""] + [NAMES[name] for name, _ in entries], [[label] + [get(item) for _, item in entries] for label, get in rows])


def group_name(index):
    return "没归进任何一群" if index < 0 else chr(65 + index) + " 群" if index < 26 else f"第 {index + 1} 群"


def color(index):
    return "#a3b1b5" if index < 0 else COLORS[index % len(COLORS)]


def scatter(rows, algorithm):
    """The first two components of every user, as a self-contained image, with its legend."""
    points = [(row["coordinates"][algorithm][:2], next(iter(row["clusters"].values()))) for row in rows
              if len(row["coordinates"].get(algorithm, [])) >= 2]
    if not points:
        return "<p>压缩后不到两维，画不出分布图。</p>"
    xs, ys = [p[0][0] for p in points], [p[0][1] for p in points]
    x0, y0, dx, dy = min(xs), min(ys), max(max(xs) - min(xs), 1e-9), max(max(ys) - min(ys), 1e-9)
    grid = "".join(f"<path d='M{20 + i * 190} 10V450M20 {10 + i * 110}H780'/>" for i in range(5))
    dots = "".join(f"<circle cx='{20 + (x - x0) / dx * 760:.1f}' cy='{450 - (y - y0) / dy * 440:.1f}' r='{2.4 if len(points) > 1000 else 4.5}' fill='{color(group)}'/>"
                   for (x, y), group in points)
    image = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 800 460'><g stroke='#e3e1e9'>" + grid + "</g><g opacity='.6'>" + dots + "</g></svg>").encode()
    counts = {group: sum(g == group for _, g in points) for group in sorted({g for _, g in points})}
    legend = "".join(f"<span><i style='background:{color(group)}'></i>{group_name(group)} · {count:,} 人</span>" for group, count in counts.items())
    return ("<img alt='" + NAMES[algorithm] + "压缩后的用户分布图' src='data:image/svg+xml;base64," + base64.b64encode(image).decode("ascii") + "'>"
            "<div class='legend'>" + legend + "</div><p class='note'>每个点是一位用户，只画了前两维；颜色是压缩之前分到的群。</p>")


CLUSTER_ROWS = [("分成几群", lambda i: i["metrics"]["clusters"]), ("没归进群的人", lambda i: percent(i["metrics"]["noise_fraction"])),
                ("轮廓系数（越大越好）", lambda i: i["metrics"]["silhouette"]), ("DB 指数（越小越好）", lambda i: i["metrics"]["davies_bouldin"]),
                ("CH 指数（越大越好）", lambda i: i["metrics"]["calinski_harabasz"])]


def report_html(result):
    r = result.report
    day = lambda v: datetime.fromtimestamp(v, timezone.utc).strftime("%Y-%m-%d")
    splits, bounds, people = r["splits"], r["time_boundaries"], r["profiles"]
    parts = ["<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>电影评分分析报告</title><style>" + STYLE + "</style><h1>电影评分分析报告</h1>",
        "<p class='note'>数据来自 MovieLens 1M。可以直接打印，也可以在打印窗口里另存为 PDF。</p>",
        "<h3>用了哪些数据</h3>", table(["", "条数", "时间"], [
            ["训练集", splits["train"], "到 " + day(bounds["train_end"])], ["验证集", splits["validation"], "到 " + day(bounds["validation_end"])],
            ["测试集", splits["test"], "之后"]]),
        f"<p>训练期评分够多的用户有 {people['eligible_users']:,} 人；另有 {people['excluded_users']:,} 人评分太少，没有算进分群和降维。</p>"]
    if r["classification"]:
        entries = list(r["classification"].items())
        rows = [("猜对的比例", "accuracy"), ("说会打高分时，真的打了", "precision"), ("打了高分的，被猜中", "recall"), ("综合得分 F1", "f1"), ("区分能力 AUC", "roc_auc")]
        parts.append("<h2 class='predict'>会不会打 4 分以上</h2>")
        for title, key in (("测试集上的成绩", "test"), ("验证集上的成绩", "validation")):
            parts += ["<h3>" + title + "</h3>", measures(entries, [("评分条数", lambda i, key=key: i[key].get("rows"))]
                      + [(label, lambda i, key=key, name=name: percent(i[key].get(name))) for label, name in rows])]
    if r["clustering"]:
        parts += ["<h2 class='cluster'>口味相近的人</h2>"]
        for algorithm, item in r["clustering"].items():
            parts += [f"<h3>{NAMES[algorithm]} 分出的 {item['metrics']['clusters']} 群</h3>",
                      table(["", "人数", "最爱看", "平均看过", "代表性电影"],
                            [[group_name(-1 if g["noise"] else g["cluster"]), g["users"], "、".join(GENRES.get(v["genre"], v["genre"]) for v in g["top_genres"]),
                              f"{g['mean_history']:.0f} 部", "；".join(m["title"] for m in g["representative_movies"])] for g in item["groups"]], words=True)]
        parts += ["<h3>分得好不好</h3>", measures(list(r["clustering"].items()), CLUSTER_ROWS),
                  "<p class='note'>代表性电影是这几类里训练期最热门的，不是推荐。没归进群的人不参与后三项打分。</p>"]
    if r["reduction"]:
        rows = result.rows()
        parts.append("<h2 class='reduce'>把画像压成一张图</h2>")
        for algorithm, item in r["reduction"].items():
            parts += [f"<h3>{NAMES[algorithm]}：从 {item['original_dimensions']} 个特征压到 {item['dimensions']} 个，保留 {percent(item['information_retained'])} 的差异</h3>",
                      scatter(rows, algorithm)]
            compared = [[name, i["metrics"]["clusters"], percent(i["metrics"]["noise_fraction"]), i["metrics"]["silhouette"], i.get("adjusted_rand_vs_original")]
                        for comparator, after in item["clustering"].items()
                        for name, i in ((NAMES[comparator] + "，压缩前", r["clustering"][comparator]), (NAMES[comparator] + "，压缩后", after))]
            if compared:
                parts.append(table(["", "群数", "没归进群", "轮廓系数", "和原来一致的程度"], compared))
        parts.append("<p class='note'>一致程度最高是 1，越接近 0 说明分群变化越大。“差异”指用户之间特征的变化幅度，不等于业务信息。</p>")
    settings = [[NAMES[name], "，".join(PARAMETERS[key] + " " + text(value) for key, value in item["parameters"].items() if key in PARAMETERS and value is not None) or "—",
                 text(item["fit_seconds"]) + " 秒" if item.get("fit_seconds") is not None else "—"]
                for part in ("classification", "clustering", "reduction") for name, item in r[part].items()]
    parts += ["<h3 style='margin-top:64px'>方法设置</h3>", table(["", "设置", "训练用时"], settings, words=True),
              "<h3>未验证内容和局限</h3><ul>" + "".join("<li>" + text(LIMITS.get(v, v)) + "</li>" for v in r["limitations"]) + "</ul></html>"]
    return "".join(parts)
