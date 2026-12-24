import { useQuery } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { useDeferredValue, useId, useState } from 'react';
import { api } from '../api';
import type { Target } from '../contracts';
import { Failure } from './ui';

export function TargetPicker({id, selected, onChange, label}: {id: string; selected?: Target; onChange: (target?: Target) => void; label: string}) {
  const inputId = useId();
  const [term, setTerm] = useState('');
  const deferred = useDeferredValue(term);
  const targets = useQuery({queryKey: ['targets', id, deferred], queryFn: ({signal}) => api.targets(id, deferred, signal)});
  const choices = targets.data ?? [];
  return <div className="target-picker">
    <label htmlFor={inputId}>{label}</label>
    <div className="input-icon"><Search size={16}/><input id={inputId} value={term} onChange={event => setTerm(event.target.value)} placeholder="Search files, classes, or functions" maxLength={240}/></div>
    <select aria-label="Matching targets" value={selected?.entity.id ?? ''} onChange={event => onChange(choices.find(item => item.entity.id === event.target.value))}>
      <option value="">Choose a target</option>
      {selected && !choices.some(item => item.entity.id === selected.entity.id) && <option value={selected.entity.id}>{selected.entity.name}</option>}
      {choices.map(item => <option key={item.entity.id} value={item.entity.id}>{item.entity.kind} · {item.entity.name}</option>)}
    </select>
    {targets.isPending && <small className="muted" role="status">Loading targets…</small>}
    {term && !choices.length && targets.isSuccess && <small className="muted">No matching targets.</small>}
    <Failure error={targets.error}/>
  </div>;
}
