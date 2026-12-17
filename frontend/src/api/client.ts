import type {
  AnswerRequest,
  AnswerResponse,
  AnswerStreamEvent,
  ChatSession,
  ChatSessionDetail,
  ContentDetail,
  ContentListItem,
  CrawlJob,
  DatabaseOverview,
  DatabaseTarget,
  DocumentModel,
  DocumentSummary,
  DocumentRecord,
  ProcessedDocumentDetail,
  DatabaseTableList,
  DatabaseTableRow,
  DatabaseTableRowsPage,
  DroneCatalog,
  DroneBrand,
  DroneDetail,
  CrawlRun,
  CrawlRunEvent,
  LiteratureRun,
  LiteratureRunCreate,
  LiteratureRunEvent,
  LiteratureRunResults,
  Page,
  SearchRequest,
  SearchResponse,
  SourceSite,
  SupplierOverview,
  SupplierBrand,
  SupplierRelation,
  SupplierVerification,
  UUID,
  VideoGraphData,
  VideoGraphEvidence,
  VideoGraphOverview,
  VideoGraphStatus,
  ForumGraphEvidence,
  DocumentGraphEvidence,
} from './types';

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '';

export function listDrones(signal?: AbortSignal, brand: DroneBrand = 'dji'): Promise<DroneCatalog> {
  return request(brand === 'dji' ? '/drones' : buildPath('/drones', { brand }), { signal });
}

export function getDrone(
  slug: string, signal?: AbortSignal, brand: DroneBrand = 'dji',
): Promise<DroneDetail> {
  const path = `/drones/${encodeURIComponent(slug)}`;
  return request(brand === 'dji' ? path : buildPath(path, { brand }), { signal });
}

export function droneDocumentUrl(slug: string, documentId: string, brand: DroneBrand): string {
  const path = `/drones/${encodeURIComponent(slug)}/documents/${encodeURIComponent(documentId)}`;
  return API_BASE_URL.replace(/\/+$/, '') + buildPath(path, { brand });
}

export function getVideoGraphOverview(): Promise<VideoGraphOverview> {
  return request('/video-graph/overview');
}

export async function getForumGraphOverview(): Promise<VideoGraphOverview> {
  const value = await request<{ topics: number; active_topics: number; entities: number;
    facts: number; evidence: number; builds: Record<string, number>; unavailable_topics: number }>('/forum-graph/overview');
  return { videos: value.topics, active_videos: value.active_topics, entities: value.entities,
    relations: value.facts, evidence: value.evidence, builds: value.builds,
    partial_videos: value.unavailable_topics };
}

export function searchForumGraphEntities(q: string, entity_type?: string): Promise<Page<{ id: string; name: string; entity_type: string }>> {
  return request(buildPath('/forum-graph/entities', { q, entity_type, limit: 50, offset: 0 }));
}

export function getForumGraph(params: VideoGraphParams = {}): Promise<VideoGraphData> {
  return request(buildPath('/forum-graph/graph', params));
}

export function getForumGraphEvidence(factId: string, params: { limit?: number; offset?: number } = {}): Promise<Page<ForumGraphEvidence>> {
  return request(buildPath(`/forum-graph/facts/${encodeURIComponent(factId)}/evidence`, params));
}

export async function getDocumentGraphOverview(): Promise<VideoGraphOverview> {
  const value = await request<{
    manuals: number;
    active_manuals: number;
    entities: number;
    facts: number;
    evidence: number;
    builds: Record<string, number>;
    unavailable_manuals: number;
  }>('/document-graph/overview');
  return {
    videos: value.manuals,
    active_videos: value.active_manuals,
    entities: value.entities,
    relations: value.facts,
    evidence: value.evidence,
    builds: value.builds,
    partial_videos: value.unavailable_manuals,
  };
}

export function searchDocumentGraphEntities(
  q: string,
  entity_type?: string,
): Promise<Page<{ id: string; name: string; entity_type: string }>> {
  return request(buildPath('/document-graph/entities', { q, entity_type, limit: 50, offset: 0 }));
}

