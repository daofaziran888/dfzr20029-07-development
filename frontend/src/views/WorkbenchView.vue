<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="onQuery">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input
          v-model="session.filters[field]"
          :data-testid="`filter-${field}`"
          :placeholder="`按${field}检索`"
        />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="onResetFilters">重置条件</button>
    </form>

    <HandoverPanel
      v-if="meta.key === 'source' || meta.key === 'alert'"
      :key="meta.key"
      :side="meta.key"
      :rule-message="meta.hold?.message"
      @resumed="onHandoverResumed"
    />

    <div
      v-if="showPager"
      class="pager-panel"
      data-testid="pagination-panel"
      :data-module="meta.key"
    >
      <div class="pager-summary" data-testid="pagination-summary">
        <span data-testid="pagination-loaded">已取记录 {{ loadedCount }}/{{ total }} 条</span>
        <span class="pager-pages-text">
          已取页：{{ loadedPages.length ? loadedPages.map((p) => `第${p}页`).join('、') : '无' }}
          <template v-if="missingPages.length">；尚未取到的续页：{{ missingPages.map((p) => `第${p}页`).join('、') }}</template>
        </span>
      </div>
      <div class="pager-chips">
        <button
          v-for="page in allPageNumbers"
          :key="page"
          type="button"
          class="page-chip"
          :class="`page-chip-${session.pages[page]?.status ?? 'idle'}`"
          :data-testid="`page-status-${page}`"
          :data-state="session.pages[page]?.status ?? 'idle'"
          :disabled="session.pages[page]?.status === 'loading'"
          @click="onPageChip(page)"
        >
          第{{ page }}页 · {{ pageStateLabel(page) }}
        </button>
      </div>
      <div class="pager-actions">
        <button
          v-if="nextMissingPage !== null"
          class="btn primary"
          type="button"
          data-testid="load-next-page"
          :disabled="session.activePage !== null"
          @click="onLoadNext"
        >
          {{ session.activePage !== null ? `第 ${session.activePage} 页读取中…` : `加载续页（第${nextMissingPage}页）` }}
        </button>
        <button
          v-for="page in errorPages"
          :key="`retry-${page}`"
          class="btn"
          type="button"
          :data-testid="`retry-page-${page}`"
          @click="onRetryPage(page)"
        >
          重试第{{ page }}页
        </button>
        <button
          v-if="session.globalError && !errorPages.length"
          class="btn"
          type="button"
          data-testid="retry-read"
          @click="onRetryAll"
        >
          重试读取
        </button>
      </div>
      <p v-if="session.globalError" class="error-text pager-error" data-testid="pagination-error">
        {{ session.globalError }}
        <button class="link" type="button" data-testid="retry-all" @click="onRetryAll">重试当前模块</button>
      </p>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
          class="data-row"
          @click="openDetail(row)"
        >
          <td v-for="column in meta.fields" :key="column" class="cell-open">
            <span :data-testid="`cell-${row.id}-${column}`">{{ row[column] ?? '—' }}</span>
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions" @click.stop>
            <button
              class="link detail-link"
              type="button"
              :data-testid="`detail-${row.id}`"
              @click="openDetail(row)"
            >
              详情
            </button>
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            {{ session.activePage !== null ? '正在读取数据…' : `暂无${meta.name}数据，可先登记${meta.entity}` }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal" @click.self="showCreate = false">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="detailOpen" class="modal-backdrop detail-backdrop" data-testid="detail-modal" @click.self="closeDetail">
      <div class="modal detail-modal" role="dialog" aria-modal="true" :aria-label="`${meta.entity}详情`">
        <div class="detail-head">
          <h3>{{ meta.entity }}详情</h3>
          <button class="btn ghost detail-close" type="button" data-testid="detail-close" @click="closeDetail">关闭</button>
        </div>
        <p v-if="detailLoading" class="detail-loading" data-testid="detail-loading">正在读取详情…</p>
        <p v-if="detailError" class="error-text" data-testid="detail-error">{{ detailError }}</p>
        <p v-if="detailNotice" class="detail-notice" data-testid="detail-notice">{{ detailNotice }}</p>
        <dl v-if="detail" class="detail-grid">
          <div v-for="field in meta.fields" :key="field" class="detail-field">
            <dt>{{ field }}</dt>
            <dd
              :data-testid="field === meta.fields[0] ? 'detail-primary-code' : `detail-field-${field}`"
            >
              <span v-if="meta.key === 'alert' && field === '事件编号'" data-testid="detail-event-code">{{ detail[field] ?? '—' }}</span>
              <template v-else>{{ detail[field] ?? '—' }}</template>
            </dd>
          </div>
          <div class="detail-field">
            <dt>当前状态</dt>
            <dd data-testid="detail-status">{{ detail.status }}</dd>
          </div>
        </dl>
        <div v-if="detail" class="detail-actions">
          <button
            v-for="action in meta.actions"
            :key="action"
            class="btn primary"
            type="button"
            :data-testid="`detail-action-${detail.id}-${action}`"
            @click="runDetailAction(action)"
          >
            {{ action }}
          </button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span data-testid="list-total">共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text" data-testid="page-error">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchEntry,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { checkoutHandover } from '@/api/handover'
import HandoverPanel from '@/components/HandoverPanel.vue'
import {
  bootstrapChain,
  getSession,
  loadNextPage,
  missingPageNumbers,
  loadedPageNumbers,
  patchEntry,
  pageCount,
  queryWithFilters,
  resetFiltersAndReload,
  retryPage,
  retryFirstMissing,
  useModuleRows,
} from '@/api/module-list-store'
import type { EntryRow, HandoverTicket } from '@/data/types'

const props = defineProps<{ moduleKey: string; entryId?: string }>()
const meta = moduleMeta(props.moduleKey)

// 模块会话是跨导航存活的注册表：来源与预警各自独立，模块号即地址段。
const session = getSession(meta.key)
const rows = useModuleRows(meta.key)
const total = computed(() => session.total)

const errorMessage = ref('')
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const detailOpen = ref(false)
const detail = ref<EntryRow | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const detailNotice = ref('')
let detailSeq = 0

const stats = computed(() => [
  { label: meta.metrics[0], value: session.total },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

const allPageNumbers = computed(() => Array.from({ length: pageCount(session) }, (_, index) => index + 1))
const missingPages = computed(() => missingPageNumbers(session))
const loadedPages = computed(() => loadedPageNumbers(session))
const loadedCount = computed(() => rows.value.length)
const errorPages = computed(() => allPageNumbers.value.filter((page) => session.pages[page]?.status === 'error'))
const nextMissingPage = computed(() => missingPages.value[0] ?? null)
const showPager = computed(
  () =>
    pageCount(session) > 1
    || Object.values(session.pages).some((page) => page.status === 'error' || page.status === 'loading'),
)

function pageStateLabel(page: number): string {
  const status = session.pages[page]?.status ?? 'idle'
  return { idle: '未取', loading: '读取中', ok: '已取', error: '失败' }[status]
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败'
}

// 筛选条件随会话持久化到 sessionStorage，返回本模块时原样沿用。
watch(
  () => session.filters,
  (filters) => {
    try {
      window.sessionStorage.setItem(`wb:module-filters:${meta.key}`, JSON.stringify(filters))
    } catch {
      /* ignore */
    }
  },
  { deep: true },
)

async function onQuery(): Promise<void> {
  errorMessage.value = ''
  await queryWithFilters(meta.key)
}

async function onResetFilters(): Promise<void> {
  errorMessage.value = ''
  await resetFiltersAndReload(meta.key)
}

async function exportRows(): Promise<void> {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, session.filters)
  } catch (error) {
    errorMessage.value = messageOf(error)
  }
}

function openCreate(): void {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate(): Promise<void> {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await queryWithFilters(meta.key)
  } catch (error) {
    errorMessage.value = messageOf(error)
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow): Promise<void> {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    if (result.entry) patchEntry(meta.key, result.entry as EntryRow)
  } catch (error) {
    errorMessage.value = messageOf(error)
  }
}

async function onLoadNext(): Promise<void> {
  errorMessage.value = ''
  await loadNextPage(meta.key)
}

async function onRetryPage(page: number): Promise<void> {
  errorMessage.value = ''
  await retryPage(meta.key, page)
}

async function onRetryAll(): Promise<void> {
  errorMessage.value = ''
  await retryFirstMissing(meta.key)
}

function onPageChip(page: number): void {
  if (session.pages[page]?.status === 'ok' || session.pages[page]?.status === 'loading') return
  void retryPage(meta.key, page)
}

// --------------------------------------------------------------- 详情
async function openDetail(row: EntryRow): Promise<void> {
  detailOpen.value = true
  detail.value = row
  detailError.value = ''
  detailNotice.value = ''
  const seq = ++detailSeq
  detailLoading.value = true
  try {
    const fresh = await fetchEntry(meta.key, Number(row.id))
    if (seq !== detailSeq) return
    detail.value = fresh
  } catch (error) {
    if (seq === detailSeq) detailError.value = messageOf(error)
  } finally {
    if (seq === detailSeq) detailLoading.value = false
  }
}

async function openDetailById(id: number): Promise<void> {
  await openDetail({ id, status: '', pending: false, abnormal: false } as EntryRow)
}

function closeDetail(): void {
  detailOpen.value = false
  detailSeq += 1
}

async function runDetailAction(action: string): Promise<void> {
  if (!detail.value) return
  detailError.value = ''
  detailNotice.value = ''
  try {
    const result = await applyAction(meta.key, Number(detail.value.id), action)
    if (!result.ok) throw new Error(result.message)
    if (result.entry) {
      detail.value = result.entry as EntryRow
      patchEntry(meta.key, result.entry as EntryRow)
    }
    detailNotice.value = result.message || '操作成功'
  } catch (error) {
    detailError.value = messageOf(error)
  }
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && detailOpen.value) closeDetail()
}

