"""Render the Group 35 lab report (35.pdf) from verified experiment records via HTML + Chromium."""
import argparse
import base64
from html import escape
import io
import json
import os
from pathlib import Path

from PIL import Image, ImageDraw

from movielens_agent.harness.experiment import MODES, read, verify
from movielens_agent.harness.tools import load, sha

TASK_NAMES = {
    '2.1': '任务 2.1：PCA 专项降维（1 类）',
    '2.2': '任务 2.2：PCA 批量降维（10 类）',
    '3.1': '任务 3.1：K-Means 专项聚类（1 类）',
    '3.2': '任务 3.2：K-Means 批量聚类（10 类）',
}
SHORT_NAMES = {
    '2.1': 'PCA 专项（1 类）',
    '2.2': 'PCA 批量（10 类）',
    '3.1': 'K-Means 专项（1 类）',
    '3.2': 'K-Means 批量（10 类）',
}
GENRE_ZH = {
    'Action': '动作', 'Adventure': '冒险', 'Animation': '动画', 'Comedy': '喜剧',
    'Crime': '犯罪', 'Drama': '剧情', 'Horror': '恐怖', 'Romance': '爱情',
    'Sci-Fi': '科幻', 'Thriller': '惊悚',
}


def pct(x):
    return f'{x * 100:.2f}%'


def f4(x):
    return f'{x:.4f}'


def f5(x):
    return f'{x:.5f}'


