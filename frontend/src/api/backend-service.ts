import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

/** 读取模块的单页数据；分页链与取消语义由 module-list-store 统一管理。 */
export async function fetchModulePage(
  key: string,
  page: number,
  size: number,
  filters: Record<string, string> = {},
  signal?: AbortSignal,
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('page', String(page))
  query.set('size', String(size))
  const response = await request(`/api/${key}?${query.toString()}`, { signal })
  if (!response.ok) throw new Error('业务数据读取失败')
  return (await response.json()) as PageResult
}

/** 列表与详情共用同一后端记录与同一份业务编号。 */
export async function fetchEntry(key: string, id: number): Promise<EntryRow> {
  const response = await request(`/api/${key}/${id}`)
  if (!response.ok) throw new Error('业务详情读取失败')
  return (await response.json()) as EntryRow
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return (await response.json()) as ActionResult
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return (await response.json()) as ActionResult
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return (await response.json()) as OverviewResult
}
