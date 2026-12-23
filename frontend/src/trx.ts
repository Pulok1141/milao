export interface Cell {
  char: string;
  same: boolean;
}

/** Line up two short strings with the fewest changes (edit distance). */
export function align(a: string, b: string): { top: Cell[]; bottom: Cell[] } {
  const cost: number[][] = Array.from({ length: a.length + 1 }, (_, i) =>
    Array.from({ length: b.length + 1 }, (_, j) => (i === 0 ? j : j === 0 ? i : 0)),
  );
  const at = (i: number, j: number) => cost[i]?.[j] ?? Infinity;
  for (let i = 1; i <= a.length; i++)
    for (let j = 1; j <= b.length; j++)
      cost[i]![j] = Math.min(at(i - 1, j - 1) + (a[i - 1] === b[j - 1] ? 0 : 1), at(i - 1, j) + 1, at(i, j - 1) + 1);
  const top: Cell[] = [];
  const bottom: Cell[] = [];
  let i = a.length;
  let j = b.length;
  while (i > 0 || j > 0) {
    const same = i > 0 && j > 0 && a[i - 1] === b[j - 1];
    if (i > 0 && j > 0 && at(i, j) === at(i - 1, j - 1) + (same ? 0 : 1)) {
      top.unshift({ char: a[--i] ?? "", same });
      bottom.unshift({ char: b[--j] ?? "", same });
    } else if (j > 0 && at(i, j) === at(i, j - 1) + 1) {
      top.unshift({ char: "", same: false });
      bottom.unshift({ char: b[--j] ?? "", same: false });
    } else {
      top.unshift({ char: a[--i] ?? "", same: false });
      bottom.unshift({ char: "", same: false });
    }
  }
  return { top, bottom };
}
