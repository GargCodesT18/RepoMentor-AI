import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import type { SourceAddress } from '../contracts';
import { Failure, Loading } from './ui';

function sourceRange(address: SourceAddress, page: number) {
  const anchor = Math.max(1, (address.line ?? 1) - 5);
  const anchorEnd = Math.min(anchor + 119, Math.max(anchor + 49, address.end ?? anchor));
  if (page === 0) return [anchor, anchorEnd];
  const start = page < 0 ? anchor + 50 * page : anchorEnd + 1 + 50 * (page - 1);
  return [Math.max(1, start), start + 49];
}

export function SourceDialog({id, address, onClose}: {id: string; address: SourceAddress; onClose: () => void}) {
  const [page, setPage] = useState(0);
  const [start, end] = sourceRange(address, page);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (!dialog.current?.open) dialog.current?.showModal(); }, []);
  const query = useQuery({
    queryKey: ['source', id, address.path, address.cell, start, end],
    queryFn: ({signal}) => api.source(id, address, start, end, signal),
    retry: false, placeholderData: keepPreviousData,
  });
  const content = query.data;
  return <dialog className="source-dialog" ref={dialog} onClose={onClose} aria-labelledby="source-title">
    <header><div><p className="eyebrow">Snapshot source</p><h2 id="source-title">{address.path}</h2>
      {address.cell && <p className="muted">Notebook cell {address.cell}</p>}</div>
      <button type="button" className="icon-button" onClick={() => dialog.current?.close()} aria-label="Close source" autoFocus><X size={20}/></button></header>
    {query.isPending && <Loading label="Loading source"/>}<Failure error={query.error}/>
    {query.isError && <div className="source-retry"><button className="button outline button-small" onClick={() => void query.refetch()}>Retry source request</button></div>}
    {content && <>
      <div key={content.start} className="code-view" tabIndex={0} aria-label="Source code" aria-busy={query.isPlaceholderData}>
        {content.lines.map((line, index) => {
          const number = index + content.start;
          return <div key={number} className={number >= (address.line ?? 0) && number <= (address.end ?? address.line ?? 0) ? 'marked-line' : ''}><span>{number}</span><code>{line || ' '}</code></div>;
        })}
      </div>
      <footer>
        <div className="row">
          <Link className="text-button" onClick={onClose} to={`/work/${id}/architecture?${new URLSearchParams({file:address.path})}`}>View in graph</Link>
          <Link className="text-button" onClick={onClose} to={`/work/${id}/assistant?${new URLSearchParams({file:address.path})}`}>Ask about file</Link>
        </div>
        <span className="muted" role="status">{query.isPlaceholderData ? 'Loading source lines…' : content.total ? `Lines ${content.start}–${content.end} of ${content.total}` : 'Empty file'}</span><div className="row">
        <button className="icon-button" aria-label="Previous source lines" aria-disabled={query.isPlaceholderData || content.start <= 1} onClick={() => {if (!query.isPlaceholderData && content.start > 1) setPage(page - 1);}}><ChevronLeft size={18}/></button>
        <button className="icon-button" aria-label="Next source lines" aria-disabled={query.isPlaceholderData || content.end >= content.total} onClick={() => {if (!query.isPlaceholderData && content.end < content.total) setPage(page + 1);}}><ChevronRight size={18}/></button>
      </div></footer>
    </>}
  </dialog>;
}
