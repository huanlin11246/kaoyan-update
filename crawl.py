# -*- coding: utf-8 -*-
"""每日全科新题：政治时政抓官方媒体，英语抓中国日报「每日一词」，数学与电路按模板出计算题，
全部发到站点更新频道，客户端二十来分钟检测一次、取到就自动并入对应章节。

运行环境：GitHub Actions（也可本机手跑）。
  python crawl.py            # 抓取并发布
  python crawl.py --dry      # 只抓不打网络发布

环境变量：
  NTFY                频道地址，默认 https://ntfy.sh/kaoyan_site_updates_v1
  MAX_PER_SOURCE      每个政治源最多取几条，默认 4
  DAYS                政治只取最近多少天，默认 30

退出码：0 正常（含部分科目无新内容），2 全科都没生成题目（工作流据此开 issue）。
"""
import hashlib
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from fractions import Fraction

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
SEEN = os.path.join(DATA, "seen.json")
PACKS = os.path.join(DATA, "packs.json")
ARCH = os.path.join(DATA, "archive")
META = os.path.join(DATA, "meta.json")
NTFY = os.environ.get("NTFY", "https://ntfy.sh/kaoyan_site_updates_v1").rstrip("/")
MAX_PER_SOURCE = int(os.environ.get("MAX_PER_SOURCE", "4"))
DAYS = int(os.environ.get("DAYS", "30"))


def fetch(url, timeout=25, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + i * 3)
    raise last


def text(url, enc="utf-8"):
    return fetch(url).decode(enc, "replace")


def load(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def save_archive(pack):
    """按月归档，永不删除：packs.json 只留最近 60 天给客户端快速同步，
    更早的包全在 data/archive/YYYY-MM.json 里，客户端检测到断档时可回补。"""
    os.makedirs(ARCH, exist_ok=True)
    month = (pack.get("date") or time.strftime("%Y-%m-%d"))[:7]
    path = os.path.join(ARCH, month + ".json")
    packs = [p for p in load(path, []) if p.get("id") != pack.get("id")]
    packs.append(pack)
    packs.sort(key=lambda p: p.get("date", ""), reverse=True)
    save(path, packs)
    return path, len(packs)


def save_meta(packs):
    months = sorted(f[:-5] for f in os.listdir(ARCH) if f.endswith(".json")) if os.path.isdir(ARCH) else []
    total = sum(len(load(os.path.join(ARCH, m + ".json"), [])) for m in months)
    meta = {
        "generated": time.strftime("%Y-%m-%d"),
        "latest": packs[0].get("id", "") if packs else "",
        "latestDate": packs[0].get("date", "") if packs else "",
        "count": len(packs),
        "total": total,
        "months": months,
    }
    save(META, meta)
    return meta


def clean(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t.replace("&nbsp;", " ").strip()


def ok_title(t):
    if not (8 <= len(t) <= 60):
        return False
    if re.search(r"(登录|注册|网站地图|关于我们|版权|举报|无障碍|客户端|招聘|English)$", t):
        return False
    return True


def split_date(s):
    s = str(s or "")
    m = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", s)
    if not m:
        m = re.search(r"(\d{4})(\d{2})(\d{2})", s)
    if not m:
        return None
    try:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


# ---------- 政治：各官方媒体 ----------
def src_gov():
    d = json.loads(text("https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"))
    out = []
    for x in d:
        t = clean(x.get("TITLE", ""))
        if ok_title(t):
            out.append({"title": t, "url": x.get("URL", ""), "date": split_date(x.get("DOCRELPUBTIME")), "src": "中国政府网"})
    return out


def src_qiushi():
    h = text("http://www.qstheory.cn/")
    out = []
    for href, d8, t in re.findall(r'<a[^>]+href="((?:\./)?(\d{8})/[0-9a-f]+/c\.html)"[^>]*>([^<]{6,80})</a>', h):
        t = clean(t)
        if ok_title(t):
            u = href if href.startswith("http") else "http://www.qstheory.cn/" + href.lstrip("./")
            out.append({"title": t, "url": u, "date": split_date(d8), "src": "求是网"})
    return out


def src_cpc():
    h = text("http://cpc.people.com.cn/")
    out = []
    for href, y, md, t in re.findall(r'<a[^>]+href="(http[^"]+/(\d{4})/(\d{4})/[^"]+\.html)"[^>]*>([^<]{6,80})</a>', h):
        t = clean(t)
        if ok_title(t):
            out.append({"title": t, "url": href, "date": "%s-%s-%s" % (y, md[:2], md[2:]), "src": "中国共产党新闻网"})
    return out


def src_people():
    out = []
    for page in ("http://www.people.com.cn/", "http://cpc.people.com.cn/"):
        try:
            h = text(page)
        except Exception:  # noqa: BLE001
            continue
        for href, y, md, t in re.findall(r'<a[^>]+href="(http[^"]*people\.com\.cn[^"]*/(\d{4})/(\d{4})/[^"]+\.html)"[^>]*>([^<]{6,80})</a>', h):
            t = clean(t)
            if ok_title(t):
                out.append({"title": t, "url": href, "date": "%s-%s-%s" % (y, md[:2], md[2:]), "src": "人民网"})
    return out


def src_xinhua():
    out = []
    for page in ("http://www.news.cn/", "http://www.news.cn/politics/"):
        try:
            h = text(page)
        except Exception:  # noqa: BLE001
            continue
        for m in re.finditer(r'href="(https?:[^"]*news\.cn[^"]*/(\d{8})/[0-9a-f]+/c\.html)"', h):
            href, d8 = m.group(1), m.group(2)
            seg = h[m.end():m.end() + 800].split("</li>")[0]
            am = re.search(r">([^<]{6,80})</a>", seg)
            if am:
                t = clean(am.group(1))
            else:
                seg = re.sub(r"<img[^>]*>", "", seg)
                seg = re.split(r"<div|</div", seg)[0]
                t = clean(seg)[:60]
                t = re.sub(r'^target="[^"]*">\s*', "", t)
            if ok_title(t):
                out.append({"title": t, "url": href, "date": split_date(d8), "src": "新华网"})
    return out


SOURCES = [("中国政府网", src_gov), ("求是网", src_qiushi), ("中国共产党新闻网", src_cpc), ("人民网", src_people), ("新华网", src_xinhua)]


def collect_politics(seen):
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - DAYS * 86400))
    fresh = []
    stats = {}
    for name, fn in SOURCES:
        try:
            items = fn()
        except Exception as e:  # noqa: BLE001
            print("[warn] %s 抓取失败：%s" % (name, e))
            stats[name] = -1
            continue
        n = 0
        for it in items:
            if not it["url"] or not it["title"]:
                continue
            if it["date"] and it["date"] < cutoff:
                continue
            h = hashlib.sha1(it["url"].encode("utf-8")).hexdigest()
            if h in seen:
                continue
            seen.add(h)
            it["hash"] = h
            fresh.append(it)
            n += 1
            if n >= MAX_PER_SOURCE:
                break
        stats[name] = n
    return [it for it in fresh if it.get("date")], stats


