import {parseSearch, Token} from 'sentry/components/searchSyntax/parser';
import {loadRegexPatternValidator} from 'sentry/components/searchSyntax/regexPatternValidator';

import {REGEX_EXAMPLES} from './regexExamples';

describe('REGEX_EXAMPLES', () => {
  it('parses each example back as one valid regex filter when wrapped in a query', async () => {
    const validateRegexPattern = await loadRegexPatternValidator();

    const filters = REGEX_EXAMPLES.map(example =>
      parseSearch(`message://${example.value}//`, {
        allowRegex: true,
        validateRegexPattern,
      })?.filter(token => token.type === Token.FILTER)
    );

    expect(filters).toEqual(
      REGEX_EXAMPLES.map(example => [
        expect.objectContaining({
          invalid: null,
          value: expect.objectContaining({value: example.value}),
        }),
      ])
    );
  });
});
