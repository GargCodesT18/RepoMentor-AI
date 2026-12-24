import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, ArrowUpRight, Braces, Clock3, FileBarChart2, FolderTree, GitBranch, Github, LayoutDashboard, MessageSquareText, Network, Plus, ScanSearch } from 'lucide-react';
import { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api';
import { SourceDialog } from '../components/SourceDialog';
import { Brand, Failure, Limitations, Loading } from '../components/ui';
import type { Job, SourceAddress } from '../contracts';

const sections = [
  {label:'Understand', items:[
  {path:'', label:'Overview', icon:LayoutDashboard},
  {path:'reports', label:'Evolution & reports', icon:FileBarChart2},
  ]},
  {label:'Explore', items:[
  {path:'files', label:'Source files', icon:FolderTree},
  {path:'architecture', label:'Architecture', icon:Network},
  ]},
  {label:'Investigate', items:[
  {path:'impact', label:'Change impact', icon:GitBranch},
  {path:'investigate', label:'Investigation', icon:ScanSearch},
  ]},
  {label:'Explain', items:[
  {path:'assistant', label:'Assistant', icon:MessageSquareText},
  ]},
];

const stages: Record<string,string> = {
  waiting:'Waiting for an analysis worker', connecting:'Fetching the public GitHub repository',
  retrying:'Fetching a smaller Git history', archive:'Reading a bounded GitHub archive', tree:'Fetching Git tree metadata',
  mapping:'Mapping inventory, imports, and calls', measuring:'Measuring risk and Git evolution',
  indexing:'Preparing source evidence', ready:'Snapshot ready', cancelling:'Stopping the worker',
  failed:'Analysis stopped', cancelled:'Analysis cancelled', interrupted:'Analysis interrupted',
};
const active = (job?: Job) => job?.status === 'queued' || job?.status === 'running';

function JobScreen({job}: {job: Job}) {
  const queryClient = useQueryClient();
  const cancel = useMutation({mutationFn:() => api.cancel(job.id), onSuccess:next => {
    queryClient.setQueryData(['job',job.id],next);
    void queryClient.invalidateQueries({queryKey:['jobs']});
  }});
  return <div className="job-page"><header><Brand/></header><main id="main" tabIndex={-1} className="job-card panel">
    <span className="feature-icon">{active(job) ? <Clock3 size={23}/> : <Braces size={23}/>}</span>
    <p className="eyebrow">{job.status === 'queued' ? 'Queued' : active(job) ? 'Analysis running' : job.status}</p>
    <h1>{stages[job.stage] ?? 'Repository analysis'}</h1>
    <p className="muted job-url"><Github size={16}/> {job.url.replace('https://github.com/','')}</p>
    <div className="job-progress"><progress aria-label="Analysis progress" max={100} value={job.progress}/><strong>{job.progress}%</strong></div>
    {job.error && <p role="alert" className="notice error">{job.error}</p>}
    <Failure error={cancel.error}/>
    <div className="row">
      <Link to="/" className="button outline"><ArrowLeft size={15}/> Back to repositories</Link>
      {active(job) && <button className="button outline" type="button" disabled={cancel.isPending || job.cancel_requested} onClick={() => cancel.mutate()}>Cancel analysis</button>}
    </div>
  </main></div>;
}

function WorkspacePage({id}: {id: string}) {
  const [source, setSource] = useState<SourceAddress>();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const reanalyze = useMutation({
    mutationFn:({url, revision}: {url:string; revision:string | null}) => api.submit(url,revision ?? undefined),
    onSuccess:next => {
      queryClient.setQueryData(['job',next.id],next);
      void queryClient.invalidateQueries({queryKey:['jobs']});
      navigate(`/work/${next.id}`);
    },
  });
  const job = useQuery({
    queryKey:['job',id], queryFn:() => api.job(id), retry:false,
    refetchInterval:query => active(query.state.data) ? 1500 : false,
  });
  const metadata = useQuery({queryKey:['metadata',id], queryFn:() => api.metadata(id), enabled:job.data?.status === 'completed'});
  if (job.isPending) return <div className="job-page"><Brand/><main id="main" tabIndex={-1}><Loading label="Loading analysis"/></main></div>;
  if (job.isError || !job.data) return <div className="job-page"><Brand/><main id="main" tabIndex={-1}><Failure error={job.error}/><Link to="/" className="button outline">Back to repositories</Link></main></div>;
  if (job.data.status !== 'completed') return <JobScreen job={job.data}/>;
  if (metadata.isError || !metadata.data) return <div className="job-page"><Brand/><main id="main" tabIndex={-1}>{metadata.isPending && <Loading/>}<Failure error={metadata.error}/></main></div>;
  const repo = metadata.data;
  return <div className="workbench">
    <aside className="sidebar">
      <div className="sidebar-heading"><Brand/><Link to="/" className="button outline button-small sidebar-new"><Plus size={15}/> New analysis</Link></div>
      <div className="sidebar-repo"><span className="repo-tile"><Github size={17}/></span><div><small>{repo.owner}</small><strong title={repo.name}>{repo.name}</strong></div></div>
      <nav aria-label="Repository workspace">{sections.map(group =>
        <div className="nav-group" key={group.label}>
          <p className="sidebar-label">{group.label}</p>
          {group.items.map(({path,label,icon:Icon}) =>
            <NavLink end={!path} key={path} to={path ? `/work/${id}/${path}` : `/work/${id}`}><Icon size={17}/><span>{label}</span></NavLink>)}
        </div>)}</nav>
      <Link to="/" className="sidebar-bottom"><Plus size={17}/> Analyze another repo</Link>
    </aside>
    <div className="work-area">
      <header className="workspace-bar"><div className="breadcrumb"><Github size={16}/><span>{repo.owner}</span><span>/</span><strong>{repo.name}</strong></div>
        <div className="row"><span className="status ready"><i/>{!repo.analysis_current ? 'Saved snapshot' : job.data.cached ? 'Cached snapshot' : 'Snapshot ready'}</span><a className="icon-button" href={repo.url} target="_blank" rel="noreferrer" aria-label="Open on GitHub"><ArrowUpRight size={18}/></a></div>
      </header>
      <main id="main" tabIndex={-1} className="workspace-content">
        {!repo.analysis_current && <section className="notice" aria-label="Saved analysis">
          <p>This report was created with an older analyzer. Reanalyze to see current graph coverage.</p>
          <button className="button outline button-small" disabled={reanalyze.isPending}
            onClick={() => reanalyze.mutate({url:repo.url,revision:repo.snapshot.revision})}>Reanalyze this revision</button>
          <Failure error={reanalyze.error}/>
        </section>}
        {!!repo.limitations?.length && <section className="notice" aria-label="Snapshot coverage"><strong>Partial snapshot coverage</strong><Limitations items={repo.limitations}/></section>}
        <Outlet context={{id, metadata:repo, openSource:setSource}}/>
      </main>
    </div>
    {source && <SourceDialog key={JSON.stringify(source)} id={id} address={source} onClose={() => setSource(undefined)}/>}
  </div>;
}

export function Workspace() {
  const {id = ''} = useParams();
  return <WorkspacePage key={id} id={id}/>;
}
