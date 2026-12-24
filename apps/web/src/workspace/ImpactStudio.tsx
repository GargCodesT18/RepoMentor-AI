import { useMutation } from '@tanstack/react-query';
import { Download, GitBranch } from 'lucide-react';
import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api, downloadJson } from '../api';
import { TargetPicker } from '../components/TargetPicker';
import { Empty, EvidenceLink, Failure, Limitations, Loading, PageHeading, TracePath } from '../components/ui';
import type { Target } from '../contracts';
import { useWorkspace } from './context';

export function ImpactStudio() {
  const {id,openSource} = useWorkspace();
  const location = useLocation();
  const [target,setTarget] = useState<Target | undefined>(() => (location.state as {impactTarget?: Target} | null)?.impactTarget);
  const [patch,setPatch] = useState('');
  const [line,setLine] = useState('');
  const [hops,setHops] = useState(3);
  const [tests,setTests] = useState(false);
  const result = useMutation({mutationFn:() => api.impact(id,{
    target:target?.entity.id, patch:patch.trim() || undefined, line:line ? Number(line) : undefined, hops,
  })});
  const data = result.data;
  const rows = data ? tests ? data.tests : data.affected : [];
  return <>
    <PageHeading label="Change simulation" title="Change impact studio">See which modules, callers, and tests a change could reach through the static graph.</PageHeading>
    <form className="panel section-panel form-layout" onSubmit={event => {event.preventDefault(); result.mutate();}}>
      <TargetPicker id={id} selected={target} onChange={item => {setTarget(item);setLine('');}} label="Changed file, class, or function"/>
      {target?.entity.kind==='file' && <label>Changed line (optional)<input type="number" min={1} max={1000000} value={line} onChange={event => setLine(event.target.value)}/></label>}
      <details><summary>Paste a unified Git diff</summary><label htmlFor="patch" className="sr-only">Unified Git diff</label><textarea id="patch" value={patch} onChange={event => setPatch(event.target.value)} maxLength={128000} placeholder={'--- a/file.py\n+++ b/file.py\n@@ ...'}/></details>
      <div className="form-actions"><label>Graph depth <select value={hops} onChange={event => setHops(Number(event.target.value))}>{[0,1,2,3,4,5,6,7,8].map(number => <option key={number}>{number}</option>)}</select></label>
        <button className="button primary" disabled={(!target && !patch.trim()) || result.isPending}><GitBranch size={17}/> Simulate change</button></div>
    </form>
    <Failure error={result.error}/>{result.isPending && <Loading label="Tracing reverse relationships"/>}
    {data && <section className="panel section-panel results">
      <div className="panel-heading"><h2>Potentially affected code</h2><button className="button outline button-small" onClick={() => downloadJson('repomentor-impact.json',data)}><Download size={15}/> Export impact</button></div>
      <div className="segmented"><button aria-pressed={!tests} onClick={() => setTests(false)}>Affected ({data.affected.length})</button><button aria-pressed={tests} onClick={() => setTests(true)}>Test candidates ({data.tests.length})</button></div>
      {data.truncated && <p className="notice">Traversal stopped at the configured node limit.</p>}
      {!!data.unmapped.length && <p className="notice">Unmapped diff paths: {data.unmapped.join(', ')}</p>}
      {!rows.length && <Empty>No matching entities within the selected graph depth.</Empty>}
      {rows.map(item => <details className="finding" key={item.entity.id}><summary>
        <div><strong>{item.entity.name}</strong><span>{item.distance} {item.distance===1?'hop':'hops'} · {item.confidence} confidence</span></div><code>{item.priority.toFixed(3)}</code>
      </summary><p>{item.reason} · {item.uncertain_relationships} uncertain relationships</p>
        {item.evidence.map(ref => <EvidenceLink key={ref.id} item={ref} onOpen={openSource}/>)}
        <TracePath path={item.path} onOpen={openSource}/>
      </details>)}
      <Limitations items={data.limitations}/>
    </section>}
  </>;
}