def politics_items(items):
    """时政判断题 + 出处辨识选择题（沿用原有出题方式）。"""
    names = [n for n, _ in SOURCES]
    qs = []
    for k, it in enumerate(items):
        d = it["date"]
        md = "%d 月 %d 日" % (int(d[5:7]), int(d[8:10]))
        if k % 2 == 0:
            src, answer = it["src"], True
        else:
            src = names[(names.index(it["src"]) + 1 + k) % len(names)]
            answer = src == it["src"]
        stem = "（时政·%s）据%s %s 报道：%s。（　）" % (md, src, d, it["title"])
        note = "该条 %s 由%s公开发布" % (d, it["src"])
        if not answer:
            note += "，题干误标为%s" % src
        qs.append({"path": "politics/shizheng",
                   "q": {"type": "judge", "stem": stem, "answer": answer,
                         "analysis": note + "。原文：" + it["url"]}})
    for i in range(0, max(0, len(items) - 3), 3):
        block = items[i:i + 4]
        if len(block) < 4:
            break
        correct = block[i % len(block)]
        opts = [b["title"] for b in block]
        qs.append({"path": "politics/shizheng",
                   "q": {"type": "choice",
                         "stem": "下列四条中，哪一条是 %s 前后官方媒体公开发布的报道标题？（　）" % block[0]["date"],
                         "options": opts, "answer": opts.index(correct["title"]),
                         "analysis": "正确项来自 %s %s 的报道：%s" % (correct["src"], correct["date"], correct["url"])}})
    return qs


# ---------- 英语：中国日报「每日一词」 ----------
ENGLISH_PAGE = "https://language.chinadaily.com.cn/thelatest"


