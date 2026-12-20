"""Render the group 35 PDF from verified remote evidence; no inference or API calls."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from movielens_agent.harness.experiment import MODES, read, verify
from movielens_agent.harness.tools import load, sha

W, H = A4
M, R = 40, W-40
SPAN = R-M
NAVY, DARK, GRAY = '#103046', '#183649', '#486174'
BLUE, TEAL, ORANGE = '#315DA3', '#007964', '#B44921'
PALE, MINT, WHITE = '#EDF3F8', '#E5F5EF', '#FFFFFF'
LABELS = {'2.1':'PCA · 专项', '2.2':'PCA · 批量', '3.1':'K-Means · 专项', '3.2':'K-Means · 批量'}
AUTHORS = '胡博（241276007）   范雨轩（241098143）   吴雨泽（241250085）'


def pct(x):
    return f'{x:.2%}'


def f4(x):
    return f'{x:.4f}'


def chart(pairs, font, output):
    im = Image.new('RGB', (1680, 698), WHITE)
    pen = ImageDraw.Draw(im)
    normal, small = [ImageFont.truetype(str(font), size) for size in (36, 32)]
    limit = max(p[m]['usage']['total_tokens'] for p in pairs for m in MODES)
    for x,c,t in [(325, BLUE, '标准模式'), (600, TEAL, 'PTC 模式')]:
        pen.rounded_rectangle((x,12,x+48,40), radius=6, fill=c)
        pen.text((x+65,4),t,fill=NAVY,font=small)
    pen.text((1636,4),'总 Token 节省率',fill=GRAY,font=small, anchor='ra')
    for i,p in enumerate(pairs):
        y = 81+151*i
        pen.text((3,y+32),LABELS[p['case']],font=normal,fill=DARK)
        for j,m in enumerate(MODES):
            value = p[m]['usage']['total_tokens']
            width = int(913*value/limit)
            h = y+49*j
            pen.rounded_rectangle((325,h,325+width,h+36), radius=6,fill=(BLUE,TEAL)[j])
            pen.text((345+width,h-5),f'{value:,}',fill=DARK,font=small)
        pen.text((1636,y+22),pct(p['saving']),font=normal,fill=TEAL if p['saving']>=0 else ORANGE,anchor='ra')
        pen.line((2,y+119,1664,y+119),fill='#DBE5ED',width=2)
    im.save(output)


class Page:
    def __init__(self, path, font):
        pdfmetrics.registerFont(TTFont('ZH', str(font), subfontIndex=0))
        self.pdf = Canvas(str(path), pagesize=A4, pageCompression=1, invariant=1)
        self.pdf.setTitle('35 组 | MovieLens：标准工具调用与 PTC 的八组对照实验')
        self.pdf.setAuthor('胡博、范雨轩、吴雨泽')
        self.n = 0

    def box(self, x, top, w, h, color, radius=5):
        self.pdf.setFillColor(HexColor(color))
        self.pdf.roundRect(x, H-top-h, w, h, radius, stroke=0, fill=1)

    def text(self, x, top, s, size=10, color=DARK, width=None, align='left', font='ZH'):
        s = str(s)
        if width and pdfmetrics.stringWidth(s,font,size)>width:
            size = width/pdfmetrics.stringWidth(s,font,1)
        if size<6.6 or top+size>H-17:
            raise ValueError(f'Page {self.n}: crowded label at {top}, size {size}: {s[:70]}')
        self.pdf.setFillColor(HexColor(color))
        self.pdf.setFont(font,size)
        fn = {'left':self.pdf.drawString,'right':self.pdf.drawRightString,'center':self.pdf.drawCentredString}[align]
        fn(x,H-top-size,s)

    def prose(self, top, s, size=10.5, line=17, x=M, width=SPAN, color=DARK):
        row = ''
        for ch in str(s):
            if ch=='\n' or pdfmetrics.stringWidth(row+ch,'ZH',size)>width-1:
                self.text(x,top,row,size,color)
                top += line
                row = ''
            if ch!='\n': row += ch
        if row:
            self.text(x,top,row,size,color)
            top += line
        if top>786:
            raise ValueError(f'Text overflow on page {self.n}: {top}')
        return top

    def start(self, label, title, subtitle):
        if self.n: self.pdf.showPage()
        self.n += 1
        self.box(M,30,4,13,TEAL,1)
        self.text(M+11,29,'MOVIELENS   /   04     •     '+label,9,TEAL,font='Helvetica-Bold')
        self.text(R,28,'大数据分析   /   第四次迭代实验                                 35 组',9,GRAY,align='right')
        self.text(M,54,title,23,NAVY,SPAN)
        self.text(M,92,subtitle,10.2,GRAY,SPAN)
        self.box(M,795,SPAN,0.7,'#CAD9E4',0)
        self.text(M,805,'我astra呢    /    35 组      ·      MovieLens 1M      /      工具调用对照实验',8.5,GRAY)
        self.text(R,804,f'{self.n:02d}    /    08',9,TEAL,align='right',font='Helvetica-Bold')

    def heading(self, top, title):
        self.text(M,top,title,13,BLUE,SPAN)
        return top+24

    def table(self, top, headers, rows, weights, *, size=9, height=22):
        for i,row in enumerate([headers]+rows):
            bg = NAVY if i==0 else (PALE if i%2 else '#F8FAFC')
            self.box(M,top,SPAN,height-0.6,bg,0)
            x = M
            for j,(cell,weight) in enumerate(zip(row,weights,strict=True)):
                w = SPAN*weight/sum(weights)
                c = WHITE if not i else (TEAL if cell in ('通过','PTC') else ORANGE if cell=='需复核' else DARK)
                self.text(x+w/2,top+(height-size)/2-1,cell,size,c,w-5,align='center')
                x += w
            top += height
        return top


def trace(root, case, mode):
    return [json.loads(l) for l in (root/f'{case}-{mode}/trace.jsonl').read_text().splitlines()]


def render(root, font, output):
    load(root/'input')
    pairs = verify(root)
    config = read(root/'comparison.json')['config']
    split = read(root/'input/split.json')
    sizes = [len(split[k]) for k in ('fit','validation','test')]
    cases = [p['case'] for p in pairs]
    runs = [p[m] for p in pairs for m in MODES]
    if any('reason' in row for r in runs for row in r['rows']):
        raise ValueError('Exception present: review and annotate before publication')
    def total(m, key, group=pairs):
        return sum(p[m]['usage'][key] for p in group)
    def saving(group):
        return 1-total('ptc','total_tokens',group)/total('standard','total_tokens',group)
    def evidence(case, genre='Action'):
        return read(root/f'{case}-standard'/genre/'report.json')
    def request(case, mode):
        return read(root/f'{case}-{mode}/request.json')
    def lines(case, mode):
        return trace(root,case,mode)
    def metric(p, m, key):
        return p[m]['usage'][key]
    def ratio(p):
        return 1-p['ptc']['returned_bytes']/p['standard']['returned_bytes']
    output.mkdir(parents=True, exist_ok=True)
    figure = output/'tokens.png'
    chart(pairs,font,figure)
    pdf = Page(output/'35.pdf',font)
    best = max(pairs,key=lambda p:p['saving'])
    least = min(pairs,key=lambda p:p['saving'])
    standard = total('standard','total_tokens')
    ptc = total('ptc','total_tokens')
    match = sum(not r['answer_errors'] for r in runs)
    calls = sum(r['business_calls'] for r in runs)
    pdf.start('RESULTS','工具怎样返回结果，影响了多少 Token？',
              '标准调用与程序化工具调用（PTC）对照    /    PCA 近邻检索与 K-Means 用户聚类')
    pdf.text(M,119,AUTHORS,10.3,NAVY,SPAN)
    for i,(label,value) in enumerate([('标准模式 · 总 Token',f'{standard:,}'),('PTC · 总 Token',f'{ptc:,}'),('合计节省率',pct(saving(pairs)))]):
        x = M+i*(SPAN+9)/3
        pdf.box(x,151,(SPAN-18)/3,69,PALE if i<2 else MINT)
        pdf.text(x+12,160,label,9.5,GRAY)
        pdf.text(x+12,180,value,21,BLUE if i==0 else TEAL,font='Helvetica-Bold')
    pdf.heading(245,'四项任务，两种回传方式')
    pdf.pdf.drawImage(str(figure),M,H-273-SPAN*698/1680,SPAN,SPAN*698/1680)
    pdf.text(M,494,'图 1   服务端逐轮 usage 求和，柱长使用相同刻度。节省率 = 1 − PTC 总量 / 标准总量。',9,GRAY,SPAN)
    top = pdf.heading(534,'最值得关注的差异')
    top = pdf.prose(top, f'本轮共完成 {calls} 次独立业务评估。相对节省最多的是{LABELS[best["case"]]}（{pct(best["saving"])}），'
                    f'最少的是{LABELS[least["case"]]}（{pct(least["saving"])}）。按各自总量合并计算，两个批量任务节省 {pct(saving(pairs[1::2]))}，'
                    f'两个专项任务节省 {pct(saving(pairs[::2]))}。')
    top = pdf.prose(top+11, f'两种模式对照的 22 对完整业务报告逐一通过 SHA-256 比对。对模型最终输出另行核查，{match}/8 组所有字段通过。'
                    '节省的是模型接收和生成文本的开销，业务计算和证据留存要求相同。')
    pdf.box(M,720,SPAN,52,MINT)
    pdf.text(M+12,729,'运行环境   /   华为云独立工作目录     ·     自建 Harness     ·     单个模型服务',9.5,TEAL,SPAN-24)
    pdf.text(M+12,749,f'模型标识 {config["model"]}   /   温度 {config["temperature"]}   /   每轮最多输出 {config["max_tokens"]} Token   /   每个条件运行一次',9.4,NAVY,SPAN-24)

    pdf.start('DESIGN','两个模式只改变工具的组织与回传方式','同一任务固定系统提示、用户提示、模型、参数、数据与单类业务函数；接口描述随调用方式变化。')
    top = pdf.heading(126,'从时间切分到用户切分')
    top = pdf.prose(top, f'第一轮清洗数据按时间过滤至 T1（2000-11-30 23:59:59 UTC），取得 {split["train_ratings"]:,} 条评分。保留至少 20 条评分且至少一次高分（≥4）的 {sum(sizes):,} 人。多类型高分电影每个类型各记一次，以用户全部类型高分计数之和为分母，得到 18 维占比，按英文名排序，不做逐维标准化。')
    top = pdf.prose(top+6, '按编号升序，以 NumPy PCG64、种子 42 打乱；在 0.64N、0.80N 向下取整处分组。先固定全局名单，再在各组筛选当前类型高分至少 5 次者。不同类型可重叠；模型只在拟合组训练，验证组选参数，测试组做最终评价。')
    pdf.table(top+7,['全局用户','拟合','验证','测试','专项类型','批量类型数'],[[sum(sizes),*sizes,'Action',10]],[1]*6)
    top = pdf.heading(355,'工具调用的两条路径')
    for i,(label,text) in enumerate([
        ('标准模式','模型逐类发出 evaluate 调用。每次返回人数、摘要、候选指标、32 人核查明细及适用的簇描述。允许同一轮发出多次独立调用。'),
        ('PTC 模式','模型生成完整 TypeScript 异步函数体，在隔离的 Node 22 VM 沙箱（SWC 类型剥离 + 权限隔离）中实际执行，通过异步 RPC 逐类调用同一个 evaluate，在沙箱内完成循环、筛选与汇总后只回传摘要。'),
    ]):
        y = top+i*64
        pdf.box(M,y,SPAN,56,[PALE,MINT][i]); pdf.text(M+10,y+19,label,11,[BLUE,TEAL][i])
        pdf.prose(y+10,text,9.6,15,M+88,SPAN-98)
    top = pdf.heading(524,'如何保证比较公平')
    top = pdf.prose(top,'每组使用新对话。专项执行一次 Action，批量按指定顺序独立执行十次。两组都重算并保存模型、候选、标签或近邻清单，不读取另一组结果。PTC 运行在独立空环境子进程与 V8 VM 沙箱中，禁用文件系统/子进程权限与 eval/Function/Wasm，支持完整 TypeScript 语法、辅助函数、解构与任意数组聚合。')
    top = pdf.prose(top+8,'按每个请求的实际输入与输出用量求和。创建工具定义、生成程序、再次输入历史及最终汇总均计入服务端口径；连接预检和离线测试不计入。输入输出相加应等于总量，缺少用量即终止，不以字符数替代。')
    pdf.text(M,712,'清洗版本   '+split['source']['version'],8.8,GRAY,SPAN)
    pdf.text(M,731,'清单摘要   sha256-'+config['split_sha256'],8.8,GRAY,SPAN)
    pdf.text(M,751,f'Python {config["python"]}    /    NumPy {config["numpy"]}    /    SciPy {config["scipy"]}    /    scikit-learn {config["sklearn"]}    /    单线程数值计算',9,GRAY,SPAN)

    pdf.start('ACCOUNTING','八组实测：分开看输入、输出和业务调用','请求是一次模型往返；接口是模型发出的工具调用；评估是实际执行一次单类型算法。三者分别计数。')
    rows = [[r['case'],'标准' if r['mode']=='standard' else 'PTC',*[f'{v:,}' for v in r['usage'].values()],r['requests'],r['interface_calls'],r['business_calls'],f'{r["returned_bytes"]/1024:.2f}'] for r in runs]
    top = pdf.table(127,['任务','模式','输入','输出','总 Token','请求','接口','评估','回传 KiB'],rows,[40,43,62,54,64,39,39,39,65],height=24,size=9.5)
    pdf.text(M,top+6,'表 1   KiB 为实际回传的工具正文 UTF-8 字节数 / 1024，不含 HTTP 头、模型回答或消息封装。',9,GRAY,SPAN)
    top = pdf.heading(top+39,'节省来自哪里？')
    diffs = [[p['case'], *[f'{metric(p,"standard",k)-metric(p,"ptc",k):+,}' for k in ('prompt_tokens','completion_tokens','total_tokens')],pct(ratio(p)),pct(p['saving'])] for p in pairs]
    top = pdf.table(top,['任务','少用输入','少用输出','少用总量','正文缩减','总量节省率'],diffs,[42,66,64,64,68,72])
    top = pdf.prose(top+10,'表 2   差值取标准减 PTC；负号表示 PTC 反而消耗更多。正文压缩比例与 Token 节省率是两种量。',9,15,color=GRAY)
    di = total('standard','prompt_tokens')-total('ptc','prompt_tokens')
    do = total('standard','completion_tokens')-total('ptc','completion_tokens')
    top = pdf.prose(top+13, f'四项合计，输入少用 {di:,}，输出差额为 {do:+,}，净节省 {standard-ptc:,} Token。程序代码本身也占输出；专项只省去一份明细，而批量可以在模型上下文以外处理十份明细，随后只返回十行摘要。')
    top = pdf.prose(top+8, f'PCA 批量标准模式回传 {pairs[1]["standard"]["returned_bytes"]/1024:.1f} KiB，K-Means 批量回传 {pairs[3]["standard"]["returned_bytes"]/1024:.1f} KiB。PCA 每个抽查用户都保留两列各十个近邻编号，聚类则主要是簇号、距离和轮廓系数。这种差异改变了可压缩的明细量。')

    pdf.start('PCA','降维：保留多少维才能找回相似用户？','任务 2.1 与 2.2    /    检索库仅由拟合用户组成；欧氏距离升序，距离相同取较小用户编号。')
    pc = evidence('2.1'); a = pc['summary']; worst = next(x for x in pc['audit'] if x['user']==a['worst_user'])
    top = pdf.heading(123,'Action   /   六个候选的验证结果')
    top = pdf.table(top,['维数','累计解释方差比','验证近邻保留率','验证重构 RMSE','双门槛'],[[x['d'],pct(x['variance']),pct(x['retention']),f'{x["rmse"]:.5f}','达标' if min(x['variance'],x['retention'])>=.8 else '未达'] for x in pc['candidates']],[44,100,104,104,57],height=19.5)
    top = pdf.prose(top+8,f'两项均达到 80% 时取最小维数，无候选达标则保留 18 维。Action 选 {a["d"]} 维，压缩 {pct(a["compression"])}。在 {a["test"]} 名测试用户中，原始与降维前十近邻的平均交集占比为 {pct(a["test_retention"])}。抽查最少保留 {a["worst_kept"]} 人的是用户 {a["worst_user"]}（并列取编号较小者）。',10,15)
    pdf.text(M,top+6,'原始近邻   '+', '.join(map(str,worst['original'])),9,GRAY,SPAN)
    pdf.text(M,top+22,'降维近邻   '+', '.join(map(str,worst['reduced'])),9,GRAY,SPAN)
    top = pdf.heading(top+48,'十类用户的全测试指标与抽查')
    rows = [[r['genre'],f"{r['fit']}/{r['validation']}/{r['test']}",r['d'],pct(r['compression']),pct(r['test_retention']),f"{r['test_rmse']:.5f}",r['status'],f"{r['fallback']}/{r['sampled']}",f"{r['worst_user']}/{r['worst_kept']}"] for r in pairs[1]['standard']['rows']]
    top = pdf.table(top,['类型','拟合/验证/测试','维','压缩','保留率','RMSE','验收','回退/抽查','最差ID/保留'],rows,[61,81,22,46,47,47,40,53,67],height=20,size=8.7)
    count = sum(r['status']=='通过' for r in pairs[1]['standard']['rows'])
    pdf.prose(top+10,f'测试保留率 ≥80% 即通过，本次 {count}/10 类通过。按测试 ID 递增等距抽查，保留少于 8 人标为回退候选。回退人数只来自抽查，不代表整组用户的损失率。',9.8,16)

    pdf.start('K-MEANS','聚类：选簇、描述偏好，再检查边界用户','任务 3.1 与 3.2    /    直接使用 18 维占比，不标准化、不先做 PCA。拟合组按用户编号升序输入。')
    km = evidence('3.1'); a = km['summary']
    top = pdf.prose(123,'欧氏距离，k-means++ 初始化，random_state=42、n_init=20、max_iter=300、tol=1e-4、algorithm=lloyd。验证用户分配到最近拟合簇心，以全部验证用户平均轮廓系数选 K，与最高分差 ≤1e-12 时取较小 K。',10,16)
    top = pdf.heading(top+10,'Action   /   验证选簇和测试组分布')
    top = pdf.table(top,['候选 K',*[x['k'] for x in km['candidates']]],[['验证轮廓',*[f4(x['validation']) if 'validation' in x else '无效' for x in km['candidates']]]],[80,73,73,73,73,73],height=21)
    top = pdf.table(top+8,['簇号','测试人数','占比','拟合簇心前三类偏好与权重'],[[r['cluster'],r['count'],pct(r['share']),'   /   '.join(f'{g} {v:.4f}' for g,v in r['top3'].items())] for r in km['clusters']],[39,56,53,310],height=21)
    u = next(x for x in km['audit'] if x['user']==a['worst_user'])
    top = pdf.prose(top+9, f'Action 选 K={a["k"]}。抽查用户 {u["user"]} 归入簇 {u["cluster"]}，距簇心 {u["distance"]:.4f}，个人轮廓系数 {u["silhouette"]:.4f}，在抽查中最低。该系数用全测试组计算；负值仅表示边界风险，不证明归属错误。',10,16)
    top = pdf.heading(top+13,'十类用户的聚类质量与边界样本')
    rows = [[r['genre'],f"{r['fit']}/{r['validation']}/{r['test']}",r['k'],f4(r['validation_silhouette']),f4(r['test_silhouette']),f4(r['test_msd']),f"{r['check']}/{r['sampled']}",f"{r['worst_user']} / {r['worst_silhouette']:.4f}"] for r in pairs[3]['standard']['rows']]
    top = pdf.table(top,['类型','拟合/验证/测试','K','验证轮廓','测试轮廓','均方距','核查/抽查','最差 ID / 轮廓'],rows,[60,86,21,52,52,52,54,87],height=21,size=8.9)
    pdf.prose(top+10,'均方距为全部测试用户到所属拟合簇心的欧氏距离平方均值。核查人数为等距抽查中个人轮廓系数小于 0 的人数。聚类是对偏好结构的描述，不作因果或真实标签解释。',9.8,16)

    pdf.start('TRACE','从实际轨迹检查执行次数与汇总质量','跟踪同一批量任务的两条路径：模型生成了什么、工具实际运行多少次、哪些内容进入下一轮。')
    top = pdf.heading(125,'任务 2.2   /   模型实际生成的 TypeScript 函数体')
    source = (root/'2.2-ptc/program.ts').read_text(encoding='utf-8').strip()
    if '\n' not in source:
        source = source.replace('; ', ';\n').replace('{ ', '{\n').replace('} return','}\nreturn')
    if len(source.splitlines()) > 16:
        source = '\n'.join(source.splitlines()[:15] + ['// ... (完整程序见证据包 2.2-ptc/program.ts)'])
    top = pdf.prose(top,source,9.2,13.5,color=TEAL)
    top = pdf.prose(top+7,'上述代码由 Node 22 原生 TypeScript 类型剥离并在隔离 VM 沙箱内真实执行；完整报告落盘保存在服务端，仅回传程序 return 的摘要。',9.5,15,color=GRAY)
    top = pdf.heading(top+13,'任务 2.2   /   每次请求的输入、输出与后续评估数')
    rounds = []
    for mode in MODES:
        for event in lines('2.2', mode):
            if event['event']=='response':
                rounds.append(['标准' if mode=='standard' else 'PTC',event['round'],event['usage']['prompt_tokens'],event['usage']['completion_tokens'],len(event['actions']),0])
            if event['event']=='evaluate': rounds[-1][-1]+=1
    if len(rounds)>7:
        rounds = [rounds[0],['…']*6,*rounds[-5:]]
    top = pdf.table(top,['模式','轮次','输入 Token','输出 Token','模型发起接口数','业务评估数'],rounds,[50,40,75,75,91,82],height=20)
    top = pdf.heading(top+13,'两级核对：业务报告与模型回答')
    rows = [[p['case'],len(p['standard']['reports']),*[len(p[m]['answer_errors']) for m in MODES],*[sum(e['event']=='rejected' for e in lines(p['case'],m)) for m in MODES]] for p in pairs]
    top = pdf.table(top,['任务','报告一致对数','标准差异项','PTC 差异项','标准拒绝次数','PTC 拒绝次数'],rows,[40,81,75,70,82,82],height=20)
    top = pdf.prose(top+10, f'业务层核对 {calls//2} 对完整报告，另核对专项与批量中的 Action。回答层逐项比较模型 JSON 与工具摘要：行序、整数和字符串完全一致，浮点绝对误差不超过 0.000001；格式错误单独记录。最终 {match}/8 组无差异。',10,16)
    if match!=8:
        pdf.prose(top+4, '差异样例：'+'；'.join(f"{r['case']} {r['mode']}: {r['answer_errors'][0]}" for r in runs if r['answer_errors'])[:130]+'。表中指标取自业务报告。',9,14,color=ORANGE)

    pdf.start('PROMPTS','复现实验的提示词','系统提示与四条任务提示直接读取实验请求。每项任务的标准组与 PTC 组使用相同提示词。')
    top = pdf.heading(125,'系统提示   /   八组共用')
    top = pdf.prose(top,request('2.1','standard')['prompt'][0]['content'],10,16)
    for case in cases:
        top = pdf.heading(top+12,case+'    '+LABELS[case])
        top = pdf.prose(top,request(case,'standard')['prompt'][1]['content'],9.6,15)
    top = pdf.heading(top+13,'接口定义中的模型可见说明')
    for m in MODES:
        d = request('2.2',m)['tool']['function']
        top = pdf.prose(top,d['name']+'  /  '+d['description'],9.1,14,color=GRAY)+6

    pdf.start('INTERPRETATION','何时值得把循环交给程序？','衡量 PTC 的关键是回传了多少不参与最终回答的信息，以及模型是否需要根据中间结果改变计划。')
    top = pdf.heading(123,'01   任务规模与回传粒度')
    top = pdf.prose(top, f'PCA 从专项到批量，节省率由 {pct(pairs[0]["saving"])} 变为 {pct(pairs[1]["saving"])}；聚类从 {pct(pairs[2]["saving"])} 变为 {pct(pairs[3]["saving"])}。两个方向的批量任务都要求固定顺序、固定算法、固定字段，因此程序可以在远端实验服务器直接循环、筛选字段，模型只需读取最终摘要。')
    top = pdf.prose(top+7, '当只需处理一类或工具已经返回很短的摘要时，程序说明和生成代码的固定成本占比更高。反过来，若每一步都要依据上一份明细改变决策，过早删去明细可能影响分析，标准模式或按需补取明细更合适。')
    top = pdf.heading(top+17,'02   请求次数、多轮上下文累积与工具次数')
    std_req = sum(p["standard"]["requests"] for p in pairs[1::2])
    ptc_req = sum(p["ptc"]["requests"] for p in pairs[1::2])
    top = pdf.prose(top, f'两项批量任务中，标准模式共请求模型 {std_req} 次，PTC 仅请求 {ptc_req} 次；两种模式都实际完成 20 次单类分析。标准模式下模型按序多轮发起单类调用，每轮都会把此前已回传的完整报告重新送入上下文，形成近似二次方的输入增长；而 PTC 在服务端沙箱内一次循环完成全部 10 次评估，仅回传紧凑摘要，将请求次数与回传字节同时压缩到常数级。')
    top = pdf.heading(top+17,'03   Harness 在数据分析中承担什么')
    top = pdf.prose(top,'模型负责选择工具或写出控制流程。Harness 把任务限定在已校验的数据版本、电影类型和允许的操作中；数值程序负责训练与评价，完整结果先落盘，之后才筛选回传内容。这样即使摘要遗漏某个用户，仍可从原始核查记录追溯近邻或簇心距离。')
    review = [r for r in pairs[1]['standard']['rows'] if r['status']=='需复核']
    if review:
        r = min(review, key=lambda x:x['test_retention'])
        selected = next(x for x in evidence('2.2',r['genre'])['candidates'] if x['d']==r['d'])
        top = pdf.prose(top+7,f"例如，{r['genre']} 选 {r['d']} 维时验证保留率为 {pct(selected['retention'])}，但测试保留率为 {pct(r['test_retention'])}，低于 80% 门槛。两种调用方式都如实保留了这条‘需复核’记录。它反映的是降维效果，而非模型汇总差异；不能用测试结果重新选维。")
    else:
        top = pdf.prose(top+7,'即使平均保留率达标，仍可能有用户损失多个近邻，因此需要保留全量近邻与回退候选标记。')
    top = pdf.heading(top+17,'04   结论适用范围')
    top = pdf.prose(top, '每个条件实测一次，结果只描述该模型路由、提示词和工具报告结构。接口返回的 Token 数不是费用或运行时间；服务端缓存和请求封装也可能改变实际成本。两模式间业务算法没有减少计算量，不能把 Token 降幅理解为训练加速比例。')
    pdf.text(M,750,'证据索引   /   comparison.json   ·   request.json   ·   trace.jsonl   ·   program.ts   ·   report.json   ·   answer.txt',8.8,GRAY,SPAN)
    pdf.pdf.save()
    print('Rendered', output/'35.pdf',sha(output/'35.pdf'))


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('root', type=Path)
    ap.add_argument('font',type=Path)
    ap.add_argument('output',type=Path)
    args = ap.parse_args()
    render(args.root, args.font, args.output)
