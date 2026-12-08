<template>
  <section class="handover-panel" data-testid="handover-panel" :data-side="side">
    <header class="handover-head">
      <div>
        <h3>跨模块交接清单 · {{ sideLabel }}办理副本</h3>
        <p class="handover-rule">{{ ruleMessage || '按原交接号续办；领取独占，一笔来源最终只能一岗持有；双侧恢复后核对已领取号、已知缺页与下一位补件人。' }}</p>
      </div>
      <button
        class="btn"
        type="button"
        data-testid="handover-recover"
        :disabled="loading"
        @click="refresh"
      >
        {{ loading ? '恢复中…' : '恢复本端副本' }}
      </button>
    </header>

    <div class="handover-resume">
      <label class="resume-input">
        <span>按原交接号续办</span>
        <input
          v-model="resumeNo"
          data-testid="handover-resume-input"
          placeholder="例如 HJ-201"
          @keyup.enter="resume"
        />
      </label>
      <button class="btn primary" type="button" data-testid="handover-resume-btn" @click="resume">
        领取并续办
      </button>
      <span class="copy-meta" data-testid="handover-copy-meta">
        本地副本：{{ copyCount }} 件
        <template v-if="copySavedAt">（{{ formatTime(copySavedAt) }}）</template>
      </span>
    </div>

    <p v-if="actionError" class="error-text handover-error" data-testid="handover-error">{{ actionError }}</p>
    <p v-if="notice" class="handover-notice" data-testid="handover-notice">{{ notice }}</p>

    <p v-if="!tickets.length && !loading" class="handover-empty" data-testid="handover-empty">
      交接清单暂无签出记录。来源页分页中断时，边界来源会按交接号自动签出到这里。
    </p>

    <article
      v-for="ticket in tickets"
      :key="ticket.handover_no"
      class="handover-card"
      :data-testid="`handover-card-${ticket.handover_no}`"
      :data-status="ticket.status"
      :data-holder="ticket.holder_side ?? ''"
    >
      <div class="handover-card-head">
        <strong class="handover-no" :data-testid="`handover-no-${ticket.handover_no}`">{{ ticket.handover_no }}</strong>
        <span class="badge" :class="`badge-${ticket.status}`" :data-testid="`handover-status-${ticket.handover_no}`">
          {{ ticket.status }}
        </span>
        <span class="holder-tag" :data-testid="`handover-holder-${ticket.handover_no}`">
          持有岗：{{ ticket.holder_side ? sideLabelOf(ticket.holder_side) : '待领取' }}
          <template v-if="ticket.claimed_by">（{{ ticket.claimed_by }}）</template>
        </span>
        <span v-if="ticket.reconciled" class="badge badge-ok" data-testid="`handover-reconciled-${ticket.handover_no}`">已双侧核对</span>
      </div>

      <dl class="handover-fields">
        <div><dt>来源记录号</dt><dd :data-testid="`handover-source-id-${ticket.handover_no}`">#{{ ticket.source_id }}<span class="ref">（{{ ticket.source_ref }}）</span></dd></div>
        <div><dt>源名称</dt><dd>{{ ticket.source_name || '—' }}</dd></div>
        <div><dt>交接所在页</dt><dd>第 {{ ticket.page }} 页 / 每页 {{ ticket.page_size }} 条（共 {{ ticket.total || '?' }} 条）</dd></div>
        <div>
          <dt>已知缺页</dt>
          <dd>
            <span v-if="!ticket.known_missing_pages.length">无</span>
            <span
              v-for="page in ticket.known_missing_pages"
              :key="page"
              class="missing-chip"
              :data-testid="`handover-missing-${ticket.handover_no}-${page}`"
            >第 {{ page }} 页未取</span>
          </dd>
        </div>
        <div v-if="ticket.event_no"><dt>关联事件编号</dt><dd data-testid="`handover-event-${ticket.handover_no}`">{{ ticket.event_no }}</dd></div>
        <div><dt>已领取号</dt><dd :data-testid="`handover-claimed-${ticket.handover_no}`">{{ ticket.claimed_numbers.length ? ticket.claimed_numbers.join('、') : '暂无' }}</dd></div>
        <div><dt>下一位补件人</dt><dd :data-testid="`handover-handler-${ticket.handover_no}`">{{ ticket.next_handler || '待核对' }}</dd></div>
      </dl>

      <form class="reconcile-form" :data-testid="`handover-reconcile-form-${ticket.handover_no}`" @submit.prevent="doReconcile(ticket)">
        <label>
          <span>核对已领取号（逗号分隔）</span>
          <input v-model="draftFor(ticket).claimed" :data-testid="`reconcile-claimed-${ticket.handover_no}`" :placeholder="ticket.claimed_numbers.join('，') || '如 HJ-201'" />
        </label>
        <label>
          <span>已知缺页（页码逗号分隔）</span>
          <input v-model="draftFor(ticket).missing" :data-testid="`reconcile-missing-${ticket.handover_no}`" :placeholder="ticket.known_missing_pages.join('，') || '如 3'" />
        </label>
        <label>
          <span>下一位补件人</span>
          <input v-model="draftFor(ticket).handler" :data-testid="`reconcile-handler-${ticket.handover_no}`" :placeholder="ticket.next_handler" />
        </label>
        <button class="btn" type="submit" :data-testid="`handover-reconcile-${ticket.handover_no}`" :disabled="busyNo === ticket.handover_no">
          核对并同步另一侧
        </button>
      </form>

      <div class="handover-card-actions">
        <button
          class="btn primary"
          type="button"
          :data-testid="`handover-claim-${ticket.handover_no}`"
          :disabled="busyNo === ticket.handover_no || Boolean(ticket.holder_side && ticket.holder_side !== side) || ticket.status === '已结清'"
          @click="claim(ticket)"
        >
          {{ claimLabel(ticket) }}
        </button>
        <button
          class="btn"
          type="button"
          :data-testid="`handover-settle-${ticket.handover_no}`"
          :disabled="busyNo === ticket.handover_no || ticket.holder_side !== side || ticket.status === '已结清'"
          @click="settle(ticket)"
        >
          核对无误，结清交班
        </button>
        <details class="handover-trail">
          <summary>交接记录</summary>
          <ul>
            <li v-for="(event, index) in ticket.events" :key="index">
              <time>{{ event.at }}</time> · {{ event.type }}<template v-if="event.side">（{{ sideLabelOf(event.side as HandoverSide) }}）</template>：{{ event.detail }}
            </li>
          </ul>
        </details>
      </div>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'