export function getDocumentGraph(params: VideoGraphParams = {}): Promise<VideoGraphData> {
  return request(buildPath('/document-graph/graph', params));
}

export function getDocumentGraphEvidence(
  factId: string,
  params: { limit?: number; offset?: number } = {},
): Promise<Page<DocumentGraphEvidence>> {
  return request(buildPath(`/document-graph/facts/${encodeURIComponent(factId)}/evidence`, params));
}

export function searchVideoGraphEntities(q: string, entity_type?: string): Promise<Page<{ id: string; name: string; entity_type: string }>> {
  return request(buildPath('/video-graph/entities', { q, entity_type, limit: 50, offset: 0 }));
}

export type VideoGraphParams = {
  q?: string; entity_id?: UUID; content_item_id?: UUID; entity_type?: string;
  assertion?: string; hops?: number; max_nodes?: number; max_edges?: number; full?: boolean;
  min_component_size?: number;
};

export function getVideoGraph(params: VideoGraphParams = {}): Promise<VideoGraphData> {
  return request(buildPath('/video-graph/graph', params));
}

export function getVideoGraphEvidence(
  relationId: UUID, params: { content_item_id?: UUID; assertion?: string; limit?: number; offset?: number } = {},
): Promise<Page<VideoGraphEvidence>> {
  return request(buildPath(`/video-graph/relations/${relationId}/evidence`, params));
}

export function getVideoGraphStatus(contentId: UUID): Promise<VideoGraphStatus> {
  return request(`/video-graph/videos/${contentId}/status`);
}

export type ScheduledTask = {
  id: string; name: string; timer: string; scope: string; schedule: string;
  timer_state: string; enabled: string; next_run: string; last_run: string;
  service_state: string; last_result: string; exit_code: string; available: boolean;
};

export function listScheduledTasks(): Promise<{ items: ScheduledTask[] }> {
  return request('/scheduled-tasks');
}

export function triggerScheduledTask(id: string, token: string): Promise<{ status: string }> {
  return request(`/scheduled-tasks/${encodeURIComponent(id)}/trigger`, {
    method: 'POST', headers: { Authorization: `Bearer ${token}` },
  });
}

