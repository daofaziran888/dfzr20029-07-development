/**
 * 跨模块交接清单接口封装与“办理副本”。
 *
 * 服务端清单是权威台账（领取独占、核对、结清都在后端裁决）；
 * 每个岗位侧别（source 来源端 / alert 预警端）在 localStorage 中另存一份
 * 办理副本，任一端先恢复时先读副本即可交付可领取部分，再与服务端对账，
 * 不允许等待对端上线。
 */
import { reactive, ref } from 'vue'

import { request } from './client'
import type {
  HandoverActionResult,
  HandoverRecoverResult,
  HandoverSide,
  HandoverTicket,
} from '@/data/types'

const COPY_STORAGE_PREFIX = 'wb:handover-copy:'

export interface HandoverCopy {
  savedAt: string
  tickets: HandoverTicket[]
}

const tickets = ref<HandoverTicket[]>([])
const loading = ref(false)
const errorMessage = ref('')
const copies = reactive<Record<HandoverSide, HandoverCopy | null>>({
  source: readCopy('source'),
  alert: readCopy('alert'),
})

function readCopy(side: HandoverSide): HandoverCopy | null {
  try {
    const raw = window.localStorage.getItem(`${COPY_STORAGE_PREFIX}${side}`)
    return raw ? (JSON.parse(raw) as HandoverCopy) : null
  } catch {
    return null
  }
}

function writeCopy(side: HandoverSide, list: HandoverTicket[]): void {
  const copy: HandoverCopy = { savedAt: new Date().toISOString(), tickets: list }
  copies[side] = copy
  try {
    window.localStorage.setItem(`${COPY_STORAGE_PREFIX}${side}`, JSON.stringify(copy))
  } catch {
    /* 存储不可用时仅保留内存副本 */
  }
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = (await response.json().catch(() => null)) as (T & { message?: string }) | null
  if (!response.ok) {
    throw new Error(data?.message || `交接接口返回 ${response.status}`)
  }
  return data as T
}

function mergeTickets(incoming: HandoverTicket[]): void {
  const byNo = new Map(tickets.value.map((ticket) => [ticket.handover_no, ticket]))
  for (const ticket of incoming) byNo.set(ticket.handover_no, ticket)
  tickets.value = [...byNo.values()].sort((a, b) => a.id - b.id)
}

export function useHandoverStore() {
  return { tickets, loading, errorMessage, copies }
}

export async function listHandovers(params: { side?: HandoverSide; status?: string } = {}): Promise<HandoverTicket[]> {
  const query = new URLSearchParams()
  if (params.side) query.set('side', params.side)
  if (params.status) query.set('status', params.status)
  const suffix = query.toString() ? `?${query.toString()}` : ''
  const data = await readJson<{ items: HandoverTicket[]; total: number }>(`/api/handover${suffix}`)
  mergeTickets(data.items)
  return data.items
}

export async function checkoutHandover(body: {
  source_id: number
  handover_no?: string
  source_module?: 'source'
  page?: number
  page_size?: number
  total?: number
  filters?: Record<string, string>
  known_missing_pages?: number[]
  source_name?: string
  source_owner?: string
  source_status?: string
  event_no?: string
  alert_id?: number | null
  next_handler?: string
}): Promise<HandoverTicket> {
  const result = await readJson<HandoverActionResult>('/api/handover/checkout', {
    method: 'POST',
    body: JSON.stringify(body),
  })
  mergeTickets([result.ticket])
  return result.ticket
}

export async function claimHandover(
  handoverNo: string,
  side: HandoverSide,
  operator?: string,
): Promise<{ ticket: HandoverTicket; alreadyHeld: boolean }> {
  const result = await readJson<HandoverActionResult & { already_held?: boolean }>(
    `/api/handover/${encodeURIComponent(handoverNo)}/claim`,
    { method: 'POST', body: JSON.stringify({ side, operator }) },
  )
  mergeTickets([result.ticket])
  return { ticket: result.ticket, alreadyHeld: Boolean(result.already_held) }
}

/**
 * 恢复某一端：先返回本地副本中可交付的件，再拉取服务端恢复快照
 * （held 本端持有 / claimable 现在就能领取 / other_held 对端独占）。
 */
export async function recoverHandover(side: HandoverSide): Promise<HandoverRecoverResult> {
  errorMessage.value = ''
  loading.value = true
  try {
    const result = await readJson<HandoverRecoverResult>('/api/handover/recover', {
      method: 'POST',
      body: JSON.stringify({ side }),
    })
    mergeTickets(result.tickets)
    // 本端办理副本 = 本端持有 + 当前可领取（先恢复即可交付的部分）。
    writeCopy(side, [...result.held, ...result.claimable])
    return result
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交接副本恢复失败'
    throw error
  } finally {
    loading.value = false
  }
}

export async function reconcileHandover(
  handoverNo: string,
  side: HandoverSide,
  facts: {
    claimed_numbers?: Array<string | number>
    missing_pages?: number[]
    next_handler?: string
    note?: string
  },
): Promise<HandoverTicket> {
  const result = await readJson<HandoverActionResult>(
    `/api/handover/${encodeURIComponent(handoverNo)}/reconcile`,
    { method: 'POST', body: JSON.stringify({ side, ...facts }) },
  )
  mergeTickets([result.ticket])
  const copy = copies[side]
  if (copy) writeCopy(side, copy.tickets.map((ticket) =>
    ticket.handover_no === result.ticket.handover_no ? result.ticket : ticket))
  return result.ticket
}

export async function settleHandover(handoverNo: string, side: HandoverSide): Promise<HandoverTicket> {
  const result = await readJson<HandoverActionResult>(
    `/api/handover/${encodeURIComponent(handoverNo)}/settle`,
    { method: 'POST', body: JSON.stringify({ side }) },
  )
  mergeTickets([result.ticket])
  return result.ticket
}
