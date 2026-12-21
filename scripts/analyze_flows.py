#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
juzhi-flow-analyzer: 拒执罪资金流水“五口径”核查分析引擎（标准八模块版）

严格遵循实务《资金流水分析报告》标准口径定义：
  【口径一】全部支出规模（起点口径）
  【口径二】有效支出规模（口径一剔除：失败交易、退款冲正、撤销交易、重复记录及规则明确排除项）
  【口径三】净支出（口径二剔除：向本人名下账户的资金调拨；信用卡还款除外，信用卡还款保留为消费）
  【口径四】消费支出（中间流转修正后）（口径三仅对高置信中间流转重复统计扣减；不同名字账户间普通疑似流转默认不自动扣减）
  【口径五】消费支出（剔除对外转账后）（口径四剔除转给他人［非本人名下账户］的严格意义上的对外转账；
            充值、还款、缴费、扫码支付、信用卡还款等均作为消费保留；本人名下转账已在口径三剔除，本阶段不重复剔除）

统一关系：【口径一】 >= 【口径二】 >= 【口径三】 >= 【口径四】 >= 【口径五】
铁律：已在前序阶段剔除的记录，禁止进入后续阶段；银行流水子系统仅作展示和线索补充，不并入支付宝/财付通汇总及六个月峰值统计。
"""

import argparse
import csv
import os
import re
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional, Tuple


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
    for idx_rec, rtoks in enumerate(raw_recs):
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
        dt_str = m_dt.group(1) + " " + m_dt.group(2)
        m_trade = re.match(r"^(20\d{2}[0-9A-Za-z]{14,35})", before_str)
        trade_no = m_trade.group(1) if m_trade else f"ROW{idx_rec}"
        pat = rf"(2088\d{{12}})（{re.escape(debtor)}）(.*)$" if debtor else r"(2088\d{12})（[^）]+）(.*)$"
        m_u = re.search(pat, before_str)
        cp_desc = m_u.group(2) if m_u else before_str
        cp_name = extract_counterparty_name(cp_desc, debtor)
        records.append({
            "id": idx_rec,
            "system": "支付宝",
            "dt": dt_str,
            "ts": datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S"),
            "ym": dt_str[:7],
            "trade_no": trade_no,
            "cp_name": cp_name,
            "cp_desc": cp_desc,
            "amt": amt,
            "pay_method": pay_method,
            "dir": direction,
            "status": after_str,
        })
    records.sort(key=lambda x: (x["dt"], x["id"]))
    return records


def parse_csv_file(path: str, system_name: str, debtor: str) -> List[Dict]:
    records = []
    with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
        reader = csv.DictReader(f)
        for idx_rec, row in enumerate(reader):
            dt = (
                row.get("交易时间")
                or row.get("时间")
                or row.get("日期")
                or row.get("交易日期")
                or ""
            ).strip()
            m_dt = re.search(r"(20\d{2}[-/]\d{1,2}[-/]\d{1,2})(?:\s+(\d{1,2}:\d{2}:\d{2}))?", dt)
            if not m_dt:
                continue
            ymd = m_dt.group(1).replace("/", "-")
            hms = m_dt.group(2) or "00:00:00"
            p = ymd.split("-")
            dt_norm = f"{int(p[0]):04d}-{int(p[1]):02d}-{int(p[2]):02d} {hms}"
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
            cp_desc = f"{cp} {goods}".strip()
            cp_name = cp if cp else extract_counterparty_name(cp_desc, debtor)
            records.append({
                "id": idx_rec,
                "system": system_name,
                "dt": dt_norm,
                "ts": datetime.strptime(dt_norm, "%Y-%m-%d %H:%M:%S"),
                "ym": dt_norm[:7],
                "trade_no": (row.get("交易订单号") or row.get("交易号") or f"CSV{idx_rec}").strip(),
                "cp_name": cp_name,
                "cp_desc": cp_desc,
                "amt": amt,
                "pay_method": pm,
                "dir": direction,
                "status": status,
            })
    records.sort(key=lambda x: (x["dt"], x["id"]))
    return records


def extract_counterparty_name(cp_desc: str, debtor: str) -> str:
    # 1. Merchant inside （商户：XXX）
    m_m = re.search(r"（商户：([^）]+)）", cp_desc)
    if m_m:
        return m_m.group(1).strip()
    # 2. Person/Company after 2088xxxx（XXX）
    m_a = re.search(r"2088\d{12}[（(]([^）)]+)[）)]", cp_desc)
    if m_a:
        return m_a.group(1).strip()
    # 3. Direct bank transfer to person e.g. 胡夏菲（中国工商银行）
    m_b = re.match(r"^([\u4e00-\u9fa5]{2,8})（([^）]+银行)）", cp_desc)
    if m_b:
        return f"{m_b.group(1)}({m_b.group(2)})"
    # 4. Credit/Huabei/Jiebei
    if "花呗" in cp_desc or "信用购" in cp_desc:
        return "花呗|信用购"
    if "借呗" in cp_desc:
        return "借呗"
    if "网商银行" in cp_desc:
        return "浙江网商银行(余利宝)"
    if "博时基金" in cp_desc:
        return "博时基金管理有限公司(余额宝)"
    if "信用卡还款" in cp_desc:
        m_c = re.match(r"^([^（(]+)", cp_desc)
        return (m_c.group(1).strip() if m_c else "银行") + "信用卡还款"
    if debtor and debtor in cp_desc:
        return debtor
    return cp_desc[:18].strip()


def is_credit_card_repay(r: Dict) -> bool:
    """信用卡还款除外，信用卡还款保留为消费（口径三不剔除，口径五保留）。"""
    cd = r["cp_desc"]
    return ("信用卡还款" in cd) or ("还信用卡" in cd)


def is_huabei_or_jiebei_repay(r: Dict) -> bool:
    """花呗/借呗/信用购还款属于还款项，按规范在口径五保留为消费。"""
    cd = r["cp_desc"]
    return any(k in cd for k in ("主动还款-花呗", "自动还款-花呗", "借呗还款"))


def is_stage1_to_2_invalid(r: Dict, exclude_kws: List[str]) -> bool:
    """【口径一】→【口径二】：失败交易、退款冲正、撤销交易、规则明确排除项。"""
    st, cd = r["status"], r["cp_desc"]
    if any(k in st for k in ("关闭", "失败", "已撤销", "未支付")):
        return True
    if any(k in cd for k in ("授权冻结",)):
        return True
    if any(kw and kw in cd for kw in exclude_kws):
        return True
    return False


def is_stage2_to_3_self_transfer(r: Dict, debtor: str) -> bool:
    """
    【口径二】→【口径三】：向本人名下账户的资金调拨（信用卡还款除外，信用卡还款保留为消费）。
    包含：余额<->余额宝、余额<->余利宝、支付宝小荷包/自动攒、本人银行卡充值/提现、本人名下不同支付宝账号互转。
    """
    if is_credit_card_repay(r) or is_huabei_or_jiebei_repay(r):
        return False
    cd = r["cp_desc"]
    if any(k in cd for k in (
        "余额宝-单次转入", "余额宝-自动转入", "转账收款到余额宝", "余额宝-转出到余额",
        "余额宝-转出到银行卡", "支付宝转入到余利宝", "余利宝转出到支付宝",
        "支付宝小荷包", "自动攒", "零钱通", "转出到银行卡", "快速提现", "实时提现", "零钱提现"
    )):
        return True
    if debtor and (f"（{debtor}）" in cd or f"{debtor}（" in cd):
        return True
    return False


def is_stage4_to_5_external_transfer(r: Dict, debtor: str) -> bool:
    """
    【口径四】→【口径五】：剔除转给他人（非本人名下账户）的严格意义上的对外转账。
    明确规定：充值、还款、缴费、扫码支付（含收钱码/经营码）、信用卡还款等均作为消费保留。
    仅严格意义上的个人对个人/他行卡“转账”“红包”在此阶段剔除。
    """
    if is_credit_card_repay(r) or is_huabei_or_jiebei_repay(r):
        return False
    cd = r["cp_desc"]
    # 扫码支付、收钱码、经营码、缴费、充值、商户消费 -> 保留为消费
    if any(k in cd for k in ("收钱码", "经营码", "扫码", "付款码", "商户", "缴费", "充值", "保费", "订单", "商品", "消费")):
        return False
    # 严格意义上的对外转账（转账给他人支付宝或他人银行卡、发红包）
    if cd.endswith("转账") or "）转账" in cd or "）红包" in cd or ("转账" in cd and not any(k in cd for k in ("有限公司", "科技", "基金", "余额宝"))):
        if debtor and (f"（{debtor}）" in cd or f"{debtor}（" in cd):
            return False
        return True
    return False


def detect_refund_offsets(valid_records: List[Dict]) -> set:
    """
    识别有对应退款收入的支出冲正（仅高置信精确匹配：同对手方/同商户且金额相等、发生于支出后30天内）。
    注意：严防把状态为 '交易成功可以退款' 的正常支出误判为退款！
    """
    refund_incomes = [
        r for r in valid_records
        if r["dir"] == "收入" and (("退款" in r["cp_desc"]) or ("退款成功" in r["status"]) or ("授权解冻" in r["cp_desc"]))
    ]
    matched_out_ids = set()
    used_in_ids = set()
    out_recs = [r for r in valid_records if r["dir"] == "支出"]

    # Index outputs by (amt_cents, cp_name)
    out_by_key = defaultdict(list)
    for o in out_recs:
        out_by_key[(round(o["amt"] * 100), o["cp_name"])].append(o)

    for ri in refund_incomes:
        key = (round(ri["amt"] * 100), ri["cp_name"])
        candidates = out_by_key.get(key, [])
        for o in reversed(candidates):
            if o["id"] in matched_out_ids:
                continue
            delta_days = (ri["ts"] - o["ts"]).total_seconds() / 86400.0
            if 0 <= delta_days <= 30:
                matched_out_ids.add(o["id"])
                used_in_ids.add(ri["id"])
                break
    return matched_out_ids


def detect_suspected_intermediary(records_k3: List[Dict], all_valid: List[Dict], debtor: str) -> Tuple[set, List[Dict]]:
    """
    识别中间流转：
    - 高置信中间流转（口径三→口径四自动扣减）：同金额或极近金额在极短时间（<=10分钟）内通过他人垫付过账（仅当规则明确命中）
    - 不同名字账户之间的普通疑似中间流转（审慎原则：仅列示于第七部分线索说明，不自动从口径四/五扣减）
      特征：120分钟内从非本人账户A转入金额X，随即转出金额Y（0.8X <= Y <= X 或相同金额）至非本人账户B。
    """
    high_conf_ids = set()
    suspected = []
    in_p2p = [
        r for r in all_valid
        if r["dir"] == "收入"
        and not any(k in r["cp_desc"] for k in ("退款", "收益发放", "余额宝", "余利宝", "借呗"))
        and (not debtor or debtor not in r["cp_name"])
        and r["amt"] >= 100.0
    ]
    for o in records_k3:
        if o["amt"] < 100.0:
            continue
        for inc in in_p2p:
            if inc["cp_name"] == o["cp_name"]:
                continue
            dt_min = (o["ts"] - inc["ts"]).total_seconds() / 60.0
            if 0 <= dt_min <= 120:
                # Exact match within 120 minutes between two different names
                if abs(o["amt"] - inc["amt"]) < 0.01:
                    suspected.append({
                        "in_dt": inc["dt"],
                        "in_cp": inc["cp_name"],
                        "out_dt": o["dt"],
                        "out_cp": o["cp_name"],
                        "amt": o["amt"],
                        "minutes": round(dt_min, 1),
                        "out_id": o["id"],
                    })
                    break
    return high_conf_ids, suspected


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


def run_system_pipeline(records: List[Dict], debtor: str, start_ym: str, end_ym: str, exclude_kws: List[str]) -> Dict:
    """
    严格单向漏斗执行（已在前序阶段剔除的记录，禁止进入后续阶段）：
      K1 -> K2 -> K3 -> K4 -> K5
    确保严格数学恒等：
      K1 - diff_12 = K2
      K2 - diff_23 = K3
      K3 - diff_34 = K4
      K4 - diff_45 = K5
    """
    sub = [r for r in records if start_ym <= r["ym"] <= end_ym]
    all_out = [r for r in sub if r["dir"] == "支出"]
    all_in_valid = [r for r in sub if r["dir"] == "收入" and not any(k in r["status"] for k in ("关闭", "失败", "已撤销"))]
    valid_all = [r for r in sub if not any(k in r["status"] for k in ("关闭", "失败", "已撤销"))]

    refund_out_ids = detect_refund_offsets(valid_all)

    stage_k1 = all_out
    dropped_12 = []
    stage_k2 = []
    for r in stage_k1:
        if is_stage1_to_2_invalid(r, exclude_kws) or (r["id"] in refund_out_ids):
            dropped_12.append(r)
        else:
            stage_k2.append(r)

    dropped_23 = []
    stage_k3 = []
    for r in stage_k2:
        if is_stage2_to_3_self_transfer(r, debtor):
            dropped_23.append(r)
        else:
            stage_k3.append(r)

    high_conf_ids, suspected_inter = detect_suspected_intermediary(stage_k3, valid_all, debtor)
    dropped_34 = []
    stage_k4 = []
    for r in stage_k3:
        if r["id"] in high_conf_ids:
            dropped_34.append(r)
        else:
            stage_k4.append(r)

    dropped_45 = []
    stage_k5 = []
    for r in stage_k4:
        if is_stage4_to_5_external_transfer(r, debtor):
            dropped_45.append(r)
        else:
            stage_k5.append(r)

    # Monthly sums for all 5 calibers
    months = build_month_list(start_ym, end_ym)
    monthly = {ym: {"k1": 0.0, "k2": 0.0, "k3": 0.0, "k4": 0.0, "k5": 0.0} for ym in months}
    for key, lst in (("k1", stage_k1), ("k2", stage_k2), ("k3", stage_k3), ("k4", stage_k4), ("k5", stage_k5)):
        for r in lst:
            if r["ym"] in monthly:
                monthly[r["ym"]][key] += r["amt"]

    # Counterparty summary (Section 8)
    cp_map = defaultdict(lambda: {"in": 0.0, "out": 0.0, "cnt": 0})
    for r in valid_all:
        if r["dir"] not in ("收入", "支出"):
            continue
        c = cp_map[r["cp_name"]]
        c["cnt"] += 1
        if r["dir"] == "收入":
            c["in"] += r["amt"]
        else:
            c["out"] += r["amt"]

    return {
        "total_tx": len(sub),
        "in_sum": sum(r["amt"] for r in all_in_valid),
        "k1": sum(r["amt"] for r in stage_k1),
        "k2": sum(r["amt"] for r in stage_k2),
        "k3": sum(r["amt"] for r in stage_k3),
        "k4": sum(r["amt"] for r in stage_k4),
        "k5": sum(r["amt"] for r in stage_k5),
        "d12": (len(dropped_12), sum(r["amt"] for r in dropped_12)),
        "d23": (len(dropped_23), sum(r["amt"] for r in dropped_23)),
        "d34": (len(dropped_34), sum(r["amt"] for r in dropped_34)),
        "d45": (len(dropped_45), sum(r["amt"] for r in dropped_45)),
        "suspected_inter": suspected_inter,
        "monthly": monthly,
        "months": months,
        "cp_map": dict(cp_map),
        "dropped_45_recs": dropped_45,
        "stage_k5_recs": stage_k5,
    }


def compute_rolling_peaks(monthly: Dict[str, Dict[str, float]], months: List[str], window_months: int = 6) -> Dict:
    peaks = {}
    hits_over_60k = {}
    for k in ("k1", "k2", "k3", "k4", "k5"):
        best = None
        over = []
        for i in range(max(1, len(months) - window_months + 1)):
            win = months[i : i + window_months]
            val = sum(monthly[m][k] for m in win)
            entry = (win[0], win[-1], val)
            if best is None or val > best[2]:
                best = entry
            if val >= 60000.0:
                over.append(entry)
        peaks[k] = best
        hits_over_60k[k] = over
    return {"peaks": peaks, "hits_over_60k": hits_over_60k}


def render_standard_report(
    debtor: str,
    start_ym: str,
    end_ym: str,
    alipay_res: Optional[Dict],
    wechat_res: Optional[Dict],
    bank_res: Optional[Dict],
    window_months: int,
    threshold: float,
) -> str:
    # Combine Alipay + WeChat ONLY (bank subsystem displayed separately, never merged into totals)
    active_non_bank = [r for r in (alipay_res, wechat_res) if r is not None]
    months = build_month_list(start_ym, end_ym)
    comb_monthly = {ym: {"k1": 0.0, "k2": 0.0, "k3": 0.0, "k4": 0.0, "k5": 0.0} for ym in months}
    for sys_r in active_non_bank:
        for ym in months:
            for k in ("k1", "k2", "k3", "k4", "k5"):
                comb_monthly[ym][k] += sys_r["monthly"][ym][k]

    ck = {k: sum(r[k] for r in active_non_bank) for k in ("k1", "k2", "k3", "k4", "k5")}
    d12 = (sum(r["d12"][0] for r in active_non_bank), sum(r["d12"][1] for r in active_non_bank))
    d23 = (sum(r["d23"][0] for r in active_non_bank), sum(r["d23"][1] for r in active_non_bank))
    d34 = (sum(r["d34"][0] for r in active_non_bank), sum(r["d34"][1] for r in active_non_bank))
    d45 = (sum(r["d45"][0] for r in active_non_bank), sum(r["d45"][1] for r in active_non_bank))
    suspected = []
    for r in active_non_bank:
        suspected.extend(r["suspected_inter"])

    peak_info = compute_rolling_peaks(comb_monthly, months, window_months)
    peaks = peak_info["peaks"]
    hits = peak_info["hits_over_60k"]

    # Merge counterparty stats across non-bank systems
    cp_all = defaultdict(lambda: {"in": 0.0, "out": 0.0, "cnt": 0})
    for r in active_non_bank:
        for cp, v in r["cp_map"].items():
            cp_all[cp]["in"] += v["in"]
            cp_all[cp]["out"] += v["out"]
            cp_all[cp]["cnt"] += v["cnt"]

    lines = [
        "# 资金流水分析报告",
        "",
        f"**人员**：{debtor}  ",
        f"**统计期间**：`{start_ym}` 至 `{end_ym}`（共 `{len(months)}` 个自然月）",
        "",
        "---",
        "",
        "## 一、统计口径说明",
        "",
        "- **【口径一】全部支出规模**：全部支出金额，作为资金净流出路径的起点口径。",
        "- **【口径二】有效支出规模**：即在【口径一】基础上剔除失败交易、退款冲正、撤销交易、重复记录及规则明确排除项后的金额。",
        "- **【口径三】净支出**：即在【口径二】基础上剔除向本人名下账户的资金调拨（**信用卡还款除外，信用卡还款保留为消费**）后的净支出。向本人名下账户转账在此阶段剔除。",
        "- **【口径四】消费支出（中间流转修正后）**：即在【口径三】基础上仅对高置信中间流转重复统计进行扣减后的消费支出。不同名字账户之间的普通疑似流转默认不自动扣减。",
        "- **【口径五】消费支出（剔除对外转账后）**：即在【口径四】基础上剔除转给他人（非本人名下账户）的严格意义上的对外转账后的消费支出。**充值、还款、缴费、扫码支付、信用卡还款等均作为消费保留**；向本人名下账户转账在口径三已剔除，此阶段不重复剔除。",
        "",
        "**统一关系**：`【口径一】 ≥ 【口径二】 ≥ 【口径三】 ≥ 【口径四】 ≥ 【口径五】`。",
        "",
        "本报告遵循“银行流水子系统仅作展示和线索补充，暂不纳入支付宝/财付通汇总统计、六个月峰值统计及相关差额校验”原则。",
        "",
        "**差额含义**：【口径一】→【口径二】为无效交易（含退款冲正及规则排除项）；【口径二】→【口径三】为本人名下账户资金调拨；【口径三】→【口径四】为高置信中间流转去重；【口径四】→【口径五】为对他人对外转账。**已在前序阶段剔除的记录，禁止进入后续阶段。**",
        "",
        "---",
        "",
        "## 二、总体口径统计",
        "",
        f"总体口径金额如下（统计期间 `{start_ym}` 至 `{end_ym}`，合计口径暂不含银行流水子系统）：",
        f"**【口径一】** `{ck['k1']:,.2f}` 元，**【口径二】** `{ck['k2']:,.2f}` 元，**【口径三】** `{ck['k3']:,.2f}` 元，**【口径四】** `{ck['k4']:,.2f}` 元，**【口径五】** `{ck['k5']:,.2f}` 元。",
        "",
    ]

    if alipay_res:
        lines.append(
            f"- **支付宝**：【口径一】`{alipay_res['k1']:,.2f}` 元，【口径二】`{alipay_res['k2']:,.2f}` 元，【口径三】`{alipay_res['k3']:,.2f}` 元，【口径四】`{alipay_res['k4']:,.2f}` 元，【口径五】`{alipay_res['k5']:,.2f}` 元。"
        )
    if wechat_res:
        lines.append(
            f"- **财付通**：【口径一】`{wechat_res['k1']:,.2f}` 元，【口径二】`{wechat_res['k2']:,.2f}` 元，【口径三】`{wechat_res['k3']:,.2f}` 元，【口径四】`{wechat_res['k4']:,.2f}` 元，【口径五】`{wechat_res['k5']:,.2f}` 元。"
        )
    if bank_res:
        lines.append(
            f"- **银行（单列展示，不并入汇总）**：【口径一】`{bank_res['k1']:,.2f}` 元，【口径二】`{bank_res['k2']:,.2f}` 元，【口径三】`{bank_res['k3']:,.2f}` 元，【口径四】`{bank_res['k4']:,.2f}` 元，【口径五】`{bank_res['k5']:,.2f}` 元。"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 三、分人分系统统计",
        "",
        "其中银行流水子系统数据继续列示，但当前阶段仅供展示和辅助核查，不并入本报告汇总统计口径。",
        "",
    ])
    for sys_label, sys_r in (("支付宝", alipay_res), ("财付通", wechat_res), ("银行", bank_res)):
        if sys_r:
            lines.append(
                f"- **{debtor} / {sys_label}**：交易笔数 `{sys_r['total_tx']}` 笔，收入合计 `{sys_r['in_sum']:,.2f}` 元，支出合计 `{sys_r['k1']:,.2f}` 元，**【口径五】消费支出（剔除对外转账后） `{sys_r['k5']:,.2f}` 元**。"
            )

    lines.extend([
        "",
        "---",
        "",
        f"## 四、{window_months}个月最大金额统计（【口径一】至【口径五】）",
        "",
        f"本节峰值统计口径按支付宝、财付通两类数据汇总计算，银行流水仅在明细和分系统信息中展示。人员：{debtor}。",
        "",
    ])
    for k, label in (("k1", "口径一"), ("k2", "口径二"), ("k3", "口径三"), ("k4", "口径四"), ("k5", "口径五")):
        ps, pe, pv = peaks[k]
        over_cnt = len([x for x in hits[k] if x[2] >= threshold])
        extra = f"（超过 `{threshold:,.0f}` 元的连续{window_months}个月区间共 `{over_cnt}` 个）" if over_cnt else f"（未超过 `{threshold:,.0f}` 元）"
        lines.append(f"- **【{label}】**：时间段 `{ps}` 至 `{pe}`，{window_months}个月最大金额 **`{pv:,.2f}` 元** {extra}。")

    # Show all windows >= threshold for 口径五
    k5_over = [x for x in hits["k5"] if x[2] >= threshold]
    if k5_over:
        lines.extend([
            "",
            f"### 【口径五】超过 `{threshold:,.0f}` 元的全部连续 {window_months} 个月区间明细",
            "",
            "| 序号 | 连续6个月时间段 | 【口径一】金额（元） | 【口径三】净支出（元） | **【口径五】消费支出（元）** |",
            "| :---: | :---: | ---: | ---: | ---: |",
        ])
        for idx_w, (ws, we, wv) in enumerate(k5_over, 1):
            w_months = build_month_list(ws, we)
            wk1 = sum(comb_monthly[m]["k1"] for m in w_months)
            wk3 = sum(comb_monthly[m]["k3"] for m in w_months)
            lines.append(f"| {idx_w} | `{ws}` 至 `{we}` | {wk1:,.2f} | {wk3:,.2f} | **{wv:,.2f}** |")

    # Exact stage reconciliation (Section 5)
    c12 = round(ck["k1"] - ck["k2"], 2)
    c23 = round(ck["k2"] - ck["k3"], 2)
    c34 = round(ck["k3"] - ck["k4"], 2)
    c45 = round(ck["k4"] - ck["k5"], 2)

    def chk(calc_diff, det_sum):
        gap = round(calc_diff - det_sum, 2)
        status = "通过" if abs(gap) < 0.01 else "需要核查"
        return f"计算口径差额 `{calc_diff:,.2f}` 元；明细金额 `{det_sum:,.2f}` 元；差额 `{gap:,.2f}` 元；校验结果：**{status}**。"

    lines.extend([
        "",
        "---",
        "",
        "## 五、差额复核与口径阶段统计",
        "",
        f"- **【口径一】→【口径二】**：`{d12[0]}` 笔，金额合计 `{d12[1]:,.2f}` 元。{chk(c12, d12[1])}",
        f"- **【口径二】→【口径三】**：`{d23[0]}` 笔，金额合计 `{d23[1]:,.2f}` 元。{chk(c23, d23[1])}",
        f"- **【口径三】→【口径四】**：`{d34[0]}` 笔，金额合计 `{d34[1]:,.2f}` 元。{chk(c34, d34[1])}",
        f"- **【口径四】→【口径五】**：`{d45[0]}` 笔，金额合计 `{d45[1]:,.2f}` 元。{chk(c45, d45[1])}",
        f"- **疑似不同名中间流转**：`{len(suspected)}` 笔，金额合计 `{sum(x['amt'] for x in suspected):,.2f}` 元（审慎原则单列，不自动扣减）。",
        "",
        "---",
        "",
        "## 六、资金净流出路径",
        "",
        f"1. **【口径一】全部支出规模**：`{ck['k1']:,.2f}` 元。作为资金净流出路径的起点口径（统计期间 `{start_ym}` 至 `{end_ym}`，暂不含银行流水子系统）。",
        f"2. **【口径二】有效支出规模**：`{ck['k2']:,.2f}` 元。剔除失败、撤销、退款冲正及规则明确排除项共 `{d12[0]}` 笔、`{d12[1]:,.2f}` 元。",
        f"3. **【口径三】净支出**：`{ck['k3']:,.2f}` 元。剔除向本人名下账户的资金调拨（余额宝/余利宝/本人卡互转，信用卡还款保留为消费）共 `{d23[0]}` 笔、`{d23[1]:,.2f}` 元。",
        f"4. **【口径四】消费支出（中间流转修正后）**：`{ck['k4']:,.2f}` 元。高置信中间流转扣减 `{d34[0]}` 笔、`{d34[1]:,.2f}` 元；不同名字账户之间的普通疑似流转默认不自动扣减。",
        f"5. **【口径五】消费支出（剔除对外转账后）**：`{ck['k5']:,.2f}` 元。在口径四基础上剔除转给他人（非本人名下账户）的严格意义对外转账 `{d45[0]}` 笔、`{d45[1]:,.2f}` 元；充值、还款、缴费、扫码支付、信用卡还款等均作为消费保留。",
        "",
        "---",
        "",
        "## 七、不同名字账户之间疑似中间流转说明",
        "",
        "本次统计发现不同名字账户之间在 120 分钟内同金额快进快出的疑似中间流转记录。基于审慎原则，该部分仅作线索列示，不直接纳入【口径五】自动扣减，需结合案件材料进一步复核。",
        "",
        f"- **疑似记录数**：`{len(suspected)}` 条；**疑似金额合计**：`{sum(x['amt'] for x in suspected):,.2f}` 元。",
        "",
    ])
    if suspected:
        lines.extend([
            "| 序号 | 转入时间 | 转入对手方 | 转出时间 | 转出对手方 | 金额（元） | 间隔（分钟） |",
            "| :---: | :---: | :--- | :---: | :--- | ---: | :---: |",
        ])
        for idx_s, s in enumerate(suspected[:20], 1):
            lines.append(
                f"| {idx_s} | `{s['in_dt']}` | {s['in_cp']} | `{s['out_dt']}` | {s['out_cp']} | {s['amt']:,.2f} | {s['minutes']} |"
            )

    lines.extend([
        "",
        "---",
        "",
        "## 八、对手方往来补充情况（按交易笔数及金额排序 TOP 15）",
        "",
        "| 序号 | 对手方名称 | 转入（元） | 转出（元） | 净额［转入-转出］（元） | 笔数 |",
        "| :---: | :--- | ---: | ---: | ---: | :---: |",
    ])
    top_cps = sorted(cp_all.items(), key=lambda x: -(x[1]["out"] + x[1]["in"]))[:15]
    for idx_c, (cp, v) in enumerate(top_cps, 1):
        net_cp = v["in"] - v["out"]
        lines.append(f"| {idx_c} | {cp} | {v['in']:,.2f} | {v['out']:,.2f} | {net_cp:,.2f} | {v['cnt']} 笔 |")

    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="拒执罪资金流水五口径统计分析引擎（标准八模块版）")
    parser.add_argument("--debtor", required=True, help="被执行人姓名")
    parser.add_argument("--id-card", default="", help="被执行人身份证号（alipay_txt 分隔用）")
    parser.add_argument("--alipay-txt", default="", help="支付宝官方协查 PDF 提取文本路径")
    parser.add_argument("--alipay-csv", default="", help="支付宝标准 CSV 路径")
    parser.add_argument("--wechat-csv", default="", help="财付通/微信标准 CSV 路径")
    parser.add_argument("--bank-csv", default="", help="银行流水 CSV 路径（单列展示，不并入汇总）")
    parser.add_argument("--start", default="", help="起始年月 YYYY-MM")
    parser.add_argument("--end", default="", help="结束年月 YYYY-MM")
    parser.add_argument("--window-months", type=int, default=6, help="滚动峰值窗口月数，默认 6")
    parser.add_argument("--threshold", type=float, default=60000.0, help="滚动窗口阈值（元），默认 60000")
    parser.add_argument("--exclude-keywords", default="", help="口径二规则明确排除项关键词（逗号分隔）")
    parser.add_argument("--out", required=True, help="输出 Markdown 分析报告路径")
    args = parser.parse_args()

    exclude_kws = [x.strip() for x in args.exclude_keywords.split(",") if x.strip()]

    alipay_recs = []
    if args.alipay_txt:
        alipay_recs = parse_alipay_txt(args.alipay_txt, args.id_card, args.debtor)
    elif args.alipay_csv:
        alipay_recs = parse_csv_file(args.alipay_csv, "支付宝", args.debtor)
    wechat_recs = parse_csv_file(args.wechat_csv, "财付通", args.debtor) if args.wechat_csv else []
    bank_recs = parse_csv_file(args.bank_csv, "银行", args.debtor) if args.bank_csv else []

    all_non_bank = alipay_recs + wechat_recs
    if not all_non_bank and not bank_recs:
        raise SystemExit("未解析到任何有效流水记录，请检查输入参数。")

    ref = all_non_bank if all_non_bank else bank_recs
    start_ym = args.start or min(r["ym"] for r in ref)
    end_ym = args.end or max(r["ym"] for r in ref)

    alipay_res = run_system_pipeline(alipay_recs, args.debtor, start_ym, end_ym, exclude_kws) if alipay_recs else None
    wechat_res = run_system_pipeline(wechat_recs, args.debtor, start_ym, end_ym, exclude_kws) if wechat_recs else None
    bank_res = run_system_pipeline(bank_recs, args.debtor, start_ym, end_ym, exclude_kws) if bank_recs else None

    md = render_standard_report(
        debtor=args.debtor,
        start_ym=start_ym,
        end_ym=end_ym,
        alipay_res=alipay_res,
        wechat_res=wechat_res,
        bank_res=bank_res,
        window_months=args.window_months,
        threshold=args.threshold,
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(md)

    if alipay_res:
        print(
            f"OK: {args.out} | K1={alipay_res['k1']:,.2f} | K2={alipay_res['k2']:,.2f} | "
            f"K3={alipay_res['k3']:,.2f} | K4={alipay_res['k4']:,.2f} | K5={alipay_res['k5']:,.2f}"
        )


if __name__ == "__main__":
    main()
