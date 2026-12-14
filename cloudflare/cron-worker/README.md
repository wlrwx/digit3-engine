# Digit3 Engine Cloudflare Cron 触发器

- **Worker 名称**：`digit3-engine-cron`
- **作用**：通过 Cloudflare Workers Cron Trigger 按北京时间准点调用 GitHub `workflow_dispatch` API 触发 `wlrwx/digit3-engine` 的 [`daily-forecast.yml`](../../.github/workflows/daily-forecast.yml)，绕过 GitHub Actions 原生 `schedule` 队列可能出现的 10～16 小时延迟。

## 定时触发计划（4 档）

| Cron (UTC) | 北京时间 (CST) | 用途说明 |
| :--- | :--- | :--- |
| `20 14 * * *` | 每日 22:20 | 开奖后主触发（0 秒入队） |
| `50 14 * * *` | 每日 22:50 | 延迟开奖补跑（幂等跳过无变更运行） |
| `25 15 * * *` | 每日 23:25 | 夜间二次补跑 |
| `15 0 * * *` | 次日 08:15 | 晨间兜底补跑 |

> 注：Worker 的 HTTP `fetch` 仅返回只读状态 JSON，不对外暴露触发入口；且仓库工作流会在无新开奖数据时自动跳过提交与 Pages 部署。

## 配置最小权限 `GITHUB_TOKEN` Secret（约 30 秒）

出于安全隔离，仓库和部署脚本不保存任何 GitHub Token，请按以下两步在网页端配置：

1. **生成最小权限 Fine-grained Token**：
   - 打开 [GitHub Fine-grained Personal Access Tokens](https://github.com/settings/personal-access-tokens/new)
   - **Repository access**：选择 `Only select repositories` → 仅勾选 `wlrwx/digit3-engine`
   - **Repository permissions**：仅将 `Actions` 设为 `Read and write`（其余保持 `No access`）
   - 点击生成并复制 Token。

2. **写入 Cloudflare Worker Secret**：
   - 打开 Cloudflare Dashboard → **Workers & Pages** → `digit3-engine-cron` → **Settings** → **Variables and Secrets**
   - 点击 **Add** → 类型选 **Secret** → 变量名填 `GITHUB_TOKEN`，值粘贴刚生成的 Token → 保存部署即可生效。
