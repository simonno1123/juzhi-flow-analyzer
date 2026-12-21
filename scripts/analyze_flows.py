#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
juzhi-flow-analyzer: 拒执罪资金流水“五口径”核查分析引擎
支持：
  1. 支付宝官方协查 PDF 提取文本 (--format alipay_txt)
  2. 标准 CSV 流水 (--format csv，自动兼容支付宝/微信财付通/银行导出常见列名)

核心规则：
  - 信用卡还款、花呗/借呗/信用购还款作为正式现金支出项目；
  - 口径一至口径五逐层剔除无效交易、本人内转、信用挂账重复项、现金类退款与特殊非个人财产过账；
  - 自动扫描连续 N 个月（默认 6 个月）口径五净支出超过阈值（默认 60,000 元）的所有区间；
  - 自动输出高频娱乐/餐饮/电商消费画像、出行与车险养护画像、金融理财“蓄水池”与亲属通道转移统计。
"""

import argparse
import csv
import os
import re
from collections import defaultdict
from typing import Dict, List, Tuple


def parse_alipay_txt(path: str, id_card: str, debtor: str) -> List[Dict]:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        raw_lines = f.readlines()

    tokens = []
    for line in raw_lines:
        if line.startswith("=== "):
            continue
        parts = [p.strip() for p in line.strip().split(" | ") if p.strip()]
        tokens.extend(parts)

    raw_recs = []
    cur = []
    started = False
    for t in tokens:
        if not started:
            if t == "对应的协查数据":
                started = True
            continue
        if id_card and t == id_card:
            if cur:
                raw_recs.append(cur)
                cur = []
        else:
            cur.append(t)

    records = []
    for rtoks in raw_recs:
        dir_idx = None
        for idx in range(len(rtoks) - 1, -1, -1):
            if rtoks[idx] in ("收入", "支出", "不计收支"):
                dir_idx = idx
                break
        if dir_idx is None:
            continue
        amt_idx = None
        for idx in range(dir_idx - 1, -1, -1):
            if re.match(r"^\d+\.\d{2}$", rtoks[idx]):
                amt_idx = idx
                break
        if amt_idx is None:
            continue
        amt = float(rtoks[amt_idx])
        pay_method = "".join(rtoks[amt_idx + 1 : dir_idx])
        direction = rtoks[dir_idx]
        after_str = "".join(rtoks[dir_idx + 1 :])
        before_str = "".join(rtoks[:amt_idx])
        m_dt = re.search(r"(20\d{2}-\d{2}-\d{2})\s*(\d{2}:\d{2}:\d{2})", before_str)
        if not m_dt:
            continue
        dt = m_dt.group(1) + " " + m_dt.group(2)
        m_trade = re.match(r"^(20\d{2}[0-9A-Za-z]{14,35})", before_str)
        trade_no = m_trade.group(1) if m_trade else ""
        pat = rf"(2088\d{{12}})（{re.escape(debtor)}）(.*)$" if debtor else r"(2088\d{12})（[^）]+）(.*)$"
        m_u = re.search(pat, before_str)
        cp_desc = m_u.group(2) if m_u else before_str
        records.append({
            "dt": dt,
            "ym": dt[:7],
            "year": dt[:4],
            "trade_no": trade_no,
            "cp_desc": cp_desc,
            "amt": amt,
            "pay_method": pay_method,
            "dir": direction,
            "status": after_str,
        })
    records.sort(key=lambda x: x["dt"])
    return records


def parse_csv_file(path: str) -> List[Dict]:
    records = []
    with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
        reader = csv.DictReader(f)
        for row in reader:
            dt = (
                row.get("交易时间")
                or row.get("时间")
                or row.get("日期")
                or row.get("交易日期")
                or ""
            ).strip()
            m_dt = re.search(r"(20\d{2}[-/]\d{1,2}[-/]\d{1,2})", dt)
            if not m_dt:
                continue
            ymd = m_dt.group(1).replace("/", "-")
            parts = ymd.split("-")
            ym = f"{parts[0]}-{int(parts[1]):02d}"
            raw_amt = (
                row.get("金额(元)")
                or row.get("金额")
                or row.get("交易金额")
                or row.get("支出金额")
                or "0"
            )
            raw_amt = re.sub(r"[^\d.\-]", "", str(raw_amt))
            if not raw_amt:
                continue
            amt = abs(float(raw_amt))
            direction = (row.get("收/支") or row.get("收支") or row.get("借贷标志") or "").strip()
            if direction in ("借", "出", "付款", "支出"):
                direction = "支出"
            elif direction in ("贷", "入", "收款", "收入"):
                direction = "收入"
            cp = (row.get("交易对方") or row.get("对方户名") or "").strip()
            goods = (row.get("商品说明") or row.get("商品") or row.get("摘要") or "").strip()
            pm = (row.get("收/付款方式") or row.get("支付方式") or row.get("交易渠道") or "").strip()
            status = (row.get("交易状态") or row.get("状态") or "交易成功").strip()
            records.append({
                "dt": dt,
                "ym": ym,
                "year": parts[0],
                "trade_no": (row.get("交易订单号") or row.get("交易号") or "").strip(),
                "cp_desc": f"{cp} {goods}".strip(),
                "amt": amt,
                "pay_method": pm,
                "dir": direction,
                "status": status,
            })
    records.sort(key=lambda x: x["dt"])
    return records


def is_invalid_tx(r: Dict) -> bool:
    return any(k in r["status"] for k in ("关闭", "失败", "已撤销", "未支付"))


def is_internal_transfer(r: Dict, debtor: str) -> bool:
    cd, pm = r["cp_desc"], r["pay_method"]
    if any(k in cd for k in ("余额宝-单次转入", "余额宝-自动转入", "转账收款到余额宝", "余额宝-转出到余额")):
        if "储蓄卡" not in pm and "银行" not in pm:
            return True
    if any(k in cd for k in ("支付宝转入到余利宝", "余利宝转出到支付宝", "支付宝小荷包", "自动攒", "零钱通")):
        if "储蓄卡" not in pm:
            return True
    if "收益发放" in cd:
        return True
    if debtor and (f"（{debtor}）" in cd):
        return True
    return False


def is_self_bank_transfer(r: Dict, debtor: str) -> bool:
    cd, pm = r["cp_desc"], r["pay_method"]
    if any(k in cd for k in ("转出到银行卡", "快速提现", "实时提现", "零钱提现")):
        return True
    if debtor and f"{debtor}（" in cd:
        return True
    if ("余额宝-单次转入" in cd or "零钱充值" in cd) and ("储蓄卡" in pm or "银行" in pm):
        return True
    return False


def is_credit_repayment(r: Dict) -> bool:
    cd = r["cp_desc"]
    return any(k in cd for k in ("主动还款-花呗", "自动还款-花呗", "借呗还款", "信用卡还款", "还信用卡"))


def is_credit_funded(r: Dict) -> bool:
    return any(k in r["pay_method"] for k in ("花呗", "信用购", "信用卡", "白条"))


def is_true_refund(r: Dict) -> bool:
    """严防把支付宝正常消费状态 '交易成功可以退款' 误判为退款：仅收入方向且为退款/解冻才计入退款冲销。"""
    if r["dir"] != "收入":
        return False
    cd, st = r["cp_desc"], r["status"]
    return ("退款" in cd) or ("退款成功" in st) or ("授权解冻" in cd)


def is_excluded_special(r: Dict, exclude_kws: List[str], exclude_exact: List[Tuple[str, str, float]]) -> bool:
    cd = r["cp_desc"]
    if any(kw and kw in cd for kw in exclude_kws):
        return True
    for dt_prefix, kw, amt in exclude_exact:
        if r["dt"].startswith(dt_prefix) and kw in cd and abs(r["amt"] - amt) < 0.01:
            return True
    return False


def is_person_transfer(r: Dict, relative_kws: List[str]) -> bool:
    cd = r["cp_desc"]
    if any(kw and kw in cd for kw in relative_kws):
        return False
    if re.search(r"2088\d{12}（[^（）]{2,4}）(转账|红包)", cd):
        return True
    if "转账" in cd and not any(k in cd for k in ("有限公司", "商户", "科技", "银行", "基金")):
        return True
    return False


def build_month_list(start_ym: str, end_ym: str) -> List[str]:
    sy, sm = map(int, start_ym.split("-"))
    ey, em = map(int, end_ym.split("-"))
    res = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        res.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return res


def analyze(
    records: List[Dict],
    debtor: str,
    start_ym: str,
    end_ym: str,
    window_months: int,
    threshold: float,
    exclude_kws: List[str],
    exclude_exact: List[Tuple[str, str, float]],
    relative_kws: List[str],
) -> Dict:
    sub = [r for r in records if start_ym <= r["ym"] <= end_ym]
    months = build_month_list(start_ym, end_ym)

    mdata = {
        ym: {
            "k1": 0.0,
            "k2": 0.0,
            "k3": 0.0,
            "k4": 0.0,
            "k5_gross": 0.0,
            "k5_refund": 0.0,
            "direct_cash": 0.0,
            "relative": 0.0,
            "other_p2p": 0.0,
            "cc_repay": 0.0,
            "huabei_repay": 0.0,
            "ext_in": 0.0,
            "ext_in_cnt": 0,
            "special_out": 0.0,
        }
        for ym in months
    }

    valid_sub = []
    for r in sub:
        ym = r["ym"]
        if ym not in mdata:
            continue
        d = mdata[ym]
        if r["dir"] == "支出":
            d["k1"] += r["amt"]
        if is_invalid_tx(r):
            continue
        valid_sub.append(r)
        if r["dir"] == "支出":
            d["k2"] += r["amt"]

        if is_internal_transfer(r, debtor) or is_self_bank_transfer(r, debtor):
            continue

        if r["dir"] == "支出":
            d["k3"] += r["amt"]

        special = is_excluded_special(r, exclude_kws, exclude_exact)
        if special:
            if r["dir"] == "支出":
                d["special_out"] += r["amt"]
                if is_credit_repayment(r) or not is_credit_funded(r):
                    d["k4"] += r["amt"]
            continue

        if is_true_refund(r):
            if not is_credit_funded(r):
                d["k5_refund"] += r["amt"]
            continue

        if r["dir"] == "收入":
            d["ext_in"] += r["amt"]
            d["ext_in_cnt"] += 1
            continue

        if r["dir"] == "支出":
            # 口径四 & 口径五：信用卡/花呗还款计作正式现金支出，不重复计入前端信用挂账消费
            if is_credit_repayment(r):
                d["k4"] += r["amt"]
                d["k5_gross"] += r["amt"]
                if "信用卡还款" in r["cp_desc"] or "还信用卡" in r["cp_desc"]:
                    d["cc_repay"] += r["amt"]
                else:
                    d["huabei_repay"] += r["amt"]
            elif not is_credit_funded(r):
                d["k4"] += r["amt"]
                d["k5_gross"] += r["amt"]
                if any(kw and kw in r["cp_desc"] for kw in relative_kws):
                    d["relative"] += r["amt"]
                elif is_person_transfer(r, relative_kws):
                    d["other_p2p"] += r["amt"]
                else:
                    d["direct_cash"] += r["amt"]

    # Rolling N-month windows on 口径五
    windows_k5 = []
    for i in range(len(months) - window_months + 1):
        win = months[i : i + window_months]
        val = sum(mdata[m]["k5_gross"] - mdata[m]["k5_refund"] for m in win)
        in_val = sum(mdata[m]["ext_in"] for m in win)
        k1_val = sum(mdata[m]["k1"] for m in win)
        k3_val = sum(mdata[m]["k3"] for m in win)
        windows_k5.append((win[0], win[-1], val, in_val, k1_val, k3_val))

    hits_k5 = [w for w in windows_k5 if w[2] >= threshold]
    peak_win = max(windows_k5, key=lambda x: x[2]) if windows_k5 else None

    # Consumption & wealth-management profiling (on all valid non-refund支出)
    profile_rules = [
        ("棋牌室/娱乐场所高消费", lambda r: any(k in r["cp_desc"] for k in ("棋牌", "KTV", "酒吧", "足浴", "会所", "桌球"))),
        ("驾校学车/培训消费", lambda r: any(k in r["cp_desc"] for k in ("学车", "驾校"))),
        ("车辆保险/财产险支出", lambda r: any(k in r["cp_desc"] for k in ("太平洋财产保险", "太保产险", "大家财险", "中国人保江苏省分公司", "人保财险", "平安产险"))),
        ("交通出行/油费/网约车/铁路", lambda r: any(k in r["cp_desc"] for k in ("哈啰", "高德", "滴滴", "铁路", "12306", "石化", "石油", "加油", "高速", "ETC", "停车"))),
        ("酒店住宿及异地旅游", lambda r: any(k in r["cp_desc"] for k in ("酒店", "宾馆", "旅馆", "民宿", "景区", "西安"))),
        ("高频网购电商(拼多多/抖音/淘宝/天猫)", lambda r: any(k in r["cp_desc"] for k in ("寻梦", "抖音", "淘宝", "天猫", "拼多多", "京东"))),
        ("餐饮外卖及商超(饿了么/美团/盒马/奶茶咖啡)", lambda r: any(k in r["cp_desc"] for k in ("拉扎斯", "美团", "盒马", "瑞幸", "星巴克", "肯德基", "麦当劳", "蜜雪", "古茗", "茶百道"))),
        ("装修建材支出", lambda r: "建材" in r["cp_desc"]),
        ("金融理财蓄水池(余额宝/博时基金转入)", lambda r: "博时基金管理有限公司" in r["cp_desc"]),
        ("金融理财蓄水池(网商银行余利宝转入)", lambda r: "网商银行" in r["cp_desc"] and "余利宝" in r["cp_desc"]),
    ]
    profiles = []
    for label, fn in profile_rules:
        items = [r for r in valid_sub if r["dir"] == "支出" and fn(r)]
        if items:
            profiles.append((label, len(items), sum(r["amt"] for r in items)))

    # Unreported/active bank cards detected in pay_method/cp_desc
    card_stats = defaultdict(lambda: [0, 0.0, "", ""])
    for r in valid_sub:
        for m in re.finditer(r"([\u4e00-\u9fa5]{2,8}(?:储蓄卡|信用卡|银行))[\(（](\d{4})[\)）]", r["pay_method"] + " " + r["cp_desc"]):
            key = f"{m.group(1)}({m.group(2)})"
            st = card_stats[key]
            st[0] += 1
            st[1] += r["amt"]
            if not st[2] or r["dt"] < st[2]:
                st[2] = r["dt"]
            if not st[3] or r["dt"] > st[3]:
                st[3] = r["dt"]

    return {
        "debtor": debtor,
        "start_ym": start_ym,
        "end_ym": end_ym,
        "window_months": window_months,
        "threshold": threshold,
        "total_recs": len(sub),
        "valid_recs": len(valid_sub),
        "months": months,
        "mdata": mdata,
        "hits_k5": hits_k5,
        "peak_win": peak_win,
        "profiles": profiles,
        "card_stats": dict(card_stats),
    }


def render_markdown(res: Dict) -> str:
    mdata = res["mdata"]
    months = res["months"]
    tot = lambda k: sum(mdata[m][k] for m in months)
    k1, k2, k3, k4 = tot("k1"), tot("k2"), tot("k3"), tot("k4")
    k5_gross, k5_refund = tot("k5_gross"), tot("k5_refund")
    k5 = k5_gross - k5_refund
    ext_in = tot("ext_in")

    lines = [
        f"# {res['debtor']}资金流水分析报告（拒执罪五口径标准版）",
        "",
        f"- **统计区间**：`{res['start_ym']}` 至 `{res['end_ym']}`（共 `{len(months)}` 个自然月）",
        f"- **有效核验记录**：原始记录 `{res['total_recs']}` 条，剔除关闭/失败等无效交易后有效记录 `{res['valid_recs']}` 条",
        "- **核心核算原则**：将**信用卡还款、花呗/借呗/信用购还款**列为正式支出项目，同时不再重复计入前端信用挂账消费，严格扣除现金类退款冲销及非个人财产过账。",
        "",
        "---",
        "",
        "## 一、 五口径资金支出对比总表",
        "",
        "| 统计口径 | 口径定义与剔除逻辑 | 全周期金额（元） | 说明 |",
        "| :---: | :--- | ---: | :--- |",
        f"| **口径一** | 原始全口径支出（含失败/关闭/内转） | **{k1:,.2f}** | 账面全部支出流水总量 |",
        f"| **口径二** | 剔除关闭/失败等无效交易后有效支出 | **{k2:,.2f}** | 排除未成交废单 |",
        f"| **口径三** | 剔除本人名下账户内部资金调拨后支出 | **{k3:,.2f}** | 剔除余额↔余额宝/余利宝/本人卡互转 |",
        f"| **口径四** | 实付现金总流出（含信用卡/花呗还款，消信用重复） | **{k4:,.2f}** | 信用卡/花呗还款计入支出，不重复计刷卡 |",
        f"| **口径五（定案净支出）** | **实际对外消费、信用清偿及对外转账净支出** | **{k5:,.2f}** | **扣现金退款 `{k5_refund:,.2f}` 元及特殊排除项 `{tot('special_out'):,.2f}` 元** |",
        f"| *附：同期外部真实流入* | *剔除内转、退款及特殊医疗退款后外部进账* | *{ext_in:,.2f}* | *月均外部流入 `{ext_in / max(1, len(months)):,.2f}` 元* |",
        "",
        "### 口径五分年度构成明细",
        "",
        "| 年度 | 直接消费（元） | 减：现金退款（元） | 亲属/特定通道转移（元） | 其他对外转账（元） | 信用卡还款（元） | 花呗/借呗还款（元） | **口径五净支出（元）** | 外部流入（元） |",
        "| :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    years = sorted(set(m[:4] for m in months))
    for y in years:
        ys = [m for m in months if m.startswith(y)]
        dc = sum(mdata[m]["direct_cash"] for m in ys)
        rf = sum(mdata[m]["k5_refund"] for m in ys)
        rl = sum(mdata[m]["relative"] for m in ys)
        op = sum(mdata[m]["other_p2p"] for m in ys)
        cc = sum(mdata[m]["cc_repay"] for m in ys)
        hb = sum(mdata[m]["huabei_repay"] for m in ys)
        net = sum(mdata[m]["k5_gross"] - mdata[m]["k5_refund"] for m in ys)
        ein = sum(mdata[m]["ext_in"] for m in ys)
        lines.append(
            f"| `{y}` | {dc:,.2f} | {rf:,.2f} | {rl:,.2f} | {op:,.2f} | {cc:,.2f} | {hb:,.2f} | **{net:,.2f}** | {ein:,.2f} |"
        )
    lines.append(
        f"| **合计** | **{tot('direct_cash'):,.2f}** | **{k5_refund:,.2f}** | **{tot('relative'):,.2f}** | **{tot('other_p2p'):,.2f}** | **{tot('cc_repay'):,.2f}** | **{tot('huabei_repay'):,.2f}** | **{k5:,.2f}** | **{ext_in:,.2f}** |"
    )

    lines.extend([
        "",
        "---",
        "",
        f"## 二、 连续 {res['window_months']} 个月口径五净支出超过 {res['threshold']:,.0f} 元的重点期间",
        "",
    ])

    if res["hits_k5"]:
        for s, e_ym, val, in_val, wk1, wk3 in res["hits_k5"]:
            lines.append(
                f"- **达标期间：`{s}` 至 `{e_ym}`**：口径五净支出高达 **`{val:,.2f}` 元**（月均 `{val/res['window_months']:,.2f}` 元）；同期全口径支出 `{wk1:,.2f}` 元、剔除内转支出 `{wk3:,.2f}` 元、外部真实资金流入 `{in_val:,.2f}` 元（月均流入 `{in_val/res['window_months']:,.2f}` 元）。"
            )
    elif res["peak_win"]:
        s, e_ym, val, in_val, wk1, wk3 = res["peak_win"]
        lines.append(f"- 本统计区间内最高连续 {res['window_months']} 个月口径五净支出为 `{s}` 至 `{e_ym}`：**`{val:,.2f}` 元**（未达 `{res['threshold']:,.0f}` 元）。")

    if res["peak_win"]:
        ps, pe = res["peak_win"][0], res["peak_win"][1]
        p_months = build_month_list(ps, pe)
        lines.extend([
            "",
            f"### 峰值区间（`{ps}` 至 `{pe}`）逐月支出明细",
            "",
            "| 月份 | 直接消费（元） | 减：现金退款（元） | 亲属/特定通道（元） | 对外转账（元） | 信用卡/花呗还款（元） | **当月口径五净支出（元）** | 当月外部流入（元） |",
            "| :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ])
        for m in p_months:
            d = mdata[m]
            net = d["k5_gross"] - d["k5_refund"]
            rep = d["cc_repay"] + d["huabei_repay"]
            lines.append(
                f"| `{m}` | {d['direct_cash']:,.2f} | {d['k5_refund']:,.2f} | {d['relative']:,.2f} | {d['other_p2p']:,.2f} | {rep:,.2f} | **{net:,.2f}** | {d['ext_in']:,.2f} |"
            )
        p_net = sum(mdata[m]["k5_gross"] - mdata[m]["k5_refund"] for m in p_months)
        p_in = sum(mdata[m]["ext_in"] for m in p_months)
        lines.append(
            f"| **6个月合计** | **{sum(mdata[m]['direct_cash'] for m in p_months):,.2f}** | **{sum(mdata[m]['k5_refund'] for m in p_months):,.2f}** | **{sum(mdata[m]['relative'] for m in p_months):,.2f}** | **{sum(mdata[m]['other_p2p'] for m in p_months):,.2f}** | **{sum(mdata[m]['cc_repay']+mdata[m]['huabei_repay'] for m in p_months):,.2f}** | **{p_net:,.2f}** | **{p_in:,.2f}** |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 三、 高消费、车辆养护及金融理财“蓄水池”画像",
        "",
        "| 行为维度与特征类别 | 交易笔数 | 累计金额（元） |",
        "| :--- | :---: | ---: |",
    ])
    for label, cnt, amt in res["profiles"]:
        lines.append(f"| {label} | {cnt} 笔 | {amt:,.2f} |")

    lines.extend([
        "",
        "---",
        "",
        "## 四、 流水交叉折射出的银行卡及关联通道清单",
        "",
        "| 银行卡/金融账户 | 出现笔数 | 涉及金额（元） | 首次出现时间 | 末次出现时间 |",
        "| :--- | :---: | ---: | :---: | :---: |",
    ])
    for k, st in sorted(res["card_stats"].items(), key=lambda x: -x[1][1]):
        lines.append(f"| {k} | {st[0]} 笔 | {st[1]:,.2f} | `{st[2]}` | `{st[3]}` |")

    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="拒执罪资金流水五口径统计分析引擎")
    parser.add_argument("--input", required=True, help="输入流水文件路径")
    parser.add_argument("--format", choices=["alipay_txt", "csv"], default="csv", help="输入格式")
    parser.add_argument("--debtor", required=True, help="被执行人姓名")
    parser.add_argument("--id-card", default="", help="被执行人身份证号(alipay_txt分隔用)")
    parser.add_argument("--start", default="", help="起始年月 YYYY-MM")
    parser.add_argument("--end", default="", help="结束年月 YYYY-MM")
    parser.add_argument("--window-months", type=int, default=6, help="滚动窗口月数，默认6")
    parser.add_argument("--threshold", type=float, default=60000.0, help="滚动窗口预警阈值，默认60000")
    parser.add_argument("--exclude-keywords", default="", help="需排除的非个人财产关键词(逗号分隔)")
    parser.add_argument("--exclude-exact", default="", help="精确排除项: YYYY-MM-DD|关键词|金额(分号分隔)")
    parser.add_argument("--relative-keywords", default="", help="重点亲属/转移通道关键词(逗号分隔)")
    parser.add_argument("--out", required=True, help="输出Markdown分析报告路径")
    args = parser.parse_args()

    if args.format == "alipay_txt":
        recs = parse_alipay_txt(args.input, args.id_card, args.debtor)
    else:
        recs = parse_csv_file(args.input)

    if not recs:
        raise SystemExit("未解析到有效流水记录，请检查输入文件与格式参数。")

    start_ym = args.start or recs[0]["ym"]
    end_ym = args.end or recs[-1]["ym"]
    exclude_kws = [x.strip() for x in args.exclude_keywords.split(",") if x.strip()]
    relative_kws = [x.strip() for x in args.relative_keywords.split(",") if x.strip()]
    exclude_exact = []
    for item in [x.strip() for x in args.exclude_exact.split(";") if x.strip()]:
        p = item.split("|")
        if len(p) == 3:
            exclude_exact.append((p[0].strip(), p[1].strip(), float(p[2].strip())))

    res = analyze(
        recs,
        debtor=args.debtor,
        start_ym=start_ym,
        end_ym=end_ym,
        window_months=args.window_months,
        threshold=args.threshold,
        exclude_kws=exclude_kws,
        exclude_exact=exclude_exact,
        relative_kws=relative_kws,
    )
    md = render_markdown(res)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"OK: Generated {args.out} | K5={sum(res['mdata'][m]['k5_gross']-res['mdata'][m]['k5_refund'] for m in res['months']):,.2f} | Hits={len(res['hits_k5'])}")


if __name__ == "__main__":
    main()
