# juzhi-flow-analyzer — 拒执罪资金流水“五口径”统计分析 Skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8+-green.svg)](https://www.python.org/)

专为中国执行实务与**拒不执行判决、裁定罪（《刑法》第313条、`法释〔2024〕13号`）**立案控告/刑事自诉设计的 AI Agent Skill 与 Python 资金流水穿透分析工具。

## 核心功能

1. **“五口径”阶梯去重核算体系**（精准对标公安经侦与刑庭质证标准）：
   - **口径一**：原始全口径支出规模
   - **口径二**：剔除失败、关闭、撤销等无效交易后支出
   - **口径三**：剔除本人名下账户内部资金调拨（余额↔余额宝/余利宝/小荷包、本人银行卡充提互转）后支出
   - **口径四**：**将信用卡还款、花呗/借呗/信用购还款作为正式支出项**，剔除前端赊购挂账重复计算后的实付现金流出
   - **口径五（核心定案净支出）**：扣除现金类商户退款冲销及非个人财产性质代付/医疗押金退回后的**实际对外消费、信用清偿及对外转账净支出**
2. **滚动 N 个月超阈值区间自动扫描**：默认自动扫描任意连续 **6 个月** 口径五净支出超过 **60,000 元**（可自定义）的所有达标区间与峰值逐月明细。
3. **三大拒执犯罪画像自动提取**：
   - **高频餐饮/娱乐/高消费画像**（棋牌室、网购电商、外卖奶茶、商超、酒店旅游、驾校学车等）
   - **车辆养护及出行支出画像**（车险保费、加油、高速、停车、网约车/铁路出行）
   - **金融理财“蓄水池”与亲属转移通道画像**（余额宝/博时基金、网商余利宝、小荷包、未成年子女/亲属银行卡单向转移、未申报漏冻银行卡）
4. **一键对接《拒不执行判决、裁定罪立案侦查申请书》**：内置经实务验证的三段式控告书模板。

## 目录结构

```text
juzhi-flow-analyzer/
├── README.md                                 # 项目说明
├── SKILL.md                                  # Antigravity / AI Agent Skill 核心指令
├── scripts/
│   └── analyze_flows.py                      # 零依赖 Python 五口径分析引擎
└── references/
    ├── five_calibers_methodology.md          # 五口径核算规则与刑事质证抗辩指南
    └── juzhi_application_template.md         # 拒执罪立案侦查申请书标准模板
```

## 快速开始

### 1. 作为 AI Agent Skill 安装
将本仓库目录复制到您的工作区 `.agents/skills/juzhi-flow-analyzer/` 或全局 `~/.gemini/config/skills/juzhi-flow-analyzer/` 即可自动被 Antigravity 等兼容 Agent 识别调用。

### 2. 直接命令行运行 Python 分析脚本（零第三方依赖）
```bash
# 分析标准 CSV 流水（支持支付宝/微信/银行导出 CSV）
python scripts/analyze_flows.py \
  --input statement.csv \
  --format csv \
  --debtor 张三 \
  --start 2023-01 \
  --end 2025-12 \
  --window-months 6 \
  --threshold 60000 \
  --out report.md

# 分析支付宝官方协查 PDF 提取文本
python scripts/analyze_flows.py \
  --input alipay_clean.txt \
  --format alipay_txt \
  --debtor 耿玉芳 \
  --id-card 341223198809011806 \
  --exclude-keywords "浙江大学医学院附属第一医院" \
  --relative-keywords "胡夏菲,2253369" \
  --out geng_report.md
```

## 免责声明
本工具仅用于法律实务人员整理与核对客观交易流水数据，具体案件法律定性及入罪标准请结合《刑法》第313条、`法释〔2024〕13号`及当地司法机关最新实务口径综合判断。
