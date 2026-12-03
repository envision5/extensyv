import i18n from 'i18next'
import LanguageDetector from 'i18next-browser-languagedetector'
import { initReactI18next, useTranslation } from 'react-i18next'

// Locale files: src/locales/<lang>/<area>.json. Each file is one subtree of the single "translation" namespace,
// so a key reads t('<area>.<path>'). User content and names are never translated.
const files = import.meta.glob<{ default: Record<string, unknown> }>('./locales/*/*.json', { eager: true })

export const LANGUAGES = [
  { code: 'en', label: 'English' },
  { code: 'es', label: 'Español' },
] as const
export type Lang = (typeof LANGUAGES)[number]['code']
export const LANG_KEY = 'extensyv-lang'

const resources: Record<string, { translation: Record<string, unknown> }> = {}
for (const [path, mod] of Object.entries(files)) {
  const m = /\.\/locales\/([^/]+)\/([^/]+)\.json$/.exec(path)
  if (!m) continue
  const [, lang, area] = m
  resources[lang] ??= { translation: {} }
  resources[lang].translation[area] = mod.default
}

void i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources,
    fallbackLng: 'en',
    supportedLngs: LANGUAGES.map((l) => l.code),
    nonExplicitSupportedLngs: true,
    load: 'languageOnly',
    interpolation: { escapeValue: false },
    // the backend has no locale field: the choice lives in this browser
    detection: { order: ['localStorage', 'navigator'], lookupLocalStorage: LANG_KEY, caches: ['localStorage'] },
    initAsync: false,
  })

const syncHtml = (lng: string) => {
  if (typeof document !== 'undefined') document.documentElement.lang = lng.split('-')[0]
}
syncHtml(i18n.resolvedLanguage ?? i18n.language ?? 'en')
i18n.on('languageChanged', syncHtml)

/** The active language as a BCP 47 tag for Intl ("en", "es"). */
export const locale = (): string => i18n.resolvedLanguage ?? i18n.language?.split('-')[0] ?? 'en'

export function setLanguage(code: Lang) {
  void i18n.changeLanguage(code)
  try { localStorage.setItem(LANG_KEY, code) } catch { /* private mode */ }
}

/** The active language code, re-rendering when it changes. */
export function useLang(): Lang {
  const { i18n: inst } = useTranslation()
  return ((inst.resolvedLanguage ?? 'en').split('-')[0] as Lang)
}

export default i18n
