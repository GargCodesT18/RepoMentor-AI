export type Point = [number, number, number];
export const points: Point[] = Array.from({length: 64}, (_, i) => {
  const angle = i * 2.399963 + .3;
  const y = 1 - 2 * (i + .5) / 64;
  const spread = Math.sqrt(1 - y*y) * (i % 8 === 0 ? 2.05 : 2.7);
  return [Math.cos(angle) * spread, y * 2.62, Math.sin(angle) * spread];
});
export const edges = points.flatMap((point, i) => points.map((other, j) => ({
  j, distance: Math.hypot(point[0]-other[0], point[1]-other[1], point[2]-other[2]),
})).filter(item => item.j > i && item.distance < 1.43).slice(0, 4).map(({j}) => [i,j] as const));
