---
name: juzhi-flow-analyzer
description: >-
  Standard 5-caliber forensic fund-flow analysis skill for Chinese Refusal to Execute
  Judgments/Rulings (拒不执行判决、裁定罪, 刑法第313条 & 法释〔2024〕13号) cases.
  Implements the exact 5-caliber waterfall (口径一全部支出 → 口径二有效支出 → 口径三净支出［信用卡还款保留］
  → 口径四中间流转修正消费支出 → 口径五剔除对外转账后消费支出), separates bank subsystem from
  Alipay/WeChat totals, runs rolling 6-month peak analysis across all 5 calibers, reconciles
  stage differences with zero-gap checks, detects suspected cross-name intermediary transfers,
  and outputs the standard 8-section 《资金流水分析报告》 and 《拒执罪立案侦查申请书》.
---

# 拒执罪资金流水“五口径”核查分析 Skill (`juzhi-flow-analyzer`)

本 Skill 严格按照实务标准《资金流水分析报告》的 **五口径单向漏斗规则** 与 **八大标准模块** 设计，用于执行案件及拒不执行判决、裁定罪（《刑法》第313条、`法释〔2024〕13号`）立案侦查申请与刑事自诉前的资金流水穿透统计。

## 五口径核心定义（强制单向漏斗）

严格满足 **`【口径一】 ≥ 【口径二】 ≥ 【口径三】 ≥ 【口径四】 ≥ 【口径五】`**，**已在前序阶段剔除的记录，禁止进入后续阶段**：

1. **【口径一】全部支出规模**：全部支出金额（起点口径）。
2. **【口径二】有效支出规模**：在【口径一】基础上剔除 **失败交易、退款冲正、撤销交易、重复记录及规则明确排除项** 后的金额。
3. **【口径三】净支出**：在【口径二】基础上剔除 **向本人名下账户的资金调拨（信用卡还款除外，信用卡还款保留为消费）** 后的净支出。向本人名下账户转账在此阶段剔除。
4. **【口径四】消费支出（中间流转修正后）**：在【口径三】基础上 **仅对高置信中间流转重复统计进行扣减** 后的消费支出；不同名字账户之间的普通疑似流转默认不自动扣减（仅于第七部分线索列示）。
5. **【口径五】消费支出（剔除对外转账后）**：在【口径四】基础上 **剔除转给他人（非本人名下账户）的严格意义上的对外转账** 后的消费支出。**充值、还款、缴费、扫码支付、信用卡还款等均作为消费保留**；向本人名下账户转账已在口径三剔除，本阶段不重复剔除。

> **银行流水子系统隔离规则**：银行流水子系统仅作展示和线索补充，**暂不纳入支付宝、财付通汇总统计、六个月峰值统计及相关差额校验**，防止第三方支付绑卡扣款与银行卡流水发生跨系统重复统计。

## 使用步骤

1. **运行标准五口径分析引擎** [scripts/analyze_flows.py](./scripts/analyze_flows.py)：
   ```bash
   python scripts/analyze_flows.py \
     --debtor <被执行人姓名> \
     --id-card <身份证号(支付宝协查文本必填)> \
     --alipay-txt <支付宝协查提取文本> \
     --wechat-csv <财付通CSV(可选)> \
     --bank-csv <银行CSV(可选，单列展示)> \
     --start <YYYY-MM> \
     --end <YYYY-MM> \
     --window-months 6 \
     --threshold 60000 \
     --out <输出资金流水分析报告.md>
   ```
2. **核验标准八大输出模块**：
   - 一、统计口径说明
   - 二、总体口径统计（支付宝+财付通汇总，银行单列）
   - 三、分人分系统统计（笔数、收入、支出、口径五）
   - 四、六个月最大金额统计（【口径一】至【口径五】全部峰值及超6万元区间）
   - 五、差额复核与口径阶段统计（校验四级差额全部“通过”，差额 0.00 元）
   - 六、资金净流出路径
   - 七、不同名字账户之间疑似中间流转说明
   - 八、对手方往来补充情况（转入、转出、净额、笔数）
3. **起草配套《拒不执行判决、裁定罪立案侦查申请书》**：
   - 参照 [references/juzhi_application_template.md](./references/juzhi_application_template.md) 与 [references/five_calibers_methodology.md](./references/five_calibers_methodology.md)，将口径一、口径五、六个月峰值及高频商户/金融理财蓄水池数据写入申请书。
