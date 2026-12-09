import {IconBuilding} from '@sentry/icons/building';
import {IconUser} from '@sentry/icons/user';

import {getSettingsFieldSections} from './settingsCommandPaletteActions';

function getSection(sections: ReturnType<typeof getSettingsFieldSections>, key: string) {
  const section = sections.find(s => s.key === key);
  if (!section) {
    throw new Error(`No field section for ${key}`);
  }
  return section;
}

describe('getSettingsFieldSections', () => {
  it('names shared titles after their scope', () => {
    const sections = getSettingsFieldSections('org-slug');

    expect(getSection(sections, '/settings/:orgId/').title).toBe(
      'Organization Settings › General'
    );
    expect(getSection(sections, '/settings/account/details/').title).toBe(
      'Account Settings › General'
    );
    // Titles unique to one scope are left alone.
    expect(getSection(sections, '/settings/account/notifications/').title).toBe(
      'Notifications'
    );
  });

  it('gives the General pages their scope icon', () => {
    const sections = getSettingsFieldSections('org-slug');
    expect(getSection(sections, '/settings/:orgId/').icon).toEqual(<IconBuilding />);
    expect(getSection(sections, '/settings/account/details/').icon).toEqual(<IconUser />);
  });
});
