# research/：完整历史与选号方法回测

独立研究资料，**不参与**每日预测、账本结算和快照锁定。

## 数据

`history/{pl3,fc3d}.csv`：2004 年起的全部开奖号码（期号、日期、三位号码）。

- 来源：<https://github.com/terry2010/china-lottery-caipiao-data>（提交 3f421da，抓自 500.com；其 README 声明 MIT）。
- 2026-12-24 核对：期号连续无重复；与 `data/*/draws.csv` 的 314 期重叠部分号码和日期一致。
- 排列3 另对照新民晚报 2019 年第 267–300 期、新浪财经第 2005113 期，一致。福彩3D 的早期数据未做独立抽查。
- 2005–2007 年有少数日期标注错误（号码分析不受影响）。
- 不含试机号。

## 回测

```bash
python3 research/selection_backtest.py   # 生成 web/data/selection_backtest.json
```

只用标准库，固定随机种子，结果可复现。这是一次性快照，不随每日任务更新。
