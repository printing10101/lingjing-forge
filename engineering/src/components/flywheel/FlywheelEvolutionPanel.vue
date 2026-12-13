<template>
  <div class="evolution-panel">
    <!-- 顶部操作栏 -->
    <div class="evo-toolbar">
      <div>
        <h3>可进化决策闭环与 Replay 回归门控</h3>
        <span class="evo-sub">
          执行 → Evaluator 统一评分 → 案例记忆 → Prompt 策略提案 → Replay 门控发布 / 自动回滚
        </span>
      </div>
      <div class="evo-actions">
        <el-button size="small" :loading="loading" @click="refresh">刷新状态</el-button>
        <el-button size="small" type="primary" :loading="runningLoop" @click="handleRunLoop">
          触发一轮演化循环
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      :closable="true"
      class="evo-alert"
      @close="errorMsg = ''"
    />

    <!-- 核心指标卡 -->
    <div v-if="statsData" class="evo-stats-grid">
      <div class="evo-stat-card">
        <span class="label">案例库总轨迹</span>
        <strong>{{ statsData.stats.total }}</strong>
        <small>成功 {{ statsData.stats.successes }} · 失败 {{ statsData.stats.failures }}</small>
      </div>
      <div class="evo-stat-card">
        <span class="label">一次通过率基线</span>
        <strong>
          {{
            statsData.stats.one_pass_rate != null
              ? `${(statsData.stats.one_pass_rate * 100).toFixed(2)}%`
              : "--"
          }}
        </strong>
        <small>回归门控拦截阈值：降幅 &gt; 5%</small>
      </div>
      <div class="evo-stat-card">
        <span class="label">当前激活修复策略</span>
        <strong>v{{ statsData.active_policy?.prompt_version ?? 1 }}</strong>
        <small>
          Z 分层恢复={{ statsData.active_policy?.stepdown_recovery ? "开启" : "关闭" }} · 余量={{
            statsData.active_policy?.stepdown_margin ?? 0.95
          }}
        </small>
      </div>
      <div class="evo-stat-card">
        <span class="label">高频失败来源 / 错误码</span>
        <strong>{{ statsData.top_failure_classes.slice(0, 2).join(", ") || "暂无" }}</strong>
        <small>作为 Prompt 补丁靶向依据</small>
      </div>
    </div>

    <!-- 提案审批与 Replay 门控表 -->
    <el-card class="evo-card" shadow="never">
      <template #header>
        <strong>Prompt 策略候选版本与门控治理记录（{{ proposals.length }} 条）</strong>
      </template>
      <el-empty v-if="!proposals.length" description="暂无候选提案，点击「触发一轮演化循环」生成待审候选" />
      <div v-else class="proposal-list">
        <div
          v-for="item in [...proposals].reverse()"
          :key="`${item.prompt_id}-${item.version}`"
          class="proposal-item"
        >
          <div class="proposal-head">
            <div>
              <strong>{{ item.prompt_id }} · v{{ item.version }}</strong>
              <el-tag :type="statusTag(item.status)" size="small" style="margin-left: 8px">
                {{ item.status }}
              </el-tag>
            </div>
            <div class="proposal-btns">
              <el-button
                v-if="item.status === 'proposed'"
                size="small"
                type="primary"
                :loading="promotingKey === `${item.prompt_id}-${item.version}`"
                @click="handlePromote(item.prompt_id, item.version)"
              >
                门控发布 (Replay Gate)
              </el-button>
              <el-button
                v-if="item.status === 'proposed'"
                size="small"
                @click="handleReject(item.prompt_id, item.version)"
              >
                拒绝
              </el-button>
              <el-button
                v-if="item.status === 'applied'"
                size="small"
                type="warning"
                @click="handleRollback(item.prompt_id, item.version)"
              >
                回滚版本
              </el-button>
            </div>
          </div>
          <p class="proposal-rationale">提案说明：{{ item.rationale || "无" }}</p>
          <pre class="proposal-tpl">{{ item.template }}</pre>
          <div v-if="item.gate" class="gate-box">
            <strong>
              Replay 门控结果：{{
                item.gate.passed
                  ? item.gate.inconclusive
                    ? "样本不足（放行观察）"
                    : "通过（允许保持上线）"
                  : "拦截并已自动回滚"
              }}
            </strong>
            <span v-if="item.gate.eval_summary?.mean_composite_score != null" class="eval-chip">
              Evaluator 平均分：{{ item.gate.eval_summary.mean_composite_score }} / 100（{{
                item.gate.eval_summary.scored_programs
              }} 份程序）
            </span>
            <p v-if="item.gate.reasons?.length" class="gate-reasons">
              判定依据：{{ item.gate.reasons.join("；") }}
            </p>
          </div>
        </div>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import {
  getEvolutionStats,
  listEvolutionProposals,
  promoteEvolutionProposal,
  rejectEvolutionProposal,
  rollbackEvolutionProposal,
  runEvolutionLoop,
  type EvolutionStatsData,
  type PromptProposalRecord,
} from "@/api/evolution";

