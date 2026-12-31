# xiansuotai-relay

公益性 RSS 中转仓库：由 GitHub Actions 每 6 小时抓取以下四个公开 RSS，并写入 `data/latest.json`，供家中 NAS 上的「线索台」读取。

- BBC World
- The Guardian World
- Al Jazeera
- DW 德国之声

数据仅包含公开 RSS 的标题、摘要、链接和配图地址；不抓全文、不绕过付费墙。
