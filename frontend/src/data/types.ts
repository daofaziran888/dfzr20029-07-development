/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleHoldRule = {
  action: string
  source: string
  match_field: string
  source_status: string
  message: string
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: ModuleHoldRule | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 交接岗位侧别：与模块地址段 /api/source、/api/alert 完全一致。 */
export type HandoverSide = 'source' | 'alert'

export type HandoverStatus = '已签出' | '已领取' | '已结清'

export type HandoverEvent = {
  at: string
  type: string
  side?: string | null
  detail?: string
}

export type HandoverTicket = {
  id: number
  handover_no: string
  source_module: string
  source_id: number
  source_ref: string
  source_name: string
  source_owner: string
  source_status: string
  page: number
  page_size: number
  total: number
  filters: Record<string, string>
  known_missing_pages: number[]
  event_no: string
  alert_id?: number | null
  status: HandoverStatus
  holder_side: HandoverSide | null
  claimed_by: string | null
  claim_token: string | null
  claimed_at?: string | null
  claimed_numbers: Array<string | number>
  recovered_sides: HandoverSide[]
  reconciled_sides: HandoverSide[]
  reconciled: boolean
  next_handler: string
  note: string
  created_at: string
  updated_at: string
  settled_at?: string
  events: HandoverEvent[]
}

export type HandoverRecoverResult = {
  side: HandoverSide
  side_label: string
  recovered_at: string
  held: HandoverTicket[]
  claimable: HandoverTicket[]
  other_held: HandoverTicket[]
  tickets: HandoverTicket[]
  message: string
}

export type HandoverActionResult = {
  ok: boolean
  message: string
  ticket: HandoverTicket
  created?: boolean
  already_held?: boolean
}
