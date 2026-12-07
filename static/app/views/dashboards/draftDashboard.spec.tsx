import {DashboardFixture} from 'sentry-fixture/dashboard';
import {WidgetFixture} from 'sentry-fixture/widget';

import {getDraftDashboardFromHash} from './draftDashboard';

function encodeDraftHash(payload: unknown): string {
  const bytes = new TextEncoder().encode(JSON.stringify(payload));
  const base64 = btoa(String.fromCharCode(...bytes));
  return `#dashboard=${base64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}`;
}

describe('getDraftDashboardFromHash', () => {
  it('returns null without a dashboard param', () => {
    expect(getDraftDashboardFromHash('')).toBeNull();
    expect(getDraftDashboardFromHash('#other=1')).toBeNull();
  });

  it('marks a payload that is not a dashboard as invalid', () => {
    const invalid = {status: 'invalid'};
    expect(getDraftDashboardFromHash('#dashboard=not-base64!')).toEqual(invalid);
    expect(getDraftDashboardFromHash('#dashboard=bm90IGpzb24')).toEqual(invalid);
    expect(getDraftDashboardFromHash(encodeDraftHash({title: 'No widgets'}))).toEqual(
      invalid
    );
    expect(getDraftDashboardFromHash(encodeDraftHash([1, 2]))).toEqual(invalid);
  });

  it('strips saved identifiers so the draft saves as a new dashboard', () => {
    const widget = WidgetFixture({id: '7', dashboardId: '3', title: 'Errors 🐛'});
    const result = getDraftDashboardFromHash(
      encodeDraftHash(
        DashboardFixture([widget], {
          id: '3',
          title: 'Generated dashboard',
          dateCreated: '2024-01-01T00:00:00Z',
          isFavorited: true,
        })
      )
    );
    const draft = result?.status === 'valid' ? result.dashboard : null;

    expect(draft).toEqual(
      expect.objectContaining({id: '', dateCreated: '', title: 'Generated dashboard'})
    );
    expect(draft).not.toHaveProperty('isFavorited');
    expect(draft?.widgets).toHaveLength(1);
    expect(draft?.widgets[0]).toEqual(
      expect.objectContaining({title: 'Errors 🐛', tempId: expect.any(String)})
    );
    expect(draft?.widgets[0]).not.toHaveProperty('id');
    expect(draft?.widgets[0]).not.toHaveProperty('dashboardId');
  });

  it('assigns a layout to widgets without one', () => {
    const result = getDraftDashboardFromHash(
      encodeDraftHash({title: 'Draft', widgets: [WidgetFixture({layout: null})]})
    );
    const draft = result?.status === 'valid' ? result.dashboard : null;

    expect(draft?.widgets[0]?.layout).toEqual(
      expect.objectContaining({x: 0, y: 0, w: expect.any(Number), h: expect.any(Number)})
    );
  });
});
