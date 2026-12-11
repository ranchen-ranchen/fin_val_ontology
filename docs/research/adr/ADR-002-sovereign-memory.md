# ADR-002: 主权记忆与联邦只读查询

- **状态：** Accepted（P0 freeze）
- **日期：** 2026-12-10
- **决策者：** 架构 / 研究
- **关联：** [ADR-001](ADR-001-cmb-schema.md)、[ADR-003](ADR-003-promotion-gate.md)

---

## 1. 背景

多 Agent 系统最常见的失败不是研究能力，而是**记忆污染**：Agent A 的推测被 Agent B 当作事实引用，几轮之后形成自洽但与现实脱节的"平行叙事"。共享一个可写记忆库会放大这个问题，因为它抹掉了"谁在什么视角下、基于什么证据说的"。

---

## 2. 决策

采用 **主权记忆 + 联邦只读查询**：

1. 每个研究 persona 拥有独立的追加式记忆分区，只有生产者可写；
2. 跨 Agent 访问通过只读联邦 API，返回完整生产者信息（role、时间、证据集、置信度、谱系）；
3. 每次联邦访问写入访问日志，供晋升与审计使用；
4. 共享层不是可写池，而是由治理任务从晋升后的 CMB **物化**出的只读投影；
5. 联邦查询不复制、不修改原 CMB；接收方上下文中必须带"视角标签"。

### 2.1 物理与逻辑隔离

v1 采用**逻辑隔离 + 写 ACL**：

```
data/research/002594/
  roles/
    financial_conservative/
      cmb.jsonl
      sessions/
      access.log
    strategic_expansionist/
      ...
    governance_skeptic/
      ...
  shared/
    cmb.jsonl            # 晋升后的只读物化投影
    views/               # 治理视图快照
  conflicts/
    conflict.jsonl
  access/
    federation.log       # 跨 role 访问
```

- 每个 role 的写入路径受 ACL 限制；
- 治理任务拥有跨分区读权限，只写 `shared/` 与 `conflicts/`；
- 若后续需要物理隔离，可迁移为独立 SQLite/Postgres schema，ID 与查询契约不变。

**不采用**每个 Agent 一个独立数据库服务：v1 规模不需要，且增加运维复杂度。

### 2.2 联邦查询契约

输入：

- `requester_role`、`target_roles`、`filters`（topic/driver/time/status/claim_type）、`as_of`、`max_results`；
- 返回：CMB 列表 + 生产者元数据 + 证据摘要 + 谱系标记 + `trust_tier`；
- 默认只返回 `shared` 与 `approved`；访问其他 role 的 `private`/`candidate` 需要显式授权并留痕；
- 每次返回必须带：`producer_role`、`known_at`、`evidence_depth`、`independence_flags`。

输出不得被接收方改写；引用时只能通过 `DERIVED_FROM`/`CITES` 建立谱系。

### 2.3 访问日志

每次联邦查询追加一条记录：

- `timestamp`、`requester_role`、`target_cmb_id`、`purpose`、`query_id`；
- 访问计数是晋升"独立访问数"的输入；
- 独立性规则：A 访问 B 不自动构成 B 的独立佐证；派生引用不计入独立访问。

### 2.4 上下文隔离

- 研究期（CMB 产出前）persona 不读取其他 persona 的草稿；
- 提示词上下文只允许包含：本角色记忆、共享层已批准内容、来源契约；
- 跨角色 CMB 进入上下文时必须带 `role`、`trust_tier`、`evidence_depth` 标签；
- 估值 Agent 只能通过治理视图与显式下钻访问 CMB，不直接读 role 分区。

---

## 3. 后果

**正面：**

- 保留视角，冲突有来源可查；
- 写隔离阻止草稿互相污染；
- 访问日志为晋升与审计提供依据；
- 共享层是投影而非副本，减少双真相源。

**负面：**

- 查询需要跨分区聚合，性能低于单库；
- ACL 与访问日志增加实现复杂度；
- 逻辑隔离仍依赖代码纪律，需测试保障。

**缓解：**

- 用统一存储接口封装分区读写；
- 用契约测试验证"角色不能写他人分区"；
- 访问日志与晋升计数器由治理任务统一计算。

---

## 4. 备选方案

| 方案 | 拒绝原因 |
|---|---|
| 共享可写记忆库 | 直接导致记忆污染；无法保留视角 |
| 每 Agent 独立数据库服务 | v1 运维过重；逻辑隔离已足够 |
| 把 nmem 作为主记忆存储 | 形成第二套来源体系，审计链断裂；只借鉴其晋升逻辑 |
| 全量复制共享层到每个 Agent | 副本漂移、存储膨胀、难以失效传播 |

---

## 5. 开放问题

1. 达到什么规模后需要物理隔离？（建议：CMB > 5,000 或并发查询 > 10/s）
2. `private` CMB 的跨角色授权是否允许？默认不允许，需显式审计。
3. 访问日志保留期与隐私/许可约束。
4. 是否需要对联邦返回做缓存？缓存必须带版本与失效规则。
