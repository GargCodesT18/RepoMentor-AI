import { useMutation } from '@tanstack/react-query';
import { ScanSearch } from 'lucide-react';
import { useState } from 'react';
import { api } from '../api';
import { TargetPicker } from '../components/TargetPicker';
import { Empty, EvidenceLink, Failure, Limitations, Loading, PageHeading, TracePath } from '../components/ui';
import type { Target } from '../contracts';
import { useWorkspace } from './context';

export function Investigation() {
  const {id,openSource} = useWorkspace();
  const [symptom,setSymptom] = useState('');
  const [suspect,setSuspect] = useState<Target>();
  const result = useMutation({mutationFn:() => api.investigate(id,{symptom,suspected:suspect ? [suspect.entity.id] : []})});
  const data = result.data;
  return <>
    <PageHeading label="Incident investigation" title="Investigation center">Map a traceback, error, or suspect to candidate locations in the selected revision.</PageHeading>
    <form className="panel section-panel form-layout" onSubmit={event => {event.preventDefault(); result.mutate();}}>
      <label htmlFor="symptom">Traceback or error log</label>
      <textarea id="symptom" value={symptom} onChange={event => setSymptom(event.target.value)} maxLength={64000} rows={7} placeholder={'Paste a stack trace, compiler output, or a source location such as src/module.ts:15'}/>
      <details><summary>Choose a suspected file or symbol</summary><TargetPicker id={id} selected={suspect} onChange={setSuspect} label="Suspected target"/></details>
      <button className="button primary fit" disabled={(!symptom.trim()&&!suspect)||result.isPending}><ScanSearch size={17}/> Investigate</button>
    </form>
    <Failure error={result.error}/>{result.isPending && <Loading label="Mapping clues to candidate locations"/>}
    {data && <section className="panel section-panel results">
      <div className="panel-heading"><h2>Candidate causes</h2><span>{data.findings.length} ranked</span></div>
      <p className="muted">{data.observations.length} mapped observations · {data.unmatched_frames} unmatched frames</p>
      {data.truncated && <p className="notice">Investigation reached the configured exploration limit.</p>}
      {data.observations.map((item,index) => <EvidenceLink key={item.id+index} item={item} onOpen={openSource}/>)}
      {!data.findings.length && <Empty>No candidate matches. Try a path from this snapshot or select a suspect.</Empty>}
      {data.findings.map(item => <details className="finding" key={item.entity.id}><summary><div><strong>{item.entity.name}</strong><span>{item.reason}</span></div><code>{item.score.toFixed(2)}</code></summary>
        {item.evidence.map((ref,index) => <EvidenceLink key={ref.id+index} item={ref} onOpen={openSource}/>)}<TracePath path={item.path} onOpen={openSource}/>
      </details>)}
      <Limitations items={data.limitations}/>
    </section>}
  </>;
}
