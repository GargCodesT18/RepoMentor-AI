import {
  Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow,
} from '@xyflow/react';
import type { Edge, Node, NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useQuery } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight, CircleDot, FileCode2, GitBranch, Search, Workflow } from 'lucide-react';
import { memo, useCallback, useDeferredValue, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { Empty, Failure, Loading, PageHeading } from '../components/ui';
import type { GraphEdge, GraphNode } from '../contracts';
import { useWorkspace } from './context';

type VisualNode = Node<{entity: GraphNode}, 'entity'>;
const EntityNode = memo(function EntityNode({data, selected}: NodeProps<VisualNode>) {
  const {entity:node} = data;
  const label = node.entity.kind === 'module' ? node.entity.path.split('/').at(-1) : node.entity.name.split(/\.|::/).at(-1);
  return <div className={`flow-node entity-${node.entity.kind} ${selected ? 'is-selected' : ''} ${node.cycle ? 'is-cycle' : ''}`}>
    <Handle type="target" position={Position.Left}/><CircleDot size={14}/>
    <div><strong title={node.entity.name}>{label}</strong><small>{node.entity.kind}</small></div>
    {node.risk >= .35 && <i title="Elevated architecture risk"/>}
    <Handle type="source" position={Position.Right}/>
  </div>;
});
const nodeTypes = {entity:EntityNode};
const pageSize = 80;
const dependencyKinds = {import:'Imports', from_import:'Python from imports', export:'Re-exports', include:'Includes'};
const edgeId = (edge: GraphEdge) => JSON.stringify([edge.source, edge.target]);
const fitViewOptions = {padding:.16};

function layout(nodes: GraphNode[], edges: GraphEdge[], focus?: string): VisualNode[] {
  const columns = Math.max(1, Math.ceil(Math.sqrt(nodes.length * .85)));
  const incoming = new Set(edges.filter(edge => edge.target === focus).map(edge => edge.source));
  const incomingCount = nodes.filter(node => node.entity.id !== focus && incoming.has(node.entity.id)).length;
  const outgoingCount = nodes.length - incomingCount - 1;
  const laneSize = 8;
  let incomingIndex = 0;
  let outgoingIndex = 0;
  return nodes.map((item, index) => {
    let col = index % columns;
    let row = Math.floor(index / columns);
    if (focus) {
      const isIncoming = incoming.has(item.entity.id);
      const laneIndex = item.entity.id === focus ? 0 : isIncoming ? incomingIndex++ : outgoingIndex++;
      const laneCount = isIncoming ? incomingCount : outgoingCount;
      col = item.entity.id === focus ? 0 : (isIncoming ? -1 : 1) * (1 + Math.floor(laneIndex / laneSize));
      row = col === 0 ? 0 : laneIndex % laneSize - (Math.min(laneSize,laneCount) - 1) / 2;
    }
    return {id:item.entity.id, type:'entity', data:{entity:item}, position:{x:col*216,y:row*86},
      initialWidth:140, initialHeight:52,
      selected:item.entity.id===focus, ariaLabel:`${item.entity.kind} ${item.entity.name}`};
  });
}

function Pager({name,offset,total,size,onPage}: {
  name:string; offset:number; total:number; size:number; onPage:(offset:number)=>void;
}) {
  if (total <= size) return null;
  return <div className="row graph-pages">
    <button className="icon-button" aria-label={`Previous ${name} page`} disabled={!offset} onClick={() => onPage(offset-size)}><ChevronLeft size={16}/></button>
    <span>{name} {Math.floor(offset/size)+1}/{Math.ceil(total/size)}</span>
    <button className="icon-button" aria-label={`Next ${name} page`} disabled={offset+size >= total} onClick={() => onPage(offset+size)}><ChevronRight size={16}/></button>
  </div>;
}

export default function Architecture() {
  const [params] = useSearchParams();
  const file = params.get('file');
  return <GraphExplorer key={file} file={file}/>;
}

function GraphExplorer({file}:{file:string|null}) {
  const {id, metadata, openSource} = useWorkspace();
  const [kind,setKind] = useState('module');
  const [term,setTerm] = useState('');
  const [risk,setRisk] = useState(false);
  const [focus,setFocus] = useState(file ? file+'::<module>' : undefined);
  const [edgeOffset,setEdgeOffset] = useState(0);
  const [incidentOffset,setIncidentOffset] = useState(0);
  const [selectedEdge,setSelectedEdge] = useState<GraphEdge>();
  const [language,setLanguage] = useState('');
  const [relationship,setRelationship] = useState('');
  const [offset,setOffset] = useState(0);
  const q = useDeferredValue(term);
  const filters: Record<string,string> = {q,kind,risk:String(risk),language,focus:focus ?? '',offset:String(offset),edge_offset:String(edgeOffset),incident_offset:String(incidentOffset),limit:String(pageSize),related_languages:'true'};
  if (kind==='module' && relationship) filters.relationship = relationship;
  const graph = useQuery({
    queryKey:['graph',id,filters],
    queryFn:({signal}) => api.graph(id,filters,signal),
  });
  const view = graph.data;
  const focused = view?.nodes.find(node => node.entity.id === focus);
  const nodeNames = useMemo(() => new Map(view?.nodes.map(node => [node.entity.id,node.entity.name])), [view]);
  const short = (value:string) => nodeNames.get(value) ?? value;
  const nodes = useMemo(() => layout(view?.nodes ?? [], view?.edges ?? [], focus),[view,focus]);
  const edges = useMemo<Edge[]>(() => (view?.edges ?? []).map(edge => ({
    id:edgeId(edge),source:edge.source,target:edge.target,type:'smoothstep',
    ariaLabel:`Inspect relationship from ${nodeNames.get(edge.source)} to ${nodeNames.get(edge.target)}`,
    interactionWidth:20, markerEnd:{type:MarkerType.ArrowClosed,color:'#9ac8b1'}, style:{stroke:'#77a68e',strokeWidth:1.5},
  })),[view,nodeNames]);
  const page = useCallback((next:number) => {
    setOffset(next);
    setEdgeOffset(0);
    setIncidentOffset(0);
    setSelectedEdge(undefined);
  },[]);
  const inspectNode = useCallback((node: GraphNode) => {setFocus(node.entity.id);page(0);},[page]);
  const reset = () => {setFocus(undefined);page(0);};
  const resolved = kind==='module' ? metadata.module_edges : metadata.call_edges;
  const noNodes = metadata.metrics.parsed_modules === 0
    ? 'This snapshot has no parsed source modules. See repository overview for coverage.'
    : file && focus ? 'No parsed module for this file. Reset focus to browse the graph.' : 'No nodes match these filters.';
  const citations = (edge: GraphEdge) => edge.evidence.slice(0,3).map((ref,index) =>
    <button className="citation" key={index} title={ref.expression} onClick={() => openSource({path:ref.location.path,line:ref.location.line,end:ref.location.end_line})}>{ref.conditional ? 'conditional ' : ''}{ref.kind} · {ref.location.path}:{ref.location.line}</button>,
  );
  const impactTarget = focused && {entity: focused.entity.kind === 'module'
    ? {id:focused.entity.path, name:focused.entity.path, path:focused.entity.path, kind:'file'}
    : focused.entity, line:focused.location.line};
  return <>
    <PageHeading label="Repository map" title="Architecture explorer">Explore static dependency direction, inspect cycles, and follow edges to their source.</PageHeading>
    <div className="graph-toolbar panel"><div className="segmented" role="group" aria-label="Graph type">
      <button aria-pressed={kind==='module'} onClick={() => {setKind('module');reset();}}>Modules</button>
      <button aria-pressed={kind==='call'} onClick={() => {setKind('call');reset();}}>Function calls</button>
    </div><div className="input-icon"><Search size={16}/><input aria-label="Search graph nodes" placeholder="Find a module or symbol" maxLength={240} value={term} onChange={event => {setTerm(event.target.value);reset();}}/></div>
    <select aria-label="Graph language" value={language} onChange={event => {setLanguage(event.target.value);reset();}}>
      <option value="">All languages</option>{Object.keys(metadata.coverage?.by_language ?? {Python:0}).map(name => <option key={name}>{name}</option>)}
    </select>
    {kind==='module' && <select aria-label="Relationship type" value={relationship} onChange={event => {setRelationship(event.target.value);reset();}}>
      <option value="">All dependencies</option>{Object.entries(dependencyKinds).map(([value,label]) => <option key={value} value={value}>{label}</option>)}
    </select>}
    <label className="check"><input type="checkbox" checked={risk} onChange={event => {setRisk(event.target.checked);reset();}}/> Elevated risk</label>
    {focus && <button className="text-button" onClick={reset}>Reset focus</button>}</div>
    {metadata.analysis_current && metadata.metrics.parsed_modules > 0 && resolved===0 && <p className="notice">
      {kind==='module' ? 'No dependency edges were resolved in the analyzed source.' : 'No call edges were resolved in the analyzed source.'}
    </p>}
    <Failure error={graph.error}/>
    <div className="graph-layout">
      <section className="panel graph-panel" aria-label="Interactive dependency graph">
        <div className="graph-count"><Workflow size={15}/>{view && <><span>{!focus && offset && nodes.length ? `${offset+1}–${offset+nodes.length}` : nodes.length} of {view.total} nodes</span><span>·</span><span>{edges.length} visible edges</span>
          {view.total_edges > edges.length && <span>of {view.total_edges} on page</span>}
          {!focus && view.matching_edges > view.total_edges && <span>· {view.matching_edges} connections across matching nodes and their neighbors</span>}</>}
          {view && <>
            <Pager name="graph" offset={offset} total={view.total-Number(!!focus)} size={pageSize-Number(!!focus)} onPage={page}/>
            <Pager name="edges" offset={edgeOffset} total={view.total_edges} size={300} onPage={next => {setEdgeOffset(next);setSelectedEdge(undefined);}}/>
          </>}
        </div>
        {graph.isPending ? <Loading/> : nodes.length ? <div className="flow"><ReactFlow key={JSON.stringify(filters)} nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={fitViewOptions} minZoom={.08} maxZoom={2} colorMode="dark"
          onlyRenderVisibleElements={nodes.length === pageSize && edges.length >= 160}
          nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,node) => inspectNode(node.data.entity)}
          onEdgeClick={(_,edge) => setSelectedEdge(view?.edges.find(item => edgeId(item)===edge.id))}
          onSelectionChange={({nodes:selection,edges:links}) => {
            if (links.length===1) setSelectedEdge(view?.edges.find(item => edgeId(item)===links[0].id));
            else if (selection.length===1 && selection[0].id!==focus) inspectNode(selection[0].data.entity);
          }}>
          <Background gap={24} color="#3d5548"/><Controls showInteractive={false} fitViewOptions={fitViewOptions}/><MiniMap pannable zoomable nodeColor="#83ba9c"/>
        </ReactFlow></div> : !graph.error && <Empty>{noNodes}</Empty>}
      </section>
      <aside className="panel section-panel graph-inspector">
        <div className="panel-heading"><h2>{selectedEdge ? 'Edge inspector' : 'Node inspector'}</h2></div>
        {selectedEdge ? <>
          <div className="graph-evidence"><strong>{short(selectedEdge.source)} → {short(selectedEdge.target)}</strong>{citations(selectedEdge)}</div>
          <button className="text-button" onClick={() => setSelectedEdge(undefined)}>Back to node inspector</button>
        </> : !focused ? <><p className="muted">Select a node to see its connections, or select an edge to inspect its evidence.</p>
          <label htmlFor="focus-node">Visible nodes</label><select id="focus-node" value="" onChange={event => {const node=view?.nodes.find(node => node.entity.id===event.target.value);if(node) inspectNode(node);}}>
            <option value="">Select a node</option>{view?.nodes.map(node => <option key={node.entity.id} value={node.entity.id}>{node.entity.name}</option>)}
          </select></> : <>
          <h3>{focused.entity.name}</h3><p className="muted">{focused.language} · {focused.incoming} incoming · {focused.outgoing} outgoing</p>
          <p className="muted">Risk {focused.risk.toFixed(2)} · Betweenness {focused.bottleneck.toFixed(2)} {focused.cycle && ' · Cyclic module'}</p>
          <div className="row graph-actions">
            <button className="button outline source-action" onClick={() => openSource({path:focused.location.path,line:focused.location.line})}><FileCode2 size={16}/> Open source</button>
            <Link className="button outline" to="../impact" state={{impactTarget}}><GitBranch size={16}/> Simulate impact</Link>
          </div>
          {view && <Pager name="connections" offset={incidentOffset} total={view.incident_total} size={80} onPage={setIncidentOffset}/>}
          {view?.incident.map(edge => <div className="graph-evidence" key={edgeId(edge)}>
            <strong>{edge.source===focused.entity.id ? 'Outgoing' : 'Incoming'}</strong><span>{short(edge.source===focused.entity.id ? edge.target : edge.source)}</span>
            {citations(edge)}
          </div>)}
          {view && view.incident_total > view.incident.length && <p className="muted">Showing {view.incident.length} of {view.incident_total} incident edges.</p>}
        </>}
      </aside>
    </div>
  </>;
}