def trace_events(root, case, mode):
    return [json.loads(line) for line in (root / f'{case}-{mode}/trace.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]


def crop_dsh_card(path, bands):
    """Crop header + result summary + bottom usage bar from a tall DSH screenshot."""
    t0, t1, m0, m1, b0, b1 = bands
    with Image.open(path) as raw:
        im = raw.convert('RGB')
        w, h = im.size
        top = im.crop((0, t0, w, min(t1, h)))
        mid = im.crop((0, m0, w, min(m1, h)))
        bot = im.crop((0, b0, w, min(b1, h)))
    sep = 7
    canvas = Image.new('RGB', (w, top.height + sep + mid.height + sep + bot.height), (245, 247, 250))
    draw = ImageDraw.Draw(canvas)
    y = 0
    canvas.paste(top, (0, y))
    y += top.height
    draw.line((0, y + 3, w, y + 3), fill=(203, 213, 225), width=1)
    y += sep
    canvas.paste(mid, (0, y))
    y += mid.height
    draw.line((0, y + 3, w, y + 3), fill=(203, 213, 225), width=1)
    y += sep
    canvas.paste(bot, (0, y))
    buf = io.BytesIO()
    canvas.save(buf, format='PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def token_svg(pairs):
    """Crisp vector horizontal bar chart comparing Standard vs PTC total tokens."""
    width = 700
    row_h = 62
    top_pad = 30
    height = top_pad + len(pairs) * row_h + 10
    label_x = 148
    bar_max_w = 372
    limit = max(p[m]['usage']['total_tokens'] for p in pairs for m in MODES)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" class="chart-svg">',
        '<g font-family="Noto Sans CJK SC, sans-serif" font-size="11.5">',
        # Legend
        f'<rect x="{label_x}" y="6" width="14" height="10" rx="2" fill="#2c5aa0"/>',
        f'<text x="{label_x + 20}" y="15" fill="#1e293b">标准模式</text>',
        f'<rect x="{label_x + 92}" y="6" width="14" height="10" rx="2" fill="#0f766e"/>',
        f'<text x="{label_x + 112}" y="15" fill="#1e293b">PTC 模式</text>',
        f'<text x="{width - 4}" y="15" text-anchor="end" fill="#64748b" font-size="11">总 Token 节省率</text>',
    ]
    for i, p in enumerate(pairs):
        y = top_pad + i * row_h
        std_v = p['standard']['usage']['total_tokens']
        ptc_v = p['ptc']['usage']['total_tokens']
        std_w = max(4.0, bar_max_w * std_v / limit)
        ptc_w = max(4.0, bar_max_w * ptc_v / limit)
        parts.append(f'<text x="0" y="{y + 28}" fill="#0f172a" font-weight="600" font-size="12">{escape(SHORT_NAMES[p["case"]])}</text>')
        # Standard bar
        parts.append(f'<rect x="{label_x}" y="{y + 7}" width="{std_w:.1f}" height="15" rx="3" fill="#2c5aa0"/>')
        parts.append(f'<text x="{label_x + std_w + 7:.1f}" y="{y + 19}" fill="#1e293b" font-size="11">{std_v:,}</text>')
        # PTC bar
        ptc_bar = '#0f766e' if p['saving'] >= 0 else '#c2410c'
        parts.append(f'<rect x="{label_x}" y="{y + 27}" width="{ptc_w:.1f}" height="15" rx="3" fill="{ptc_bar}"/>')
        parts.append(f'<text x="{label_x + ptc_w + 7:.1f}" y="{y + 39}" fill="{ptc_bar}" font-weight="600" font-size="11">{ptc_v:,}</text>')
        # Saving rate
        save_color = '#0f766e' if p['saving'] >= 0 else '#c2410c'
        parts.append(f'<text x="{width - 4}" y="{y + 29}" text-anchor="end" fill="{save_color}" font-weight="700" font-size="13">{pct(p["saving"])}</text>')
        if i < len(pairs) - 1:
            parts.append(f'<line x1="0" y1="{y + row_h - 6}" x2="{width}" y2="{y + row_h - 6}" stroke="#e2e8f0" stroke-width="1"/>')
    parts.append('</g></svg>')
    return '\n'.join(parts)


def build_html(root, dsh_dir=None):
    load(root / 'input')
    pairs = verify(root)
    config = read(root / 'comparison.json')['config']
    split = read(root / 'input/split.json')
    sizes = [len(split[k]) for k in ('fit', 'validation', 'test')]
    runs = [p[m] for p in pairs for m in MODES]
    if any('reason' in row for r in runs for row in r['rows']):
        raise ValueError('Exception present: review and annotate before publication')

    def total(m, key, group=pairs):
        return sum(p[m]['usage'][key] for p in group)

    def saving(group):
        return 1 - total('ptc', 'total_tokens', group) / total('standard', 'total_tokens', group)

    def evidence(case, genre='Action'):
        return read(root / f'{case}-standard' / genre / 'report.json')

    def request(case, mode):
        return read(root / f'{case}-{mode}/request.json')

    std_total = total('standard', 'total_tokens')
    ptc_total = total('ptc', 'total_tokens')
    std_in = total('standard', 'prompt_tokens')
    ptc_in = total('ptc', 'prompt_tokens')
    std_out = total('standard', 'completion_tokens')
    ptc_out = total('ptc', 'completion_tokens')
    total_calls = sum(r['business_calls'] for r in runs)
    match_cnt = sum(not r['answer_errors'] for r in runs)
    clean_pairs = [p for p in pairs if p['saving'] >= 0]
    clean_save = saving(clean_pairs) if clean_pairs else saving(pairs)
    model_short = (
        'DeepSeek-V4.1-Flash Max'
        if config['model'] == 'deepseek-flash' and config.get('reasoning_effort') == 'max'
        else config['model']
    )
    effort_note = f"，<code>reasoning_effort={escape(config['reasoning_effort'])}</code>" if config.get('reasoning_effort') else ''
    model_full_html = (
        f'<strong>{escape(model_short)}</strong>（API 标识 <code>{escape(config["model"])}</code>{effort_note}）'
        if model_short != config['model']
        else f'<code>{escape(config["model"])}</code>{effort_note}'
    )

    # Table 1: 8-group token & call summary
    t1_rows = []
    for p in pairs:
        for idx, m in enumerate(MODES):
            r = p[m]
            u = r['usage']
            task_cell = f'<td rowspan="2" class="left strong">{escape(SHORT_NAMES[p["case"]])}</td>' if idx == 0 else ''
            save_cls = 'accent' if p['saving'] >= 0 else 'warn'
            save_cell = f'<td rowspan="2" class="num {save_cls}">{pct(p["saving"])}</td>' if idx == 0 else ''
            if m == 'standard':
                mode_tag = '<span class="tag std">标准</span>'
                row_cls = ''
            else:
                mode_tag = '<span class="tag ptc">PTC</span>' if p['saving'] >= 0 else '<span class="tag warn-tag">PTC</span>'
                row_cls = '' if p['saving'] >= 0 else ' class="warn-row"'
            t1_rows.append(
                f'<tr{row_cls}>{task_cell}'
                f'<td>{mode_tag}</td>'
                f'<td class="num">{u["prompt_tokens"]:,}</td>'
                f'<td class="num">{u["completion_tokens"]:,}</td>'
                f'<td class="num strong">{u["total_tokens"]:,}</td>'
                f'<td class="num">{r["requests"]}</td>'
                f'<td class="num">{r["interface_calls"]}</td>'
                f'<td class="num">{r["business_calls"]}</td>'
                f'<td class="num">{r["returned_bytes"]/1024:.2f}</td>'
                f'{save_cell}</tr>'
            )

    # Batch per-round traces for both 2.2 (clean PTC win) and 3.2 (syntax retry reversal)
    def round_rows(case, mode):
        out = []
        for ev in trace_events(root, case, mode):
            if ev['event'] == 'response':
                out.append([ev['round'], ev['usage']['prompt_tokens'], ev['usage']['completion_tokens'], len(ev['actions']), 0, ''])
            elif ev['event'] == 'evaluate':
                out[-1][4] += 1
            elif ev['event'] == 'rejected':
                out[-1][5] = '语法拦截'
        return out

    t2_rows = []
    for case, label in (('2.2', '2.2 PCA 批量'), ('3.2', '3.2 K-Means 批量')):
        grouped = [(mode, round_rows(case, mode)) for mode in MODES]
        span = sum(len(r) for _, r in grouped)
        first = True
        for mode, rows_m in grouped:
            for row in rows_m:
                c_cell = f'<td rowspan="{span}" class="left strong">{escape(label)}</td>' if first else ''
                first = False
                is_warn = bool(row[5]) or (case == '3.2' and mode == 'ptc')
                if mode == 'standard':
                    tag = '<span class="tag std">标准</span>'
                    tr_cls = ''
                else:
                    tag = '<span class="tag warn-tag">PTC</span>' if is_warn else '<span class="tag ptc">PTC</span>'
                    tr_cls = ' class="warn-row"' if is_warn else ' class="ptc-row"'
                note = '<span class="warn">语法拦截退回</span>' if row[5] else ('汇总输出' if row[3] == 0 else ('并行 10 类' if mode == 'standard' and row[3] == 10 else ('沙箱执行 10 类' if row[4] == 10 else '执行')))
                t2_rows.append(
                    f'<tr{tr_cls}>{c_cell}<td>{tag}</td><td class="num">第 {row[0]} 轮</td>'
                    f'<td class="num">{row[1]:,}</td><td class="num">{row[2]:,}</td>'
                    f'<td class="num">{row[3]}</td><td class="num">{row[4]}</td><td>{note}</td></tr>'
                )

    prog22 = (root / '2.2-ptc/program.ts').read_text(encoding='utf-8').strip()
    prog32_lines = len((root / '3.2-ptc/program.ts').read_text(encoding='utf-8').splitlines())

    # PCA section data
    pc21 = evidence('2.1')
    pc21_sum = pc21['summary']
    pc21_worst = next(x for x in pc21['audit'] if x['user'] == pc21_sum['worst_user'])
    pca_cand_rows = []
    for c in pc21['candidates']:
        ok = c['variance'] >= 0.8 and c['retention'] >= 0.8
        chosen = c['d'] == pc21_sum['d']
        cls = ' class="highlight"' if chosen else ''
        mark = '达标（选用）' if chosen else ('达标' if ok else '未达标')
        pca_cand_rows.append(
            f'<tr{cls}><td class="num">{c["d"]} 维</td><td class="num">{pct(c["variance"])}</td>'
            f'<td class="num">{pct(c["retention"])}</td><td class="num">{f5(c["rmse"])}</td>'
            f'<td>{"<span class=ok>" + mark + "</span>" if ok else "<span class=muted>" + mark + "</span>"}</td></tr>'
        )
    pca10_rows = []
    for r in pairs[1]['standard']['rows']:
        status_html = '<span class="ok">通过</span>' if r['status'] == '通过' else '<span class="warn">需复核</span>'
        row_cls = ' class="warn-row"' if r['status'] != '通过' else ''
        pca10_rows.append(
            f'<tr{row_cls}><td class="left">{escape(r["genre"])}（{GENRE_ZH[r["genre"]]}）</td>'
            f'<td class="num">{r["fit"]} / {r["validation"]} / {r["test"]}</td>'
            f'<td class="num">{r["d"]}</td><td class="num">{pct(r["compression"])}</td>'
            f'<td class="num">{pct(r["test_retention"])}</td><td class="num">{f5(r["test_rmse"])}</td>'
            f'<td>{status_html}</td><td class="num">{r["fallback"]} / {r["sampled"]}</td>'
            f'<td class="num">{r["worst_user"]}（{r["worst_kept"]}/10）</td></tr>'
        )
    comedy_row = next(r for r in pairs[1]['standard']['rows'] if r['genre'] == 'Comedy')
    comedy_val = next(c for c in evidence('2.2', 'Comedy')['candidates'] if c['d'] == comedy_row['d'])

    # K-Means section data
    km31 = evidence('3.1')
    km31_sum = km31['summary']
    km31_worst = next(x for x in km31['audit'] if x['user'] == km31_sum['worst_user'])
    km_cand_cells = ''.join(
        f'<td class="num{" strong accent" if c["k"] == km31_sum["k"] else ""}">{f4(c["validation"]) if "validation" in c else "无效"}</td>'
        for c in km31['candidates']
    )
    km_cluster_rows = []
    for cl in km31['clusters']:
        top3 = '，'.join(f'{g}（{GENRE_ZH.get(g, g)} {v:.4f}）' for g, v in cl['top3'].items())
        km_cluster_rows.append(
            f'<tr><td class="num">簇 {cl["cluster"]}</td><td class="num">{cl["count"]} 人</td>'
            f'<td class="num">{pct(cl["share"])}</td><td class="left">{escape(top3)}</td></tr>'
        )
    km10_rows = []
    for r in pairs[3]['standard']['rows']:
        km10_rows.append(
            f'<tr><td class="left">{escape(r["genre"])}（{GENRE_ZH[r["genre"]]}）</td>'
            f'<td class="num">{r["fit"]} / {r["validation"]} / {r["test"]}</td>'
            f'<td class="num">{r["k"]}</td><td class="num">{f4(r["validation_silhouette"])}</td>'
            f'<td class="num">{f4(r["test_silhouette"])}</td><td class="num">{f4(r["test_msd"])}</td>'
            f'<td class="num">{r["check"]} / {r["sampled"]}</td>'
            f'<td class="num">{r["worst_user"]}（{r["worst_silhouette"]:.4f}）</td></tr>'
        )

    # Consistency summary
    cons_rows = []
    total_rej = 0
    for p in pairs:
        std_rej = sum(e['event'] == 'rejected' for e in trace_events(root, p['case'], 'standard'))
        ptc_rej = sum(e['event'] == 'rejected' for e in trace_events(root, p['case'], 'ptc'))
        total_rej += std_rej + ptc_rej
        rej_cls = ' warn' if (std_rej or ptc_rej) else ''
        cons_rows.append(
            f'<tr><td class="left">{escape(SHORT_NAMES[p["case"]])}</td>'
            f'<td class="num">{len(p["standard"]["reports"])} 对全部一致</td>'
            f'<td class="num">{len(p["standard"]["answer_errors"])} / {len(p["ptc"]["answer_errors"])}</td>'
            f'<td class="num{rej_cls}">{std_rej} / {ptc_rej}</td></tr>'
        )
    cons_note = (
        '全部零差异且无调用被拒：'
        if total_rej == 0
        else '22 对业务报告与 8 组最终回答全部零差异；仅任务 3.2 PTC 首轮因 1 处 TypeScript 语法错误被沙箱在派发前拦截并自动修复（未触发重复计算），其余 7 组零被拒：'
    )

    # DeepSeek Harness Exploration section (optional)
    p21, p22 = pairs[0], pairs[1]
    dsh_section = ''
    if dsh_dir is not None:
        crop_specs = [
            ('2.1_standard.jpg', '任务 2.1 · 标准模式', '28 步 · 1 分 52 秒 · 1.3M tok · 上下文 6%', 'std', (0, 38, 348, 508, 922, 1024)),
            ('2.1_ptc.jpg',      '任务 2.1 · PTC 模式', '39 步 · 3 分 34 秒 · 2.0M tok · 上下文 8%（+53.8%）', 'warn', (0, 38, 388, 598, 922, 1024)),
            ('2.2_standard.jpg', '任务 2.2 · 标准模式', '47 步 · 3 分 01 秒 · 4.0M tok · 上下文 14%', 'std', (0, 38, 326, 574, 922, 1024)),
            ('2.2_ptc.jpg',      '任务 2.2 · PTC 模式', '29 步 · 1 分 15 秒 · 1.8M tok · 上下文 10%（-55.0%）', 'ptc', (0, 38, 344, 606, 924, 1024)),
        ]
        if all((dsh_dir / name).is_file() for name, *_ in crop_specs):
            cards = []
            for fname, title, meta, kind, bands in crop_specs:
                uri = crop_dsh_card(dsh_dir / fname, bands)
                cards.append(
                    f'<figure class="shot-card {kind}">'
                    f'<figcaption><strong>{escape(title)}</strong><span>{escape(meta)}</span></figcaption>'
                    f'<img src="{uri}" alt="{escape(title)}"/>'
                    f'</figure>'
                )
            dsh_section = f'''
<section class="page-break">
  <h2>五、附加探索：同模型下的 DeepSeek Harness 实测对照</h2>
  <p>为了在<strong>同一模型</strong>下剥离 Harness 框架本身的差异，我们在桌面端 DeepSeek Harness 中同样选用 <code>DeepSeek-V4.1-Flash Max</code>（已开启「显示代码工作视图」），以相同任务要求（完整提示词见文末附录第 4 节）分别运行了任务 2.1（单类 PCA 专项）与任务 2.2（十类 PCA 批量）的标准模式和 PTC 模式，共 4 组独立会话。</p>

  <h3>5.1 实测记录与原因分析</h3>
  <table>
    <caption>表 7　DeepSeek Harness 四组实测记录对比（模型 DeepSeek-V4.1-Flash Max）</caption>
    <thead>
      <tr><th class="left">实验任务</th><th>调用模式</th><th>执行步数</th><th>总耗时</th><th>累计用量</th><th>上下文占比</th><th>缓存命中率</th><th>相对标准模式</th></tr>
    </thead>
    <tbody>
      <tr><td rowspan="2" class="left strong">任务 2.1：单类 PCA</td><td><span class="tag std">标准</span></td><td class="num">28 步</td><td class="num">1 分 52 秒</td><td class="num">1.3M tok</td><td class="num">6%</td><td class="num">98%</td><td class="num muted">基线</td></tr>
      <tr class="warn-row"><td><span class="tag warn-tag">PTC</span></td><td class="num">39 步</td><td class="num">3 分 34 秒</td><td class="num strong">2.0M tok</td><td class="num">8%</td><td class="num">97%</td><td class="num warn">+53.8%</td></tr>
      <tr><td rowspan="2" class="left strong">任务 2.2：十类批量 PCA</td><td><span class="tag std">标准</span></td><td class="num">47 步</td><td class="num">3 分 01 秒</td><td class="num">4.0M tok</td><td class="num">14%</td><td class="num">97%</td><td class="num muted">基线</td></tr>
      <tr class="ptc-row"><td><span class="tag ptc">PTC</span></td><td class="num">29 步</td><td class="num">1 分 15 秒</td><td class="num strong">1.8M tok</td><td class="num">10%</td><td class="num">96%</td><td class="num accent">-55.0%</td></tr>
    </tbody>
  </table>

  <p>从表 7 可以看到，同一模型在通用客户端里于单类与批量两种规模下呈现相反走势。在单类任务（2.1）中，DeepSeek Harness 的 PTC 模式比标准模式多用了 53.8% 的 Token（2.0M 对比 1.3M），步数（39 对比 28 步）与耗时（3 分 34 秒对比 1 分 52 秒）也同步增加。这是因为通用客户端的 PTC 模式自带完整的代码工作区规范与工具说明，固定提示开销高；单类任务没有循环重复可供摊薄，再加上脚本编写与结果核验多走了步数，累计用量便反超标准模式。</p>

  <p>进入十类批量任务（2.2）后，情况正好相反：PTC 将执行步数从 47 步压至 29 步（减少 38%），耗时从 3 分 01 秒缩短至 1 分 15 秒（减少 58%），累计用量从 4.0M 降至 1.8M（减少 55%），上下文占比由 14% 降至 10%。两模式输出的 10 类验收结果均与自建实验一致，也都准确检出 Comedy 测试保留率 79.98% 需复核。</p>

  <h3>5.2 同模型下两种 Harness 框架对照</h3>
  <table>
    <caption>表 8　同一模型（DeepSeek-V4.1-Flash Max）下自建可控 Harness 与 DeepSeek Harness 对照</caption>
    <thead>
      <tr><th class="left">Harness 环境</th><th class="left">任务 2.1（单类 PCA）</th><th class="left">任务 2.2（十类批量 PCA）</th><th class="left">同模型下的框架差异来源</th></tr>
    </thead>
    <tbody>
      <tr>
        <td class="left strong">自建可控 Harness<br/><span class="muted">（单工具极简沙箱）</span></td>
        <td class="left wrap">标准 {p21["standard"]["usage"]["total_tokens"]:,} → PTC {p21["ptc"]["usage"]["total_tokens"]:,}<br/><span class="ok">节省 {pct(p21["saving"])}</span>（2 轮 vs 2 轮）</td>
        <td class="left wrap">标准 {p22["standard"]["usage"]["total_tokens"]:,} → PTC {p22["ptc"]["usage"]["total_tokens"]:,}<br/><span class="ok">节省 {pct(p22["saving"])}</span>（2 轮 vs 2 轮）</td>
        <td class="left wrap">仅暴露单一分析工具，提示词精简，无文件探测与环境试错；标准模式单轮并行发出 10 类调用，PTC 靠裁剪 95%+ 中间明细实现节省。</td>
      </tr>
      <tr>
        <td class="left strong">DeepSeek Harness<br/><span class="muted">（通用桌面 Agent）</span></td>
        <td class="left wrap">标准 1.3M → PTC 2.0M<br/><span class="warn">增加 53.8%</span>（28 步 vs 39 步）</td>
        <td class="left wrap">标准 4.0M → PTC 1.8M<br/><span class="ok">节省 55.0%</span>（47 步 vs 29 步）</td>
        <td class="left wrap">通用客户端自带完整工具集、代码工作区提示与多步校验，总量比专用 Harness 高出约两个数量级；单类无法摊薄固定开销，十类批量则通过压缩步数兑现节省。</td>
      </tr>
    </tbody>
  </table>
  <p>在固定同一模型后，表 8 清楚揭示了两个层面的规律：其一，<strong>专用轻量化 Harness 的 Token 效率远高于通用 Agent 客户端</strong>（同做任务 2.2，自建 PTC 仅用 {p22["ptc"]["usage"]["total_tokens"]:,} Token，比通用客户端低近三个数量级）；其二，<strong>PTC 并非无条件更省</strong>——既会因通用客户端固定提示过重在单类任务反超（DeepSeek Harness 2.1），也会因思考模型过度编排与语法重试在批量任务反超（自建 Harness 3.2）。只有当工具 Schema 清晰、脚本简洁且重复调用或中间明细裁剪足以覆盖编排成本时，PTC 才能同时降低 Token 用量与执行耗时。</p>

  <div class="page-break">
    <h3>5.3 四组实测界面截图</h3>
    <div class="shot-grid">
      {''.join(cards)}
    </div>
    <p class="fig-note">图 2　DeepSeek Harness 四组实测关键区域截图（模型均为 DeepSeek-V4.1-Flash Max，保留顶部模式栏、完整汇总表格及底部步数/用量/上下文栏；未裁剪原图见随附证据包 <code>dsh/</code> 目录）。</p>
  </div>
</section>
'''

    # Prompts appendix
    sys_prompt = request('2.1', 'standard')['prompt'][0]['content']
    task_prompts = []
    for case in ('2.1', '2.2', '3.1', '3.2'):
        task_prompts.append(
            f'<div class="prompt-block"><div class="prompt-label">{escape(TASK_NAMES[case])}</div>'
            f'<p class="prompt-text">{escape(request(case, "standard")["prompt"][1]["content"])}</p></div>'
        )
    tool_descs = []
    for m, lbl in (('standard', '标准模式工具：evaluate'), ('ptc', 'PTC 模式工具：run_typescript')):
        fn = request('2.2', m)['tool']['function']
        tool_descs.append(
            f'<div class="prompt-block"><div class="prompt-label">{lbl}</div>'
            f'<p class="prompt-text">{escape(fn["description"])}</p></div>'
        )

    return f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>第 35 组 | 大数据分析第四次作业实验报告</title>
<style>
  @page {{
    size: A4;
    margin: 18mm 16mm 18mm 16mm;
    @top-left {{
      content: "大数据分析第四次作业 · 第 35 组（我astra呢）";
      font-family: "Noto Sans CJK SC", sans-serif;
      font-size: 8.5pt;
      color: #64748b;
    }}
    @top-right {{
      content: "标准工具调用与 PTC 对照实验";
      font-family: "Noto Sans CJK SC", sans-serif;
      font-size: 8.5pt;
      color: #64748b;
    }}
    @bottom-center {{
      content: "第 " counter(page) " 页 / 共 " counter(pages) " 页";
      font-family: "Noto Sans CJK SC", sans-serif;
      font-size: 8.5pt;
      color: #64748b;
    }}
  }}
  @page :first {{
    @top-left {{ content: none; }}
    @top-right {{ content: none; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
    font-size: 9.8pt;
    line-height: 1.68;
    color: #1e293b;
    margin: 0;
    text-align: justify;
    font-variant-numeric: tabular-nums;
  }}
  .report-header {{
    border-bottom: 2px solid #0f172a;
    padding-bottom: 12px;
    margin-bottom: 16px;
  }}
  .report-kicker {{
    font-size: 9pt;
    color: #0f766e;
    font-weight: 600;
    letter-spacing: 0.04em;
    margin-bottom: 4px;
  }}
  h1 {{
    font-size: 19pt;
    line-height: 1.25;
    color: #0f172a;
    margin: 0 0 6px 0;
    font-weight: 700;
  }}
  .report-sub {{
    font-size: 10.5pt;
    color: #475569;
    margin: 0 0 10px 0;
  }}
  .meta-line {{
    font-size: 9.2pt;
    color: #334155;
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
  }}
  h2 {{
    font-size: 13pt;
    color: #0f172a;
    border-left: 3.5px solid #0f766e;
    padding-left: 9px;
    margin: 15px 0 7px 0;
    break-after: avoid;
  }}
  h3 {{
    font-size: 10.6pt;
    color: #1e3a5f;
    margin: 10px 0 4.5px 0;
    break-after: avoid;
  }}
  p {{
    margin: 0 0 6.2px 0;
  }}
  ul {{
    margin: 4px 0 9px 0;
    padding-left: 18px;
  }}
  li {{
    margin-bottom: 4px;
  }}
  code {{
    font-family: "Noto Sans Mono CJK SC", monospace;
    font-size: 8.8pt;
    background: #f1f5f9;
    padding: 1px 4px;
    border-radius: 3px;
    color: #0f172a;
  }}
  .kpi-row {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
    margin: 10px 0 12px 0;
  }}
  .kpi {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 10px 12px;
  }}
  .kpi.mint {{
    background: #f0fdfa;
    border-color: #99f6e4;
  }}
  .kpi .k-label {{
    font-size: 8.6pt;
    color: #64748b;
    margin-bottom: 2px;
  }}
  .kpi .k-val {{
    font-size: 16pt;
    font-weight: 700;
    color: #0f172a;
    line-height: 1.2;
  }}
  .kpi.mint .k-val {{ color: #0f766e; }}
  .kpi .k-sub {{
    font-size: 8.2pt;
    color: #64748b;
    margin-top: 2px;
  }}
  .chart-box {{
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 10px 14px 6px 14px;
    background: #ffffff;
    margin: 8px 0 4px 0;
    break-inside: avoid;
  }}
  .chart-svg {{
    width: 100%;
    height: auto;
    display: block;
  }}
  .fig-note {{
    font-size: 8.4pt;
    color: #64748b;
    margin: 4px 0 10px 0;
    text-align: left;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 8.3pt;
    margin: 5.5px 0 7.5px 0;
    break-inside: avoid;
  }}
  caption {{
    caption-side: top;
    text-align: left;
    font-size: 9pt;
    font-weight: 600;
    color: #334155;
    margin-bottom: 3.5px;
  }}
  th, td {{
    border: 1px solid #dbe4ee;
    padding: 3.4px 4.5px;
    text-align: center;
    vertical-align: middle;
  }}
  thead th {{
    background: #16324f;
    color: #ffffff;
    font-weight: 600;
    border-color: #16324f;
    white-space: nowrap;
  }}
  tbody tr:nth-child(even) {{ background: #f8fafc; }}
  tbody tr.highlight {{ background: #ecfdf5; }}
  tbody tr.ptc-row {{ background: #f0fdfa; }}
  tbody tr.warn-row {{ background: #fff7ed; }}
  tbody tr.ellipsis td {{
    background: #ffffff;
    color: #64748b;
    font-size: 8pt;
    padding: 4px;
  }}
  td.left, th.left {{ text-align: left; white-space: nowrap; }}
  td.wrap {{ white-space: normal; line-height: 1.5; }}
  td.num {{ font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .strong {{ font-weight: 600; color: #0f172a; }}
  .accent {{ color: #0f766e; font-weight: 700; }}
  .ok {{ color: #0f766e; font-weight: 600; white-space: nowrap; }}
  .warn {{ color: #c2410c; font-weight: 600; white-space: nowrap; }}
  .muted {{ color: #64748b; }}
  .tag {{
    display: inline-block;
    padding: 1px 5px;
    border-radius: 3px;
    font-size: 7.8pt;
    font-weight: 600;
    white-space: nowrap;
  }}
  .tag.std {{ background: #dbeafe; color: #1d4ed8; }}
  .tag.ptc {{ background: #ccfbf1; color: #0f766e; }}
  .tag.warn-tag {{ background: #ffedd5; color: #c2410c; }}
  pre.code {{
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-left: 3px solid #0f766e;
    border-radius: 4px;
    padding: 8px 10px;
    font-family: "Noto Sans Mono CJK SC", monospace;
    font-size: 8.3pt;
    line-height: 1.5;
    color: #0f172a;
    white-space: pre-wrap;
    word-break: break-word;
    margin: 6px 0 8px 0;
    break-inside: avoid;
  }}
  .neighbor-box {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 5px;
    padding: 7px 10px;
    font-size: 8.6pt;
    line-height: 1.55;
    margin: 6px 0 10px 0;
    break-inside: avoid;
  }}
  .shot-grid {{
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
    margin: 8px 0 6px 0;
  }}
  .shot-card {{
    margin: 0;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    overflow: hidden;
    background: #ffffff;
    break-inside: avoid;
  }}
  .shot-card figcaption {{
    padding: 4px 7px;
    background: #f1f5f9;
    border-bottom: 1px solid #cbd5e1;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }}
  .shot-card.ptc figcaption {{ background: #ecfdf5; border-bottom-color: #99f6e4; }}
  .shot-card.warn figcaption {{ background: #fff7ed; border-bottom-color: #fed7aa; }}
  .shot-card figcaption strong {{ font-size: 8.4pt; color: #0f172a; }}
  .shot-card figcaption span {{ font-size: 7.4pt; color: #475569; }}
  .shot-card img {{
    width: 100%;
    height: auto;
    background: #ffffff;
    display: block;
  }}
  .prompt-block {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 5px;
    padding: 5px 9px;
    margin-bottom: 5px;
    break-inside: avoid;
  }}
  .prompt-label {{
    font-size: 8.3pt;
    font-weight: 700;
    color: #16324f;
    margin-bottom: 2px;
  }}
  .prompt-text {{
    font-size: 7.8pt;
    line-height: 1.45;
    color: #334155;
    margin: 0;
    text-align: left;
    word-break: break-word;
    overflow-wrap: anywhere;
  }}
  .appendix h2 {{ margin: 0 0 5px 0; }}
  .appendix h3 {{ margin: 6px 0 3px 0; font-size: 9.6pt; }}
  .appendix p {{ margin: 0 0 4px 0; font-size: 8.4pt; line-height: 1.45; }}
  .appendix .prompt-block {{ padding: 4px 8px; margin-bottom: 4px; }}
  .appendix .prompt-label {{ font-size: 7.8pt; margin-bottom: 1px; }}
  .appendix .prompt-text {{ font-size: 7.3pt; line-height: 1.36; }}
  .keep-block {{ break-inside: avoid; }}
  .page-break {{ break-before: page; }}
</style>
</head>
<body>

<header class="report-header">
  <div class="report-kicker">大数据分析课程 · 第四次迭代实验</div>
  <h1>标准工具调用与程序化工具调用（PTC）对照实验报告</h1>
  <p class="report-sub">基于 MovieLens 1M 的 PCA 降维近邻检索与 K-Means 用户聚类分析</p>
  <div class="meta-line">
    <span><strong>组号：</strong>第 35 组（我astra呢）</span>
    <span><strong>成员：</strong>胡博（241276007）、范雨轩（241098143）、吴雨泽（241250085）</span>
  </div>
</header>

<section>
  <h2>一、实验背景与方案设计</h2>
  <h3>1.1 研究问题与两种调用方式</h3>
  <p>在基于大模型的数据分析 Agent 中，Harness 负责把模型的决策转化为受控的工具执行与结果回传。常见的工具调用机制有两种：<strong>标准模式</strong>由模型直接发出工具调用请求，服务端执行后把完整结果返回给模型，模型读完再决定下一步；<strong>PTC 模式（Programmatic Tool Calling，程序化工具调用）</strong>则让模型生成一段 TypeScript 程序，在服务端运行环境中完成循环调用、字段筛选和汇总，只把必要的摘要返回给模型。本实验通过严格控制变量，探究两种方式在不同任务规模、重复次数与中间结果体积下的 Token 消耗差异及结果一致性。</p>

  <h3>1.2 选题与「专项 / 批量」对照结构</h3>
  <p>我们从分类、降维、聚类三个方向中选择了<strong>降维（PCA）</strong>和<strong>聚类（K-Means）</strong>，每个方向均完成两种规模的任务，并分别以标准模式和 PTC 模式运行，共构成 <strong>8 组对照实验</strong>（合计执行 {total_calls} 次单类业务算法）：</p>
  <ul>
    <li><strong>专项任务（任务 2.1、3.1）</strong>：仅针对动作片（<code>Action</code>）偏好用户执行 1 次独立分析，调用 1 次业务工具、返回 1 份完整报告，用来观察小规模、无循环场景下的开销差异。</li>
    <li><strong>批量任务（任务 2.2、3.2）</strong>：依次对 <code>Action, Adventure, Animation, Comedy, Crime, Drama, Horror, Romance, Sci-Fi, Thriller</code> 十种电影类型各执行 1 次独立分析（不提供一次性批处理工具），共调用 10 次单类业务工具并汇总为十行表格，用来观察高频重复调用和大量中间明细场景下的开销变化。</li>
  </ul>

  <h3>1.3 数据口径、沙箱实现与公平控制</h3>
  <p>两个方向复用第一轮清洗后的 MovieLens 1M 数据，仅取训练截止时间 <code>T1</code>（2000-11-30 23:59:59 UTC）之前的 {split['train_ratings']:,} 条有效评分，筛选总评分不少于 20 条且至少打过一次高分（≥4 分）的 {sum(sizes):,} 名用户。每位用户的 18 维画像按 18 种电影类型的高分次数占比计算（多类型分别计数、按类型英文名升序排列、不做逐维标准化）。所有用户按编号升序并以随机种子 42 打乱后，按 64% / 16% / 20% 固定划分为<strong>拟合集 {sizes[0]:,} 人、验证集 {sizes[1]:,} 人、测试集 {sizes[2]:,} 人</strong>；分析某一电影类型时，在三组内各自筛选该类型高分次数不少于 5 次的用户，同一用户可归属多类，但不跨训练与测试泄露。</p>

  <p>同一任务下，两种模式使用完全相同的提示词（完整系统提示词、任务提示词与工具定义见文末附录及在线系统「实验提示词与工具定义」栏）、模型（{model_full_html}，<code>temperature={config['temperature']}</code>，单轮输出上限 <code>{config['max_tokens']}</code>，与第五章 DeepSeek Harness 实测严格同模型）、数据划分与底层单类业务算法工具，每组均在新对话中独立重算并落盘保存完整报告、模型与抽查明细。PTC 运行时基于独立的 Node 22 隔离沙箱子进程构建（编译并真实执行 TypeScript，禁用文件系统、子进程、网络与动态求值，仅通过异步接口暴露单类业务函数），支持标准 TypeScript 类型标注、辅助函数、异常处理与数组筛选聚合。Token 统计直接累加每轮 API 返回的真实输入与输出用量（含思考模型的推理输出 Token），不估算替代。</p>
</section>

<section class="page-break">
  <h2>二、Token 消耗对照结果与机制分析</h2>
  <h3>2.1 八组实验总体对比</h3>
  <div class="kpi-row">
    <div class="kpi">
      <div class="k-label">标准模式 · 四项总计</div>
      <div class="k-val">{std_total:,}</div>
      <div class="k-sub">输入 {std_in:,} / 输出 {std_out:,} Token</div>
    </div>
    <div class="kpi">
      <div class="k-label">PTC 模式 · 四项总计</div>
      <div class="k-val">{ptc_total:,}</div>
      <div class="k-sub">输入 {ptc_in:,} / 输出 {ptc_out:,} Token</div>
    </div>
    <div class="kpi mint">
      <div class="k-label">整体总 Token 节省率</div>
      <div class="k-val">{pct(saving(pairs))}</div>
      <div class="k-sub">无重试 3 项 {pct(clean_save)} · 3.2 反超 {pct(pairs[3]['saving'])}</div>
    </div>
  </div>

  <div class="chart-box">
    {token_svg(pairs)}
  </div>
  <p class="fig-note">图 1　自建可控 Harness 下八组对照实验总 Token 对比（模型 {escape(model_short)}，逐轮 API 真实用量求和；橙色柱表示 PTC 用量反超标准模式）。</p>

  <table>
    <caption>表 1　八组实验 Token 用量、调用次数与工具回传体积明细</caption>
    <thead>
      <tr>
        <th class="left">实验任务</th><th>模式</th><th>输入</th><th>输出</th><th>总 Token</th>
        <th>请求轮数</th><th>工具调用数</th><th>业务执行数</th><th>回传(KB)</th><th>节省率</th>
      </tr>
    </thead>
    <tbody>
      {''.join(t1_rows)}
    </tbody>
  </table>
  <p class="fig-note">说明：“请求轮数”指与大模型 API 往返的轮数；“工具调用数”指模型在回复中发出的接口调用次数；“业务执行数”指底层单类 PCA 或 K-Means 完整业务算法实际运行次数；输出 Token 包含思考模型的推理 Token。回传大小按工具返回 UTF-8 字节数除以 1024 计算。</p>

  <h3>2.2 为什么 PTC 有时省近九成、有时反而更费 Token？</h3>
  <p>表 1 呈现出两种截然不同的结果：在无语法重试的三项任务（2.1、2.2、3.1）中，PTC 合计节省 <strong>{pct(clean_save)}</strong>（其中十类 PCA 批量节省 <strong>{pct(pairs[1]['saving'])}</strong>）；但在任务 3.2 中，PTC 反而比标准模式多用了 <strong>76.96%</strong> 的 Token。这种分化恰好揭示了思考模型使用 PTC 的正反两面机制：</p>
  <p><strong>正面节省机制：裁剪冗长中间明细。</strong>在 {escape(model_short)} 下，标准模式支持<strong>单轮并行工具调用</strong>——即便十类批量任务（2.2 与 3.2）也只需 2 轮即可完成（第 1 轮同时发出 10 个 <code>evaluate</code> 调用，第 2 轮接收全部报告并输出汇总）。然而同为 2 轮，标准模式仍须把单类 4～6 KB、十类高达 40.75～59.60 KB 的完整报告（含候选对比表与 32 人抽查明细）原样塞入第 2 轮输入（如 2.2 第 2 轮输入高达 30,022 Token）。PTC 在 Node 22 沙箱内将完整报告落盘后，只返回 0.24～2.39 KB 的紧凑摘要（正文缩减 94%～96%），尽管首轮编写脚本多花少量思考与输出 Token，第二轮输入却断崖式下降，最终在 2.1、3.1、2.2 分别净省 47.87%、30.03% 与 88.00%。</p>
  <p><strong>反超诱因：思考模型过度编排 + 语法重试放大上下文。</strong>任务 3.2 的轨迹完整记录了 PTC 失效的条件：因为工具描述未显式列出 <code>summary</code> 内部每个键名，高推理档位（<code>reasoning_effort=max</code>）下的模型在 3.2 首轮过度防御，生成了一段长达 {prog32_lines} 行、包含递归键搜索与正则模糊匹配的 TypeScript 代码，单轮思考与代码输出就耗去 8,414 Token；更致命的是，其中第 115 行漏写了一个点号（<code>(shape as any)__evKeys</code>），被 Node 22 沙箱在执行前拦截退回（零算法浪费）。模型在第 2 轮修正并通过，但 3 轮往返反复重传了失败与修正后的两版长脚本，输入一路滚到 9,289 与 12,443 Token，总消耗（33,897）反超标准模式（19,155）。</p>

  <h3>2.3 任务 2.2 实际程序与两项批量任务逐轮轨迹对比</h3>
  <pre class="code">{escape(prog22)}</pre>
  <p class="fig-note">以上为任务 2.2 中模型实际生成并经 Node 22 沙箱一次通过的 TypeScript 函数体（仅 7 行）；而任务 3.2 的防御性脚本长达 {prog32_lines} 行，完整源码见随附证据包 <code>results/3.2-ptc/program.ts</code>。</p>

  <table>
    <caption>表 2　两项十类批量任务（2.2 与 3.2）逐轮请求与开销对比</caption>
    <thead>
      <tr><th class="left">批量任务</th><th>模式</th><th>轮次</th><th>本轮输入</th><th>本轮输出</th><th>工具数</th><th>业务次数</th><th>本轮状态</th></tr>
    </thead>
    <tbody>
      {''.join(t2_rows)}
    </tbody>
  </table>
</section>

<section class="page-break">
  <h2>三、降维与聚类结果及一致性核查</h2>
  <h3>3.1 PCA 降维与相似用户检索结果（任务 2.1 &amp; 2.2）</h3>
  <p>对每一类电影偏好用户，仅用拟合集训练 PCA 并构建相似用户检索库，依次评估 2、4、6、8、10、12 六个候选维数，选取“累计解释方差比”与“验证集前 10 近邻保留率”均达到 80% 的最小维数（无达标项则保留 18 维）。以 Action 专项（表 3）为例：当降到 6 维时，累计解释方差比已达 85.98%，但前 10 近邻保留率仅 54.15%，说明单纯依据方差保留率会严重损伤近邻检索质量；直到 10 维时两项指标才同时达标（96.31% 与 82.87%），压缩比例为 44.44%。</p>

  <table>
    <caption>表 3　任务 2.1（Action 专项）六个候选维数的验证结果</caption>
    <thead>
      <tr><th>候选维数 d</th><th>累计解释方差比</th><th>验证近邻保留率</th><th>验证重构 RMSE</th><th>双 80% 门槛</th></tr>
    </thead>
    <tbody>
      {''.join(pca_cand_rows)}
    </tbody>
  </table>

  <div class="neighbor-box">
    <strong>Action 测试集与抽查说明：</strong>固定 10 维后，{pc21_sum['test']} 名测试用户的平均近邻保留率为 <strong>{pct(pc21_sum['test_retention'])}</strong>（重构 RMSE = {f5(pc21_sum['test_rmse'])}），验收<strong>通过</strong>。按编号升序等距抽查 32 人，有 {pc21_sum['fallback']} 人保留近邻少于 8 位（标为回退候选）；最差抽查用户为编号 <strong>{pc21_sum['worst_user']}</strong>（保留 {pc21_sum['worst_kept']}/10 位近邻）：<br/>
    原始 18 维前十近邻：<code>{', '.join(map(str, pc21_worst['original']))}</code><br/>
    降维 10 维前十近邻：<code>{', '.join(map(str, pc21_worst['reduced']))}</code>
  </div>

  <table>
    <caption>表 4　任务 2.2（十类批量 PCA）全测试集验收指标与 32 人抽查统计</caption>
    <thead>
      <tr>
        <th class="left">电影类型</th><th>拟合/验证/测试</th><th>选维</th><th>压缩率</th>
        <th>测试保留率</th><th>RMSE</th><th>验收</th><th>回退/抽查</th><th>最差用户(保留)</th>
      </tr>
    </thead>
    <tbody>
      {''.join(pca10_rows)}
    </tbody>
  </table>
  <p>十类电影中有 9 类测试保留率达到 80% 验收门槛（其中 Horror 仅需 8 维即可达标，压缩 55.56%；其余 9 类均选 10 维）。唯一未通过的是 <strong>Comedy</strong>：选 10 维时验证保留率为 {pct(comedy_val['retention'])}（刚好高出 80% 门槛 0.12 个百分点），但在独立测试集上保留率为 <strong>{pct(comedy_row['test_retention'])}</strong>（859 名测试用户共 8,590 个近邻席位，距 80% 门槛差 2 个命中），按规范如实标为“需复核”，不能依据测试结果反调维数。此外，回退候选数仅反映 32 人抽查中的个体波动，不等同于全测试集失效率。</p>

  <h3 class="page-break">3.2 K-Means 用户聚类与边界核查结果（任务 3.1 &amp; 3.2）</h3>
  <p>聚类任务直接使用 18 维原始偏好占比（不做 PCA 与逐维标准化），固定 <code>k-means++</code> 初始化、随机种子 42、<code>n_init=20</code>、<code>max_iter=300</code>、<code>tol=1e-4</code> 与 <code>lloyd</code> 算法，在拟合集上训练 K = 2…6 五个候选模型，按全验证集平均轮廓系数选择最优 K（与最高分相差不超过 10<sup>-12</sup> 时取较小 K）。</p>

  <table>
    <caption>表 5　任务 3.1（Action 专项）验证选簇得分与两类群体偏好画像</caption>
    <thead>
      <tr><th>候选簇数 K</th><th>K = 2</th><th>K = 3</th><th>K = 4</th><th>K = 5</th><th>K = 6</th></tr>
    </thead>
    <tbody>
      <tr><td class="strong">验证平均轮廓系数</td>{km_cand_cells}</tr>
    </tbody>
  </table>

  <table>
    <thead>
      <tr><th>拟合簇号</th><th>测试集人数</th><th>测试集占比</th><th class="left">拟合簇心权重前三的电影类型（实际权重）</th></tr>
    </thead>
    <tbody>
      {''.join(km_cluster_rows)}
    </tbody>
  </table>
  <p>Action 偏好用户在 K = 2 时轮廓系数最高（{f4(km31_sum['validation_silhouette'])}），测试集 762 人自然分为两群：簇 0（45.14%）集中在动作、科幻与惊悚类型，偏向核心类型片观众；簇 1（54.86%）以剧情和喜剧为主、兼看动作片，偏向大众综合观影群体。32 人等距抽查中，最差用户为编号 {km31_worst['user']}（归入簇 {km31_worst['cluster']}，距簇心 {km31_worst['distance']:.4f}，基于全测试集计算的个人轮廓系数为 {km31_worst['silhouette']:.4f}）；负值仅提示该用户位于两簇交界处、存在归属边界风险，不代表聚类错误。</p>

  <table>
    <caption>表 6　任务 3.2（十类批量 K-Means）全测试集聚类质量与边界抽查汇总</caption>
    <thead>
      <tr>
        <th class="left">电影类型</th><th>拟合/验证/测试</th><th>K</th><th>验证轮廓</th>
        <th>测试轮廓</th><th>平均平方距离</th><th>核查/抽查</th><th>最差用户(轮廓)</th>
      </tr>
    </thead>
    <tbody>
      {''.join(km10_rows)}
    </tbody>
  </table>

  <div class="keep-block">
    <h3>3.3 两模式结果一致性核查</h3>
    <p>为确认 PTC 节省 Token 的同时未影响分析准确性，我们对全部 8 组实验执行了两级自动核对：业务层比对两种模式落盘的 22 对完整报告（含专项与批量中 Action 报告的交叉核对）；回答层将模型最终输出的 JSON 与底层工具摘要逐字段比对（浮点绝对容差 10<sup>-6</sup>）。结果如下，{cons_note}</p>
    <table>
      <thead>
        <tr><th class="left">实验任务</th><th>业务报告一致性</th><th>模型回答差异项（标准 / PTC）</th><th>调用被拒次数（标准 / PTC）</th></tr>
      </thead>
      <tbody>
        {''.join(cons_rows)}
      </tbody>
    </table>
  </div>
</section>

<section class="page-break">
  <h2>四、规律总结与对 Harness 的理解</h2>
  <h3>4.1 哪些任务适合 PTC，哪些不适合？</h3>
  <p>综合八组自建实验与第五章同模型 DeepSeek Harness 实测，PTC 本质上是用一次性的“工具说明 + 思考编写脚本”成本，去换取大规模重复调用和冗余中间明细的边际低成本。因此，当任务同时具备以下特征时，PTC 的收益最稳定：</p>
  <ul>
    <li><strong>单次工具返回包含大量中间明细，但最终只需紧凑摘要</strong>：即使模型在标准模式下支持单轮并行调用（无需 11 轮串联），十类 PCA 的完整报告仍有近 60 KB；PTC 在服务端筛选出摘要后再回传，正文缩减 94%～96%，直接压低第 2 轮输入（任务 2.2 节省 88.00%）。</li>
    <li><strong>重复调用次数多、流程确定且返回结构明确</strong>：确定性的批量循环最容易摊薄固定提示开销（DeepSeek Harness 任务 2.2 将步数由 47 压至 29 步、耗时缩减 58%）；清晰告知返回对象字段结构，则能避免思考模型编写冗长的防御性解析脚本。</li>
  </ul>
  <p>反过来，三类场景下 PTC 容易失去优势甚至反超标准模式：一是<strong>单次调用且固定提示词较重的通用客户端场景</strong>（如 DeepSeek Harness 任务 2.1，PTC 反增 53.8%）；二是<strong>高推理模型面对未完全约束返回 Schema 的任务</strong>，容易过度编排长脚本并在触发语法或运行时重试后反复重传代码（如自建 Harness 任务 3.2，首轮 8,414 输出叠加一次语法拦截使总量反增 76.96%）；三是<strong>探索性强、每一步决策都依赖上一步完整明细的任务</strong>，过早裁剪中间结果会让模型丢失判断依据。</p>
  <p>同时需要说明实验局限：本轮每个条件实测一次，思考模型的推理 Token 存在一定随机波动（例如任务 3.2 的防御代码长度）；API 统计的 Token 数不等同于实际费用或耗时（还会受前缀缓存命中与网络延迟影响）；此外，两种模式实际执行的底层 PCA 与 K-Means 计算次数完全一致，不能把 Token 节省率误解为算法训练加速比例。</p>

  <h3>4.2 对 Harness 在大数据分析任务中作用的理解</h3>
  <p>结合本轮实验与项目实践，如果把大模型比作提供动力的引擎，Harness 就是确保分析任务既准确又可控的工程框架，在大数据分析中承担四个不可或缺的作用：</p>
  <p><strong>第一，将模型决策与确定性数值计算解耦。</strong>大模型擅长理解用户意图、组织工具顺序和解释结论，但并不适合直接做大规模数值运算或手工抄录明细表。Harness 把特征构造、PCA 降维、K-Means 聚类和评价指标计算封装为确定性工具，让模型只负责编排与解读，避免口头估算或编造指标。</p>
  <p><strong>第二，从工程上守住数据口径与实验边界。</strong>大数据分析最容易因时间穿越或样本泄露导致指标虚高。Harness 把输入锁定在经校验的清洗版本、时间截点 <code>T1</code> 与固定全局划分名单内，并按预设规则输出验收结论——例如 Comedy 测试保留率 79.98% 略低于 80% 门槛，两种模式都在 Harness 约束下如实标出“需复核”，而不是静默调参掩盖问题。</p>
  <p><strong>第三，兼顾“低上下文开销”与“全量可追溯”。</strong>分析系统一方面需要完整保存模型权重、全量近邻表和抽查明细以供复核，另一方面又不能把几十 KB 的中间数组反复塞进模型上下文。Harness 通过“完整结果先落盘、再按调用模式筛选回传”的分层设计，同时满足了审计追溯和低 Token 消耗。</p>
  <p><strong>第四，提供安全隔离与资源护栏。</strong>在 PTC 模式下执行模型生成的程序，必须依赖隔离沙箱屏蔽密钥、文件系统与网络权限并限制内存和超时；在线上对外提供服务时，还需记录真实 Token 用量、限制并发与频次，防止失控调用和意外计费。</p>
</section>

{dsh_section}

<section class="page-break appendix">
  <h2>附录：实验提示词（Prompt）与工具定义</h2>
  <p>以下第 1～3 节直接读取自本次自建可控 Harness 八组实验的实际请求记录（同一任务下，标准模式与 PTC 模式使用完全相同的系统与用户提示词）；第 4 节为第五章 DeepSeek Harness 实测所使用的任务提示词（标准与 PTC 会话一致）。</p>

  <h3>1. 自建可控 Harness 共用的系统提示词</h3>
  <div class="prompt-block">
    <p class="prompt-text">{escape(sys_prompt)}</p>
  </div>

  <h3>2. 自建可控 Harness 四项任务的用户提示词</h3>
  {''.join(task_prompts)}

  <h3>3. 自建可控 Harness 两种模式的工具接口说明</h3>
  {''.join(tool_descs)}

  <h3>4. DeepSeek Harness 附加探索提示词（任务 2.1 &amp; 2.2）</h3>
  <div class="prompt-block">
    <div class="prompt-label">DeepSeek Harness · 任务 2.1（单类 PCA 专项，标准与 PTC 共用）</div>
    <p class="prompt-text">请完成大数据分析第四次作业的「任务 2.1：专项降维」（仅 Action 动作片偏好用户）：1. 数据来源：使用与 2.1.csv 对应的同一份清洗画像，在 WSL humanlm 环境中调用项目 movielens_agent.harness.tools 对 &apos;Action&apos; 执行一次单类 PCA 降维评估（6 个候选维数 2,4,6,8,10,12，选累计解释方差比与验证近邻保留率均 &gt;=80% 的最小维数，计算测试近邻保留率、重构 RMSE 与 32 人抽查明细，输出完整 JSON 报告）。2. 注意：不要修改仓库文件，临时输出写到系统临时目录。3. 最终汇总输出：拟合/验证/测试人数、候选维数对比表、推荐维数、压缩比例、测试保留率、重构 RMSE、验收状态、回退候选数、抽查人数及最差用户与保留数。</p>
  </div>
  <div class="prompt-block">
    <div class="prompt-label">DeepSeek Harness · 任务 2.2（十类 PCA 批量，标准与 PTC 共用）</div>
    <p class="prompt-text">请完成大数据分析第四次作业的「任务 2.2：批量降维与近邻验收」，依次对 Action, Adventure, Animation, Comedy, Crime, Drama, Horror, Romance, Sci-Fi, Thriller 十种电影类型各执行一次独立的单类 PCA 评估。要求：1. 每次调用只处理 1 个电影类型，严格按上述顺序共执行 10 次单类评估（不要写一次性遍历 10 类的单次批处理脚本替代 10 次调用），每次输出该类型完整报告（含 summary、6 个候选维数和 32 人抽查明细）。2. 不修改仓库源码。3. 汇总为 10 行表格（类型、拟合/验证/测试人数、推荐维数、压缩比例、测试保留率、重构 RMSE、验收状态、回退候选数、抽查人数、最差用户与保留数），并指出未通过 80% 验收门槛的类型及原因。</p>
  </div>
</section>

</body>
</html>
'''


def render(root, output, dsh_dir=None, browser_path=None):
    from playwright.sync_api import sync_playwright

    output.mkdir(parents=True, exist_ok=True)
    html_text = build_html(root, dsh_dir=dsh_dir)
    html_file = output / '35.html'
    pdf_file = output / '35.pdf'
    html_file.write_text(html_text, encoding='utf-8')

    launch_opts = {'headless': True}
    exe = browser_path or os.environ.get('HARNESS_BROWSER')
    if exe:
        launch_opts['executable_path'] = exe
    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_opts)
        page = browser.new_page()
        page.set_content(html_text, wait_until='networkidle')
        page.emulate_media(media='print')
        page.pdf(
            path=str(pdf_file),
            format='A4',
            print_background=True,
            prefer_css_page_size=True,
        )
        browser.close()
    print('Rendered', pdf_file, sha(pdf_file))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='Render Group 35 PDF report via HTML + Chromium.')
    ap.add_argument('root', type=Path, help='Verified formal results directory')
    ap.add_argument('output', type=Path, help='Output directory for 35.pdf and 35.html')
    ap.add_argument('--dsh-dir', type=Path, default=None, help='Directory containing 4 DSH screenshots')
    ap.add_argument('--browser', default=None, help='Optional Chromium executable path')
    args = ap.parse_args()
    render(args.root, args.output, dsh_dir=args.dsh_dir, browser_path=args.browser)
