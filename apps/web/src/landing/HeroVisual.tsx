import { Component, lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Network } from 'lucide-react';
import { edges, points } from './network';

const NetworkScene = lazy(() => import('./NetworkScene'));

class WebGLBoundary extends Component<{children: ReactNode; fallback: ReactNode}, {failed: boolean}> {
  state = {failed:false};
  static getDerivedStateFromError() { return {failed:true}; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

function Fallback() {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = canvas.current?.getContext('2d');
    if (!context) return;
    const coords = points.map(([x,y,z]) => [250 + x * (72 + z * 3.8), 225 - y * (71 + z * 3.8), z]);
    context.clearRect(0,0,500,450);
    for (const [a,b] of edges) {
      context.strokeStyle = `rgba(113,186,169,${.28 + (coords[a][2]+2.8)*.05})`;
      context.beginPath(); context.moveTo(coords[a][0],coords[a][1]); context.lineTo(coords[b][0],coords[b][1]); context.stroke();
    }
    coords.forEach(([x,y,z], i) => {
      const bright = i % 8 === 0;
      context.fillStyle = bright ? '#dbf9ce' : `rgba(148,216,197,${.56 + (z+2.8)*.08})`;
      context.shadowColor = '#87cfa4'; context.shadowBlur = bright ? 9 : 0;
      context.beginPath(); context.arc(x,y,bright ? 4.3 : 1.9,0,Math.PI*2); context.fill();
    });
  }, []);
  return <canvas ref={canvas} width={500} height={450} className="network-fallback" aria-hidden="true"/>;
}

export function HeroVisual() {
  const container = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(false);
  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    let supportsWebGL: boolean | undefined;
    let intersecting = false;
    const sync = () => {
      if (!intersecting || media.matches || document.hidden) {
        setActive(false);
        return;
      }
      if (supportsWebGL === undefined) {
        const probe = document.createElement('canvas').getContext('webgl2');
        supportsWebGL = probe !== null;
        probe?.getExtension('WEBGL_lose_context')?.loseContext();
      }
      setActive(supportsWebGL);
    };
    const observer = new IntersectionObserver(([item]) => { intersecting = item.isIntersecting; sync(); }, {threshold:.08});
    if (container.current) observer.observe(container.current);
    media.addEventListener('change', sync);
    document.addEventListener('visibilitychange', sync);
    return () => { observer.disconnect(); media.removeEventListener('change', sync); document.removeEventListener('visibilitychange', sync); };
  }, []);
  return <div className="hero-visual" ref={container} aria-hidden="true">
    <div className="visual-header"><span><Network size={16}/> Dependency graph</span><span>Illustration</span></div>
    <div className="network-frame">
      {active ? <WebGLBoundary fallback={<Fallback/>}><Suspense fallback={<Fallback/>}><NetworkScene/></Suspense></WebGLBoundary> : <Fallback/>}
    </div>
    <div className="visual-legend"><span><i/> Modules</span><span><i/> Dependencies</span></div>
  </div>;
}