def src_english(seen):
    """从「每日一词」取中文—英文对照，做成词义与出处题。"""
    try:
        h = text(ENGLISH_PAGE)
    except Exception as e:  # noqa: BLE001
        print("[warn] 英语源抓取失败：%s" % e)
        return []
    pairs = []
    for href, raw in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>([^<]{6,140})</a>', h):
        t = clean(raw)
        if "每日一词" not in t:
            continue
        m = re.search(r"每日一词\s*\|\s*(.+?)\s+([A-Za-z][A-Za-z0-9\-\s,.'’&/+()]{2,90})$", t)
        if not m:
            continue
        cn, en = m.group(1).strip(), m.group(2).strip()
        if not cn or not en or len(en.split()) > 9:
            continue
        u = href if href.startswith("http") else "https:" + href
        hh = hashlib.sha1(u.encode("utf-8")).hexdigest()
        if hh in seen:
            continue
        seen.add(hh)
        pairs.append({"cn": cn, "en": en, "url": u, "hash": hh})
    return pairs


def english_items(pairs):
    qs = []
    pool = [p for p in pairs]
    if len(pool) < 4:
        return qs
    for k, p in enumerate(pool):
        others = [x["cn"] for x in pool if x["cn"] != p["cn"]]
        random.Random(p["hash"]).shuffle(others)
        opts = [p["cn"]] + others[:3]
        if len(opts) < 4:
            continue
        random.Random(p["hash"] + "o").shuffle(opts)
        path = "english/eng1/cloze" if k % 2 == 0 else "english/eng2/cloze"
        qs.append({"path": path,
                   "q": {"type": "choice",
                         "stem": "《中国日报》每日一词收录 **%s**，它的汉语意思是（　）" % p["en"],
                         "options": opts, "answer": opts.index(p["cn"]),
                         "analysis": "“%s” 对应汉语「%s」。原文：%s" % (p["en"], p["cn"], p["url"])}})
    for j in range(0, len(pool) - 1, 2):
        a, b = pool[j], pool[j + 1]
        same = j % 4 == 0
        shown = b["cn"] if same else a["cn"]
        qs.append({"path": "english/eng1/cloze",
                   "q": {"type": "judge",
                         "stem": "《中国日报》每日一词中，**%s** 的汉语表述是「%s」。（　）" % (a["en"], shown),
                         "answer": same,
                         "analysis": "%s 对应「%s」%s。原文：%s" % (
                             a["en"], a["cn"], "" if same else "，不是「%s」" % b["cn"], a["url"])}})
    return qs


# 新闻标题里常见的时政/经济词，用来出词义题（比纯猜词好判）
EN_WORDS = {
    "economy": "经济", "economic": "经济的", "trade": "贸易", "policy": "政策",
    "reform": "改革", "innovation": "创新", "technology": "技术", "digital": "数字的",
    "green": "绿色的", "carbon": "碳", "energy": "能源", "climate": "气候",
    "education": "教育", "employment": "就业", "healthcare": "医疗保健", "tourism": "旅游业",
    "culture": "文化", "infrastructure": "基础设施", "investment": "投资", "market": "市场",
    "finance": "金融", "agriculture": "农业", "rural": "农村的", "urban": "城市的",
    "consumption": "消费", "exports": "出口", "imports": "进口", "cooperation": "合作",
    "summit": "峰会", "agreement": "协议", "security": "安全", "defense": "国防",
    "diplomacy": "外交", "environment": "环境", "pollution": "污染", "renewable": "可再生的",
    "satellite": "卫星", "spacecraft": "航天器", "railway": "铁路", "port": "港口",
    "shipping": "航运", "vaccine": "疫苗", "population": "人口", "housing": "住房",
    "taxation": "税收", "tariff": "关税", "regulation": "监管", "legislation": "立法",
    "court": "法院", "election": "选举", "parliament": "议会", "province": "省",
    "poverty": "贫困", "modernization": "现代化", "opening-up": "对外开放", "talent": "人才",
    "research": "研究", "semiconductor": "半导体", "automobile": "汽车", "aviation": "航空",
    "exam": "考试", "civil": "公民的", "astronaut": "航天员", "capsule": "太空舱",
    "shopping": "购物", "consumer": "消费者", "traveler": "旅客", "waste": "废弃物",
    "recycled": "回收利用的", "legacy": "遗产", "revolutionary": "革命的", "harvest": "丰收",
    "grain": "粮食", "seed": "种子", "heritage": "文化遗产", "museum": "博物馆",
    "exhibition": "展览", "art": "艺术", "film": "电影", "sports": "体育",
    "champion": "冠军", "olympic": "奥运的", "medal": "奖牌", "coach": "教练",
}


