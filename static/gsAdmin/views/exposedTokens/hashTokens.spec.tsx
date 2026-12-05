import {hashTokens} from 'admin/views/exposedTokens/hashTokens';

const LEGACY = 'a'.repeat(64);

describe('hashTokens', () => {
  it('sends the sha256 hex digest of a prefixed token', async () => {
    expect(await hashTokens('sntrys_abc')).toEqual([
      {
        type: 'sntrys_',
        hashes: ['a33490379a66566079097e952a7d661402dfe6590127286d219d35e981833a7a'],
      },
    ]);
  });

  it('sends both forms of a personal token, however it was reported', async () => {
    const both = {
      type: 'sntryu_',
      hashes: [
        'ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb',
        'd7444760f7a6e15108bf26d4a59cf89497b23ad8f5078779932e4b4d25888b9e',
      ].sort(),
    };
    expect(await hashTokens(LEGACY)).toEqual([both]);
    expect(await hashTokens(`sntryu_${LEGACY}`)).toEqual([both]);
    expect(await hashTokens(`${LEGACY}\nsntryu_${LEGACY}`)).toEqual([both]);
  });

  it('finds tokens anywhere in a CSV and drops duplicates', async () => {
    const text = [
      'name,token,owner',
      'ci,sntrys_eyJ0ZXN0IjoxfQ==_abc,someone',
      'deploys,"sntrym_abc"',
      'ci-copy,sntrys_eyJ0ZXN0IjoxfQ==_abc,someone',
    ].join('\n');

    const tokens = await hashTokens(text);

    expect(tokens.map(t => t.type)).toEqual(['sntrys_', 'sntrym_']);
    expect(JSON.stringify(tokens)).not.toContain('abc');
  });
});
