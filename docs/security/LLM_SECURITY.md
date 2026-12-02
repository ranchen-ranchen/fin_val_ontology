# LLM 与 API Key 安全检查

- 检查日期：2026-12-02（Phase 1 更新）
- 范围：`finval/`、`config/`、`tests/`、`tools/`、`README.md`、`.env.example`
- 方法：源码检索、依赖检查、环境变量名检查、产物抽样检查、离线测试（不调用外部模型）

> 结论：**默认流程仍不调用 LLM。** Phase 1 新增了显式启用的假设编译器：
> 只有 `ENABLE_LLM=1` + `DEEPSEEK_API_KEY` + 命令显式
> `--allow-data-egress` 才会把公开财报文本发送到外部模型。默认分析、估值、
> 报告、本体迁移和本地 API 均不导入/调用 `finval.llm`。测试使用注入的 fake
> client 或离线引用核验，不访问网络。

---

## 1. LLM 调用检查

| 检查项 | 结果 |
|---|---|
| `finval/` 中导入 OpenAI/Anthropic/DeepSeek/LangChain 等 SDK | 无；`finval/llm/client.py` 只用标准库 `urllib` |
| `pyproject.toml` 声明 LLM SDK | 无 |
| CLI 是否有 LLM 子命令 | 有：`python -m finval.agent.assumptions propose/validate/evaluate/apply`；`propose` 默认禁用 |
| `propose_assumptions` 调用点 | `finval/agent/assumptions.py::cmd_propose`，需显式启用 |
| 默认分析/估值/报告/本体流程 | 不导入 `finval.llm` |
| 测试是否调用 LLM | 无；使用注入 fake client、离线 PDF 引用核验 |

`finval/llm/proposal.py` 的实际行为：

- `config_from_env()` 读取 `ENABLE_LLM` / `DEEPSEEK_API_KEY` /
  `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / timeout / retry；
- `LLMConfig` 把 `base_url` 限制在 `https://api.deepseek.com`（含 `/v1`）；
- `propose_assumptions(..., client=None)` 只有在 `ENABLE_LLM=1`、key 存在且
  `allow_data_egress=True` 时才创建 `OpenAICompatibleClient`；否则抛
  `NotImplementedError`（未启用）或 `PermissionError`（未同意外发）；
- 显式传入 fake/OpenAI-compatible `client` 时不发起隐式网络调用；
- `propose_assumptions` 只解析 JSON 提案；schema、driver/unit/range 和 PDF
  引用核验在 `finval/llm/validation.py` / `finval/llm/citations.py` 中完成；
- 写回只经过 `finval/agent/assumptions.py::cmd_apply`，且必须显式
  `--approve` 和 actor；LLM 本身没有工具、文件写权限或发布权限。

因此：**LLM 是显式启用、默认关闭的提议路径；确定性引擎仍是唯一计算源。**

---

## 2. API Key 检查结果

| 检查项 | 结果 |
|---|---|
| 仓库内实际 `.env` | 不存在 |
| `.env.example` | 存在，`DEEPSEEK_API_KEY=` 为空 |
| 硬编码 `sk-...` / `AKIA...` / `ghp_...` / Bearer token | 未发现 |
| `data/`、`output/` 产物中的 key-like 字符串 | 未发现 |
| `config/`、`docs/` 中的真实 key | 未发现 |
| 读取环境变量的代码 | 仅 `proposal.py` 的 3 个 `DEEPSEEK_*` |
| 将 key 写入日志/报告/页面的代码 | 未发现 |
| `LLMConfig` 的 `repr` | 已改为 `api_key` 不参与 repr，避免误打印 |

### 已做的加固

1. `.gitignore` 从仅忽略 `.env` 扩展为：
   ```text
   .env
   .env.*
   !.env.example
   ```
   防止未来 `.env.local`、`.env.production` 被误提交。
2. `LLMConfig.api_key` 改为 `field(default=None, repr=False)`，防止
   `print(config)` / 日志 / traceback 中泄露 key。
3. 新增 `tests/test_llm_stub.py`：
   - 设置测试 key 后，`repr(config)` 不包含 key；
   - 未传 client 时 `propose_assumptions` 抛 `NotImplementedError`；
   - 无环境变量时默认 key 为 `None`。
4. `tests/test_ontology_pglite.py` 启动第三方 `node` 子进程时，会剔除
   `ANTHROPIC_*`、`CLAUDE_*`、`DEEPSEEK_*`、`OPENAI_*` 环境变量，避免把
   Claude Code 或 LLM 凭证传给 npm 包。

### Phase 1/2 新增护栏

- **显式启用**：`ENABLE_LLM=0` 是默认值；没有开启时 `propose_assumptions`
  直接抛 `NotImplementedError`。
- **显式外发同意**：CLI 必须带 `--allow-data-egress`；否则抛
  `PermissionError`，不会创建 HTTP client。
- **固定 base URL**：`LLMConfig` 只接受 `https://api.deepseek.com` 或
  `https://api.deepseek.com/v1`，环境变量不能把 key 发往任意域名。
- **超时/重试/预算**：`DEEPSEEK_TIMEOUT`、`DEEPSEEK_MAX_RETRIES`、
  `DEEPSEEK_MAX_TOKENS` 有默认值；client 不记录 key。
- **严格 schema**：driver 必须在注册表内，period 必须为
  `Q4_2026/FY2027E..FY2030E`，unit 必须匹配注册表，value 必须在允许范围。
- **引用核验**：每条 citation 必须是
  `{filing_id, page, quote}`，且 quote 归一化后必须出现在该 PDF 页原文中；
  找不到即拒绝。
