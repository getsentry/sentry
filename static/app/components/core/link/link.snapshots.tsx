import {ExternalLink, Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

describe('Link', () => {
  function Wrapper({children}: {children: React.ReactNode}) {
    // Padding prevents rootElement.screenshot() from clipping the focus ring.
    return <div style={{padding: 8}}>{children}</div>;
  }

  it.snapshot(
    'default',
    () => (
      <Wrapper>
        <Link to="/issues/">Link</Link>
      </Wrapper>
    ),
    {tags: {area: 'core'}}
  );

  it.snapshot(
    'hover',
    () => (
      <Wrapper>
        <Link to="/issues/">Link</Link>
      </Wrapper>
    ),
    {tags: {state: 'hover', area: 'core'}, interaction: {hover: 'a'}}
  );

  it.snapshot(
    'disabled',
    () => (
      <Wrapper>
        <Link to="/issues/" disabled>
          Link
        </Link>
      </Wrapper>
    ),
    {tags: {disabled: 'true', area: 'core'}}
  );

  it.snapshot(
    'external',
    () => (
      <Wrapper>
        <ExternalLink href="https://example.com/">External link</ExternalLink>
      </Wrapper>
    ),
    {tags: {external: 'true', area: 'core'}}
  );

  it.snapshot(
    'underline',
    () => (
      <Wrapper>
        <Text>
          Read the{' '}
          <Link to="/issues/" underline>
            setup guide
          </Link>{' '}
          or the{' '}
          <ExternalLink href="https://example.com/" underline>
            external docs
          </ExternalLink>
          .
        </Text>
      </Wrapper>
    ),
    {tags: {underline: 'true', area: 'core'}}
  );
});
