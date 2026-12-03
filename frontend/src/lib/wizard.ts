/** The steps of the New Extensyv form, in order. Decision formats set constraints and decisions; the others fill in their own inputs. */
export type StepKey = 'format' | 'basics' | 'constraints' | 'inputs' | 'people' | 'decisions' | 'options' | 'review'

export const stepsFor = (decisionFormat: boolean): StepKey[] =>
  decisionFormat
    ? ['format', 'basics', 'constraints', 'people', 'decisions', 'options', 'review']
    : ['format', 'basics', 'inputs', 'people', 'options', 'review']

/** The index of the furthest step the person may open: the first step whose required fields are missing (it can be opened,
 * nothing after it can), or the last step when everything is filled in. A step absent from `valid` counts as valid. */
export function furthestOpen(steps: readonly StepKey[], valid: Readonly<Partial<Record<StepKey, boolean>>>): number {
  const i = steps.findIndex((s) => valid[s] === false)
  return i === -1 ? steps.length - 1 : i
}
