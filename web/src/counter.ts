// Exists because the counter is bumped from effect cleanups, where react-hooks/exhaustive-deps flags a direct ref .current write.
export function bump(counter: { current: number }): number {
  return ++counter.current;
}
