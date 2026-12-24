import { Download, GitCommitHorizontal } from 'lucide-react';
import { useState } from 'react';
import { api } from '../api';
import { Empty, EvidenceLink, Limitations, PageHeading } from '../components/ui';
import { useWorkspace } from './context';

export function Reports() {
  const {id,metadata,openSource} = useWorkspace();
  const history = metadata.evolution;
  const [selectedMonth, setSelectedMonth] = useState<string>();
  const months = Object.entries(history.monthly_commits);
  const hotspots = history.hotspots.filter(item => !selectedMonth || item.months[selectedMonth]);
  const max = Math.max(1,...months.map(([,count]) => count));
  return <>
    <PageHeading label="History and exports" title="Evolution & reports" action={<div className="row"><a className="button outline" href={api.report(id,'html')}>HTML brief</a><a className="button primary" href={api.report(id,'json')}><Download size={17}/> Export JSON</a></div>}>Review historical hotspots, co-change relationships, and static architecture risk.</PageHeading>
    <section className="panel section-panel">
      <div className="panel-heading"><h2><GitCommitHorizontal size={18}/> Commit activity</h2><span>{history.commits_compared} commits compared</span></div>
      {history.shallow && <p className="notice">Shallow Git history. Earlier commits may be outside the analysis window.</p>}
      {months.length ? <div className="chart" role="group" aria-label="Monthly Git commits">{months.map(([month,count]) => <button
        type="button" key={month} aria-label={`${month}, ${count} commits`} aria-pressed={selectedMonth===month}
        onClick={() => setSelectedMonth(current => current===month ? undefined : month)}>
        <span>{count}</span><i style={{height:`${Math.round(count/max*118)}px`}}/><code>{month}</code>
      </button>)}</div> : <Empty>No comparable commits.</Empty>}
      <Limitations items={history.limitations}/>
    </section>
    <div className="two-columns">
      <section className="panel section-panel"><div className="panel-heading"><h2>Historical hotspots</h2>
        {selectedMonth && <button type="button" className="text-button" onClick={() => setSelectedMonth(undefined)}>{selectedMonth} · Show all</button>}</div>
        {hotspots.slice(0,12).map(item => <div className="list-line" key={item.path}><EvidenceLink item={item.evidence[0]} onOpen={openSource}/><span>{selectedMonth ? item.months[selectedMonth] : item.commits} commits</span></div>)}
        {!hotspots.length && <Empty>No hotspots in this history window.</Empty>}
      </section>
      <section className="panel section-panel"><div className="panel-heading"><h2>Co-changing files</h2></div>
        {history.co_changes.slice(0,8).map(item => <details className="finding" key={item.left+item.right}><summary><div><strong>{item.left}</strong><span>{item.right}</span></div><code>{item.commits}</code></summary>{item.evidence.map(ref => <EvidenceLink key={ref.id} item={ref} onOpen={openSource}/>)}</details>)}
        {!history.co_changes.length && <Empty>No repeated co-changes found.</Empty>}
      </section>
    </div>
    <section className="panel section-panel"><div className="panel-heading"><h2>Structural risk</h2><span>Within this snapshot</span></div>
      {metadata.architecture.findings.slice(0,15).map(item => <details className="finding" key={item.path}><summary><div><strong>{item.path}</strong><span>{item.reverse_dependencies} reverse dependencies · {item.decision_points} decision points</span></div><code>{item.score.toFixed(3)}</code></summary>
        <div className="row risk-factors">{Object.entries(item.factors).map(([label,value]) => <span className="pill" key={label}>{label} {value.toFixed(2)}</span>)}</div>
        {item.cycle.length>0 && <p className="muted">Cycle: {item.cycle.join(' → ')}</p>}
        {item.evidence.slice(0,5).map((ref,index) => <EvidenceLink key={ref.id+index} item={ref} onOpen={openSource}/>)}
      </details>)}
      {!metadata.architecture.findings.length && <Empty>No static risk findings for this repository.</Empty>}
    </section>
  </>;
}
