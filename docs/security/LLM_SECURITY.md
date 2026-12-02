# LLM 与 API Key 安全检查

- 检查日期：2026-12-01
- 范围：`finval/`、`config/`、`tests/`、`tools/`、`README.md`、`.env.example`
- 方法：源码检索、依赖检查、环境变量名检查、产物抽样检查、运行 stub 测试

> 结论：**当前项目不会在分析、估值、报告、本体迁移、API 服务中调用 LLM。**
> 仅存在一个未接入的 `finval/llm/proposal.py` stub；默认调用会直接抛
> `NotImplementedError`，不会发起网络请求。

---

## 1. LLM 调用检查

| 检查项 | 结果 |
|---|---|
| `finval/` 中导入 OpenAI/Anthropic/DeepSeek/LangChain 等 SDK | 无 |
| `pyproject.toml` 声明 LLM SDK | 无 |
| CLI 是否有 LLM 子命令 | 无（17 个子命令，均为数据/分析/本体操作） |
| `propose_assumptions` 调用点 | 只有函数定义本身，无调用方 |
| `finval/llm/__init__.py` | 空文件，不导入 stub |
| 默认分析/估值/报告/本体流程 | 不导入 `finval.llm` |
| 测试是否调用 LLM | 无；新增测试只验证 stub 抛异常和 key 脱敏 |

`finval/llm/proposal.py` 的实际行为：

- `config_from_env()` 读取 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`；
- `propose_assumptions(..., client=None)` 构造配置后直接抛 `NotImplementedError`；
- 只有当调用方显式传入一个 OpenAI-compatible `client` 时，才会执行
  `client.chat.completions.create(...)`；
- 当前项目没有任何地方传入这个 `client`。

因此：**LLM 是预留接口，不是运行路径。**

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

---

## 3. 如果未来启用 LLM，需要注意的风险

当前没有实际调用，但 stub 的设计存在几个需要补的护栏：

1. **数据外发**：`build_prompt` 会把最多 20,000 字符的官方报告文本和
   历史指标发送给外部模型。虽然财报是公开信息，仍需明确告知用户数据会离开本机。
2. **Base URL 可被环境变量改写**：`DEEPSEEK_BASE_URL` 可指向任意地址。
   如果未来把 key 传给该地址，恶意环境变量可导致 key 外泄。建议固定域名或
   使用 allowlist。
3. **Key 没有真正传给 client**：stub 构造了 `cfg.api_key`，但
   `client.chat.completions.create` 没有使用它；实际 key 取决于调用方如何
   构造 client。未来实现时应显式、单向地传递 key，避免误用 `OPENAI_API_KEY`
   或其他环境变量。
4. **输出未做 schema 校验**：`json.loads(content)` 后直接转
   `AssumptionProposal`，缺少严格校验。建议用 JSON Schema/Pydantic 校验，
   并保留“仅提议、不参与算术”的边界。
5. **Prompt injection**：官方 PDF 文本可能包含指令性内容。LLM 不应拥有工具、
   文件写权限或发布权限；当前设计符合这一点，但未来要保持。
6. **超时/重试/成本**：stub 没有 timeout、重试、token 预算和调用日志脱敏。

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

| 优先级 | 建议 |
|---|---|
| 高 | 保持默认流程不调用 LLM；如启用，增加显式 `ENABLE_LLM` 开关 |
| 高 | 不要把 `.env` 提交；已加入 `.gitignore`，创建后 `chmod 600 .env` |
| 高 | 启用 LLM 前固定 `base_url`，不要把 key 发往环境变量指定的任意域名 |
| 中 | 对 LLM 输出做严格 schema 校验和引用核验 |
| 中 | 给 LLM 调用加 timeout、重试上限、token 预算和脱敏日志 |
| 低 | 巨潮下载优先 HTTPS，或增加 PDF 哈希核验 |
| 低 | 运行第三方 node 子进程时清理无关环境变量 |

---

## 6. 复查命令

```bash
# 1. 查找实际 env/key 文件
find . -maxdepth 3 -name '.env*' -o -name '*.pem' -o -name '*credential*'

# 2. 查找 LLM SDK 导入与调用点
rg -n 'openai|anthropic|deepseek|langchain|propose_assumptions' finval tests

# 3. 查找 key-like 字符串（排除第三方依赖）
rg -n --glob '!**/node_modules/**' 'sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}'

# 4. 验证 stub 行为
python -m pytest -q tests/test_llm_stub.py
```
