import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { useEffect, useMemo, useRef } from 'react';
import type { Group } from 'three';
import { edges, points } from './network';

function Network() {
  const group = useRef<Group>(null);
  const animating = useRef(true);
  const invalidate = useThree(state => state.invalidate);
  const links = useMemo(() => new Float32Array(edges.flatMap(([a,b]) => [...points[a], ...points[b]])), []);
  const vertices = useMemo(() => new Float32Array(points.flat()), []);
  useEffect(() => {
    animating.current = true;
    const frameTimer = window.setInterval(invalidate, 34);
    const settleTimer = window.setTimeout(() => {
      animating.current = false;
      window.clearInterval(frameTimer);
    }, 4000);
    return () => {
      window.clearInterval(frameTimer);
      window.clearTimeout(settleTimer);
    };
  }, [invalidate]);
  useFrame(({clock, pointer}) => {
    if (!animating.current || !group.current) return;
    const time = clock.getElapsedTime();
    group.current.rotation.y += (pointer.x * .45 + time * .18 - group.current.rotation.y) * .08;
    group.current.rotation.x += (-pointer.y * .22 - .15 - group.current.rotation.x) * .08;
    group.current.position.y = Math.sin(time * .9) * .09;
  });
  return <group ref={group}>
    <lineSegments>
      <bufferGeometry><bufferAttribute attach="attributes-position" args={[links,3]}/></bufferGeometry>
      <lineBasicMaterial color="#8ad5bc" transparent opacity={.42}/>
    </lineSegments>
    <points>
      <bufferGeometry><bufferAttribute attach="attributes-position" args={[vertices,3]}/></bufferGeometry>
      <pointsMaterial color="#9edbbd" size={.052} sizeAttenuation/>
    </points>
    {[2, 8, 17, 21, 31, 42, 49, 59].map((index, i) => <mesh key={index} position={points[index]}>
      <sphereGeometry args={[i % 3 === 0 ? .103 : .067, 10, 8]}/>
      <meshBasicMaterial color={i % 3 === 0 ? '#e3f8cb' : '#97d9bf'}/>
    </mesh>)}
  </group>;
}

export default function NetworkScene() {
  return <Canvas aria-hidden="true" frameloop="demand" dpr={[1,1.45]} camera={{position:[0,0,10.5],fov:41}}
    gl={{alpha:true,antialias:true,powerPreference:'low-power'}}><Network/></Canvas>;
}
