import {RuleTester} from 'oxlint/plugins-dev';

import {preferTokens} from './preferTokens';

const ruleTester = new RuleTester({languageOptions: {parserOptions: {lang: 'tsx'}}});
const emotion =
  "import styled from '@emotion/styled'; import {css} from '@emotion/react';\n";

const suggestion = (value: string, replacement: string, output: string) => ({
  messageId: 'replaceWithToken' as const,
  data: {value, replacement},
  output,
});

ruleTester.run('prefer-tokens', preferTokens, {
  valid: [
    {
      name: 'theme tokens',
      code: `${emotion}const C = styled.div\`
  padding: \${p => p.theme.space.md};
  background: \${p => p.theme.tokens.background.primary};
\`;`,
    },
    {
      name: 'raw values without a matching token',
      code: `${emotion}const C = styled.div\`
  padding: 7px;
  border-radius: 7px;
  color: #123456;
\`;`,
    },
    {
      name: 'zero values and properties without a token scale',
      code: `${emotion}const C = styled.div\`
  margin: 0;
  padding: 0px;
  width: 8px;
\`;`,
    },
    {
      name: 'tokens from another scale',
      code: `${emotion}const C = styled.div\`
  font-size: 8px;
\`;`,
    },
    {
      name: 'unrelated styled binding',
      code: 'const styled = x => y => y; const C = styled.div`padding: 8px;`;',
    },
    {
      name: 'css directive',
      code: `${emotion}const C = styled.div\`
  /* oxlint-disable-next-line rule-to-test/prefer-tokens */
  padding: 8px;
\`;`,
    },
  ],
  invalid: [
    {
      name: 'spacing in a styled template',
      code: `${emotion}const C = styled.div\`
  padding: 8px;
\`;`,
      errors: [
        {
          messageId: 'useToken',
          data: {value: '8px', tokens: '`theme.space.md`'},
          line: 3,
          column: 11,
          endColumn: 14,
          suggestions: [
            suggestion(
              '8px',
              '${p => p.theme.space.md}',
              `${emotion}const C = styled.div\`
  padding: \${p => p.theme.space.md};
\`;`
            ),
          ],
        },
      ],
    },
    {
      name: 'each matching component of a shorthand, with bracket notation',
      code: `${emotion}const C = styled(Button)\`
  margin: 24px auto 0 4px;
\`;`,
      errors: [
        {
          messageId: 'useToken',
          data: {value: '24px', tokens: '`theme.space.2xl`'},
          suggestions: [
            suggestion(
              '24px',
              "${p => p.theme.space['2xl']}",
              `${emotion}const C = styled(Button)\`
  margin: \${p => p.theme.space['2xl']} auto 0 4px;
\`;`
            ),
          ],
        },
        {
          messageId: 'useToken',
          data: {value: '4px', tokens: '`theme.space.xs`'},
          suggestions: [
            suggestion(
              '4px',
              '${p => p.theme.space.xs}',
              `${emotion}const C = styled(Button)\`
  margin: 24px auto 0 \${p => p.theme.space.xs};
\`;`
            ),
          ],
        },
      ],
    },
    {
      name: 'radius and font size',
      code: `${emotion}const C = styled('span')\`
  border-radius: 6px;
  font-size: 14px;
\`;`,
      errors: [
        {
          messageId: 'useToken',
          data: {value: '6px', tokens: '`theme.radius.md`'},
          suggestions: [
            suggestion(
              '6px',
              '${p => p.theme.radius.md}',
              `${emotion}const C = styled('span')\`
  border-radius: \${p => p.theme.radius.md};
  font-size: 14px;
\`;`
            ),
          ],
        },
        {
          messageId: 'useToken',
          data: {value: '14px', tokens: '`theme.font.size.md`'},
          suggestions: [
            suggestion(
              '14px',
              '${p => p.theme.font.size.md}',
              `${emotion}const C = styled('span')\`
  border-radius: 6px;
  font-size: \${p => p.theme.font.size.md};
\`;`
            ),
          ],
        },
      ],
    },
    {
      name: 'values around a comment',
      code: `${emotion}const C = styled.div\`
  padding: 8px /* gap */ 4px;
\`;`,
      errors: [
        {
          messageId: 'useToken',
          data: {value: '8px', tokens: '`theme.space.md`'},
          line: 3,
          column: 11,
          endColumn: 14,
          suggestions: [
            suggestion(
              '8px',
              '${p => p.theme.space.md}',
              `${emotion}const C = styled.div\`
  padding: \${p => p.theme.space.md} /* gap */ 4px;
\`;`
            ),
          ],
        },
        {
          messageId: 'useToken',
          data: {value: '4px', tokens: '`theme.space.xs`'},
          line: 3,
          column: 25,
          endColumn: 28,
          suggestions: [
            suggestion(
              '4px',
              '${p => p.theme.space.xs}',
              `${emotion}const C = styled.div\`
  padding: 8px /* gap */ \${p => p.theme.space.xs};
\`;`
            ),
          ],
        },
      ],
    },
    {
      name: 'object style template with an interpolation',
      code: `${emotion}const C = styled.div({padding: \`8px \${gap}\`});`,
      errors: [
        {
          messageId: 'useToken',
          data: {value: '8px', tokens: '`theme.space.md`'},
          suggestions: [],
        },
      ],
    },
    {
      name: 'css templates and object styles report without suggestions',
      code: `${emotion}const block = css\`
  gap: 8px;
\`;
const C = styled.div({paddingTop: '8px'});
const el = <div style={{borderRadius: '6px'}} />;`,
      errors: [
        {
          messageId: 'useToken',
          data: {value: '8px', tokens: '`theme.space.md`'},
          suggestions: [],
        },
        {
          messageId: 'useToken',
          data: {value: '8px', tokens: '`theme.space.md`'},
          suggestions: [],
        },
        {
          messageId: 'useToken',
          data: {value: '6px', tokens: '`theme.radius.md`'},
          suggestions: [],
        },
      ],
    },
  ],
});
