export type UUID = string;
export type ISODateTime = string;
export type JsonObject = Record<string, unknown>;

export type DroneBrand = 'dji' | 'parrot' | 'autel' | 'hubsan' | 'skydio';

export type DroneSummary = {
  slug: string;
  name: string;
  manufacturer: string;
  category: string;
  status: string;
  group_count: number;
  parameter_count: number;
  source_url: string;
  collected_at: string;
  note: string;
  official_version?: string | null;
  updated_at?: string | null;
};

export type DroneCatalog = {
  items: DroneSummary[];
  total: number;
  parameter_count: number;
  partial_count: number;
};

export type DroneParameterGroup = {
  name: string;
  parameters: { name: string; value: string }[];
};

export type DroneDetail = DroneSummary & {
  groups: DroneParameterGroup[];
  documents?: { id: string; title: string }[];
};

export type Page<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
};

export type SourceSite = {
  id: UUID;
  name: string;
  site_type: string;
  base_url: string;
  allowed_domains: string[];
  fetch_mode: string;
  default_language: string | null;
  active: boolean;
  config_json: JsonObject;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type CrawlJob = {
  id: UUID;
  source_site_id: UUID;
  name: string;
  trigger_mode: string;
  cron_expr: string | null;
  seed_config_json: JsonObject;
  parser_profile: string;
  max_pages: number;
  enabled: boolean;
  agent_policy_json: JsonObject;
  last_run_at: ISODateTime | null;
  next_run_at: ISODateTime | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type CrawlRun = {
  id: UUID;
  source_site_id: UUID;
  crawl_job_id: UUID;
  trigger_type: string;
  execution_mode: string;
  seed_url: string | null;
  status: string;
  started_at: ISODateTime | null;
  finished_at: ISODateTime | null;
  discovered_count: number;
  fetched_count: number;
  parsed_count: number;
  extracted_count: number;
  deduped_count: number;
  chunked_count: number;
  embedded_count: number;
  error_count: number;
  config_snapshot_json: JsonObject;
  error_message: string | null;
  created_at: ISODateTime;
};

export type CrawlRunEvent = {
  id: UUID;
  crawl_run_id: UUID;
  stage: string;
  level: string;
  event_type: string;
  message: string;
  related_url: string | null;
  related_raw_page_id: UUID | null;
  related_content_item_id: UUID | null;
  counters_json: JsonObject;
  agent_trace_json: JsonObject;
  created_at: ISODateTime;
};

export type ContentListItem = {
  id: UUID;
  source_site_id: UUID;
  item_type: string;
  canonical_url: string;
  title: string | null;
  author_name: string | null;
  published_at: ISODateTime | null;
  fetched_at: ISODateTime;
  summary_text: string | null;
  tags: string[];
  extraction_confidence: number | null;
};

export type RawPage = {
  id: UUID;
  source_site_id: UUID;
  crawl_run_id: UUID;
  requested_url: string;
  final_url: string | null;
  http_status: number | null;
  content_type: string | null;
  response_headers_json: JsonObject;
  raw_html: string | null;
  raw_text: string | null;
  raw_json: JsonObject;
  fetched_at: ISODateTime;
  fetch_error: string | null;
  parser_profile: string | null;
  extraction_method: string | null;
  extraction_confidence: number | null;
  parse_status: string;
  parse_error: string | null;
  body_hash: string | null;
  created_at: ISODateTime;
};

export type ContentChunk = {
  id: UUID;
  content_item_id: UUID;
  chunk_index: number;
  char_start: number | null;
  char_end: number | null;
  display_text: string;
  embed_text: string;
  token_count: number | null;
  chunk_metadata_json: JsonObject;
  qdrant_point_id: string | null;
  vector_backend: string | null;
  vector_point_id: string | null;
  embedded_at: ISODateTime | null;
  embed_status: string;
  embed_error: string | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type ContentDetail = ContentListItem & {
  raw_page: RawPage;
  source: SourceSite;
  crawl_run: CrawlRun;
  chunks: ContentChunk[];
};

export type SearchFilters = {
  source_site_id?: UUID;
  item_type?: string;
  language?: string;
  tags?: string[];
  published_after?: ISODateTime;
  published_before?: ISODateTime;
};

export type SearchRequest = {
  query: string;
  mode?: 'search' | 'answer';
  filters?: SearchFilters;
  top_k?: number;
};

export type SearchQueryRead = {
  id: UUID;
  raw_query: string;
  filter_json: JsonObject;
  mode: string;
  top_k: number;
  used_agent: boolean;
  optimized_query_text: string | null;
  keyword_terms_json: string[];
  entity_hints_json: string[];
  time_hints_json: JsonObject;
  result_summary_json: JsonObject;
  query_trace_json: JsonObject;
  result_count: number | null;
  created_at: ISODateTime;
};

export type AnswerRequest = SearchRequest & { session_id?: UUID };

export type GenerationInfo = {
  response_mode?: 'knowledge' | 'conversation';
  conversation_intent?: string | null;
  history_used?: boolean;
  status: 'generated' | 'fallback' | 'no_evidence' | 'cancelled' | 'error';
  model: string | null;
  reason: string | null;
  latency_ms: number;
  total_latency_ms: number;
  evidence_count: number;
  context_chars: number;
  context_chunk_ids: UUID[];
  retrieval_query: string | null;
  rewrite_status: string;
  reranking?: Record<string, unknown>;
  graph_retrieval?: Record<string, unknown>;
};

export type ChatSession = {
  id: UUID; title: string; created_at: ISODateTime; updated_at: ISODateTime;
};

export type ChatTurn = {
  id: UUID; session_id: UUID; query: string; answer: string;
  status: 'pending' | 'completed' | 'cancelled' | 'error';
  supporting_evidence: EvidenceObject[];
  generation: GenerationInfo | null;
  created_at: ISODateTime;
};

export type ChatSessionDetail = { session: ChatSession; turns: ChatTurn[] };

export type ImageEvidence = {
  asset_id: string;
  source_guid: string;
  url: string;
  source_url: string;
  guide_url: string;
  step_order: number | null;
  step_title: string | null;
  caption: string;
  width: number;
  height: number;
  observation?: string | null;
  ocr_text?: string[];
  description_generated?: boolean;
  citation_index?: number | null;
};

export type EvidenceObject = {
  chunk_id: UUID;
  content_item_id: UUID;
  raw_page_id: UUID;
  source_site_id: UUID;
  title: string | null;
  snippet: string;
  canonical_url: string;
  source_site_name: string;
  author_name: string | null;
  published_at: ISODateTime | null;
  item_type: string;
  score: number;
  vector_score: number | null;
  keyword_score: number | null;
  rerank_score?: number | null;
  matched_by: 'vector' | 'keyword' | 'hybrid' | 'graph';
  graph_evidence?: Array<{
    id: UUID; relation_id: UUID; subject: string; predicate: string; object: string;
    quote: string; assertion: 'asserted' | 'uncertain' | 'negated';
    qualifiers: Record<string, string>; video_url: string;
  }>;
  forum_graph_evidence?: Array<{
    id: string; fact_id: string; source_id: string; content_item_id: UUID;
    post_id: number; post_number: number; author: string; post_url: string; quote: string;
    case_id: string | null; claim_id: string | null;
    role: 'claim' | 'context' | 'feedback'; act: string;
    assertion: 'asserted' | 'uncertain' | 'negated';
    subject: string; predicate: string; object: string | null; value: string | null;
    qualifiers: Record<string, unknown>; outcome: string | null;
    combined_operations: boolean; accepted_answer: boolean;
  }>;
  thread_summary: string | null;
  video_url: string | null;
  description_text: string | null;
  images?: ImageEvidence[];
};

export type SearchResponse = {
  query: SearchQueryRead;
  evidence: EvidenceObject[];
};

export type AnswerResponse = {
  query: SearchQueryRead;
  answer: string;
  supporting_evidence: EvidenceObject[];
  images?: ImageEvidence[];
  generation?: GenerationInfo;
  session_id?: UUID | null;
  turn_id?: UUID | null;
};

export type AnswerStreamEvent =
  | { event: 'status'; data: { stage: 'retrieving' | 'graph_retrieving' | 'reranking' | 'generating' } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'reset'; data: { text: string; generation: GenerationInfo } }
  | { event: 'evidence'; data: { query_id: UUID; turn_id: UUID | null; supporting_evidence: EvidenceObject[] } }
  | { event: 'done'; data: AnswerResponse };

export type DatabaseTableCount = {
  table_name: string;
  count: number;
};

export type ChunkVectorStatus = {
  embed_status: string;
  vector_backend: string | null;
  count: number;
};

export type DatabaseRunSummary = {
  id: UUID;
  status: string;
  created_at: ISODateTime;
  parsed_count: number;
  chunked_count: number;
  embedded_count: number;
  error_count: number;
};

export type DatabaseSearchSummary = {
  id: UUID;
  raw_query: string;
  mode: string;
  result_count: number | null;
  created_at: ISODateTime;
};

export type PostgresOverview = {
  status: 'ok';
  database_name: string;
  server_version: string;
  checked_at: ISODateTime;
  table_counts: DatabaseTableCount[];
  latest_run: DatabaseRunSummary | null;
  latest_search: DatabaseSearchSummary | null;
  chunk_vector_status: ChunkVectorStatus[];
};

export type QdrantOverview = {
  status: 'ok' | 'unavailable' | 'not_applicable';
  collection: string;
  points_count: number | null;
  vector_size: number | null;
  distance: string | null;
  error: string | null;
};

export type DatabaseReconciliation = {
  postgres_qdrant_chunk_count: number;
  qdrant_points_count: number | null;
  status: 'matched' | 'mismatch' | 'unknown' | 'not_applicable';
};

export type DatabaseOverview = {
  postgres: PostgresOverview;
  qdrant: QdrantOverview;
  reconciliation: DatabaseReconciliation;
};

export type DatabaseTarget = {
  id: string;
  label: string;
  database_name: string;
  collection: string | null;
};

export type DocumentModel = { slug: string; name: string; manufacturer: string; documents?: number };
export type DocumentSummary = {
  id: UUID;
  title: string;
  document_type: string;
  official_version: string | null;
  published_at: string | null;
  active_processing_id: UUID | null;
  processing_id: UUID | null;
  status: string | null;
  created_at: string | null;
  models: DocumentModel[];
};
export type DocumentProcessing = {
  id: UUID;
  status: string;
  parser_version: string;
  chunker_version: string;
  language_policy: string;
  created_at: string;
  indexed_at: string | null;
  is_active?: boolean;
  metadata_json?: JsonObject;
};
export type ProcessedDocumentDetail = {
  document: {
    id: UUID; title: string; document_type: string; official_version: string | null;
    source_url: string; source_asset_id: UUID; active_processing_id: UUID | null;
    published_at: string | null; metadata_json: JsonObject;
  };
  models: DocumentModel[];
  processing: DocumentProcessing;
  processings: DocumentProcessing[];
  stats: { pages: number; chinese_pages: number; elements: number; chunks: number;
    indexed_chunks: number; tables: number; figures: number; quarantined_figures: number };
};
export type DocumentRecord = {
  id: UUID;
  source_page_no?: number;
  included?: boolean;
  language_state?: string;
  inclusion_reason?: string;
  render_asset_id?: UUID | null;
  element_type?: string;
  section_path?: string;
  text?: string;
  table_json?: { rows?: unknown[][]; [key: string]: unknown } | null;
  asset_id?: UUID | null;
  metadata_json: JsonObject;
  regions?: { source_page_no: number; bbox: number[]; page_id: UUID }[];
  chunk_index?: number;
  chunk_type?: string;
  display_text?: string;
  embed_text?: string;
  embed_status?: string;
};

export type DatabaseTableMeta = {
  table_name: string;
  label: string;
  description: string;
  default_sort: string;
  preview_columns: string[];
  searchable_columns: string[];
};

export type DatabaseTableList = {
  items: DatabaseTableMeta[];
  total: number;
};

export type DatabaseJsonValue = JsonObject | unknown[] | string | number | boolean | null;

export type DatabaseTableRow = {
  id: UUID;
  table_name: string;
  preview: Record<string, DatabaseJsonValue>;
  detail: Record<string, DatabaseJsonValue>;
  related: Record<string, DatabaseJsonValue>;
};

export type DatabaseTableRowsPage = {
  items: DatabaseTableRow[];
  total: number;
  limit: number;
  offset: number;
};

export type LiteratureRunCreate = {
  query: string;
  year_from: number;
  direction_count: number;
  candidates_per_direction: number;
  top_n_per_direction: number;
  include_fulltext: boolean;
};

export type LiteratureRun = {
  id: UUID;
  query: string;
  status: string;
  current_stage: string;
  progress_current: number;
  progress_total: number;
  progress_message: string | null;
  options_json: JsonObject;
  directions_json: JsonObject[];
  raw_search_results_json: JsonObject;
  picks_json: JsonObject[];
  analyses_json: JsonObject[];
  final_report_markdown: string | null;
  error_message: string | null;
  started_at: ISODateTime | null;
  finished_at: ISODateTime | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type LiteratureRunEvent = {
  id: UUID;
  literature_run_id: UUID;
  stage: string;
  level: string;
  event_type: string;
  message: string;
  counters_json: JsonObject;
  trace_json: JsonObject;
  created_at: ISODateTime;
};

export type LiteratureArtifact = {
  id: UUID;
  literature_run_id: UUID;
  paper_id: UUID | null;
  artifact_type: string;
  mime_type: string | null;
  byte_size: number | null;
  sha256: string | null;
  source_url: string | null;
  created_at: ISODateTime;
};

export type LiteraturePaper = {
  id: UUID;
  ieee_article_number: string | null;
  doi: string | null;
  title: string;
  authors_json: JsonObject[];
  abstract: string | null;
  publication_title: string | null;
  publication_year: number | null;
  citation_count: number;
  access_type: string | null;
  document_url: string | null;
  pdf_url: string | null;
  raw_metadata_json: JsonObject;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type LiteratureEvidence = {
  id: UUID;
  literature_run_paper_id: UUID;
  matched_term: string;
  match_level: string;
  evidence_text: string;
  evidence_source: string;
  page_number: number | null;
  section_name: string | null;
  char_start: number | null;
  char_end: number | null;
  verified: boolean;
  created_at: ISODateTime;
};

export type LiteratureRunPaper = {
  id: UUID;
  literature_run_id: UUID;
  paper_id: UUID;
  direction_id: string;
  direction_title: string | null;
  search_query: string;
  candidate_rank: number | null;
  selected_rank: number | null;
  score: number | null;
  score_detail_json: JsonObject;
  selected: boolean;
  analysis_status: string;
  abstract_zh: string | null;
  match_how: string | null;
  match_use: string | null;
  conclusion: string | null;
  analysis_json: JsonObject;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type LiteratureResultItem = {
  selection: LiteratureRunPaper;
  paper: LiteraturePaper;
  evidence: LiteratureEvidence[];
  artifacts: LiteratureArtifact[];
};

export type LiteratureRunResults = {
  run: LiteratureRun;
  items: LiteratureResultItem[];
  run_artifacts: LiteratureArtifact[];
};

export type SupplierRelation = {
  id: UUID;
  supplier_name: string;
  supply_content: string | null;
  buyer_name: string | null;
  credibility: string;
  seen_count: number;
  source_urls: string[];
  drone_models: string[];
  evidence_years: number[];
  evidence_items: {
    url: string;
    models?: string[];
    evidence_years?: number[];
    quote?: string;
    relation_type?: string;
  }[];
  verify_status: string;
  latest_verification_confidence: string | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type SupplierVerification = {
  id: UUID;
  relation_id: UUID;
  supplier_name: string;
  verdict: string;
  confidence: string | null;
  supply_content: string | null;
  evidence_md: string | null;
  evidence_urls: string[];
  orig_source_urls: string[];
  verify_time: ISODateTime | null;
  drone_models: string[];
  evidence_years: number[];
  execution_status: string;
  created_at: ISODateTime;
  updated_at: ISODateTime;
};

export type SupplierOverview = {
  total_suppliers: number;
  confirmed_relations: number;
  verified: number;
  unverified: number;
  verify_failed: number;
};

export type SupplierBrand = {
  buyer_name: string;
  total_suppliers: number;
};
export type VideoGraphNode = {
  id: string; label: string; kind: 'entity' | 'video' | 'fact';
  entity_type: string | null; content_item_id: UUID | null;
};

export type VideoGraphEdge = {
  id: string; source: string; target: string; predicate: string;
  kind: 'relation' | 'mention'; evidence_count: number;
  assertions: Record<string, number>; qualifiers: Record<string, string>;
};

export type VideoGraphData = {
  nodes: VideoGraphNode[]; edges: VideoGraphEdge[]; truncated: boolean;
};

export type VideoGraphOverview = {
  videos: number; active_videos: number; entities: number; relations: number;
  evidence: number; builds: Record<string, number>;
  partial_videos?: number;
  chunk_coverage?: {
    videos: number; total_chunks: number; passed_chunks: number;
    skipped_chunks: number; pending_chunks: number;
  };
};

export type ForumGraphEvidence = {
  id: string; fact_id: string; content_item_id: UUID; title: string;
  quote: string; post_url: string; post_id: number; post_number: number; author: string;
  role: string; act: string; assertion: 'asserted' | 'uncertain' | 'negated';
  qualifiers: Record<string, unknown>; accepted_answer: boolean;
  evaluations: Array<{ outcome: string; case_anchor_post_id: number; post_id: number }>;
};

export type DocumentGraphEvidenceImage = {
  region_id: string;
  bbox: number[];
  asset_id: string;
  sha256: string;
  url: string;
};

export type DocumentGraphEvidence = {
  id: string;
  fact_id: string;
  source_id: string;
  case_id: string;
  section_path: string;
  title: string;
  model: string;
  manual_version: string;
  source_url: string;
  predicate: string;
  attribute: string | null;
  value: string | null;
  assertion: 'asserted' | 'uncertain' | 'negated';
  qualifiers: Record<string, unknown>;
  led_pattern: string[] | null;
  operating_state: string | null;
  page: number;
  quote: string;
  visual_label: string | null;
  images: DocumentGraphEvidenceImage[];
};

export type VideoGraphEvidence = {
  id: UUID; relation_id: UUID; content_item_id: UUID; chunk_id: UUID | null;
  title: string | null; video_url: string; quote: string;
  start_seconds: number | null; end_seconds: number | null;
  assertion: 'asserted' | 'uncertain' | 'negated'; confidence: number;
  caption_source: string | null; extractor_version: string;
  qualifiers?: Record<string, string>;
};

export type VideoGraphStatus = {
  content_item_id: UUID; withdrawn: boolean; status: string;
  active_build_id: UUID | null; source_changed: boolean;
  assessment: { relevant: boolean; reason: string } | null;
  attempts: number; error: string | null; transcript_chunks: number; summary_only: boolean;
  coverage?: {
    applicable: boolean; total_chunks: number; passed_chunks: number;
    skipped_chunks: number; pending_chunks: number; coverage_ratio: number | null; complete: boolean;
  } | null;
  skipped_chunks?: Array<{ chunk_id: UUID; chunk_index: number; code: string; message: string }>;
  projection_activated?: boolean;
  retained_active_build_id?: UUID | null;
};
