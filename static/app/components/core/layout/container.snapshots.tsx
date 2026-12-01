import type {ReactNode} from 'react';

import {Container, Flex, type ContainerProps} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {lightTheme, type BorderToken} from '@sentry/scraps/theme';

type TokenTree = {readonly [key: string]: string | TokenTree};

/**
 * Every leaf path of a token object, e.g. `'transparent.neutral.muted'`.
 */
function tokenPaths(tokens: TokenTree, prefix = ''): string[] {
  return Object.entries(tokens).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key;
    return typeof value === 'string' ? [path] : tokenPaths(value, path);
  });
}

function isBorderToken(path: string): path is BorderToken {
  let node: string | TokenTree | undefined = lightTheme.tokens.border;
  for (const segment of path.split('.')) {
    if (node === undefined || typeof node === 'string') {
      return false;
    }
    node = node[segment];
  }
  return typeof node === 'string';
}

const BORDER_COLORS = tokenPaths(lightTheme.tokens.border).filter(isBorderToken);

function Swatch({children, ...props}: ContainerProps & {children: ReactNode}) {
  return (
    <Container padding="md" radius="md" minWidth="96px" {...props}>
      <Text size="sm">{children}</Text>
    </Container>
  );
}

function Gallery({children}: {children: ReactNode}) {
  return (
    <Flex gap="md" padding="md" wrap="wrap" width="560px" background="primary">
      {children}
    </Flex>
  );
}

describe('Container', () => {
  it.snapshot(
    'border colors',
    () => (
      <Gallery>
        {BORDER_COLORS.map(color => (
          <Swatch key={color} borderColor={color}>
            {color}
          </Swatch>
        ))}
      </Gallery>
    ),
    {tags: {area: 'core'}}
  );

  it.snapshot(
    'border sides',
    () => (
      <Gallery>
        <Swatch borderTopColor="primary">top only</Swatch>
        <Swatch borderRightColor="primary">right only</Swatch>
        <Swatch borderBottomColor="primary">bottom only</Swatch>
        <Swatch borderLeftColor="primary">left only</Swatch>
        <Swatch borderColor="primary" borderTopColor="danger.vibrant">
          gray, red top
        </Swatch>
        <Swatch borderColor="primary" borderBottomColor="none">
          gray, no bottom
        </Swatch>
      </Gallery>
    ),
    {tags: {area: 'core'}}
  );

  // The snapshot body is the query container: narrower than `md` (576px) at 480
  // and wider at 800.
  it.snapshot.each([480, 800])(
    'responsive borders at %s',
    width => (
      <Flex gap="md" padding="md" wrap="wrap" width="100%" background="primary">
        <Swatch borderColor={{zero: 'primary', md: 'danger.vibrant'}}>
          {width < 576 ? 'gray' : 'red'}
        </Swatch>
        <Swatch borderBottomColor={{zero: 'primary', md: 'none'}}>
          {width < 576 ? 'gray bottom' : 'no border'}
        </Swatch>
        <Swatch
          borderColor={{zero: 'primary', md: 'danger.vibrant'}}
          borderTopColor="accent.vibrant"
        >
          {width < 576 ? 'gray, purple top' : 'red, purple top'}
        </Swatch>
        <Swatch
          borderColor={{zero: 'primary', md: 'danger.vibrant'}}
          borderTopColor={{zero: 'none', lg: 'accent.vibrant'}}
        >
          {width < 576 ? 'gray, no top' : 'red, purple top'}
        </Swatch>
        <Swatch borderColor={{zero: 'none', md: 'danger.vibrant'}} borderTopColor={{}}>
          {width < 576 ? 'gray top' : 'red'}
        </Swatch>
      </Flex>
    ),
    width => ({viewport: width, tags: {area: 'core'}})
  );
});
