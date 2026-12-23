/** Round numbers for an axis that starts at zero: 73.4 -> 0, 20, 40, 60, 80. */
export function ticks(max: number, about = 4): number[] {
  if (max <= 0) return [0];
  const rough = max / about;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((size) => size >= rough)!;
  const steps = Math.ceil(max / step - 1e-9);
  return Array.from({ length: steps + 1 }, (_, i) => Number((i * step).toPrecision(12)));
}
