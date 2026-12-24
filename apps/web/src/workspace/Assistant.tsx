import { useMutation } from '@tanstack/react-query';
import { ArrowUp } from 'lucide-react';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { Empty, EvidenceLink, Failure, Limitations, Loading, PageHeading } from '../components/ui';
import type { Answer, SourceAddress } from '../contracts';
import { useWorkspace } from './context';

const suggestions = ['Where should I start?', 'Which functions handle data processing?', 'How are dependencies organized?'];
const hostedStatus: Record<string, string> = {
  provider_unavailable: 'Hosted interpretation is unavailable for this request.',
  provider_failed: 'The hosted provider could not complete the request.',
  invalid_response: 'The hosted response failed citation or format validation.',
  insufficient_evidence: 'There was insufficient evidence for a hosted interpretation.',
};

const stepLabels: Record<string, string> = {
  guide: 'Built a repository reading guide',
  impact: 'Traced potential dependents',
  investigate: 'Investigated a source location',
  unmapped: 'Could not map the requested target',
  semantic: 'Requested semantic search',
  semantic_failed: 'Semantic search was unavailable',
  lexical: 'Searched with BM25 and graph evidence',
  hybrid: 'Searched with keywords and embeddings',
};

interface Exchange {
  question: string;
  answer: Answer;
  hostedRequested: boolean;
}

function additionalEvidence(answer: Answer) {
  if (!answer.explanation || answer.explanation.interpretation) return [];
  const displayed = new Set(answer.retrieval.hits.flatMap(hit =>
    [hit.chunk.source.id, ...hit.graph_evidence.slice(0,2).map(item => item.id)]));
  return answer.explanation.evidence.filter(item => !displayed.has(item.id));
}

function AnswerCard({exchange, openSource}: {
  exchange: Exchange;
  openSource: (address: SourceAddress) => void;
}) {
  const {question, answer, hostedRequested} = exchange;
  const {explanation, retrieval} = answer;
  const interpretation = explanation?.interpretation;
  const evidenceById = new Map(explanation?.evidence.map(item => [item.id, item]));
  const additionalSources = additionalEvidence(answer);
  const steps = (answer.trace ?? []).map(step => stepLabels[step]).filter(Boolean);
  const status = hostedRequested && !interpretation && hostedStatus[explanation?.status ?? ''];

  return <article className="panel section-panel answer">
    <header className="panel-heading"><h2>{question}</h2></header>

    {interpretation ? <div className="interpretation">
      <h3>Answer</h3>
      <ul>{interpretation.claims.map((claim, index) => <li key={index}>
        <p>{claim.statement}</p>
        {claim.citations.map(id => {
          const source = evidenceById.get(id);
          return source && <EvidenceLink key={id} item={source} onOpen={openSource}/>;
        })}
      </li>)}</ul>
      {interpretation.uncertainty && <p className="answer-note">{interpretation.uncertainty}</p>}
    </div> : answer.summary && <div className="interpretation">
      <h3>Local findings</h3>
      <p>{answer.summary}</p>
    </div>}

    {status && <p className="answer-note">{status}</p>}
    {additionalSources.length > 0 && <div className="answer-sources">
      <h3>Supporting sources</h3>
      {additionalSources.map(source => <EvidenceLink key={source.id} item={source} onOpen={openSource}/>)}
    </div>}
    {retrieval.hits.length > 0 && <div className="answer-sources">
      <h3>Retrieved evidence</h3>
      {retrieval.hits.map((hit, index) => <details className="finding" key={hit.chunk.id} open={index === 0 && !interpretation}>
        <summary><div>
          <strong>{hit.chunk.source.path}</strong>
          <span>Lines {hit.chunk.source.start_line}–{hit.chunk.source.end_line}{hit.graph > 0 && ' · graph evidence'}</span>
        </div></summary>
        <pre>{hit.chunk.text}</pre>
        <EvidenceLink item={hit.chunk.source} onOpen={openSource}/>
        {hit.graph_evidence.slice(0, 2).map(source => <EvidenceLink key={source.id} item={source} onOpen={openSource}/>)}
      </details>)}
    </div>}
    {!retrieval.hits.length && !additionalSources.length && !interpretation &&
      <Empty>Try an exact symbol or file name to narrow the search.</Empty>}
    {steps.length > 0 && <details className="limitations">
      <summary>How this was found</summary>
      <ol>{steps.map(step => <li key={step}>{step}</li>)}</ol>
    </details>}
    <Limitations items={retrieval.limitations}/>
  </article>;
}

export function Assistant() {
  const [params] = useSearchParams();
  const path = params.get('file')?.slice(0,1000);
  return <Conversation key={path} path={path}/>;
}

function Conversation({path}:{path?:string}) {
  const {id,metadata,openSource} = useWorkspace();
  const [question,setQuestion] = useState(path ? `What does ${path} do?` : '');
  const [semantic,setSemantic] = useState(false);
  const [consent,setConsent] = useState(false);
  const [thread,setThread] = useState<Exchange[]>([]);
  const result = useMutation({
    mutationFn:(body: Parameters<typeof api.explain>[1]) => api.explain(id,body),
    onSuccess:(answer,body) => {
      setThread(items => [...items.slice(-7), {
        question: body.question, answer, hostedRequested: body.hosted_consent ?? false,
      }]);
      setQuestion(current => current.trim()===body.question ? '' : current);
    },
  });
  return <>
    <PageHeading label="Source-grounded questions" title="Repository assistant">Search the current snapshot and open the exact lines behind each result.</PageHeading>
    {!thread.length && !path && <div className="assistant-start panel section-panel"><h2>Try a question</h2><div className="suggestions">{suggestions.map(item => <button className="button outline button-small" onClick={() => setQuestion(item)} key={item}>{item}</button>)}</div></div>}
    {path && <p className="notice">The file path is included in your draft question. Search covers the entire snapshot.</p>}
    {thread.map((exchange, index) => <AnswerCard key={exchange.question + index} exchange={exchange} openSource={openSource}/>)}
    <form className="panel section-panel form-layout" onSubmit={event => {
      event.preventDefault();
      const text = question.trim();
      if (!text || result.isPending) return;
      result.mutate({question:text,semantic,hosted_consent:consent});
      setConsent(false);
    }}>
      <label htmlFor="question">Question about this repository</label>
      <div className="question-box"><textarea id="question" value={question} onChange={event => setQuestion(event.target.value)} maxLength={2000} rows={3} placeholder="Ask about a function, dependency, or workflow…"/><button className="button primary" disabled={!question.trim()||result.isPending}><ArrowUp size={17}/> Ask</button></div>
      <div className="row"><label className="check"><input type="checkbox" disabled={!metadata.semantic_enabled} checked={semantic} onChange={event => setSemantic(event.target.checked)}/> Semantic search</label>
        {!metadata.semantic_enabled && <small className="muted">BM25 and graph search available</small>}</div>
      {metadata.hosted_enabled ? <label className="check"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)}/> Send this question and bounded source excerpts to the configured hosted provider</label> : <small className="muted">The hosted provider is unavailable. Source evidence remains available.</small>}
    </form>
    <Failure error={result.error}/>{result.isPending && <Loading label="Finding source evidence"/>}
  </>;
}
