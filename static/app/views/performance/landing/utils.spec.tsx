import {getLandingDisplayFromParam} from './utils';

describe('getLandingDisplayFromParam', () => {
  it('returns undefined without a landing display', () => {
    expect(getLandingDisplayFromParam(undefined)).toBeUndefined();
  });

  it('returns the selected landing display', () => {
    expect(getLandingDisplayFromParam('frontend_other')).toEqual({
      field: 'frontend_other',
      label: 'Frontend',
    });
  });
});
