import {OrganizationFixture} from 'sentry-fixture/organization';

import {orgNeedsSeerTrial} from './orgNeedsSeerTrial';

describe('orgNeedsSeerTrial', () => {
  it('returns true when the org has no Seer plan', () => {
    const organization = OrganizationFixture({features: []});

    expect(orgNeedsSeerTrial(organization)).toBe(true);
  });

  it('returns false when hideAiFeatures is true', () => {
    const organization = OrganizationFixture({features: [], hideAiFeatures: true});

    expect(orgNeedsSeerTrial(organization)).toBe(false);
  });

  it('returns false when seat-based-seer-enabled is present', () => {
    const organization = OrganizationFixture({features: ['seat-based-seer-enabled']});

    expect(orgNeedsSeerTrial(organization)).toBe(false);
  });

  it('returns false when token-billed-seer-enabled is present', () => {
    const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});

    expect(orgNeedsSeerTrial(organization)).toBe(false);
  });

  it('returns false when the org is on the old Seer plan', () => {
    const organization = OrganizationFixture({features: ['seer-added']});

    expect(orgNeedsSeerTrial(organization)).toBe(false);
  });
});
