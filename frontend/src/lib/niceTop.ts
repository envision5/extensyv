/** A round top for a chart axis: the smallest of 1, 2, 5 or 10 times a power of ten that is at least `max`.
 * Nothing (or zero) gives 1, so an empty chart still has an axis. */
export function niceTop(max: number): number {
  if (!(max > 0)) return 1
  const pow = 10 ** Math.floor(Math.log10(max))
  return [1, 2, 5, 10].map((m) => m * pow).find((x) => x >= max) ?? max
}