function buildPath(path: string, params: Record<string, unknown> = {}): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') {
      continue;
    }
    if (Array.isArray(value)) {
      for (const item of value) {
        query.append(key, String(item));
      }
    } else {
      query.set(key, String(value));
    }
  }
  const suffix = query.toString();
  return suffix ? `${path}?${suffix}` : path;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const base = API_BASE_URL.replace(/\/+$/, '');
  const response = await fetch(`${base}${path}`, init);
  if (!response.ok) {
    throw new Error(await response.text());
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function jsonPost<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

export function listSources(limit = 50, offset = 0): Promise<Page<SourceSite>> {
  return request<Page<SourceSite>>(buildPath('/sources', { limit, offset }));
}

export function listJobs(limit = 50, offset = 0): Promise<Page<CrawlJob>> {
  return request<Page<CrawlJob>>(buildPath('/jobs', { limit, offset }));
}

export function listRuns(limit = 50, offset = 0): Promise<Page<CrawlRun>> {
  return request<Page<CrawlRun>>(buildPath('/runs', { limit, offset }));
}

export function getRun(id: UUID): Promise<CrawlRun> {
  return request<CrawlRun>(`/runs/${id}`);
}

export function getRunEvents(id: UUID, limit = 100, offset = 0): Promise<Page<CrawlRunEvent>> {
  return request<Page<CrawlRunEvent>>(buildPath(`/runs/${id}/events`, { limit, offset }));
}

export function triggerJob(jobId: UUID, seedUrl?: string): Promise<CrawlRun> {
  return jsonPost<CrawlRun>(`/jobs/${jobId}/trigger`, { seed_url: seedUrl || null });
}

export function listContents(
  params: { source_site_id?: UUID; item_type?: string; q?: string; limit?: number; offset?: number } = {},
): Promise<Page<ContentListItem>> {
  return request<Page<ContentListItem>>(
    buildPath('/contents', {
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
      source_site_id: params.source_site_id,
      item_type: params.item_type,
      q: params.q,
    }),
  );
}

export function getContent(id: UUID): Promise<ContentDetail> {
  return request<ContentDetail>(`/contents/${id}`);
}

export function listDatabaseTargets(): Promise<{ items: DatabaseTarget[] }> {
  return request('/database/catalog');
}

export function getDatabaseOverview(database = 'primary'): Promise<DatabaseOverview> {
  return request<DatabaseOverview>(buildPath('/database/overview', { database: database === 'primary' ? undefined : database }));
}

export function listDatabaseTables(database = 'primary'): Promise<DatabaseTableList> {
  return request<DatabaseTableList>(buildPath('/database/tables', { database: database === 'primary' ? undefined : database }));
}

export function listDatabaseRows(
  tableName: string,
  params: { q?: string; limit?: number; offset?: number; database?: string } = {},
): Promise<DatabaseTableRowsPage> {
  return request<DatabaseTableRowsPage>(
    buildPath(`/database/tables/${tableName}/rows`, {
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
      q: params.q,
      database: params.database === 'primary' ? undefined : params.database,
    }),
  );
}

export function getDatabaseRow(tableName: string, rowId: UUID): Promise<DatabaseTableRow> {
  return request<DatabaseTableRow>(`/database/tables/${tableName}/rows/${rowId}`);
}

export function listDocumentModels(): Promise<{ items: DocumentModel[] }> {
  return request('/document-library/models');
}

export function listProcessedDocuments(params: { q?: string; model?: string; offset?: number } = {}): Promise<Page<DocumentSummary>> {
  return request(buildPath('/document-library', { limit: 50, offset: params.offset ?? 0, q: params.q, model: params.model }));
}

export function getProcessedDocument(id: UUID, processingId?: UUID): Promise<ProcessedDocumentDetail> {
  return request(buildPath(`/document-library/${id}`, { processing_id: processingId }));
}

export function listDocumentRecords(id: UUID, section: 'pages' | 'elements' | 'chunks', params: {
  processing_id: UUID; kind?: string; page_no?: number; offset?: number;
}): Promise<Page<DocumentRecord> & { processing_id: UUID }> {
  return request(buildPath(`/document-library/${id}/${section}`, { limit: 30, offset: params.offset ?? 0,
    processing_id: params.processing_id, kind: params.kind, page_no: params.page_no }));
}

export function documentAssetUrl(id: UUID): string {
  return `${API_BASE_URL.replace(/\/+$/, '')}/document-library/assets/${encodeURIComponent(id)}`;
}

export function search(requestBody: SearchRequest): Promise<SearchResponse> {
  return jsonPost<SearchResponse>('/search', {
    ...requestBody,
    mode: 'search',
    filters: requestBody.filters ?? {},
    top_k: requestBody.top_k ?? 10,
  });
}

export function createLiteratureRun(requestBody: LiteratureRunCreate): Promise<LiteratureRun> {
  return jsonPost<LiteratureRun>('/literature-runs', requestBody);
}

export function listLiteratureRuns(limit = 20, offset = 0): Promise<Page<LiteratureRun>> {
  return request<Page<LiteratureRun>>(buildPath('/literature-runs', { limit, offset }));
}

export function getLiteratureRun(id: UUID): Promise<LiteratureRun> {
  return request<LiteratureRun>(`/literature-runs/${id}`);
}

export function getLiteratureRunEvents(id: UUID, limit = 100, offset = 0): Promise<Page<LiteratureRunEvent>> {
  return request<Page<LiteratureRunEvent>>(buildPath(`/literature-runs/${id}/events`, { limit, offset }));
}

export function getLiteratureRunResults(id: UUID): Promise<LiteratureRunResults> {
  return request<LiteratureRunResults>(`/literature-runs/${id}/results`);
}

export function cancelLiteratureRun(id: UUID): Promise<LiteratureRun> {
  return jsonPost<LiteratureRun>(`/literature-runs/${id}/cancel`, {});
}

export function answer(requestBody: AnswerRequest): Promise<AnswerResponse> {
  return jsonPost<AnswerResponse>('/answer', {
    ...requestBody,
    mode: 'answer',
    filters: requestBody.filters ?? {},
    top_k: requestBody.top_k ?? 10,
  });
}
export function getLiteratureArtifactUrl(id: UUID): string {
  const base = API_BASE_URL.replace(/\/+$/, '');
  return `${base}/literature-artifacts/${id}/download`;
}

export function listChatSessions(signal?: AbortSignal): Promise<ChatSession[]> {
  return request('/chat-sessions', { signal });
}

export function createChatSession(signal?: AbortSignal): Promise<ChatSession> {
  return request('/chat-sessions', { method: 'POST', signal });
}

export function getChatSession(id: UUID, signal?: AbortSignal): Promise<ChatSessionDetail> {
  return request(`/chat-sessions/${encodeURIComponent(id)}`, { signal });
}

export function deleteChatSession(id: UUID, signal?: AbortSignal): Promise<void> {
  return request(`/chat-sessions/${encodeURIComponent(id)}`, { method: 'DELETE', signal });
}

export async function streamAnswer(
  body: AnswerRequest,
  onEvent: (event: AnswerStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE_URL.replace(/\/+$/, '')}/answer/stream`, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify({ ...body, mode: 'answer' }),
  });
  if (!response.ok) throw new Error(await response.text());
  if (!response.body) throw new Error('浏览器未提供流式响应');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let completed = false;
  try {
    while (!completed) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let boundary: RegExpMatchArray | null;
      while ((boundary = buffer.match(/\r?\n\r?\n/))) {
        const frame = buffer.slice(0, boundary.index);
        buffer = buffer.slice(boundary.index! + boundary[0].length);
        const lines = frame.split(/\r?\n/);
        const event = lines.find((line) => line.startsWith('event:'))?.slice(6).trim();
        const data = lines.filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trimStart()).join('\n');
        if (!event || !data) continue;
        const parsed = JSON.parse(data);
        if (event === 'error') throw new Error(parsed.message || '问答处理失败');
        if (['status', 'evidence', 'delta', 'reset', 'done'].includes(event)) {
          onEvent({ event, data: parsed } as AnswerStreamEvent);
        }
        if (event === 'done') { completed = true; break; }
      }
      if (done) break;
    }
    if (!completed) throw new Error('回答连接中断，内容可能不完整，请重试');
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export function listSupplierBrands(): Promise<SupplierBrand[]> {
  return request<SupplierBrand[]>('/supplier/brands');
}

export function getSupplierOverview(buyerName?: string): Promise<SupplierOverview> {
  return request<SupplierOverview>(buildPath('/supplier/overview', { buyer_name: buyerName }));
}

export function listSupplierRelations(
  params: { buyer_name?: string; q?: string; credibility?: string; verify_status?: string; limit?: number; offset?: number } = {},
): Promise<Page<SupplierRelation>> {
  return request<Page<SupplierRelation>>(
    buildPath('/supplier/relations', {
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
      q: params.q,
      buyer_name: params.buyer_name,
      credibility: params.credibility,
      verify_status: params.verify_status,
    }),
  );
}

export function listSupplierVerifications(relationId: UUID): Promise<SupplierVerification[]> {
  return request<SupplierVerification[]>(`/supplier/relations/${relationId}/verifications`);
}

export type FirmwareContent = { entries: { name: string; size: number | null }[] } | { source: string };

export function browseFirmware(path: string, signal: AbortSignal): Promise<FirmwareContent> {
  return request(buildPath('/firmware', { path }), { signal });
}