// --------------------------------------------- 交接号续办 → 回到可办理对象
async function onHandoverResumed(ticket: HandoverTicket): Promise<void> {
  if (meta.key === 'source') {
    const page = ticket.page || Math.ceil(ticket.source_id / session.pageSize)
    if (session.pages[page]?.status !== 'ok') await retryPage(meta.key, page)
    await openDetailById(ticket.source_id)
    await nextTick()
    document
      .querySelector(`[data-testid="row-${ticket.source_id}"]`)
      ?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  } else if (meta.key === 'alert') {
    if (ticket.alert_id) {
      await openDetailById(Number(ticket.alert_id))
    } else if (ticket.event_no) {
      const linked = rows.value.find((row) => String(row['事件编号'] ?? '') === ticket.event_no)
      if (linked) await openDetail(linked)
    }
  }
}

// ----------------- 来源页第 2 页发起时，把边界来源（401 条/200 每页即 #201）签出
async function ensureSourceHandover(): Promise<void> {
  if (meta.key !== 'source') return
  if (Object.keys(session.filters).length > 0) return // 筛选态的分页边界不做默认签出
  const deadline = Date.now() + 5000
  while (!session.total && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
  const total = session.total || 0
  if (!total || total <= session.pageSize) return // 没有第 2 页
  const boundaryPage = 2
  const boundaryId = (boundaryPage - 1) * session.pageSize + 1
  const lastPage = Math.ceil(total / session.pageSize)
  try {
    await checkoutHandover({
      source_id: boundaryId,
      page: boundaryPage,
      page_size: session.pageSize,
      total,
      filters: { ...session.filters },
      known_missing_pages: Array.from({ length: Math.max(0, lastPage - boundaryPage) }, (_, index) => boundaryPage + 1 + index),
    })
  } catch {
    // 交接登记失败不阻断列表读取；面板仍可按原交接号手工恢复。
  }
}

// 迟到的第 2 页响应抵达后，用真实记录补全交接清单中的源名称/补件人。
watch(
  () => session.pages[2]?.status,
  (status) => {
    if (meta.key !== 'source' || status !== 'ok') return
    const boundary = session.itemsByPage[2]?.find((row) => row.id === 201)
    if (!boundary) return
    void checkoutHandover({
      source_id: 201,
      page: 2,
      page_size: session.pageSize,
      total: session.total,
      source_name: String(boundary['源名称'] ?? ''),
      source_owner: String(boundary['负责人'] ?? ''),
      source_status: String(boundary.status ?? ''),
    }).catch(() => undefined)
  },
)

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  session.chainViewActive = true
  if (!session.started) void bootstrapChain(meta.key)
  if (props.entryId) void openDetailById(Number(props.entryId))
  if (meta.key === 'source') void ensureSourceHandover()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  // 仅停止自动续页链路：在途页响应仍写回各自模块会话，保证迟到响应不丢、
  // 且绝不会跨模块回写新页面。
  session.chainViewActive = false
})
</script>