import {
  claimHandover,
  reconcileHandover,
  recoverHandover,
  settleHandover,
  useHandoverStore,
} from '@/api/handover'
import type { HandoverSide, HandoverTicket } from '@/data/types'

const props = defineProps<{ side: HandoverSide; ruleMessage?: string }>()
const emit = defineEmits<{ resumed: [ticket: HandoverTicket] }>()

const { tickets, loading, copies } = useHandoverStore()
const resumeNo = ref('')
const actionError = ref('')
const notice = ref('')
const busyNo = ref('')

type Draft = { claimed: string; missing: string; handler: string }
const drafts = reactive<Record<string, Draft>>({})

function draftFor(ticket: HandoverTicket): Draft {
  if (!drafts[ticket.handover_no]) {
    drafts[ticket.handover_no] = {
      claimed: ticket.claimed_numbers.join(', '),
      missing: ticket.known_missing_pages.join(', '),
      handler: ticket.next_handler || '',
    }
  }
  return drafts[ticket.handover_no]
}

const SIDE_LABELS: Record<HandoverSide, string> = { source: '来源端', alert: '预警端' }
function sideLabelOf(side: HandoverSide | string): string {
  return SIDE_LABELS[side as HandoverSide] ?? String(side)
}
const sideLabel = SIDE_LABELS[props.side]
const copyCount = computed(() => copies[props.side]?.tickets.length ?? 0)
const copySavedAt = computed(() => copies[props.side]?.savedAt ?? '')

function formatTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleTimeString('zh-CN')
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : '交接操作失败'
}

async function refresh(): Promise<void> {
  actionError.value = ''
  try {
    const result = await recoverHandover(props.side)
    notice.value = result.message
  } catch (error) {
    actionError.value = messageOf(error)
  }
}

async function claim(ticket: HandoverTicket): Promise<void> {
  actionError.value = ''
  notice.value = ''
  busyNo.value = ticket.handover_no
  try {
    const { ticket: updated, alreadyHeld } = await claimHandover(ticket.handover_no, props.side)
    notice.value = alreadyHeld ? `交接号 ${updated.handover_no} 已由本端持有，可直接续办` : `领取成功：${updated.handover_no} 现在由${sideLabel}办理`
    emit('resumed', updated)
  } catch (error) {
    actionError.value = messageOf(error)
  } finally {
    busyNo.value = ''
  }
}

async function resume(): Promise<void> {
  const no = resumeNo.value.trim()
  if (!no) {
    actionError.value = '请输入原交接号，例如 HJ-201'
    return
  }
  actionError.value = ''
  notice.value = ''
  busyNo.value = no
  try {
    const { ticket } = await claimHandover(no, props.side)
    notice.value = `已按原交接号 ${ticket.handover_no} 续办，本端可交付：来源 #${ticket.source_id}（第 ${ticket.page} 页）`
    resumeNo.value = ''
    emit('resumed', ticket)
  } catch (error) {
    actionError.value = messageOf(error)
  } finally {
    busyNo.value = ''
  }
}

async function doReconcile(ticket: HandoverTicket): Promise<void> {
  const draft = draftFor(ticket)
  actionError.value = ''
  busyNo.value = ticket.handover_no
  try {
    const claimedNumbers = draft.claimed
      .split(/[,，\s]+/)
      .map((value) => value.trim())
      .filter(Boolean)
    const missingPages = draft.missing
      .split(/[,，\s]+/)
      .map((value) => Number(value.trim()))
      .filter((value) => Number.isInteger(value) && value > 0)
    const updated = await reconcileHandover(ticket.handover_no, props.side, {
      claimed_numbers: claimedNumbers,
      missing_pages: missingPages,
      next_handler: draft.handler.trim() || undefined,
    })
    draft.claimed = updated.claimed_numbers.join(', ')
    draft.missing = updated.known_missing_pages.join(', ')
    draft.handler = updated.next_handler || ''
    notice.value = `交接号 ${ticket.handover_no} 已核对：已领取号、缺页与补件人已合并`
  } catch (error) {
    actionError.value = messageOf(error)
  } finally {
    busyNo.value = ''
  }
}

async function settle(ticket: HandoverTicket): Promise<void> {
  actionError.value = ''
  busyNo.value = ticket.handover_no
  try {
    const updated = await settleHandover(ticket.handover_no, props.side)
    notice.value = `交接号 ${updated.handover_no} 已结清，交班完成`
  } catch (error) {
    actionError.value = messageOf(error)
  } finally {
    busyNo.value = ''
  }
}

function claimLabel(ticket: HandoverTicket): string {
  if (ticket.status === '已结清') return '已结清'
  if (ticket.holder_side === props.side) return '本端已领取，去办理'
  if (ticket.holder_side) return `已由${sideLabelOf(ticket.holder_side)}持有`
  return '领取并由本端续办'
}

// 任一端挂载即恢复副本：先交付可领取部分，不等待对端。
void refresh()
</script>
