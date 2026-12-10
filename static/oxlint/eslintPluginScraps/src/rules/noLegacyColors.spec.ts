import {RuleTester} from 'oxlint/plugins-dev';

import {noLegacyColors} from './noLegacyColors';

const ruleTester = new RuleTester({languageOptions: {parserOptions: {lang: 'tsx'}}});
const filename = '/static/app/components/example.tsx';

ruleTester.run('no-legacy-colors', noLegacyColors, {
  valid: [
    {
      name: 'semantic tokens',
      code: 'const C = styled.div`color: ${p => p.theme.tokens.content.secondary};`;',
      filename,
    },
    {
      name: 'colors on something that is not a theme',
      code: 'const fill = flamegraph.colors.gray500; const {colors} = palette;',
      filename,
    },
    {
      name: 'the theme definition',
      code: 'export const darkTheme = {colors: darkColors}; const c = lightTheme.colors;',
      filename: '/static/packages/scraps/src/theme/theme.tsx',
    },
    {
      name: 'other computed keys and other calls',
      code: "const t = theme['tokens'].content; const c = getPalette().colors;",
      filename,
    },
    {
      name: 'destructuring colors from something that is not a theme',
      code: 'const {colors} = flamegraph; const f = ({config: {colors}}) => colors;',
      filename,
    },
  ],
  invalid: [
    {
      name: 'styled template',
      code: 'const C = styled.div`color: ${p => p.theme.colors.gray500};`;',
      filename,
      errors: [{messageId: 'forbidden', line: 1, column: 35, endColumn: 49}],
    },
    {
      name: 'theme from useTheme, props, and test fixtures',
      code: `const theme = useTheme();
const a = theme.colors.red400;
const b = props.theme.colors.blue400;
const c = useTheme().colors.white;
const d = ThemeFixture().colors.gray400;`,
      filename,
      errors: [
        {messageId: 'forbidden', line: 2},
        {messageId: 'forbidden', line: 3},
        {messageId: 'forbidden', line: 4},
        {messageId: 'forbidden', line: 5},
      ],
    },
    {
      name: 'named themes and computed access',
      code: "const a = lightTheme.colors; const b = theme['colors'].gray100; const c = theme?.colors;",
      filename,
      errors: [
        {messageId: 'forbidden'},
        {messageId: 'forbidden'},
        {messageId: 'forbidden'},
      ],
    },
    {
      name: 'destructured from a theme',
      code: `const {colors} = useTheme();
const {colors: palette} = props.theme;
const Swatch = ({theme: {colors}}) => colors.gray500;`,
      filename,
      errors: [
        {messageId: 'forbidden', line: 1},
        {messageId: 'forbidden', line: 2},
        {messageId: 'forbidden', line: 3},
      ],
    },
  ],
});
