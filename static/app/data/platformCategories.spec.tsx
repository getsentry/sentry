import {PREFIX_MATCHED_PLATFORM_KEYS} from './platformCategories';
import {platforms} from './platforms';

describe('platformCategories', () => {
  it('lists every apple, java, node and python platform', () => {
    expect(PREFIX_MATCHED_PLATFORM_KEYS).toEqual(
      platforms
        .map(platform => platform.id)
        .filter(id => /^(apple|java|node|python)/.test(id))
    );
  });
});
