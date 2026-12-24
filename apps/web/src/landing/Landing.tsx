import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRight, ArrowUpRight, GitBranch, Github, Network, ScanSearch } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api';
import { Brand, Failure, Loading } from '../components/ui';
import { HeroVisual } from './HeroVisual';

const example = 'https://github.com/lohitsasanapuri/regression_ml_end_to_end';
const capabilities = [
  {icon:Network, title:'Architecture explorer', detail:'Follow module dependencies and function calls through an interactive map with source evidence.'},
  {icon:GitBranch, title:'Change impact studio', detail:'Trace the callers, files, and test candidates a proposed change may affect.'},
  {icon:ScanSearch, title:'Investigation center', detail:'Turn a traceback into ranked leads, with exact lines and static paths to follow.'},
];

export function Landing() {
  const [url, setUrl] = useState('');
  const [revision, setRevision] = useState('');
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const jobs = useQuery({queryKey:['jobs'], queryFn:api.jobs});
  const mutation = useMutation({mutationFn:() => api.submit(url.trim(), revision.trim() || undefined), onSuccess:job => {
    queryClient.setQueryData(['job',job.id],job);
    void queryClient.invalidateQueries({queryKey:['jobs']});
    navigate(`/work/${job.id}`);
  }});
  return <div className="landing">
    <header className="landing-header"><div className="site-container">
      <Brand/><nav aria-label="Main navigation"><a href="#capabilities">Capabilities</a><a href="/api/docs">API docs <ArrowUpRight size={13}/></a></nav>
      <a className="button button-small outline" href="#repo-url">Analyze a repo <ArrowRight size={15}/></a>
    </div></header>
    <main id="main" tabIndex={-1}>
      <section className="hero site-container">
        <div className="hero-copy">
          <p className="eyebrow hero-tag"><GitBranch size={15}/> Repository workbench</p>
          <h1>See how your codebase <em>fits together.</em></h1>
          <p className="hero-description">Turn a GitHub link into an interactive map of dependencies, change impact, and source evidence.</p>
          <form id="analyze" className="analyze-form" onSubmit={event => {event.preventDefault(); mutation.mutate();}}>
            <label htmlFor="repo-url" className="sr-only">Public GitHub repository URL</label>
            <div className="repo-input"><Github size={18}/><input id="repo-url" type="url" maxLength={300} value={url} onChange={event => setUrl(event.target.value)} placeholder="https://github.com/owner/repository" autoComplete="url" spellCheck={false} required aria-describedby="repository-help"/></div>
            <button className="button primary" disabled={mutation.isPending}>Analyze repository <ArrowRight size={17}/></button>
          </form>
          <Failure error={mutation.error}/>{mutation.isPending && <Loading label="Submitting repository"/>}
          <div className="hero-actions"><button type="button" className="text-button" onClick={() => {setUrl(example);setRevision('');}}>Use example repository <ArrowRight size={14}/></button><span id="repository-help">Public repositories only</span></div>
          <details className="revision-option"><summary>Analyze a specific revision</summary><label htmlFor="revision">Branch, tag, or commit SHA</label><input form="analyze" id="revision" value={revision} onChange={event => setRevision(event.target.value)} maxLength={200} placeholder="main, v2.0.0, or full commit SHA" autoComplete="off"/></details>
        </div>
        <HeroVisual/>
      </section>
      <section className="landing-features site-container" id="capabilities">
        <h2>From architecture to source</h2>
        <div className="feature-grid">{capabilities.map(({icon:Icon,title,detail}) => <article key={title}><span className="feature-icon"><Icon size={20}/></span><h3>{title}</h3><p>{detail}</p></article>)}</div>
      </section>
      {!!jobs.data?.length && <section className="site-container recent"><h2>Recent analyses</h2>{jobs.data.slice(0, 6).map(job => <Link to={`/work/${job.id}`} key={job.id}><Github size={16}/><span>{job.url.replace('https://github.com/','')}</span><small>{job.status}</small><ArrowRight size={16}/></Link>)}</section>}
    </main>
    <footer className="landing-footer site-container"><Brand/><a href="/api/docs">OpenAPI documentation <ArrowUpRight size={13}/></a></footer>
  </div>;
}
