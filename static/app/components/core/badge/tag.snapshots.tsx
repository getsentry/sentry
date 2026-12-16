import {Tag, type TagProps} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Container} from '@sentry/scraps/layout';

// The snapshot mock skips the trigger styles that draw the dotted underline.
jest.unmock('@sentry/scraps/tooltip');

describe('Tag', () => {
  it.snapshot.each<TagProps['variant']>([
    'muted',
    'success',
    'danger',
    'warning',
    'info',
    'promotion',
  ])(
    '%s with inherited InfoText',
    variant => (
      <Container padding="md">
        <Tag variant={variant}>
          <InfoText variant="inherit" title="Status details">
            {variant}
          </InfoText>
        </Tag>
      </Container>
    ),
    variant => ({tags: {variant, area: 'core'}})
  );
});
