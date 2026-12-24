import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ChevronRight, FileCode2, Folder, Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { Empty, Failure, Loading, PageHeading } from '../components/ui';
import type { ReadingPoint } from '../contracts';
import { useWorkspace } from './context';

function useGuide() {
  const {id, metadata} = useWorkspace();
  return useQuery({
    queryKey:['guide', id, metadata.snapshot.snapshot_id],
    queryFn:async () => {
      const guide = await api.guide(id);
      if (guide.snapshot_id !== metadata.snapshot.snapshot_id) {
        throw new Error('The source inventory has changed. Reload this snapshot.');
      }
      return guide;
    },
    staleTime: Infinity,
  });
}

function Points({title, items}: {title:string; items:ReadingPoint[]}) {
  const {openSource} = useWorkspace();
  return <div>
    <h3>{title}</h3>
    {items.length ? <ol>
      {items.map(({path,line,reason}) => <li key={path+':'+line}>
        <button className="citation" onClick={() => openSource({path,line})}>{path}:{line}</button>
        <p className="muted">{reason}</p>
      </li>)}
    </ol> : <Empty>No candidates detected.</Empty>}
  </div>;
}

export function ReadingGuide() {
  const {data, isPending, error} = useGuide();
  if (isPending) return <Loading label="Mapping the repository"/>;
  if (!data) return <Failure error={error}/>;
  return <section className="panel section-panel guide">
    <div className="panel-heading"><h2>Repository guide</h2><Link to="files">Browse source <ArrowRight size={14}/></Link></div>
    <p>{data.summary}</p>
    {!!data.technologies.length && <div className="row">{data.technologies.map(name => <span className="pill" key={name}>{name}</span>)}</div>}
    <div className="two-columns">
      <Points title="Likely entry points" items={data.entries}/>
      <Points title="Suggested reading order" items={data.reading_order}/>
    </div>
  </section>;
}

function listDirectory(paths:string[], directory:string, query:string) {
  const folders = new Map<string,number>();
  const files:string[] = [];
  const search = query.toLowerCase().trim();
  for (const path of paths) {
    if (!path.startsWith(directory)) continue;
    const relative = path.slice(directory.length);
    const slash = relative.indexOf('/');
    if (!search && slash >= 0) {
      const folder = relative.slice(0,slash+1);
      folders.set(folder, (folders.get(folder) ?? 0) + 1);
    } else if (relative.toLowerCase().includes(search)) {
      files.push(relative);
    }
  }
  return [...Array.from(folders.keys()).sort().map(name => ({name,count:folders.get(name)})),
    ...files.sort().map(name => ({name,count:undefined}))];
}

export function Files() {
  const {metadata,openSource} = useWorkspace();
  const {data,isPending,error} = useGuide();
  const [params,setParams] = useSearchParams();
  const directory = params.get('dir') ?? '';
  const parts = directory.split('/').filter(Boolean);
  const [query,setQuery] = useState('');
  const [limit,setLimit] = useState(100);
  const rows = useMemo(() => listDirectory(data?.files ?? [],directory,query), [data,directory,query]);
  const browse = (dir:string) => {
    setParams(dir ? {dir} : {});
    setQuery('');
    setLimit(100);
  };
  return <>
    <PageHeading label="Explore" title="Source files">Browse readable snapshot files. Search includes subfolders of the current directory.</PageHeading>
    <section className="panel section-panel explorer">
      <nav className="row" aria-label="Directory path">
        <button className="text-button" onClick={() => browse('')}>{metadata.name}</button>
        {parts.map((part,index) => <button className="text-button" key={index} onClick={() => browse(parts.slice(0,index+1).join('/')+'/')}>
          <ChevronRight size={15}/>{part}
        </button>)}
      </nav>
      <div className="input-icon"><Search size={16}/><input aria-label="Find source files" type="search" placeholder="Filter paths in this folder" value={query} onChange={event => {setQuery(event.target.value); setLimit(100);}}/></div>
      {isPending && <Loading/>}<Failure error={error}/>
      {data && !rows.length && <Empty>{query ? 'No paths match this search.' : 'No readable files in this folder.'}</Empty>}
      {!!rows.length && <p className="muted" role="status">{Math.min(limit,rows.length)} of {rows.length} items</p>}
      {rows.slice(0,limit).map(({name,count}) => <button key={name} className="file-row"
        onClick={() => count ? browse(directory+name) : openSource({path:directory+name})}>
        {count ? <Folder size={17}/> : <FileCode2 size={17}/>}
        <code>{name}</code>{count ? <span>{count} {count===1?'file':'files'}</span> : <ChevronRight size={15}/>}
      </button>)}
      {limit < rows.length && <button className="button outline button-small" onClick={() => setLimit(limit+100)}>Show more</button>}
    </section>
  </>;
}