- **人工审批**：`apply` 默认返回 2，必须显式 `--approve` 和 `--actor`；
  有 rejected 提案时默认拒绝写入；动作账本记录 proposal ID、理由、证伪条件和
  引用页码。
- **批量写回（Phase 2）**：`UpdateAssumptions` 先校验全部 changes 再生成单一
  Scenario 版本；重复 driver/period、非法 period、非有限值会在写入前拒绝，
  不会留下半成品批次。
- **审批链**：`UpdateAssumptions` → `ApproveScenario` → `PublishValuation`
  共享 `batch_id`；动作账本记录 agent 元数据（agent_id/model/prompt_version/
  source_file）和每条 proposal/citation。
- **监控只读**：`finval.agent.monitor` 只读取最新官方数据和假设，输出检查
  报告与候选提案；候选提案立即经过 Phase 1 schema/引用核验，不会自动写回。
- **LLM 无工具/无写权限**：提议阶段只调用一次 chat completion，不向模型提供
  文件、shell、动作或发布工具；写回由确定性 ActionService 执行。
- **测试隔离**：测试使用 fake client 和本地 PDF；没有外部网络调用。

---

## 3. 启用 LLM 时仍需注意的风险

Phase 1 已补上大部分护栏，但以下风险不能被 schema 校验完全消除：

1. **数据外发（已缓解）**：`build_prompt` 最多发送 20,000 字符的公开报告
   文本和历史指标。现在需要显式 `--allow-data-egress`，但用户仍需知晓数据
   会离开本机。
2. **Base URL（已修复）**：`LLMConfig` 只接受 DeepSeek 域名；环境变量不能
   把 key 发往任意地址。
3. **Key 传递（已修复）**：`OpenAICompatibleClient` 从 `LLMConfig.api_key`
   显式读取并放入 Authorization header；不读取 `OPENAI_API_KEY` 等无关变量，
   key 不进入 repr/日志。
4. **输出 schema（已加固）**：driver/period/unit/range 全部校验；但“数值是否
   经济上合理”仍需人工 review，schema 只能防明显错误。
5. **Prompt injection（仍存在）**：财报文本可能包含指令性内容。LLM 没有工具、
   文件写权限或发布权限；所有引用必须通过 PDF 原文核验；写回必须人工
   `--approve`。不要把 LLM 输出直接当事实。
6. **超时/重试/成本（已加固）**：client 有 timeout、有限重试和
   `max_tokens`；仍建议监控 token 成本和调用失败率。
7. **引用核验的边界**：只验证 quote 是否出现在指定页，不验证该句是否真的
   支持这个假设；经济逻辑仍需分析师判断。

---

## 4. 与 API Key 无关、但相关的安全观察

1. **本地 API 无认证**：`ontology-serve` 只监听 `127.0.0.1`，无登录、无 CORS、
   无写接口。适合 demo/个人自用，但不要做端口转发或暴露到局域网/公网。
2. **巨潮下载使用 HTTP**：`cninfo.py` 的 `BASE`/`STATIC` 是 `http://`。
   这不涉及 API key，但存在中间人篡改风险；项目记录了 PDF SHA-256，但没有与
   可信第三方哈希比对。若条件允许，优先使用 HTTPS 或增加哈希核验。
3. **子进程环境继承**：`tests/test_ontology_pglite.py` 会启动 `node` 子进程；
   子进程默认继承当前 shell 环境。当前 Claude Code 环境里存在
   `ANTHROPIC_AUTH_TOKEN`、`CLAUDE_CODE_MESSAGING_TOKEN` 等变量（不打印值）。
   项目代码不读取它们；测试已剔除 `ANTHROPIC_*`/`CLAUDE_*`/`DEEPSEEK_*`/
   `OPENAI_*` 变量后再启动 node。手工运行 `node load_and_check.mjs` 时仍会继承
   当前 shell，若在意环境隔离，可在干净 shell 中运行。
4. **npm 依赖**：`tools/ontology_pglite` 只依赖 `@electric-sql/pglite`，
   不是 LLM SDK；`package-lock.json` 已锁定版本。仍建议定期更新依赖。

---

## 5. 建议优先级

| 优先级 | 建议 | 状态 |
|---|---|---|
| 高 | 默认流程不调用 LLM；显式 `ENABLE_LLM` 开关 | 已完成 |
| 高 | 不要把 `.env` 提交；已加入 `.gitignore`，创建后 `chmod 600 .env` | 持续 |
| 高 | 固定 `base_url` allowlist，不把 key 发往任意域名 | 已完成 |
| 中 | 对 LLM 输出做严格 schema 校验和引用核验 | 已完成 |
| 中 | 给 LLM 调用加 timeout、重试上限、token 预算和脱敏日志 | 已完成 |
| 低 | 巨潮下载优先 HTTPS，或增加 PDF 哈希核验 | 待办 |
| 低 | 运行第三方 node 子进程时清理无关环境变量 | 已完成 |

---

## 6. 复查命令

```bash
# 1. 查找实际 env/key 文件
find . -maxdepth 3 -name '.env*' -o -name '*.pem' -o -name '*credential*'

# 2. 查找 LLM SDK 导入与调用点
rg -n 'openai|anthropic|deepseek|langchain|propose_assumptions|OpenAICompatibleClient|allow_data_egress' finval tests

# 3. 查找 key-like 字符串（排除第三方依赖）
rg -n --glob '!**/node_modules/**' 'sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}'

# 4. 验证默认禁用、schema、引用核验和审批门禁
python -m pytest -q tests/test_llm_stub.py tests/test_llm_proposal.py \
  tests/test_llm_validation.py tests/test_llm_citations.py \
  tests/test_assumptions_cli.py tests/test_ontology_actions_batch.py \
  tests/test_monitor.py
```
