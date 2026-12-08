/**
 * 模块列表的分页会话注册表。
 *
 * 关键约束（跨模块导航性能与数据归属）：
 * 1. 每个模块 key（与路由地址段、/api/<key> 一致）持有独立会话，来源页的迟到
 *    响应只会写回 source 会话，永远不会写进当前预警页的 alert 会话；
 * 2. 首页加载后按页顺序自动续取，链路上的每一跳都检查“当前视图是否仍激活”，
 *    离开模块（路由确认切换、组件卸载）后链路立即停在在途页之后，绝不发起第 3 页；
 * 3. 已取页与未取续页逐页记录状态，返回来源页时沿用筛选并可逐页加载/重试；
 * 4. 筛选变化或重新查询会递增 epoch 并中止旧请求，过期响应一律丢弃，
 *    在途读取失败后的重试只作用于当前模块会话。
 */
import { computed, reactive, type ComputedRef } from 'vue'

import { request } from './client'
import type { EntryRow, PageResult } from '@/data/types'

export const PAGE_SIZE = 200

export type PageStatus = 'idle' | 'loading' | 'ok' | 'error'

export interface PageState {
  status: PageStatus
  count: number
  error: string
}

export interface ModuleListSession {
  key: string
  filters: Record<string, string>
  total: number
  pageSize: number
  pages: Record<number, PageState>
  itemsByPage: Record<number, EntryRow[]>
  epoch: number
  /** 当前挂载的工作台视图是否仍允许自动续页链路继续。 */
  chainViewActive: boolean
  /** 首次加载链路是否已经启动过（返回本模块时不自动全量续取）。 */
  started: boolean
  chainRunning: boolean
  activePage: number | null
  globalError: string
  lastUpdated: number
}

const FILTER_STORAGE_PREFIX = 'wb:module-filters:'
const sessions = new Map<string, ModuleListSession>()
const controllers = new Map<string, Map<number, AbortController>>()
const pageSeq = new Map<string, Map<number, number>>()

function storageKey(key: string): string {
  return `${FILTER_STORAGE_PREFIX}${key}`
}

function readStoredFilters(key: string): Record<string, string> {
  try {
    const raw = window.sessionStorage.getItem(storageKey(key))
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, unknown>
    const filters: Record<string, string> = {}
    for (const [field, value] of Object.entries(parsed)) {
      if (typeof value === 'string' && value.trim()) filters[field] = value
    }
    return filters
  } catch {
    return {}
  }
}

export function persistFilters(key: string, filters: Record<string, string>): void {
  try {
    window.sessionStorage.setItem(storageKey(key), JSON.stringify(filters))
  } catch {
    /* 隐私模式或配额受限时退化为内存筛选 */
  }
}

export function getSession(key: string): ModuleListSession {
  let session = sessions.get(key)
  if (!session) {
    session = reactive<ModuleListSession>({
      key,
      filters: readStoredFilters(key),
      total: 0,
      pageSize: PAGE_SIZE,
      pages: {},
      itemsByPage: {},
      epoch: 0,
      chainViewActive: false,
      started: false,
      chainRunning: false,
      activePage: null,
      globalError: '',
      lastUpdated: 0,
    })
    sessions.set(key, session)
    controllers.set(key, new Map())
    pageSeq.set(key, new Map())
  }
  return session
}

export function pageCount(session: ModuleListSession): number {
  if (!session.total) return 0
  return Math.max(1, Math.ceil(session.total / session.pageSize))
}

export function loadedPageNumbers(session: ModuleListSession): number[] {
  return Object.keys(session.pages)
    .map(Number)
    .filter((page) => session.pages[page]?.status === 'ok')
    .sort((a, b) => a - b)
}

export function missingPageNumbers(session: ModuleListSession): number[] {
  const totalPages = pageCount(session)
  if (!totalPages) return []
  const result: number[] = []
  for (let page = 1; page <= totalPages; page += 1) {
    if (session.pages[page]?.status !== 'ok') result.push(page)
  }
  return result
}

export function flattenedRows(session: ModuleListSession): EntryRow[] {
  const pages = Object.keys(session.itemsByPage)
    .map(Number)
    .sort((a, b) => a - b)
  const seen = new Set<number>()
  const rows: EntryRow[] = []
  for (const page of pages) {
    for (const row of session.itemsByPage[page] ?? []) {
      if (seen.has(row.id)) continue
      seen.add(row.id)
      rows.push(row)
    }
  }
  return rows
}

export function useModuleRows(key: string): ComputedRef<EntryRow[]> {
  const session = getSession(key)
  return computed(() => flattenedRows(session))
}

/** 用动作接口回传的最新记录就地修补已取页，避免整链重拉。 */
export function patchEntry(key: string, entry: EntryRow): void {
  const session = getSession(key)
  for (const page of Object.keys(session.itemsByPage)) {
    const rows = session.itemsByPage[Number(page)]
    const index = rows.findIndex((row) => row.id === entry.id)
    if (index >= 0) {
      rows[index] = { ...rows[index], ...entry }
      return
    }
  }
}

function abortPageController(key: string, page: number): void {
  const map = controllers.get(key)
  const controller = map?.get(page)
  if (controller) {
    controller.abort()
    map?.delete(page)
  }
}

