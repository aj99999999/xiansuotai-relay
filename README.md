# xiansuotai-relay

「线索台」的免费 RSS 中转仓库：由 GitHub Actions 每 6 小时（UTC 00:07 / 06:07 / 12:07 / 18:07）抓取以下公开 RSS，并写入 `data/latest.json`，供家中 NAS 通过 GitHub Contents API 读取。

- BBC World
- The Guardian World（直连 RSS 被 GitHub Runner 返回 403，自动回退到 Google News RSS 的 Guardian World 检索）
- Al Jazeera
- DW 德国之声

NAS 读取地址（公开仓库，匿名读取，每轮只占少量 GitHub API 配额）：

`https://api.github.com/repos/aj99999999/xiansuotai-relay/contents/data/latest.json?ref=main`

数据只包含公开 RSS 的标题、摘要、链接和配图地址；不抓全文、不绕过付费墙。每轮抓取结束都会更新 `fetched_at` 并提交，保持仓库活跃。
