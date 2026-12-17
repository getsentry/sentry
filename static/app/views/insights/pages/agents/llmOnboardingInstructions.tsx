import {tct} from 'sentry/locale';

export function ManualInstrumentationNote({docsLink}: {docsLink: React.ReactNode}) {
  return (
    <p>
      {tct(
        'Then follow the [link:manual instrumentation guide] to instrument your AI calls, or let an AI coding agent do it for you.',
        {link: docsLink}
      )}
    </p>
  );
}