def src_en_news(seen):
    """中国日报英文首页标题：挑含常用时政词的标题出词义题。"""
    out = []
    for page in ("https://www.chinadaily.com.cn/", "https://www.chinadaily.com.cn/china",
                 "https://www.chinadaily.com.cn/world", "https://www.chinadaily.com.cn/business"):
        try:
            h = text(page)
        except Exception:  # noqa: BLE001
            continue
        for href, raw in re.findall(r'href="((?://[^"/]+)?/a/\d{6}/\d{2}/[^"]+\.html)"[^>]*>\s*([^<]{25,120})\s*<', h):
            t = clean(raw)
            if not t or re.search(r"[^\x20-\x7e]", t):
                continue
            if len(t.split()) < 4:
                continue
            words = [w.lower().strip(".,:;!?'\"") for w in re.findall(r"[A-Za-z][A-Za-z\-]+", t)]
            hit = [w for w in words if w in EN_WORDS]
            if not hit:
                continue
            u = href if href.startswith("//") else "https://www.chinadaily.com.cn" + href
            u = "https:" + u if u.startswith("//") else u
            hh = hashlib.sha1(u.encode("utf-8")).hexdigest()
            if hh in seen:
                continue
            seen.add(hh)
            out.append({"title": t, "word": hit[0], "url": u, "hash": hh})
            if len(out) >= 8:
                return out
    return out


def news_items(news):
    qs = []
    for k, n in enumerate(news):
        cn = EN_WORDS[n["word"]]
        others = [v for w, v in EN_WORDS.items() if v != cn]
        random.Random(n["hash"]).shuffle(others)
        opts = [cn] + others[:3]
        random.Random(n["hash"] + "o").shuffle(opts)
        path = "english/eng1/reading" if k % 2 == 0 else "english/eng2/reading"
        qs.append({"path": path,
                   "q": {"type": "choice",
                         "stem": "China Daily 报道标题：**%s** 其中的 “%s” 最接近的意思是（　）" % (n["title"], n["word"]),
                         "options": opts, "answer": opts.index(cn),
                         "analysis": "“%s” 在新闻中意为「%s」。原文：%s" % (n["word"], cn, n["url"])}})
    return qs


# ---------- 数学：每日计算题（按日期换数字） ----------
def num(fr):
    """把 Fraction 变成好看的答案串：能整除给整数，否则给最简分数。"""
    if isinstance(fr, Fraction):
        if fr.denominator == 1:
            return str(fr.numerator)
        return "%d/%d" % (fr.numerator, fr.denominator)
    return str(fr)


def sgn(v, first=False):
    """把整数项写成 +3 / -3 / 3（首项不带加号）。"""
    if v >= 0:
        return ("" if first else "+") + str(v)
    return "−" + str(abs(v)) if False else "-" + str(abs(v))


