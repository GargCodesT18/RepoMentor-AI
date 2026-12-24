import { describe, expect, it } from 'vitest';
import { edges, points } from './network';
import { errorMessage } from '../api';

describe('network hero', () => {
  it('has a bounded and connected visual dataset', () => {
    expect(points).toHaveLength(64);
    expect(edges.length).toBeLessThanOrEqual(64 * 4);
    expect(new Set(edges.flat()).size).toBe(64);
    expect(edges.every(([a,b]) => a < b && b < points.length)).toBe(true);
  });
});

describe('API response errors', () => {
  it('supports structured FastAPI validation and non-JSON failures', () => {
    expect(errorMessage([{msg:'Invalid GitHub URL'}], 422)).toBe('Invalid GitHub URL');
    expect(errorMessage(undefined, 502)).toBe('Request failed (HTTP 502).');
  });
});