/** 作废某模块全部在途页请求（重新查询/重置时调用）。 */
export function abortAllPages(key: string): void {
  const map = controllers.get(key)
  if (map) {
    for (const controller of map.values()) controller.abort()
    map.clear()
  }
}

export function resetSession(key: string): ModuleListSession {
  const session = getSession(key)
  abortAllPages(key)
  session.epoch += 1
  session.total = 0
  session.pages = {}
  session.itemsByPage = {}
  session.activePage = null
  session.globalError = ''
  session.started = false
  session.chainRunning = false
  return session
}

function buildPageUrl(key: string, page: number, filters: Record<string, string>): string {
  const query = new URLSearchParams()
  for (const [field, value] of Object.entries(filters)) {
    const trimmed = String(value ?? '').trim()
    if (trimmed) query.set(field, trimmed)
  }
  query.set('page', String(page))
  query.set('size', String(PAGE_SIZE))
  return `/api/${key}?${query.toString()}`
}

/**
 * 读取单个页。返回是否成功应用。
 * 过期 epoch / 被新请求取代 / 主动 abort 的结果一律不写会话。
 */
export async function fetchPage(key: string, page: number): Promise<boolean> {
  const session = getSession(key)
  if (page < 1) return false

  const epoch = session.epoch
  const seqMap = pageSeq.get(key)!
  const seq = (seqMap.get(page) ?? 0) + 1
  seqMap.set(page, seq)

  abortPageController(key, page)
  const controller = new AbortController()
  controllers.get(key)!.set(page, controller)

  session.pages[page] = { status: 'loading', count: session.pages[page]?.count ?? 0, error: '' }
  session.activePage = page
  session.globalError = ''

  try {
    const response = await request(buildPageUrl(key, page, session.filters), {
      signal: controller.signal,
    })
    if (!response.ok) {
      throw new Error(`业务数据读取失败（HTTP ${response.status}）`)
    }
    const result = (await response.json()) as PageResult

    // 只接受当前 epoch、当前页序号且模块 key 仍匹配的响应。
    if (session.epoch !== epoch || seqMap.get(page) !== seq || controller.signal.aborted) {
      return false
    }
    session.pages[page] = { status: 'ok', count: result.items.length, error: '' }
    session.itemsByPage[page] = result.items
    session.total = result.total
    session.activePage = null
    session.lastUpdated = Date.now()
    return true
  } catch (error) {
    if (session.epoch !== epoch || seqMap.get(page) !== seq) return false
    const aborted = controller.signal.aborted || (error instanceof DOMException && error.name === 'AbortError')
    if (aborted) {
      session.pages[page] = {
        status: session.pages[page]?.status === 'ok' ? 'ok' : 'idle',
        count: session.pages[page]?.count ?? 0,
        error: '',
      }
      return false
    }
    const message = error instanceof Error ? error.message : '业务数据读取失败'
    session.pages[page] = { status: 'error', count: session.pages[page]?.count ?? 0, error: message }
    session.activePage = null
    session.globalError = `第 ${page} 页读取失败：${message}`
    return false
  } finally {
    if (controllers.get(key)?.get(page) === controller) {
      controllers.get(key)!.delete(page)
    }
  }
}

/**
 * 初始/查询后的自动续页链路：从第 1 页顺序取到末页。
 * 每一跳都检查 chainViewActive——视图卸载（导航确认离开）后不再发起下一页，
 * 因此离开来源页后不可能再出现第 3 页请求。
 */
export async function bootstrapChain(key: string): Promise<void> {
  const session = getSession(key)
  if (session.chainRunning) return
  session.chainRunning = true
  session.started = true
  try {
    let page = 1
    for (;;) {
      if (!session.chainViewActive) return
      const state = session.pages[page]
      if (state?.status !== 'ok') {
        const ok = await fetchPage(key, page)
        if (!session.chainViewActive) return
        if (!ok) return // 失败页保留错误态，由用户在当前模块重试
      }
      if (flattenedRows(session).length >= session.total) return
      if (page >= pageCount(session)) return
      page += 1
    }
  } finally {
    session.chainRunning = false
  }
}

/** 用户显式加载下一个尚未取到的续页（返回来源页后的续取入口）。 */
export async function loadNextPage(key: string): Promise<number | null> {
  const session = getSession(key)
  const next = missingPageNumbers(session)[0]
  if (!next) return null
  await fetchPage(key, next)
  return next
}

/** 重试指定页（仅由当前可见模块的按钮触发，key 来自当前路由）。 */
export async function retryPage(key: string, page: number): Promise<boolean> {
  return fetchPage(key, page)
}

/** 重试第一个失败/缺失页。 */
export async function retryFirstMissing(key: string): Promise<number | null> {
  const session = getSession(key)
  const target = missingPageNumbers(session).find((page) => session.pages[page]?.status === 'error')
    ?? missingPageNumbers(session)[0]
  if (!target) return null
  await fetchPage(key, target)
  return target
}

/** 查询：以当前筛选重建会话并启动自动链路。 */
export async function queryWithFilters(key: string): Promise<void> {
  const session = resetSession(key)
  persistFilters(key, session.filters)
  await bootstrapChain(key)
}

/** 重置筛选并重新查询。 */
export async function resetFiltersAndReload(key: string): Promise<void> {
  const session = getSession(key)
  session.filters = {}
  persistFilters(key, {})
  await queryWithFilters(key)
}