def math_items(seed):
    rnd = random.Random(seed + ":math")
    qs = []

    def add(path, stem, ans, accept_extra, analysis):
        a = num(ans)
        accept = [a] + accept_extra
        if isinstance(ans, Fraction) and ans.denominator != 1:
            accept.append("%.2f" % float(ans))
        qs.append({"path": "math/" + path, "q": {"type": "calc", "stem": stem, "answer": a,
                                                "accept": accept, "analysis": analysis}})

    # 数学一 / 数学二 高数
    for lvl in ("math1", "math2"):
        a = rnd.randint(2, 7)
        b = rnd.randint(2, 9)
        g = math.gcd(a, b)
        add("%s/gaoshu" % lvl,
            "求极限 \\(\\lim\\limits_{x\\to0}\\dfrac{\\sin %dx}{%dx}\\)。" % (a, b),
            Fraction(a, b),
            ["%.2f" % (a / b)],
            "\\(x\\to0\\) 时 \\(\\sin %dx\\sim %dx\\)，原式 \\(=\\dfrac{%d}{%d}\\)。" % (a, a, a, b))
        p = rnd.randint(-4, 4)
        q = rnd.randint(-5, 5)
        r = rnd.randint(1, 3)
        fv = 3 * r * r + 2 * p * r + q
        add("%s/gaoshu" % lvl,
            "设 \\(f(x)=x^{3}%sx^{2}%sx\\)，求 \\(f'(%d)\\)。" % (sgn(p), sgn(q), r),
            fv, [],
            "\\(f'(x)=3x^{2}%sx%s\\)，代入 \\(x=%d\\) 得 \\(%d\\)。"
            % (sgn(2 * p), sgn(q), r, fv))
        a2 = rnd.randint(1, 4)
        b2 = rnd.randint(1, 5)
        c2 = rnd.randint(1, 6)
        v = Fraction(b2 * a2 * a2, 2) + c2 * a2
        bx = "x" if b2 == 1 else "%dx" % b2
        add("%s/gaoshu" % lvl,
            "求定积分 \\(\\int_{0}^{%d}(%s+%d)\\,\\mathrm{d}x\\)。" % (a2, bx, c2),
            v, ["%.2f" % float(v)],
            "\\(\\left[\\dfrac{%d}{2}x^{2}+%dx\\right]_{0}^{%d}=%s\\)。"
            % (b2, c2, a2, num(v)))

    # 线代
    for lvl in ("math1", "math2"):
        a, b, c, d = rnd.randint(1, 6), rnd.randint(1, 6), rnd.randint(1, 6), rnd.randint(1, 6)
        v = a * d - b * c
        add("%s/xiandai" % lvl,
            "计算二阶行列式 \\(\\begin{vmatrix}%d&%d\\\\%d&%d\\end{vmatrix}\\)。" % (a, b, c, d),
            v, [],
            "二阶行列式 \\(=ad-bc=%d\\times%d-%d\\times%d=%d\\)。" % (a, d, b, c, v))
        t1, t2 = rnd.randint(1, 5), rnd.randint(1, 5)
        add("%s/xiandai" % lvl,
            "矩阵 \\(A=\\begin{bmatrix}%d&%d\\\\0&%d\\end{bmatrix}\\) 的两个特征值之和为多少？" % (t1, t2, t2),
            t1 + t2, [],
            "上三角矩阵的特征值就是对角元 \\(%d,%d\\)，其和为迹 \\(%d\\)。" % (t1, t2, t1 + t2))

    # 概率（仅数学一）
    n = rnd.randint(3, 8)
    m = rnd.randint(2, 7)
    add("math1/gailv",
        "袋中有 %d 个白球、%d 个黑球，随机取出一球，取到白球的概率是（　）。" % (n, m),
        Fraction(n, n + m),
        ["%d/%d" % (n, n + m)],
        "古典概型，\\(P=\\dfrac{%d}{%d+%d}=%s\\)。" % (n, n, m, num(Fraction(n, n + m))))
    pa = Fraction(rnd.randint(1, 5), 10)
    pb = Fraction(rnd.randint(1, 5), 10)
    pab = Fraction(rnd.randint(1, min(3, int(pa * 10), int(pb * 10))), 10)
    add("math1/gailv",
        "已知 \\(P(A)=%s,\\ P(B)=%s,\\ P(AB)=%s\\)，求 \\(P(A\\cup B)\\)。" % (num(pa), num(pb), num(pab)),
        pa + pb - pab, [],
        "\\(P(A\\cup B)=P(A)+P(B)-P(AB)=%s\\)。" % num(pa + pb - pab))
    return qs


