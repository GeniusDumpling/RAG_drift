import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL } from '../src/api/client';
import { VideoGraphPage } from '../src/pages/VideoGraphPage';
import type { VideoGraphData, VideoGraphEdge } from '../src/api/types';

vi.mock('../src/components/video-graph/InteractiveGraphCanvas', () => ({
  InteractiveGraphCanvas: ({ graph, onEdge }: { graph: VideoGraphData; onEdge: (edge: VideoGraphEdge) => void }) => (
    <div>
      {graph.nodes.map((n) => <span key={n.id}>{n.label}</span>)}
      {graph.edges.map((e) => <button key={e.id} onClick={() => onEdge(e)}>选择文档事实</button>)}
    </div>
  ),
}));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); localStorage.clear(); });

function mockApi(empty = false) {
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    calls.push(url.pathname);
    let data: unknown;
    if (url.pathname === '/document-graph/overview') {
      data = {
        manuals: empty ? 0 : 1,
        active_manuals: empty ? 0 : 1,
        unavailable_manuals: 0,
        entities: empty ? 0 : 2,
        facts: empty ? 0 : 1,
        evidence: empty ? 0 : 1,
        builds: {},
      };
    } else if (url.pathname === '/document-graph/graph') {
      expect(url.searchParams.get('min_component_size')).toBe('0');
      data = {
        nodes: empty ? [] : [
          { id: 'drone', label: 'DJI Air 2S', kind: 'entity', entity_type: 'product', content_item_id: null },
          { id: 'fact:f1', label: '起飞重量: 595 g', kind: 'fact', entity_type: 'attribute', content_item_id: null },
        ],
        edges: empty ? [] : [
          { id: 'f1', source: 'drone', target: 'fact:f1', predicate: 'has_parameter', kind: 'relation',
            evidence_count: 1, assertions: { asserted: 1 }, qualifiers: {} },
        ],
        truncated: false,
      };
    } else if (url.pathname === '/document-graph/facts/f1/evidence') {
      data = {
        items: [{
          id: 'ev1',
          fact_id: 'f1',
          source_id: 'a'.repeat(64),
          case_id: 'DJI-parts-p9',
          section_path: '产品概述 / 部件名称',
          title: 'DJI Air 2S 用户手册',
          model: 'DJI Air 2S',
          manual_version: '1.0',
          source_url: 'https://dl.djicdn.com/manual.pdf',
          predicate: 'contains',
          attribute: null,
          value: null,
          assertion: 'asserted',
          qualifiers: {},
          led_pattern: null,
          operating_state: null,
          page: 9,
          quote: '5. 一体式云台相机',
          visual_label: '5',
          images: [{
            region_id: 'r0',
            bbox: [10, 20, 300, 400],
            asset_id: 'b'.repeat(64),
            sha256: 'b'.repeat(64),
            url: `/document-graph/assets/${'a'.repeat(64)}/${'b'.repeat(64)}`,
          }],
        }],
        total: 1,
        offset: 0,
        limit: 20,
      };
    } else {
      return Promise.reject(new Error(`Unexpected ${url}`));
    }
    return Promise.resolve(new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  }));
  return calls;
}

describe('document graph page', () => {
  it('uses document-graph endpoints and renders page citations and crop images', async () => {
    const calls = mockApi();
    render(<VideoGraphPage source="document" onOpenContent={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: '选择文档事实' }));
    expect(await screen.findByText(/PDF 第 9 页 · 产品概述 \/ 部件名称/)).toBeInTheDocument();
    expect(screen.getByText(/图示编号：#5/)).toBeInTheDocument();
    expect(screen.getByText(/5\. 一体式云台相机/)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /第 9 页图示 r0/ })).toHaveAttribute(
      'src',
      `${API_BASE_URL.replace(/\/+$/, '')}/document-graph/assets/${'a'.repeat(64)}/${'b'.repeat(64)}`,
    );
    expect(screen.getByRole('link', { name: '查看官方手册原文' })).toHaveAttribute('href', 'https://dl.djicdn.com/manual.pdf');
    expect(calls.every((path) => path.startsWith('/document-graph/'))).toBe(true);
  });

  it('shows an explicit empty state before building documents', async () => {
    mockApi(true);
    render(<VideoGraphPage source="document" onOpenContent={() => undefined} />);
    expect(await screen.findByText(/文档图谱尚无可展示数据/)).toBeInTheDocument();
  });
});