const loading = ref(false);
const runningLoop = ref(false);
const promotingKey = ref("");
const errorMsg = ref("");
const statsData = ref<EvolutionStatsData | null>(null);
const proposals = ref<PromptProposalRecord[]>([]);

function statusTag(status: string): "info" | "success" | "warning" | "danger" {
  if (status === "applied") return "success";
  if (status === "proposed") return "warning";
  if (status === "rolled_back" || status === "rejected") return "danger";
  return "info";
}

async function refresh(): Promise<void> {
  loading.value = true;
  errorMsg.value = "";
  try {
    const [stats, recs] = await Promise.all([getEvolutionStats(), listEvolutionProposals()]);
    statsData.value = stats;
    proposals.value = recs;
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "读取演化数据失败";
  } finally {
    loading.value = false;
  }
}

async function handleRunLoop(): Promise<void> {
  runningLoop.value = true;
  errorMsg.value = "";
  try {
    const res = await runEvolutionLoop(true);
    if (res.proposal) {
      ElMessage.success(`已生成候选提案 v${res.proposal.version}（待人工门控审核）`);
    } else {
      ElMessage.info("演化循环已完成统计与报告落盘");
    }
    await refresh();
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "触发演化循环失败";
  } finally {
    runningLoop.value = false;
  }
}

async function handlePromote(promptId: string, version: number): Promise<void> {
  promotingKey.value = `${promptId}-${version}`;
  errorMsg.value = "";
  try {
    const res = await promoteEvolutionProposal(promptId, version);
    ElMessage.info(`Replay 门控处理完成：${res.final_status}`);
    await refresh();
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "门控发布失败";
  } finally {
    promotingKey.value = "";
  }
}

async function handleReject(promptId: string, version: number): Promise<void> {
  await rejectEvolutionProposal(promptId, version);
  ElMessage.success("候选提案已拒绝");
  await refresh();
}

async function handleRollback(promptId: string, version: number): Promise<void> {
  await rollbackEvolutionProposal(promptId, version);
  ElMessage.warning("版本已回滚至上一稳定版本");
  await refresh();
}

onMounted(() => {
  void refresh();
});
</script>

<style scoped>
.evolution-panel {
  display: grid;
  gap: 16px;
}
.evo-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.evo-sub {
  font-size: 13px;
  color: var(--text-secondary, #64748b);
}
.evo-actions {
  display: flex;
  gap: 8px;
}
.evo-stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.evo-stat-card {
  padding: 14px;
  border-radius: 10px;
  border: 1px solid var(--border-light, #e2e8f0);
  background: var(--bg-100, #fff);
  display: grid;
  gap: 4px;
}
.evo-stat-card .label {
  font-size: 12px;
  color: #64748b;
}
.evo-stat-card strong {
  font-size: 18px;
}
.evo-stat-card small {
  font-size: 12px;
  color: #475569;
}
.proposal-list {
  display: grid;
  gap: 14px;
}
.proposal-item {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px;
}
.proposal-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.proposal-btns {
  display: flex;
  gap: 8px;
}
.proposal-rationale {
  margin: 8px 0;
  font-size: 13px;
}
.proposal-tpl {
  margin: 0;
  padding: 8px 10px;
  background: #f8fafc;
  border-radius: 6px;
  font-size: 12px;
  white-space: pre-wrap;
}
.gate-box {
  margin-top: 8px;
  padding: 8px 10px;
  background: #eff6ff;
  border-radius: 6px;
  font-size: 12px;
}
.eval-chip {
  margin-left: 12px;
  color: #0f766e;
  font-weight: 600;
}
.gate-reasons {
  margin: 4px 0 0;
}
@media (max-width: 960px) {
  .evo-stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