# ---------- 电路：每日计算题（按日期换数字） ----------
def circuit_items(seed):
    rnd = random.Random(seed + ":circuit")
    qs = []

    def add(path, stem, ans, analysis, accept_extra=None):
        a = num(ans)
        accept = [a] + list(accept_extra or [])
        if isinstance(ans, Fraction) and ans.denominator != 1:
            accept.append("%.2f" % float(ans))
        qs.append({"path": "circuit/" + path, "q": {"type": "calc", "stem": stem, "answer": a,
                                                   "accept": accept, "analysis": analysis}})

    r1, r2, r3 = rnd.randint(2, 12), rnd.randint(2, 12), rnd.randint(2, 12)
    u = rnd.randint(6, 36)
    add("laws", "三个电阻 \\(R_1=%d\\,\\Omega,R_2=%d\\,\\Omega,R_3=%d\\,\\Omega\\) 串联接在 \\(%d\\,\\text{V}\\) 电压源上，求电流 \\(I\\)（A）。"
        % (r1, r2, r3, u),
        Fraction(u, r1 + r2 + r3),
        "\\(I=\\dfrac{U}{R_1+R_2+R_3}=\\dfrac{%d}{%d}\\)。" % (u, r1 + r2 + r3))
    add("laws", "\\(R=%d\\,\\Omega\\) 的电阻流过 \\(I=%d\\,\\text{A}\\) 的电流，求它吸收的功率（W）。" % (r1, r2),
        r1 * r2 * r2, "\\(P=RI^{2}=%d\\times%d^{2}\\)。" % (r1, r2))
    add("equiv", "\\(R_1=%d\\,\\Omega\\) 与 \\(R_2=%d\\,\\Omega\\) 并联，求等效电阻（\\(\\Omega\\)）。" % (r1, r2),
        Fraction(r1 * r2, r1 + r2), "\\(R_{eq}=\\dfrac{R_1R_2}{R_1+R_2}=\\dfrac{%d}{%d}\\)。" % (r1 * r2, r1 + r2))
    isrc = rnd.randint(1, 6)
    vnode = Fraction(isrc * r1 * r2, r1 + r2)
    add("analysis", "节点电路中，\\(%d\\,\\text{A}\\) 电流源全部注入某节点，该节点经 \\(R_1=%d\\,\\Omega\\) 与 \\(R_2=%d\\,\\Omega\\) 接地，求节点电压（V）。"
        % (isrc, r1, r2),
        vnode, "节点方程 \\(\\left(\\dfrac1{%d}+\\dfrac1{%d}\\right)U=%d\\)，解得 \\(U=%s\\)。" % (r1, r2, isrc, num(vnode)))
    uoc = rnd.randint(4, 24)
    p = Fraction(uoc * uoc * (r1 + r2), 4 * r1 * r2)
    add("theorems", "戴维南等效电路中 \\(U_{oc}=%d\\,\\text{V}\\)，\\(R_{eq}=\\dfrac{%d\\times%d}{%d+%d}\\,\\Omega\\)，求负载可获得的最大功率（W）。"
        % (uoc, r1, r2, r1, r2),
        p, "最大功率 \\(P_{max}=\\dfrac{U_{oc}^{2}}{4R_{eq}}=%s\\)。" % num(p))
    rf, rin, ui = rnd.randint(10, 60), rnd.randint(2, 10), rnd.randint(1, 5)
    add("opamp", "反相放大电路中 \\(R_f=%d\\,\\text{k}\\Omega\\)，\\(R_1=%d\\,\\text{k}\\Omega\\)，\\(u_i=%d\\,\\text{mV}\\)，求 \\(u_o\\)（mV）。"
        % (rf, rin, ui),
        -Fraction(rf * ui, rin), "\\(u_o=-\\dfrac{R_f}{R_1}u_i=-\\dfrac{%d}{%d}\\times%d\\)。" % (rf, rin, ui))
    c1 = rnd.randint(2, 20)
    u1 = rnd.randint(3, 24)
    add("energystore", "\\(C=%d\\,\\mu\\text{F}\\) 的电容两端电压为 \\(%d\\,\\text{V}\\)，求储存的电场能量（mJ）。"
        % (c1, u1),
        Fraction(c1 * u1 * u1, 2000), "\\(W=\\dfrac12CU^{2}=\\dfrac12\\times%d\\,\\mu\\text{F}\\times(%d\\,\\text{V})^{2}\\)。"
        % (c1, u1))
    add("dynamic", "\\(R=%d\\,\\text{k}\\Omega\\) 与 \\(C=%d\\,\\mu\\text{F}\\) 构成一阶 RC 电路，求时间常数 \\(\\tau\\)（ms）。"
        % (r1, c1),
        Fraction(r1 * c1, 1000), "\\(\\tau=RC=%d\\,\\text{k}\\Omega\\times%d\\,\\mu\\text{F}\\)。" % (r1, c1))
    rr, xx = rnd.randint(3, 20), rnd.randint(3, 25)
    add("sinusoid", "阻抗 \\(Z=%d+j%d\\,\\Omega\\)，求其模 \\(|Z|\\)（\\(\\Omega\\)，保留两位小数）。" % (rr, xx),
        round(Fraction(rr * rr + xx * xx).__float__() ** 0.5, 2),
        "\\(|Z|=\\sqrt{R^{2}+X^{2}}=\\sqrt{%d^{2}+%d^{2}}\\)。" % (rr, xx))
    ll, cc = rnd.randint(1, 20), rnd.randint(10, 200)
    f0 = 1 / (2 * math.pi * math.sqrt(ll * 1e-3 * cc * 1e-6))
    add("frequency", "RLC 串联电路中 \\(L=%d\\,\\text{mH}\\)，\\(C=%d\\,\\mu\\text{F}\\)，求谐振频率 \\(f_0\\)（Hz，保留一位小数）。"
        % (ll, cc), round(f0, 1),
        "\\(f_0=\\dfrac1{2\\pi\\sqrt{LC}}\\)，代入 \\(L=%d\\,\\text{mH},C=%d\\,\\mu\\text{F}\\)。" % (ll, cc))
    k1 = rnd.randint(2, 9) / 10
    l1, l2 = rnd.randint(2, 20), rnd.randint(2, 20)
    add("coupling", "两线圈 \\(L_1=%d\\,\\text{mH}\\)，\\(L_2=%d\\,\\text{mH}\\)，耦合系数 \\(k=%.1f\\)，求互感 \\(M\\)（mH）。"
        % (l1, l2, k1),
        round(k1 * math.sqrt(l1 * l2), 2),
        "\\(M=k\\sqrt{L_1L_2}=%.1f\\times\\sqrt{%d\\times%d}\\)。" % (k1, l1, l2))
    ul = rnd.choice([380, 400, 415])
    add("threephase", "三相电源线电压为 \\(%d\\,\\text{V}\\)，对称星形负载的相电压是多少 V（保留一位小数）？" % ul,
        round(ul / math.sqrt(3), 1),
        "星形连接 \\(U_l=\\sqrt3 U_p\\)，故 \\(U_p=\\dfrac{%d}{\\sqrt3}\\)。" % ul)
    dc, amp = rnd.randint(2, 12), rnd.randint(2, 10)
    add("nonsinusoid", "非正弦电流 \\(i(t)=%d+%d\\sin\\omega t\\,\\text{A}\\)，求其有效值（A，保留两位小数）。" % (dc, amp),
        round(math.sqrt(dc * dc + amp * amp / 2), 2),
        "\\(I=\\sqrt{%d^{2}+\\left(\\dfrac{%d}{\\sqrt2}\\right)^{2}}\\)。" % (dc, amp))
    a1 = rnd.randint(1, 9)
    add("laplace", "已知 \\(F(s)=\\dfrac1{s+%d}\\)，求初值 \\(f(0_+)\\)。" % a1, 1,
        "初值定理 \\(f(0_+)=\\lim\\limits_{s\\to\\infty}sF(s)=\\lim\\limits_{s\\to\\infty}\\dfrac{s}{s+%d}=1\\)。" % a1)
    z11, z12, z22, zl = rnd.randint(6, 20), rnd.randint(1, 4), rnd.randint(6, 20), rnd.randint(2, 12)
    zin = Fraction(z11) - Fraction(z12 * z12, z22 + zl)
    add("twoport", "二端口 \\(Z_{11}=%d\\,\\Omega,Z_{12}=Z_{21}=%d\\,\\Omega,Z_{22}=%d\\,\\Omega\\)，负载 \\(Z_L=%d\\,\\Omega\\)，求输入阻抗（\\(\\Omega\\)）。"
        % (z11, z12, z22, zl),
        zin, "\\(Z_{in}=Z_{11}-\\dfrac{Z_{12}Z_{21}}{Z_{22}+Z_L}=%d-\\dfrac{%d^{2}}{%d+%d}\\)。"
        % (z11, z12, z22, zl))
    return qs


