<template>
  <div class="ontology-governance">
    <div v-if="errorMsg" class="gov-alert" role="alert">{{ errorMsg }}</div>
    <div v-if="noticeMsg" class="gov-notice" role="status">{{ noticeMsg }}</div>

    <!-- 1. 制造本体扩展词典（固定 + 已人工批准） -->
    <section class="gov-card">
      <div class="gov-card__header">
        <div>
          <h2>动态制造本体词典（固定核心 + 人工审批扩展）</h2>
          <p class="gov-muted">
            AI 仅可检出候选并提出提案，未批准前绝不进入正式本体注册表。
          </p>
        </div>
        <div class="gov-actions">
          <button type="button" :disabled="busy" @click="loadAll">刷新数据</button>
          <button type="button" class="primary" :disabled="busy" @click="runSampleScan">
            演示候选本体扫描
          </button>
        </div>
      </div>

      <div v-if="registry" class="dict-grid">
        <div class="dict-col">
          <h3>实体类型 ({{ registry.active.entity_types.length }})</h3>
          <div class="tag-list">
            <span
              v-for="item in registry.active.entity_types"
              :key="`e-${item}`"
              class="tag"
              :class="{ 'tag--approved': registry.approved.entity_types.includes(item) }"
            >
              {{ item }}
              <small v-if="registry.approved.entity_types.includes(item)">扩展</small>
            </span>
          </div>
        </div>
        <div class="dict-col">
          <h3>关系类型 ({{ registry.active.relation_types.length }})</h3>
          <div class="tag-list">
            <span
              v-for="item in registry.active.relation_types"
              :key="`r-${item}`"
              class="tag"
              :class="{ 'tag--approved': registry.approved.relation_types.includes(item) }"
            >
              {{ item }}
            </span>
          </div>
        </div>
        <div class="dict-col">
          <h3>属性键 ({{ registry.active.property_keys.length }})</h3>
          <div class="tag-list">
            <span
              v-for="item in registry.active.property_keys"
              :key="`p-${item}`"
              class="tag"
              :class="{ 'tag--approved': registry.approved.property_keys.includes(item) }"
            >
              {{ item }}
            </span>
          </div>
        </div>
      </div>
    </section>

    <!-- 2. 本体扩展提案队列与人工审批 -->
    <section class="gov-card">
      <div class="gov-card__header">
        <div>
          <h2>本体扩展提案审批队列</h2>
          <p class="gov-muted">
            总计 {{ counts.total }} 条 · 待审 {{ counts.pending }} · 已批准 {{ counts.approved }} · 已拒绝 {{ counts.rejected }}
          </p>
        </div>
        <div class="gov-actions">
          <select v-model="statusFilter" aria-label="提案状态筛选" @change="loadProposals">
            <option value="all">全部状态</option>
            <option value="pending">待审核</option>
            <option value="approved">已批准</option>
            <option value="rejected">已拒绝</option>
          </select>
        </div>
      </div>

      <p v-if="!proposals.length && !busy" class="gov-muted">
        当前筛选下暂无本体扩展提案，可点击上方“演示候选本体扫描”生成待审示例。
      </p>

      <div v-for="item in proposals" :key="item.proposal_id" class="proposal-row">
        <div class="proposal-main">
          <div class="proposal-title">
            <strong>{{ item.name }}</strong>
            <span class="badge">{{ kindLabel(item.kind) }}</span>
            <span class="badge" :class="`badge--${item.status}`">{{ statusLabel(item.status) }}</span>
            <span class="gov-muted">出现 {{ item.occurrences }} 次</span>
          </div>
          <p class="gov-muted">{{ item.rationale }}</p>
          <p v-if="item.evidence.length" class="proposal-evidence">
            证据来源：{{ item.evidence[0].source_id }} · 字段 {{ item.evidence[0].field }}
            <span v-if="item.evidence[0].excerpt"> · “{{ item.evidence[0].excerpt }}”</span>
          </p>
          <p v-if="item.reviewer" class="proposal-evidence">
            审核人：{{ item.reviewer }} · {{ item.reviewed_at }}
          </p>
        </div>
        <div v-if="item.status === 'pending'" class="proposal-ops">
          <button type="button" class="primary" :disabled="busy" @click="handleApprove(item.proposal_id)">
            批准入典
          </button>
          <button type="button" :disabled="busy" @click="handleReject(item.proposal_id)">
            拒绝（别名/无效）
          </button>
        </div>
      </div>
    </section>

    <!-- 3. 日期感知的国家标准合规审计 -->
    <section class="gov-card">
      <div class="gov-card__header">
        <div>
          <h2>日期感知国家标准对齐审计</h2>
          <p class="gov-muted">
            按核验日期实时判定现行/未实施/废止状态，显式拦截已废止国标（如 GB 15760-2004）及无对应国标的缺口。
          </p>
        </div>
        <div class="gov-actions">
          <button type="button" :disabled="busy" @click="loadAudit('2026-07-01')">
            模拟 2026-07-01
          </button>
          <button type="button" :disabled="busy" @click="loadAudit('2026-11-26')">
            现行 2026-11-26
          </button>
          <input v-model="auditDate" type="date" aria-label="核验日期" @change="loadAudit(auditDate)" />
        </div>
      </div>

      <div v-if="auditReport" class="audit-wrap">
        <div class="audit-summary">
          <span>核验日期：<strong>{{ auditReport.as_of }}</strong></span>
          <span>规则总数：<strong>{{ auditReport.counts.total }}</strong></span>
          <span>现行可用：<strong>{{ auditReport.counts.usable }}</strong></span>
          <span>已阻断（废止/未实施）：<strong>{{ auditReport.counts.blocked }}</strong></span>
          <span>标准缺口：<strong>{{ auditReport.counts.gaps }}</strong></span>
        </div>

        <table class="audit-table">
          <thead>
            <tr>
              <th>规则编号</th>
              <th>关联标准</th>
              <th>生效状态</th>
              <th>合规宣称门禁</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in auditReport.results" :key="row.rule_id">
              <td>{{ row.rule_id }} · {{ row.rule_name }}</td>
              <td>{{ row.standard?.code || "无对应国标" }}</td>
              <td>
                <span class="badge" :class="`badge--${row.state}`">{{ stateLabel(row.state) }}</span>
              </td>
              <td>{{ row.may_claim_compliance ? "允许" : "禁止宣称符合条款" }}</td>
              <td>{{ row.message }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import {
  approveOntologyProposal,
  auditNationalStandards,
  getOntologyRegistry,
  listOntologyProposals,
  rejectOntologyProposal,
  scanOntologyCandidate,
  type OntologyProposal,
  type OntologyRegistryResponse,
  type StandardAuditResponse,
} from "@/api/ontologyGovernance";

const busy = ref(false);
const errorMsg = ref("");
const noticeMsg = ref("");
const statusFilter = ref<"all" | "pending" | "approved" | "rejected">("all");
const registry = ref<OntologyRegistryResponse | null>(null);
const proposals = ref<OntologyProposal[]>([]);
const counts = reactive({ total: 0, pending: 0, approved: 0, rejected: 0 });
const auditDate = ref("2026-11-26");
const auditReport = ref<StandardAuditResponse | null>(null);

function kindLabel(kind: string): string {
  if (kind === "entity_type") return "实体概念";
  if (kind === "relation_type") return "关系";
  return "属性键";
}

function statusLabel(status: string): string {
  if (status === "approved") return "已批准";
  if (status === "rejected") return "已拒绝";
  return "待审核";
}

function stateLabel(state: string): string {
  if (state === "current") return "现行有效";
  if (state === "repealed") return "已废止(拦截)";
  if (state === "not_yet_effective") return "尚未实施(拦截)";
  return "标准缺口";
}

async function loadProposals(): Promise<void> {
  const res = await listOntologyProposals(statusFilter.value);
  proposals.value = res.proposals;
  Object.assign(counts, res.counts);
}

async function loadAudit(day = auditDate.value): Promise<void> {
  auditDate.value = day;
  auditReport.value = await auditNationalStandards(day);
}

async function loadAll(): Promise<void> {
  busy.value = true;
  errorMsg.value = "";
  try {
    const [reg] = await Promise.all([getOntologyRegistry(), loadProposals(), loadAudit()]);
    registry.value = reg;
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "加载本体治理数据失败";
  } finally {
    busy.value = false;
  }
}

async function runSampleScan(): Promise<void> {
  busy.value = true;
  errorMsg.value = "";
  noticeMsg.value = "";
  try {
    const res = await scanOntologyCandidate(
      {
        entity_types: ["CoolantType"],
        relation_types: ["requires_coolant"],
        conditions: { hardness: 28, feed_per_revolution_mm: 0.16 },
      },
      "dormer-pilot-ui-demo",
    );
    noticeMsg.value = `已检出 ${res.detected} 条未登记本体概念/属性提案（当前状态：待审核，尚未生效）。`;
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "扫描失败";
  } finally {
    busy.value = false;
  }
}

async function handleApprove(proposalId: string): Promise<void> {
  busy.value = true;
  errorMsg.value = "";
  noticeMsg.value = "";
  try {
    await approveOntologyProposal(proposalId);
    noticeMsg.value = "已批准该提案并写入制造本体注册表。";
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "批准失败（需工程师或管理员权限）";
  } finally {
    busy.value = false;
  }
}

async function handleReject(proposalId: string): Promise<void> {
  busy.value = true;
  errorMsg.value = "";
  noticeMsg.value = "";
  try {
    await rejectOntologyProposal(proposalId, "与现有规范键重复或不适用于正式本体");
    noticeMsg.value = "已拒绝该提案并保留审计记录。";
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "拒绝操作失败";
  } finally {
    busy.value = false;
  }
}

onMounted(() => {
  void loadAll();
});
</script>

<style scoped>
.ontology-governance {
  display: grid;
  gap: 20px;
}
.gov-card {
  border: 1px solid var(--border-light, #d7e0ea);
  border-radius: 12px;
  padding: 20px;
  background: var(--bg-100, #fff);
}
.gov-card__header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 14px;
}
.gov-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.gov-muted {
  color: var(--text-secondary, #5a6b7d);
  font-size: 13px;
  margin: 4px 0;
}
.gov-alert {
  padding: 12px 14px;
  border-radius: 8px;
  background: #fff0f0;
  color: #a72e2e;
}
.gov-notice {
  padding: 12px 14px;
  border-radius: 8px;
  background: #edf9f2;
  color: #19613b;
}
.dict-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
.dict-col h3 {
  font-size: 14px;
  margin-bottom: 8px;
}
.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.tag {
  padding: 4px 8px;
  border-radius: 6px;
  background: #eef3f9;
  font-size: 12px;
}
.tag--approved {
  background: #e6f6ec;
  color: #166534;
  border: 1px solid #86efac;
}
.proposal-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  padding: 12px;
  border-top: 1px solid var(--border-light, #e5ecf3);
}
.proposal-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.proposal-evidence {
  font-size: 12px;
  color: #475569;
  margin: 2px 0 0;
}
.proposal-ops {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}
.badge {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 999px;
  background: #e2e8f0;
}
.badge--pending { background: #fef3c7; color: #92400e; }
.badge--approved, .badge--current { background: #dcfce7; color: #166534; }
.badge--rejected, .badge--repealed { background: #fee2e2; color: #991b1b; }
.badge--not_yet_effective, .badge--gap { background: #e0f2fe; color: #075985; }
.audit-summary {
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  font-size: 13px;
}
.audit-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.audit-table th,
.audit-table td {
  border-bottom: 1px solid #e5ecf3;
  padding: 8px 10px;
  text-align: left;
}
button.primary {
  background: #2465b8;
  color: #fff;
  border: 1px solid #2465b8;
  border-radius: 6px;
  padding: 6px 12px;
  cursor: pointer;
}
button {
  border: 1px solid #bac9da;
  border-radius: 6px;
  background: #fff;
  padding: 6px 12px;
  cursor: pointer;
}
@media (max-width: 900px) {
  .dict-grid {
    grid-template-columns: 1fr;
  }
}
</style>
