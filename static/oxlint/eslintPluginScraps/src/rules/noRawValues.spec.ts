import {RuleTester} from 'oxlint/plugins-dev';

import {noRawValues} from './noRawValues';

const ruleTester = new RuleTester({languageOptions: {parserOptions: {lang: 'tsx'}}});
const emotion =
  "import styled from '@emotion/styled'; import {css} from '@emotion/react';\n";

const error = (value: string, property: string, theme: string) => ({
  messageId: 'forbidden' as const,
  data: {value, property, theme},
});

ruleTester.run('no-raw-values', noRawValues, {
  valid: [
    {
      name: 'theme tokens',
      code: `${emotion}const C = styled.div\`
  color: \${p => p.theme.tokens.content.primary};
  padding: \${p => p.theme.space.md} \${p => p.theme.space.lg};
  border-radius: \${p => p.theme.radius.md};
  font-size: \${p => p.theme.font.size.sm};
\`;`,
    },
    {
      name: 'zero, keywords, and expressions',
      code: `${emotion}const C = styled.div\`
  margin: 0 auto;
  padding: 0px;
  color: inherit;
  background: transparent;
  border-color: currentColor;
  gap: calc(\${p => p.theme.space.md} * 2);
  line-height: 0;
\`;`,
    },
    {
      name: 'color functions that read a variable',
      code: `${emotion}const C = styled.div\`
  color: rgb(var(--color-channels));
  background: hsla(var(--hue), 50%, 50%, 0.5);
\`;`,
    },
    {
      name: 'properties without a token scale',
      code: `${emotion}const C = styled.div\`
  width: 240px;
  height: 1rem;
  top: 8px;
  z-index: 10;
  opacity: 0.5;
  --custom-color: #fff;
\`;`,
    },
    {
      name: 'negative and percentage values',
      code: `${emotion}const C = styled.div\`
  margin-top: -8px;
  border-radius: 50%;
\`;`,
    },
    {
      name: 'border shorthand widths have no token scale',
      code: `${emotion}const C = styled.div\`
  border: 1px solid \${p => p.theme.tokens.border.primary};
\`;`,
    },
    {
      name: 'unrelated styled and css bindings',
      code: 'const styled = x => y => y; const css = x => x; const C = styled.div`color: #fff;`; const s = css`margin: 8px;`;',
    },
    {
      name: 'object styles outside Emotion',
      code: "const config = {color: '#fff', margin: '8px'};",
    },
    {
      name: 'numbers in object styles',
      code: `${emotion}const C = styled.div({padding: 8, fontWeight: 600});`,
    },
    {
      name: 'numeric object values that are not lengths',
      code: `${emotion}const C = styled.div({lineHeight: 1.25});`,
    },
    {
      name: 'line-height keyword',
      code: `${emotion}const C = styled.div\`
  line-height: normal;
\`;`,
    },
    {
      name: 'relative em lengths',
      code: `${emotion}const C = styled.div\`
  font-size: 0.9em;
  line-height: 1em;
  margin-left: 0.5em;
\`;`,
    },
    ...['eslint', 'oxlint'].map(prefix => ({
      name: `${prefix} next-line directive inside CSS`,
      code: `${emotion}const C = styled.div\`
  /* ${prefix}-disable-next-line rule-to-test/no-raw-values */
  color: #fff;
\`;`,
    })),
  ],
  invalid: [
    {
      name: 'colors',
      code: `${emotion}const C = styled.div\`
  color: #FFF;
  background-color: rgba(0, 0, 0, 0.5);
  border-color: hsl(250 100% 66%);
  fill: #7553ff;
\`;`,
      errors: [
        error('#FFF', 'color', 'theme.tokens'),
        error('rgba(0, 0, 0, 0.5)', 'background-color', 'theme.tokens'),
        error('hsl(250 100% 66%)', 'border-color', 'theme.tokens'),
        error('#7553ff', 'fill', 'theme.tokens'),
      ],
    },
    {
      name: 'color inside a shorthand',
      code: `${emotion}const C = styled.div\`
  border: 1px solid #dadadc;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.1);
\`;`,
      errors: [
        {
          ...error('#dadadc', 'border', 'theme.tokens'),
          line: 3,
          column: 20,
          endColumn: 27,
        },
        error('rgba(0, 0, 0, 0.1)', 'box-shadow', 'theme.tokens'),
      ],
    },
    {
      name: 'each component of a spacing shorthand',
      code: `${emotion}const C = styled.div\`
  padding: 8px \${p => p.theme.space.md} 0 1.5rem;
\`;`,
      errors: [
        {...error('8px', 'padding', 'theme.space'), line: 3, column: 11, endColumn: 14},
        {
          ...error('1.5rem', 'padding', 'theme.space'),
          line: 3,
          column: 42,
          endColumn: 48,
        },
      ],
    },
    {
      name: 'radius, border width, and typography',
      code: `${emotion}const C = styled('span')\`
  border-top-left-radius: 6px;
  border-bottom-width: 2px;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.4;
\`;`,
      errors: [
        error('6px', 'border-top-left-radius', 'theme.radius'),
        error('2px', 'border-bottom-width', 'theme.border'),
        error('14px', 'font-size', 'theme.font.size'),
        error('600', 'font-weight', 'theme.font.weight'),
        error('1.4', 'line-height', 'theme.font.lineHeight'),
      ],
    },
    {
      name: 'nested rules, css blocks, and styled components',
      code: `${emotion}const block = css\`
  &:hover {
    margin-inline: 4px;
  }
\`;
const C = styled(Button)\`
  gap: 12px;
\`;`,
      errors: [
        error('4px', 'margin-inline', 'theme.space'),
        error('12px', 'gap', 'theme.space'),
      ],
    },
    {
      name: 'object styles',
      code: `${emotion}const C = styled.div({backgroundColor: '#fff', marginTop: \`8px\`});
const s = css({borderRadius: '4px'});
const el = <div style={{color: '#000'}} css={{padding: '2px 4px'}} />;`,
      errors: [
        {
          ...error('#fff', 'background-color', 'theme.tokens'),
          line: 2,
          column: 40,
          endColumn: 44,
        },
        error('8px', 'margin-top', 'theme.space'),
        error('4px', 'border-radius', 'theme.radius'),
        error('#000', 'color', 'theme.tokens'),
        error('2px', 'padding', 'theme.space'),
        error('4px', 'padding', 'theme.space'),
      ],
    },
    {
      name: 'values around a comment',
      code: `${emotion}const C = styled.div\`
  padding: 8px /* gap */ 4px;
\`;`,
      errors: [
        {...error('8px', 'padding', 'theme.space'), line: 3, column: 11, endColumn: 14},
        {...error('4px', 'padding', 'theme.space'), line: 3, column: 25, endColumn: 28},
      ],
    },
    {
      name: 'value inside a comment',
      code: `${emotion}const C = styled.div\`
  padding: 8px /* was 4px */;
\`;`,
      errors: [error('8px', 'padding', 'theme.space')],
    },
    {
      name: 'strings inside interpolations',
      code: `${emotion}const C = styled.div\`
  color: \${p => (p.on ? '#fff' : '#000')};
  padding: \${p => p.on && '8px'};
\`;`,
      errors: [
        error('#fff', 'color', 'theme.tokens'),
        error('#000', 'color', 'theme.tokens'),
        error('8px', 'padding', 'theme.space'),
      ],
    },
    {
      name: 'template literals inside conditionals',
      code: `${emotion}const C = styled.div\`
  padding: \${p => (p.on ? \`8px\` : \`16px\`)};
\`;
const D = styled.div({color: on && \`#fff\`});`,
      errors: [
        error('8px', 'padding', 'theme.space'),
        error('16px', 'padding', 'theme.space'),
        error('#fff', 'color', 'theme.tokens'),
      ],
    },
    {
      name: 'values after a function and a comma',
      code: `${emotion}const C = styled.div\`
  box-shadow: 0 1px rgba(0, 0, 0, 0.1), 0 2px #fff;
\`;`,
      errors: [
        error('rgba(0, 0, 0, 0.1)', 'box-shadow', 'theme.tokens'),
        error('#fff', 'box-shadow', 'theme.tokens'),
      ],
    },
    {
      name: 'line-height length',
      code: `${emotion}const C = styled.div\`
  line-height: 20px;
\`;`,
      errors: [error('20px', 'line-height', 'theme.font.lineHeight')],
    },
    {
      name: 'object style template with an interpolation',
      code: `${emotion}const C = styled.div({padding: \`8px \${gap}\`});`,
      errors: [error('8px', 'padding', 'theme.space')],
    },
    {
      name: 'aliased styled import',
      code: `import emotionStyled from '@emotion/styled';
const C = emotionStyled.div\`color: #333;\`;`,
      errors: [error('#333', 'color', 'theme.tokens')],
    },
  ],
});