def build_pack(pol, eng, news, math_qs, circ, stats):
    today = time.strftime("%Y-%m-%d")
    md = "%d 月 %d 日" % (int(today[5:7]), int(today[8:10]))
    qs = []
    hi = []
    tags = []
    if pol:
        qs.extend(politics_items(pol))
        tags.append("时政")
        for it in pol[:6]:
            hi.append({"subject": "政治", "text": "[%s] %s（%s）" % (it["src"], it["title"], it["date"])})
    if eng or news:
        qs.extend(english_items(eng))
        qs.extend(news_items(news))
        tags.append("词汇")
        for p in eng[:3]:
            hi.append({"subject": "英语", "text": "每日一词：%s = %s" % (p["en"], p["cn"])})
        for n in news[:3]:
            hi.append({"subject": "英语", "text": "新闻词义：%s（%s）" % (n["word"], EN_WORDS[n["word"]])})
    if math_qs:
        qs.extend(math_qs)
        tags.append("计算")
        hi.append({"subject": "数学", "text": "高数极限/导数/积分、线代行列式、概率古典概型各一题，答案可自判。"})
    if circ:
        qs.extend(circ)
        tags.append("电路")
        hi.append({"subject": "电路", "text": "定律、等效、节点法、戴维南、运放、动态元件与二端口各一题，答案可自判。"})
    tags = ["全科"] + tags
    return {"id": "d" + today.replace("-", ""), "date": today,
            "title": "每日全科新题 · %s" % md,
            "tags": tags, "highlights": hi, "items": qs}


