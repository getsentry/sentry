import {legacyLocationDescriptorToTo} from './location';

describe('legacyLocationDescriptorToTo', () => {
  it('clears the search when the query has no serializable values', () => {
    expect(
      legacyLocationDescriptorToTo({
        pathname: '/issues/views/1/',
        search: '?new=true',
        query: {new: undefined},
      })
    ).toEqual({pathname: '/issues/views/1/', search: ''});
  });
});
