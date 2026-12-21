---
name: juzhi-flow-analyzer
description: >-
  Forensic fund-flow analysis skill for Chinese Refusal to Execute Judgments/Rulings
  (拒不执行判决、裁定罪, 刑法第313条 & 法释〔2024〕13号) cases. Use when analyzing
  Alipay (支付宝协查流水), WeChat Pay (财付通), or bank statements of judgment debtors
  to compute 5-caliber expenditure breakdowns (口径一至口径五), detect rolling 6-month
  spending windows exceeding RMB 60,000, profile high-consumption/entertainment/vehicle
  outflows and wealth-management reservoirs (余额宝/余利宝/基金/亲属卡), and draft
  criminal investigation applications (拒执罪立案侦查申请书) and forensic reports.
---

# 拒执罪资金流水“五口径”核查与文书生成 Skill (`juzhi-flow-analyzer`)

本 Skill 用于执行案件及拒不执行判决、裁定罪（《刑法》第313条、`法释〔2024〕13号`）移送侦查/刑事自诉前的资金流水穿透统计、异常消费画像与控告文书生成。

## 核心工作流

1. **确定法定时间锚点**
   - 收集案件的 **民事立案日**、**宣判/生效日**、**执行立案及送达《报告财产令》《限制消费令》日**、**罚款/拘留决定日**（验证 `法释〔2024〕13号` 第3条第4项及第6条回溯起点）。
   - 诉前（接到应诉通知前）流水仅作背景参考，**不得**混入拒执罪客观实行行为统计。

2. **运行五口径资金流水分析引擎**
   - 调用 [scripts/analyze_flows.py](./scripts/analyze_flows.py)，支持标准 CSV（银行/微信/支付宝账单）及支付宝官方协查 PDF 提取文本：
     ```bash
     python scripts/analyze_flows.py \
       --input <流水文件路径> \
       --format <alipay_txt|csv> \
       --debtor <被执行人姓名> \
       --start <起始年月 YYYY-MM> \
       --end <结束年月 YYYY-MM> \
       --window-months 6 \
       --threshold 60000 \
       --out <输出报告路径.md>
     ```
   - 如存在应主动剔除的特殊非个人财产支出（如亲属垫付医疗押金原路退回），可通过 `--exclude-keywords` 参数排除并单列附注，防止办案机关质疑证据客观性。

3. **核验“五口径”数据与滚动6个月超6万元区间**
   - 严格遵循 [references/five_calibers_methodology.md](./references/five_calibers_methodology.md)：
     - **口径一**：原始全口径支出（含失败/关闭/内转）
     - **口径二**：剔除失败、关闭、撤销等无效交易后的有效支出
     - **口径三**：剔除本人名下账户内部资金调拨（余额↔余额宝/余利宝/小荷包、本人银行卡充提互转）后的对外支出
     - **口径四**：**以信用卡还款、花呗/借呗/信用购还款作为正式现金支出项**，剔除前端赊购挂账重复计算后的实付支出
     - **口径五（核心定案净支出）**：在口径四基础上扣除现金类商户退款冲销及非个人财产性质代付/医疗押金后的**实际对外消费、信用清偿及对外转账净支出**
   - **特别注意**：支付宝 2024—2026 年协查流水中，正常消费状态常显示为 `交易成功可以退款`，**严禁**将含“退款”字样的支出状态误判为退款冲销；仅 `收支方向=收入` 且交易说明含“退款/授权解冻”时方可计作退款冲销。

4. **生成两份核心交付文书**
   - **交付件 1：《资金流水分析报告（五口径标准版）》**：包含五口径对照表、分年度/分月净流出表、滚动6个月超6万元峰值期间逐月明细、高频餐饮/娱乐/出行车辆养护画像、金融理财“蓄水池”与亲属转移通道统计、未申报漏冻账户清单。
   - **交付件 2：《拒不执行判决、裁定罪立案侦查申请书》**：参照 [references/juzhi_application_template.md](./references/juzhi_application_template.md)，按“① 隐瞒巨额资金有能力履行而拒不履行（全口径 vs 口径五净支出 + 6个月超6万区间）→ ② 藐视司法权威大肆挥霍高消费 → ③ 利用金融理财工具/亲属通道隐匿转移财产”三段式结构成文。

## 验证清单
- [ ] 口径五实付净支出是否已彻底消除“花呗/信用卡刷卡消费”与“还款”的重复计算？
- [ ] 是否已确认“信用卡还款”被正式列为支出项？
- [ ] 商户退款是否仅在 `收入` 方向扣减，未误删 `交易成功可以退款` 的正常支出？
- [ ] 医院押金垫付/退回等非个人逃债流水是否已单列剔除说明？
- [ ] 涉及法律法规引用时，是否已优先核对国家法律法规数据库/两高官网现行有效版本？