def chunk_bytes(s, maxb=3800):
    out, cur, n = [], "", 0
    for ch in s:
        b = len(ch.encode("utf-8"))
        if n + b > maxb and cur:
            out.append(cur)
            cur, n = "", 0
        cur += ch
        n += b
    if cur:
        out.append(cur)
    return out


def publish(packs):
    payload = json.dumps({"generated": time.strftime("%Y-%m-%d"), "packs": packs}, ensure_ascii=False)
    batch = str(int(time.time() * 1000))
    parts = chunk_bytes(payload)
    for k, part in enumerate(parts):
        body = ("KY1|%s|%d|%d|%s" % (batch, k, len(parts), part)).encode("utf-8")
        req = urllib.request.Request(NTFY + "?cache=yes", data=body, method="POST",
                                     headers={"Content-Type": "text/plain; charset=utf-8", "User-Agent": UA["User-Agent"]})
        with urllib.request.urlopen(req, timeout=30) as r:
            if r.status not in (200, 201):
                raise RuntimeError("ntfy HTTP %d" % r.status)
    return len(parts), len(payload)

def main():
    dry = "--dry" in sys.argv
    old = load(PACKS, [])
    seen = set(load(SEEN, []))
    today = time.strftime("%Y-%m-%d")

    pol, stats = collect_politics(seen)
    eng = src_english(seen)
    news = src_en_news(seen)
    math_qs = math_items(today)
    circ = circuit_items(today)
    print("政治 %d 条 / 英语词条 %d / 英语新闻 %d / 数学 %d 题 / 电路 %d 题；各源：%s"
          % (len(pol), len(eng), len(news), len(math_qs), len(circ),
             "，".join("%s %s" % (k, v) for k, v in stats.items())))
    if not (pol or eng or news or math_qs or circ):
        print("全科都没有新内容")
        if not dry:
            save(SEEN, sorted(seen)[-6000:])
        return 2
    pack = build_pack(pol, eng, news, math_qs, circ, stats)
    if not pack["items"]:
        print("新内容不足，未生成题目")
        return 2
    # 同一天被定时 + 手动跑多次时并进当天那一条，别产生同 id 的重复包
    same = [p for p in old if p.get("id") == pack["id"]]
    if same:
        have = set()
        for p in same:
            for it in p.get("items", []):
                have.add(json.dumps(it.get("q"), ensure_ascii=False, sort_keys=True))
        for h in same[0].get("highlights", []):
            if h not in pack["highlights"]:
                pack["highlights"].append(h)
        for p in same[1:]:
            for it in p.get("items", []):
                k = json.dumps(it.get("q"), ensure_ascii=False, sort_keys=True)
                if k not in have:
                    pack.setdefault("items", []).append(it)
                    have.add(k)
        # 保住当天更早生成的题，再补这次的新题
        base = [it for p in same for it in p.get("items", [])]
        merged = []
        for it in pack["items"]:
            k = json.dumps(it.get("q"), ensure_ascii=False, sort_keys=True)
            if k not in have:
                merged.append(it)
                have.add(k)
        pack["items"] = base + merged
        old = [p for p in old if p.get("id") != pack["id"]]
    packs = ([pack] + old)[:60]
    print("生成 %s：%d 条要点 / %d 道题" % (pack["title"], len(pack["highlights"]), len(pack["items"])))
    if dry:
        print(json.dumps(pack, ensure_ascii=False, indent=1)[:1600])
        return 0
    # 先落盘再推送：ntfy 免费频道会 429/限流，推不上去也必须让仓库拿到今天的包
    save(PACKS, packs)
    save(SEEN, sorted(seen)[-6000:])
    apath, an = save_archive(pack)
    meta = save_meta(packs)
    print("已写入 data/packs.json：最近 %d 个包，最新 %s" % (len(packs), packs[0]["id"]))
    print("归档 %s：当月 %d 个包；全库共 %d 个包（%d 个月）" %
          (os.path.basename(apath), an, meta["total"], len(meta["months"])))
    try:
        n, size = publish(packs)
        print("已推送到更新频道：%d 片，共 %d 字节" % (n, size))
    except Exception as e:  # noqa: BLE001
        print("[warn] 频道推送失败（仓库已更新，客户端仍能从 GitHub 拉到）：%s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
