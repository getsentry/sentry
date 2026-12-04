import {t} from 'sentry/locale';

export const REGEX_EXAMPLES = [
  {label: t('IPv4-like address'), value: String.raw`\b(?:\d{1,3}\.){3}\d{1,3}\b`},
  {label: t('Email address'), value: String.raw`[\w.+-]+@[\w-]+(?:\.[\w-]+)+`},
  {label: t('UUID'), value: String.raw`(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}`},
  {label: t('URL'), value: String.raw`https?://[^\s/]+(?:/\S*)?`},
  {
    label: t('Any of several phrases, ignoring case'),
    value: String.raw`(?i)(?:timeout|connection refused)`,
  },
];
