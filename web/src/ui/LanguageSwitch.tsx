import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select';
import { useLocale } from '../i18n/locale';
import { isSupportedLocale, LOCALE_REGISTRY } from '../i18n/registry';

export function LanguageSwitch() {
  const { locale, setLocale, t } = useLocale();

  return (
    <NativeSelect
      className="lang-select"
      aria-label={t('lang.switchLabel')}
      value={locale}
      onChange={(event) => {
        const next = event.currentTarget.value;
        if (isSupportedLocale(next)) setLocale(next);
      }}
    >
      {LOCALE_REGISTRY.map(({ code, englishName, nativeName }) => (
        <NativeSelectOption key={code} value={code}>
          {code === 'en' ? englishName : `${englishName} (${nativeName})`}
        </NativeSelectOption>
      ))}
    </NativeSelect>
  );
}
