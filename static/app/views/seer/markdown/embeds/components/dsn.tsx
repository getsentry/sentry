import {TextCopyInput} from 'sentry/components/textCopyInput';
import {defineSeerEmbed} from 'sentry/views/seer/markdown/embeds/utils';

export const Dsn = defineSeerEmbed({
  name: 'dsn',
  render({value}, level) {
    switch (level) {
      case 'markdown':
        // Fenced so a paste target cannot linkify the DSN.
        return `\`${value}\``;
      case 'block':
      case 'inline':
        return <TextCopyInput size="xs">{value}</TextCopyInput>;
    }
  },
});
