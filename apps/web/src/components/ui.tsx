import { AlertCircle, ArrowRight, Box, FileCode2, LoaderCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { Evidence, SourceAddress, Trace } from '../contracts';

export function Brand() {
  return <Link to="/" className="brand" aria-label="RepoMentor AI home"><span className="brand-mark"><Box size={18}/></span><strong>RepoMentor<span> AI</span></strong></Link>;
}
export function Failure({error}: {error: Error | null}) {
  return error ? <p role="alert" className="notice error"><AlertCircle size={17}/>{error.message}</p> : null;
}
export function Loading({label = 'Loading repository data'}: {label?: string}) {
  return <div role="status" className="notice"><LoaderCircle className="spin" size={17}/>{label}</div>;
}
export function Empty({children}: {children: ReactNode}) {
  return <p className="empty">{children}</p>;
}
export function EvidenceLink({item, onOpen}: {item: Evidence; onOpen: (address: SourceAddress) => void}) {
  if (item.readable === false) return <span className="citation" title="Source content is unavailable for this inventoried path"><FileCode2 size={14}/>{item.path} · metadata only</span>;
  return <button className="citation" type="button" onClick={() => onOpen({
    path: item.path, line: item.start_line ?? undefined, end: item.end_line ?? undefined, cell: item.cell ?? undefined,
  })}>
    <FileCode2 size={14}/><span>{item.path}{item.cell ? ` · cell ${item.cell}` : ''}{item.start_line ? `:${item.start_line}` : ''}</span>
  </button>;
}
export function TracePath({path, onOpen}: {path: Trace; onOpen: (address: SourceAddress) => void}) {
  if (!path.steps.length) return null;
  return <ol className="trace">{path.steps.map((step, index) => <li key={`${step.target}-${index}`}>
    <ArrowRight size={13}/><span>{step.relation === 'file_scope' ? 'Inferred file scope' : step.relation}</span>
    <code>{step.target}</code>
    {step.evidence.slice(0, 2).map(item => <EvidenceLink key={item.id} item={item} onOpen={onOpen}/>)}
  </li>)}</ol>;
}
export function PageHeading({label, title, children, action}: {label: string; title: string; children: ReactNode; action?: ReactNode}) {
  return <header className="page-heading"><div><p className="eyebrow">{label}</p><h1>{title}</h1><p>{children}</p></div>{action}</header>;
}
export function Limitations({items}: {items: string[]}) {
  return items.length ? <details className="limitations"><summary>Analysis limitations</summary><ul>{items.map(item => <li key={item}>{item}</li>)}</ul></details> : null;
}
