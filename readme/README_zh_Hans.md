# 智能搜索（满血版）

**给 Dify Agent 与工作流用的多轮网页调研工具。**

市面上大多数搜索插件只做一件事：拿到查询词，调一次搜索 API，返回十条链接，然后结束。这个插件把搜索当成一个过程：先规划几个角度、跑一遍、判断结果够不够、不够就换个说法再搜，最后给出一份把正反观点分开的结构化结论。适用于市场调研、竞品分析、事实核查、文献扫描，以及任何答案散落在多个来源里的问题。

## 功能

- **多轮**：最多三轮，只在结果被判定为不够时才带着新角度重搜。每一轮都记录用了哪些查询、以及为什么继续或停止。
- **平衡输出**：支持、反对、中性三类要点，各带来源，外加一个置信度。
- **六个后端自动降级**：DeepSeek 搜索、Serper、SerpApi、Google Programmable Search、Bing、SearXNG。至少配置一个即可，未配置的后端瞬时跳过、不产生成本。

## 配置

1. 从市场安装本插件，或在自托管的 Dify 中作为本地插件添加。
2. 在 provider 设置里配置**至少一个**搜索后端。DeepSeek 搜索成本最低、中文覆盖最好；完整的后端密钥列表见 provider 表单。
3. 所有 LLM 工作（拆词、评质、汇总）都走 Dify 的**反向调用**，使用工作区自己的模型。插件自身不持有任何 LLM API 密钥。

凭证提示：SerpApi 与 Google 按各自厂商 API 的设计，把 key 放在请求 URL 的查询串里，因此 key 会出现在记录完整 URL 的代理、网关或网络审计日志中。SearXNG 的基础地址不要内嵌 `user:pass@`，认证请配置在 SearXNG 实例一侧。

## 用法

把 **智能搜索** 工具加到 Agent 或工作流中，选择模型，问一个调研型的问题。

| 参数 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `query` | string | 是 | – | 要调研的问题或主题。 |
| `model` | model-selector | 是 | – | 用于拆词、评质、汇总的工作区 LLM。 |
| `max_rounds` | number | 否 | 3 | 最大搜索轮数（1-10）。 |
| `fetch_content` | boolean | 否 | false | 抓取并阅读高质量结果的正文，遵守 `robots.txt`。 |

工具返回 JSON：`search_process`、`supporting`、`opposing`、`neutral_facts`、`summary`、`confidence`。下游节点可以消费这些结构化字段，也可以直接用散文形式的 `text` 输出。

## 隐私

插件只会联系以下目标：

- 你配置的搜索后端（DeepSeek、Serper、SerpApi、Google、Bing，或你自己的 SearXNG 实例）。
- 结果页 URL，**仅在开启 `fetch_content` 时**，且只在目标站点的 `robots.txt` 允许的情况下。

本插件不包含任何网页抓取。详见 [PRIVACY.md](../PRIVACY.md)。

## 源码与许可

源码：<https://github.com/Kagurazaka135/dify-smart-search-full> — MIT 许可。

另有一个姊妹插件，直接读取公开结果页而不调用搜索 API：<https://github.com/Kagurazaka135/smart-search-scraper>（面向个人与自托管使用）。
