export const cn = (...parts: (string | false | null | undefined | 0)[]) => parts.filter(Boolean).join(' ')

/** lucide icons at UI size: 16px, 1.5 stroke. Spread onto an icon: <Check {...ICON} />. */
export const ICON = { className: 'h-4 w-4 shrink-0', strokeWidth: 1.5, 'aria-hidden': true } as const
