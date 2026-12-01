"""Portable, readable analysis report built only from verified published files."""
import base64
from datetime import datetime, timezone
from html import escape
import json


NAMES = {"decision_tree": "决策树", "svm": "SVM", "kmeans": "K-Means",
         "dbscan": "DBSCAN", "pca": "PCA", "svd": "截断 SVD"}


def text(value):
    if value is None:
        return "不适用"
    if isinstance(value, float):
        return format(value, ".6g")
    return escape(str(value))


def table(headers, rows):
    return "<div class='scroll'><table><thead><tr>" + "".join("<th>" + text(h) + "</th>" for h in headers) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join("<td>" + text(v) + "</td>" for v in row) + "</tr>" for row in rows) + "</tbody></table></div>"


def details(label, value):
    return "<h3>" + text(label) + "</h3><pre>" + escape(json.dumps(value, ensure_ascii=False, indent=2)) + "</pre>"


def cluster_metrics(item):
    m = item["metrics"]
    return table(["用户数", "非噪声群体数", "噪声比例", "轮廓系数", "DB 指数", "CH 指数"],
                 [[m.get(k) for k in ("rows", "clusters", "noise_fraction", "silhouette", "davies_bouldin", "calinski_harabasz")]])


def report_html(result):
    r = result.report
    utc = lambda v: datetime.fromtimestamp(v, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    parts = ["<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>MovieLens 分析评价报告</title><style>body{max-width:1100px;margin:32px auto;padding:0 24px;color:#252824;font:15px/1.8 'Microsoft YaHei',sans-serif}h1{font-size:28px}h2{margin-top:32px;border-bottom:1px solid #ddd;padding-bottom:8px}h3{font-size:16px}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border:1px solid #ddd;padding:8px;text-align:left;vertical-align:top}th{background:#f3f2ed}pre,code{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}img{max-width:100%;height:auto}.scroll{overflow:auto}.help{color:#64675f}section{break-inside:avoid}li{margin-bottom:8px}@media print{body{margin:0;font-size:11px}h2{break-after:avoid}table{font-size:10px}.help{color:#444}@page{size:A4;margin:15mm}}</style>",
        "<h1>MovieLens 分析评价报告</h1><p class='help'>本页可直接阅读，也可通过浏览器打印（Ctrl+P）另存为 PDF。下载的 HTML 可离线打开，图表已包含在文件中。比例指标取值为 0–1；null 表示不适用。</p>",
        "<h2>数据与切分</h2>", table(["训练评分", "验证评分", "测试评分", "训练截止 T1", "验证截止 T2"],
          [[r["splits"]["train"], r["splits"]["validation"], r["splits"]["test"], utc(r["time_boundaries"]["train_end"]), utc(r["time_boundaries"]["validation_end"])]]),
        "<p>用户画像仅使用训练期信息；合格用户 " + text(r["profiles"]["eligible_users"]) + " 人，历史不足排除 " + text(r["profiles"]["excluded_users"]) + " 人。</p>"]
    for algorithm, item in r["classification"].items():
        parts += ["<section><h2>" + NAMES[algorithm] + " · 分类评价</h2>",
                  table(["分区", "样本数", "F1", "准确率", "精确率", "召回率", "ROC AUC"],
                    [[name] + [item[key].get(k) for k in ("rows", "f1", "accuracy", "precision", "recall", "roc_auc")]
                     for name, key in (("验证集", "validation"), ("测试集", "test"))]),
                  details("实际参数", item["parameters"]), "</section>"]
    for algorithm, item in r["clustering"].items():
        parts += ["<h2>" + NAMES[algorithm] + " · 原始画像分群</h2>", cluster_metrics(item),
                  table(["群体", "人数", "主要类型", "平均历史量", "代表性电影", "解释范围"],
                    [[g["cluster"], g["users"], "、".join(v["genre"] for v in g["top_genres"]), g["mean_history"],
                      "；".join(m["title"] + " (ID " + str(m["movie_id"]) + ")" for m in g["representative_movies"]), g["interpretation"]] for g in item["groups"]]),
                  details("实际参数", item["parameters"])]
    for algorithm, item in r["reduction"].items():
        parts += ["<h2>" + NAMES[algorithm] + " · 降维</h2>",
                  table(["原始维数", "实际维数", "解释方差保留", "重构 MSE", "拟合秒数", "输入数组字节数", "输出数组字节数"],
                    [[item.get(k) for k in ("original_dimensions", "dimensions", "information_retained", "reconstruction_mse", "fit_seconds", "input_array_bytes", "output_array_bytes")]])]
        chart = algorithm + ".svg"
        if chart in result.files:
            image = base64.b64encode(result.path(chart).read_bytes()).decode("ascii")
            parts += ["<img alt='" + NAMES[algorithm] + " 二维图' src='data:image/svg+xml;base64," + image + "'>",
                      "<p class='help'>每点是一名实际训练期用户，仅展示前两个分量；颜色表示原始画像群体。</p>"]
        else:
            parts.append("<p>该结果不足二维，没有可展示的二维图。</p>")
        for comparator, after in item["clustering"].items():
            parts += ["<h3>" + NAMES[comparator] + " 降维前后对照</h3><p>原始画像</p>",
                      cluster_metrics(r["clustering"][comparator]), "<p>降维表示</p>", cluster_metrics(after),
                      "<p>与原始分群的 ARI：" + text(after["adjusted_rand_vs_original"]) + "</p>",
                      details("对照聚类参数", after["parameters"])]
        parts.append(details("降维实际参数", item["parameters"]))
    parts += [details("模型 / 结果版本", result.artifact["ref"]), details("清洗数据版本", r["dataset_ref"]),
              details("配置版本", r["config_refs"]), details("软件版本", r["software"]),
              "<h2>未验证内容、局限与解释范围</h2><ul>" + "".join("<li>" + text(v) + "</li>" for v in r["limitations"]) + "</ul></html>"]
    return "".join(parts)
