# TODO

> 0.0.4 已合并（`langgenius/dify-plugins` PR #3353）并上架 marketplace。
> 下面是下一版计划（2026-10-17 定）。

## 0.0.5

- [ ] 把 DDG 抓取缝进降级链尾：`Serper → SerpApi → Google → Bing → SearXNG → DDG 抓取`
  - 只用 DDG，不用 Bing：DDG 的 robots 显式 Allow SERP 且 AUP/ToS 无 scraping 条款；`cn.bing.com/robots.txt` 有 `Disallow: /search` 且无例外
  - 抓取路径同时也兼任"没配 API key 时的兜底"
- [ ] 补 `network.domains` 声明（现为 `no_declaration`）
- [ ] 放宽 `provider/_validate_credentials`：没钥匙也能装（当前没 API key 就装不上，这是"没 API"那半边的真闸）
- [ ] `_bing` 重名处理（会覆盖官方 API 版）
- [ ] bump 0.0.5 → 重打包 → 新 PR → README 披露改动

## 已知环境问题

- 本机 Python 无 `dify_plugin` 包，不能直接 `python -c` 来 import 插件源码；绕法是桩模块 + `importlib`
- daemon 日志 `--until` 在当前 docker 版不生效（返回空），取证改用 `--since` + grep 时间过滤
