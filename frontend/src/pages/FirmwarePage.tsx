import { Fragment, useEffect, useMemo, useState } from 'react';
import { ChevronRight, FileCode2, Folder, FolderUp } from 'lucide-react';
import { browseFirmware, type FirmwareContent } from '../api/client';
import { formatErrorMessage } from '../utils/errors';
import './FirmwarePage.css';

const PAGE_SIZE = 1000;

function Source({ source }: { source: string }) {
  const [page, setPage] = useState(0);
  const [copy, setCopy] = useState('复制源码');
  const lines = useMemo(() => source ? source.replace(/\n$/, '').split('\n') : [], [source]);
  const start = page * PAGE_SIZE;

  async function copySource() {
    try {
      await navigator.clipboard.writeText(source);
      setCopy('已复制');
    } catch {
      setCopy('复制失败，请手动复制');
    }
  }

  return <>
    <div className="fw-bar">
      <span>{lines.length} 行</span>
      {lines.length > PAGE_SIZE && <>
        <button disabled={!page} onClick={() => setPage(page - 1)}>上一页</button>
        {page + 1} / {Math.ceil(lines.length / PAGE_SIZE)}
        <button disabled={start + PAGE_SIZE >= lines.length} onClick={() => setPage(page + 1)}>下一页</button>
      </>}
      <button onClick={copySource}>{copy}</button>
    </div>
    <div className="fw-source" key={page} tabIndex={0}>
      {lines.slice(start, start + PAGE_SIZE).map((line, i) =>
        <div key={i}><span aria-hidden="true">{start + i + 1}</span>{line}</div>)}
    </div>
  </>;
}

export default function FirmwarePage() {
  const [path, setPath] = useState('');
  const [content, setContent] = useState<FirmwareContent>();
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const parts = path ? path.split('/') : [];

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setContent(undefined);
    setError('');
    browseFirmware(path, signal).then(result => {
      if (!signal.aborted) setContent(result);
    }).catch(reason => {
      if (!signal.aborted) setError(formatErrorMessage('无法加载飞控代码', reason));
    });
    return () => controller.abort();
  }, [path, reload]);

  return <section className="fw" aria-label="飞控代码">
    <header className="page-title"><div>
      <p className="eyebrow">FIRMWARE</p>
      <h1>飞控代码</h1>
    </div></header>
    <nav aria-label="源码路径">
      <button onClick={() => setPath('')}>全部项目</button>
      {parts.map((part, i) => <Fragment key={i}>
        <ChevronRight size={15} />
        {i === parts.length - 1 ? <strong>{part}</strong> :
          <button onClick={() => setPath(parts.slice(0, i + 1).join('/'))}>{part}</button>}
      </Fragment>)}
    </nav>
    <div className="fw-panel">
      {error ? <div role="alert" className="fw-bar">{error}
        <button onClick={() => setReload(reload + 1)}>重试</button>
      </div> : !content ? <div className="fw-bar" role="status">正在加载…</div> :
        'source' in content ? <Source key={path} source={content.source} /> : <>
          <div className="fw-bar"><strong>{path ? '名称' : '飞控项目'}</strong>
            <span>共 {content.entries.length} 项</span>
          </div>
          {path && <button className="fw-row" onClick={() => setPath(parts.slice(0, -1).join('/'))}>
            <FolderUp size={18} />上级目录
          </button>}
          {content.entries.map(({ name, size }) =>
            <button className="fw-row" key={name} onClick={() => setPath([...parts, name].join('/'))}>
              {size === null ? <Folder size={18} fill="currentColor" /> : <FileCode2 size={18} />}
              {name}
              <small>{size === null ? '目录' : size < 1024 ? size + ' B' : (size / 1024).toFixed(1) + ' KB'}</small>
            </button>)}
        </>}
    </div>
  </section>;
}
