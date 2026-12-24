import { ArrowRight, Braces, Files, GitBranch, GitCommitHorizontal, Layers3, Network } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Empty, EvidenceLink, PageHeading } from '../components/ui';
import { ReadingGuide } from './Files';
import { useWorkspace } from './context';

export function Overview() {
  const {metadata:repo, openSource} = useWorkspace();
  const symbols = repo.metrics.symbols_by_kind;
  const callables = Object.entries(symbols).reduce((total, [kind,count]) =>
    ['function','method','constructor'].includes(kind) ? total + count : total, 0);
  const byLanguage = repo.coverage?.by_language ?? {};
  const coverage = Object.entries(byLanguage);
  const outsideParsers = Object.entries(repo.structure.languages)
    .filter(([name]) => !Object.hasOwn(byLanguage, name))
    .reduce((total, [,count]) => total+count, 0);
  const sourceStatuses = Object.entries(repo.structure.file_status).filter(([status]) => status!=='included');
  const totals = [
    {label:'Files inventoried', value:repo.structure.files, icon:Files},
    {label:'Functions & methods', value:callables, icon:Braces},
    {label:'Resolved dependencies', value:repo.metrics.parsed_modules ? repo.module_edges : null, icon:Network},
    {label:'Commits compared', value:repo.evolution.commits_compared, icon:GitCommitHorizontal},
  ];
  return <>
    <PageHeading label="Repository overview" title={repo.name} action={<Link to="architecture" className="button primary">Explore architecture <ArrowRight size={16}/></Link>}>Analysis of <strong>{repo.owner}/{repo.name}</strong> at the selected Git revision.</PageHeading>
    <div className="snapshot-card panel"><span className="feature-icon"><Layers3 size={20}/></span><div><span>Git revision</span><code title={repo.snapshot.revision ?? undefined}>{repo.snapshot.revision ?? 'Unavailable'}</code></div><div><span>Snapshot ID</span><code title={repo.snapshot.snapshot_id}>{repo.snapshot.snapshot_id.slice(0,16)}</code></div></div>
    <div className="stat-grid">{totals.map(({icon:Icon,label,value}) => <article className="panel stat" key={label}><Icon size={17}/><p>{label}</p><strong>{value?.toLocaleString() ?? 'Unavailable'}</strong></article>)}</div>
    <ReadingGuide/>
    {repo.coverage ? <section className="panel section-panel coverage">
      <div className="panel-heading"><h2>Analysis coverage</h2></div>
      <div className="micro-metrics">
        <span><strong>{repo.structure.file_status.included ?? 0}</strong> readable source files</span>
        <span><strong>{outsideParsers}</strong> files in inventory categories outside structural parsers</span>
        <span><strong>{repo.coverage.excluded_files}</strong> inventoried files outside graph analysis</span>
        <span><strong>{repo.coverage.unresolved_dependencies}</strong> unresolved dependencies</span>
        <span><strong>{repo.coverage.ambiguous_dependencies}</strong> ambiguous dependencies</span>
      </div>
      {!!sourceStatuses.length && <details>
        <summary>Source availability by inventory status</summary>
        <ul>{sourceStatuses.map(([status,count]) => <li key={status}>{count.toLocaleString()} {status}</li>)}</ul>
      </details>}
      {coverage.length ? <div className="coverage-table"><table aria-label="Analysis coverage by language">
        <thead><tr>{['Language','Supported','Parsed','Partial','Failed','Excluded'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{coverage.map(([name, counts]) => <tr key={name}><th scope="row">{name}</th><td>{counts.supported}</td><td>{counts.parsed}</td><td>{counts.partial}</td><td>{counts.failed}</td><td>{counts.excluded}</td></tr>)}</tbody>
      </table></div> : <Empty>No files with a supported parser appear in this inventory.</Empty>}
      <p className="muted">Analyzer {repo.analyzer_version} · Report schema {repo.schema_version}</p>
    </section> : null}
    <div className="two-columns">
      <section className="panel section-panel"><div className="panel-heading"><h2>Language breakdown</h2><span>Files</span></div>
        {Object.entries(repo.structure.languages).sort((a,b) => b[1]-a[1]).map(([language, count]) => <div className="language" key={language}><span>{language}</span><div><i style={{width:`${count/repo.structure.files*100}%`}}/></div><code>{count}</code></div>)}
        {!repo.structure.files && <Empty>No files in the analyzed inventory.</Empty>}
      </section>
      <section className="panel section-panel"><div className="panel-heading"><h2>Architecture signals</h2><Link to="architecture">Open map <ArrowRight size={14}/></Link></div>
        {repo.metrics.parse_issues > 0 && <p className="notice">{repo.metrics.parse_issues} files had parse issues. The JSON report lists their paths and reasons.</p>}
        <div className="micro-metrics"><span><strong>{repo.imports}</strong> imports</span><span><strong>{symbols.class ?? 0}</strong> classes</span><span><strong>{repo.call_edges}</strong> resolved call edges</span><span><strong>{repo.cycles}</strong> cycles</span></div>
        {repo.architecture.findings.slice(0,4).map(item => <div className="list-line" key={item.path}>
          <EvidenceLink item={item.evidence[0]} onOpen={openSource}/><code>{item.score.toFixed(2)}</code>
        </div>)}
        {!repo.architecture.findings.length && <Empty>No parsed source modules in this snapshot.</Empty>}
      </section>
    </div>
    <section className="panel section-panel shortcuts"><div className="panel-heading"><h2>Continue exploring</h2></div>
      <Link to="impact"><GitBranch size={18}/><div><strong>Simulate a change</strong><span>Find callers, dependents, and potentially affected tests.</span></div><ArrowRight size={18}/></Link>
      <Link to="reports"><GitCommitHorizontal size={18}/><div><strong>Review evolution</strong><span>Identify hotspots and export the snapshot report.</span></div><ArrowRight size={18}/></Link>
    </section>
  </>;
}
