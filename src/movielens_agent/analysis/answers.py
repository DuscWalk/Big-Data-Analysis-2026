"""Concise Agent answers derived exclusively from actual registered results."""

NAMES = {'decision_tree': '决策树', 'svm': 'SVM', 'kmeans': 'K-Means', 'dbscan': 'DBSCAN', 'pca': 'PCA', 'svd': '截断 SVD'}

def number(value):
    return f'{value:.4f}' if isinstance(value, (int, float)) else '不适用'

def render(data):
    value = data['value']
    if 'sources' in value:
        return ('清洗数据已就绪，可以选择算法并提出问题。' if value['sources'] else '数据不可用：请先导入清洗数据和匹配的评估依据。')
    if 'report' in value:
        report = value['report']
        if value.get('section') == 'limitations':
            lines = []
            if report['classification']:
                lines.append('预测针对已发生评分条件下的高分标签，不能证明真实偏好或推荐效果。')
                for name in report['classification']:
                    lines.append('决策树的概率未经校准。' if name == 'decision_tree' else 'SVM 返回决策分数，不能当作概率。')
            if report['clustering'] and not report['reduction']:
                lines.append('分群只描述训练期历史，不代表真实身份、固定偏好或后续行为。')
                lines.append('轮廓系数等内部指标不能证明群体真实存在或有业务价值。')
                if 'dbscan' in report['clustering']:
                    lines.append('噪声点不参与簇质量指标，必须同时查看噪声覆盖率。')
            if report['reduction']:
                lines.append('解释方差衡量线性投影信息，不能等同于业务信息保留；图中只显示前两个分量。')
                lines.append('降维只描述训练期用户画像，不反映之后的偏好变化；不同空间的聚类指标不能直接判定算法优劣。')
            if report.get('quality_evidence_kind') == 'archived_verification_summary':
                lines.append('质量依据是原任务的归档验收摘要；原 ZIP 未包含 quality.json 的逐项明细。')
            return '\n\n'.join(lines) or '\n\n'.join(report['limitations'])
        if value.get('section') == 'parameters':
            lines = []
            for section in ('classification', 'clustering', 'reduction'):
                for name, item in report[section].items():
                    params = '，'.join(f'{key}={value}' for key, value in item['parameters'].items())
                    lines.append(f'{NAMES[name]} 的实际参数：{params}。')
            return '\n\n'.join(lines) or '所选算法尚无已登记参数。'
        lines = []
        for name, item in report['classification'].items():
            metric = item['test']
            lines.append(f"{NAMES[name]}：测试 F1 {number(metric.get('f1'))}，准确率 {number(metric.get('accuracy'))}，ROC AUC {number(metric.get('roc_auc'))}。")
        for name, item in report['clustering'].items():
            metric = item['metrics']
            lines.append(f"{NAMES[name]}：{metric['clusters']} 个非噪声群体；噪声比例 {metric['noise_fraction']:.1%}；轮廓系数 {number(metric['silhouette'])}。")
        for name, item in report['reduction'].items():
            lines.append(f"{NAMES[name]}：{item['original_dimensions']} → {item['dimensions']} 维；解释方差保留 {item['information_retained']:.1%}；重构误差 {number(item['reconstruction_mse'])}。")
        lines += ['这些指标来自实际评价。预测不代表真实偏好已经得到验证；聚类和降维只是训练期数据的统计描述。']
        return '\n\n'.join(lines)
    name = NAMES[value['algorithm']]
    if 'prediction' in value:
        label = '高分（评分不低于 4）' if value['prediction'] else '低于 4 分'
        score = (f"决策分数 {value['score']:+.4f}（不是概率）" if value['score_kind'] == 'decision_score'
                 else f"未校准的高分概率 {value['score']:.1%}")
        text = f"{name}预测：用户 {value['user_id']} 对电影 {value['movie_id']} 为{label}。\n{score}。"
        if value['history_insufficient']:
            text += '\n这名用户的训练期历史不足，预测可靠性有限。'
        return text
    evaluation = value['evaluation']
    lines = [name + ' 的实际分析结果：']
    for item in value['items'][:20]:
        if 'cluster' in item:
            state = '噪声点，未归入稳定群体' if item['noise'] else f"群体 {item['cluster']}"
            lines.append(f"用户 {item['user_id']}：{state}。")
    for item in value['unavailable']:
        lines.append(f"用户 {item['user_id']}：{'训练期历史不足' if item['status'] == 'history_insufficient' else '用户不存在'}。")
    if 'information_retained' in evaluation:
        lines += [f"画像从 {evaluation['original_dimensions']} 维压缩到 {evaluation['dimensions']} 维，保留 {evaluation['information_retained']:.1%} 的解释方差。二维图只显示前两维。"]
        for algorithm, comparison in evaluation['clustering'].items():
            metric = comparison['metrics']
            lines.append(f"降维后的 {NAMES[algorithm]}：{metric['clusters']} 个非噪声群体，噪声比例 {metric['noise_fraction']:.1%}，轮廓系数 {number(metric['silhouette'])}。")
    else:
        metric = evaluation['metrics']
        lines.append(f"整体为 {metric['clusters']} 个非噪声群体，噪声比例 {metric['noise_fraction']:.1%}。")
        for group in evaluation['groups'][:8]:
            if group['noise']: continue
            genres = '、'.join(item['genre'] for item in group['top_genres'])
            lines.append(f"群体 {group['cluster']}：{group['users']} 人，常见观影类型为 {genres}。")
    return '\n\n'.join(lines)
