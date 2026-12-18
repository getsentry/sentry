import {Fragment} from 'react';
import {IconStar} from '@sentry/icons/star';
import {expectTypeOf} from 'expect-type';
import {UserFixture} from 'sentry-fixture/user';
import type {DistributedOmit} from 'type-fest';

import {
  isInaccessible,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {Tag} from '@sentry/scraps/badge';
import {DateTimeProvider} from '@sentry/scraps/dateTime';
import type {
  EntityHeaderMetadataItemProps,
  EntityHeaderMetadataListEntry,
  EntityHeaderPeopleProps,
  EntityHeaderProps,
  EntityHeaderStatProps,
} from '@sentry/scraps/entityHeader';
import {EntityHeader} from '@sentry/scraps/entityHeader';
import {ContainerQueryContext} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import type {AvatarUser} from 'sentry/types/user';

describe('EntityHeader', () => {
  describe('title', () => {
    it('renders the title as an h2, leaving the h1 to the TopBar', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'anonymous@example.com'}}
        />
      );

      // The descriptor is read before the value, so heading navigation lands on
      // "Replay user, anonymous@example.com" rather than a bare email address.
      expect(
        screen.getByRole('heading', {
          name: 'Replay user, anonymous@example.com',
          level: 2,
        })
      ).toBeInTheDocument();
      expect(screen.getByText('anonymous@example.com')).toBeVisible();

      // The page's single h1 lives in the TopBar title slot, so the header must
      // not introduce a competing one.
      const header = screen.getByRole('banner');
      expect(within(header).queryByRole('heading', {level: 1})).not.toBeInTheDocument();
    });

    it('renders a text title with nothing to navigate to', () => {
      render(
        <EntityHeader title={{type: 'text', label: 'Replay user', value: 'Session'}} />
      );

      expect(
        screen.getByRole('heading', {level: 2, name: 'Replay user, Session'})
      ).toBeVisible();
      expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('names a link title from its label and its value', () => {
      render(
        <EntityHeader
          title={{
            type: 'link',
            label: 'Replay user',
            value: 'Session',
            to: '/replays/?query=user.email%3A%22me%40example.com%22',
          }}
        />
      );

      // The anchor wraps the heading rather than sitting inside it: `ellipsis`
      // puts `overflow: hidden` on the heading, which would clip the focus
      // ring the other way round. The heading keeps the name it has as plain
      // text and the link carries the same one, so a links list reads
      // "Replay user, Session" rather than a bare value.
      const link = screen.getByRole('link', {name: 'Replay user, Session'});
      expect(link).toHaveAttribute(
        'href',
        '/replays/?query=user.email%3A%22me%40example.com%22'
      );
      expect(
        within(link).getByRole('heading', {level: 2, name: 'Replay user, Session'})
      ).toBeVisible();
    });

    it('opens an external link title in a new tab', () => {
      render(
        <EntityHeader
          title={{
            type: 'link',
            label: 'Branch',
            value: 'seer/spans-table',
            externalHref: 'https://github.com/getsentry/sentry/tree/seer/spans-table',
          }}
        />
      );

      const link = screen.getByRole('link', {name: 'Branch, seer/spans-table'});
      expect(link).toHaveAttribute(
        'href',
        'https://github.com/getsentry/sentry/tree/seer/spans-table'
      );
      expect(link).toHaveAttribute('target', '_blank');
      expect(
        within(link).getByRole('heading', {level: 2, name: 'Branch, seer/spans-table'})
      ).toBeVisible();
    });

    it('renders tags beside the title and hides the leading graphic from AT', () => {
      render(
        <EntityHeader
          title={{
            type: 'text',
            label: 'Replay user',
            value: 'Session',
            leadingGraphic: {type: 'platform', platform: 'javascript'},
            tags: [
              <Tag key="live" variant="success">
                {'Live'}
              </Tag>,
            ],
          }}
        />
      );

      const heading = screen.getByRole('heading', {level: 2});
      expect(within(heading).getByText('Session')).toBeInTheDocument();
      expect(screen.getByText('Live')).toBeInTheDocument();
      // The title already names the entity, so an unlabelled graphic repeats
      // nothing and stays out of the accessibility tree.
      expect(screen.queryByRole('img')).not.toBeInTheDocument();
    });

    it('exposes a labelled leading graphic, with its tooltip', async () => {
      render(
        <EntityHeader
          title={{
            type: 'text',
            label: 'Trace',
            value: 'Trace 8f2c1a',
            leadingGraphic: {
              type: 'project',
              projects: [
                {slug: 'frontend', platform: 'javascript'},
                {slug: 'backend', platform: 'python'},
              ],
              label: '2 projects',
              tooltip: 'frontend, backend',
            },
          }}
        />
      );

      // Which projects a trace touched is not in the title, so here the graphic
      // carries meaning and has to be reachable.
      const graphic = screen.getByRole('img', {name: '2 projects'});

      await userEvent.hover(graphic);
      expect(await screen.findByText('frontend, backend')).toBeInTheDocument();
    });

    it('opens a labelled leading graphic tooltip from the keyboard', async () => {
      render(
        <EntityHeader
          title={{
            type: 'text',
            label: 'Trace',
            value: 'Trace 8f2c1a',
            leadingGraphic: {
              type: 'project',
              projects: [
                {slug: 'frontend', platform: 'javascript'},
                {slug: 'backend', platform: 'python'},
              ],
              label: '2 projects',
              tooltip: 'frontend, backend',
            },
          }}
        />
      );

      await userEvent.tab();
      expect(screen.getByRole('img', {name: '2 projects'})).toHaveFocus();
      expect(await screen.findByText('frontend, backend')).toBeInTheDocument();
    });

    it('falls back to the generic tile when no project has a known platform', () => {
      render(
        <EntityHeader
          title={{
            type: 'text',
            label: 'Trace',
            value: 'GET /api/',
            leadingGraphic: {
              type: 'project',
              projects: [{slug: 'backend'}],
              label: '1 project',
            },
          }}
        />
      );

      // Not an empty 24px box, and not a named image with nothing in it.
      const graphic = screen.getByRole('img', {name: '1 project'});
      expect(graphic.querySelector('img')).toBeInTheDocument();
    });

    it('renders no project graphic when no platform is known', () => {
      render(
        <EntityHeader
          title={{
            type: 'text',
            label: 'Trace',
            value: 'Trace 8f2c1a',
            leadingGraphic: {type: 'project', projects: [{slug: 'frontend'}]},
          }}
        />
      );

      expect(screen.getByRole('heading', {level: 2})).toBeInTheDocument();
      expect(screen.queryByRole('img')).not.toBeInTheDocument();
    });

    it('drops null tag entries', () => {
      const isLive = false;
      render(
        <EntityHeader
          title={{
            type: 'text',
            label: 'Replay user',
            value: 'Session',
            tags: [
              isLive ? (
                <Tag key="live" variant="success">
                  {'Live'}
                </Tag>
              ) : null,
              <Tag key="mobile" variant="muted">
                {'Mobile'}
              </Tag>,
            ],
          }}
        />
      );

      expect(screen.getByText('Mobile')).toBeInTheDocument();
      expect(screen.queryByText('Live')).not.toBeInTheDocument();
    });

    describe('when the value is truncated', () => {
      const longValue = 'a-very-long-replay-user@example.com';

      // jsdom lays nothing out, so only the heading is made to overflow; a
      // prototype-wide overflow would also truncate every other element.
      function mockTitleOverflow(isOverflowing: boolean) {
        jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(100);
        jest.spyOn(Element.prototype, 'scrollWidth', 'get').mockImplementation(function (
          this: Element
        ) {
          return this.tagName === 'H2' && isOverflowing ? 200 : 100;
        });
      }

      afterEach(() => {
        jest.restoreAllMocks();
      });

      it('shows the full text title on hover and keyboard focus', async () => {
        mockTitleOverflow(true);
        render(
          <EntityHeader title={{type: 'text', label: 'Replay user', value: longValue}} />
        );

        const heading = screen.getByRole('heading', {
          level: 2,
          name: `Replay user, ${longValue}`,
        });
        await userEvent.tab();
        expect(heading).toHaveFocus();
        // The tooltip repeats the value, so there is a second copy on screen.
        await waitFor(() => expect(screen.getAllByText(longValue)).toHaveLength(2));

        await userEvent.tab();
        expect(document.body).toHaveFocus();
        // Closed first, so the hover below has to open it again.
        await waitFor(() => expect(screen.getAllByText(longValue)).toHaveLength(1));
        await userEvent.hover(heading);
        await waitFor(() => expect(screen.getAllByText(longValue)).toHaveLength(2));
      });

      it('shows the full link title on focus without a second tab stop', async () => {
        mockTitleOverflow(true);
        render(
          <EntityHeader
            title={{
              type: 'link',
              label: 'Replay user',
              value: longValue,
              to: '/replays/',
            }}
          />
        );

        const link = screen.getByRole('link', {name: `Replay user, ${longValue}`});
        expect(within(link).getByRole('heading', {level: 2})).not.toHaveAttribute(
          'tabindex'
        );

        await userEvent.tab();
        expect(link).toHaveFocus();
        await waitFor(() => expect(screen.getAllByText(longValue)).toHaveLength(2));

        await userEvent.tab();
        expect(document.body).toHaveFocus();
      });

      it('leaves a title that fits without a tooltip or a tab stop', async () => {
        mockTitleOverflow(false);
        render(
          <EntityHeader title={{type: 'text', label: 'Replay user', value: longValue}} />
        );

        const heading = screen.getByRole('heading', {level: 2});
        expect(heading).not.toHaveAttribute('tabindex');

        await userEvent.hover(heading);
        expect(screen.getAllByText(longValue)).toHaveLength(1);
      });

      it('leaves a link title that fits without a tooltip', async () => {
        mockTitleOverflow(false);
        render(
          <EntityHeader
            title={{
              type: 'link',
              label: 'Replay user',
              value: longValue,
              to: '/replays/',
            }}
          />
        );

        const link = screen.getByRole('link', {name: `Replay user, ${longValue}`});
        await userEvent.hover(link);
        expect(screen.getAllByText(longValue)).toHaveLength(1);
      });
    });
  });

  describe('stats and metadata', () => {
    it('names a label link by its label, leaving the count beside it', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {
                  type: 'link',
                  content: 'Dead Clicks',
                  to: '/replays/1/?t_main=breadcrumbs',
                },
                value: 4,
              },
              {label: 'Rage Clicks', value: 0},
            ],
          }}
        />
      );

      // The label navigates, so a links list reads "Dead Clicks" rather than
      // a bare "4". The count sits beside it in the same list item.
      const link = screen.getByRole('link', {name: 'Dead Clicks'});
      expect(link).toHaveAttribute('href', '/replays/1/?t_main=breadcrumbs');
      expect(link).not.toHaveAttribute('aria-label');
      expect(link).not.toHaveTextContent('4');

      // The count is read as itself, not hidden behind the link's name.
      expect(screen.getByText('4')).not.toHaveAttribute('aria-hidden');

      // A text stat links nothing at all.
      expect(screen.getByText('Rage Clicks')).toBeInTheDocument();
      expect(screen.queryByRole('link', {name: 'Rage Clicks'})).not.toBeInTheDocument();
    });

    it('reads the label before the value in every kind of stat', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {label: 'Text', value: 1},
              {label: {type: 'link', content: 'Link', to: '/a/'}, value: 2},
              {label: {type: 'text', content: 'Label tip', tooltip: 'About'}, value: 3},
              {label: 'Value tip', value: {type: 'text', content: 4, tooltip: 'Split'}},
              {
                label: {type: 'link', content: 'Both tips', to: '/b/', tooltip: 'About'},
                value: {type: 'text', content: 5, tooltip: 'Split'},
              },
              {label: 'Value link', value: {type: 'link', content: 6, to: '/c/'}},
              {
                label: {type: 'link', content: 'Both links', to: '/d/'},
                value: {type: 'link', content: 7, to: '/d/'},
              },
            ],
          }}
        />
      );

      // A number is never read before what it counts.
      const items = within(screen.getByRole('list', {name: 'Replay stats'})).getAllByRole(
        'listitem'
      );
      expect(items[0]).toHaveTextContent(/^Text1$/);
      expect(items[1]).toHaveTextContent(/^Link2$/);
      expect(items[2]).toHaveTextContent(/^Label tip3$/);
      expect(items[3]).toHaveTextContent(/^Value tip4$/);
      expect(items[4]).toHaveTextContent(/^Both tips5$/);
      expect(items[5]).toHaveTextContent(/^Value link6$/);
      expect(items[6]).toHaveTextContent(/^Both links7$/);
    });

    it('visits each tooltip in turn, label first, each opening its own', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {
                  type: 'text',
                  content: 'Errors',
                  tooltip: 'Errors recorded during this replay',
                },
                value: {type: 'text', content: 3, tooltip: 'From 2 projects'},
              },
            ],
          }}
        />
      );

      await userEvent.tab();
      expect(screen.getByText('Errors')).toHaveFocus();
      expect(
        await screen.findByText('Errors recorded during this replay')
      ).toBeInTheDocument();
      expect(screen.queryByText('From 2 projects')).not.toBeInTheDocument();

      await userEvent.tab();
      expect(screen.getByText('3')).toHaveFocus();
      expect(await screen.findByText('From 2 projects')).toBeInTheDocument();
    });

    it('lets a link stat carry a value tooltip after the link', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {type: 'link', content: 'Errors', to: '/replays/1/?t_main=errors'},
                value: {type: 'text', content: 3, tooltip: 'From 2 projects'},
              },
            ],
          }}
        />
      );

      await userEvent.tab();
      expect(screen.getByRole('link', {name: 'Errors'})).toHaveFocus();

      // The value is its own trigger, not nested inside the anchor.
      await userEvent.tab();
      const value = screen.getByText('3');
      expect(value).toHaveFocus();
      expect(screen.getByRole('link', {name: 'Errors'})).not.toContainElement(value);
      expect(await screen.findByText('From 2 projects')).toBeInTheDocument();
    });

    it('explains a stat label through a tooltip without restyling it', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {
                  type: 'text',
                  content: 'Dead Clicks',
                  tooltip: 'A click that did not change anything.',
                },
                value: 4,
              },
            ],
          }}
        />
      );

      await userEvent.hover(screen.getByText('Dead Clicks'));
      expect(
        await screen.findByText('A click that did not change anything.')
      ).toBeInTheDocument();
    });

    it('carries a breakdown in the value tooltip rather than in the row', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: 'Errors',
                value: {
                  type: 'text',
                  content: 3,
                  tooltip: (
                    <Fragment>
                      <Tooltip.Header>Errors</Tooltip.Header>
                      <Tooltip.Grid columns="1fr max-content">
                        <Tooltip.Row trailingItems={<span>2</span>}>
                          <span>javascript</span>
                        </Tooltip.Row>
                        <Tooltip.Row trailingItems={<span>1</span>}>
                          <span>python</span>
                        </Tooltip.Row>
                      </Tooltip.Grid>
                    </Fragment>
                  ),
                },
              },
            ],
          }}
        />
      );

      expect(screen.getByText('3')).toBeInTheDocument();
      expect(screen.queryByText('javascript')).not.toBeInTheDocument();

      await userEvent.hover(screen.getByText('3'));
      expect(await screen.findByText('javascript')).toBeInTheDocument();
      expect(screen.getByText('python')).toBeInTheDocument();
    });

    it('attaches a label tooltip to the link rather than nesting a tab stop', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {
                  type: 'link',
                  content: 'Errors',
                  to: '/replays/1/?t_main=errors',
                  tooltip: 'Errors recorded during this replay',
                },
                value: 3,
              },
            ],
          }}
        />
      );

      const link = screen.getByRole('link', {name: 'Errors'});
      expect(link).toHaveAttribute('href', '/replays/1/?t_main=errors');

      // The link is the only tab stop; InfoText would add a second one inside
      // the anchor.
      await userEvent.tab();
      expect(link).toHaveFocus();
      await userEvent.tab();
      expect(link).not.toHaveFocus();
      expect(document.body).toHaveFocus();

      await userEvent.hover(link);
      expect(
        await screen.findByText('Errors recorded during this replay')
      ).toBeInTheDocument();
    });

    it('keeps the same element when a link stat receives its value', () => {
      const {rerender} = render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {type: 'link', content: 'Errors', to: '/replays/1/?t_main=errors'},
                value: 0,
              },
            ],
          }}
        />
      );
      const before = screen.getByRole('link', {name: 'Errors'});
      expect(screen.getByRole('listitem')).toHaveTextContent(/^Errors0$/);

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {type: 'link', content: 'Errors', to: '/replays/1/?t_main=errors'},
                value: 3,
              },
            ],
          }}
        />
      );

      expect(screen.getByRole('link', {name: 'Errors'})).toBe(before);
      expect(screen.getByRole('listitem')).toHaveTextContent(/^Errors3$/);
    });

    it('names a value link by its own text, after the label', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          stats={{
            label: 'Conversation stats',
            items: [
              {
                label: 'Errors',
                value: {type: 'link', content: 7, to: '/explore/traces/?query=errors'},
              },
            ],
          }}
        />
      );

      // Nothing is renamed: the link reads "7", and the label beside it in the
      // same list item says what it counts.
      const link = screen.getByRole('link', {name: '7'});
      expect(link).toHaveAttribute('href', '/explore/traces/?query=errors');
      expect(link).not.toHaveAttribute('aria-label');
      expect(screen.queryByRole('link', {name: 'Errors'})).not.toBeInTheDocument();
      expect(screen.getByRole('listitem')).toHaveTextContent(/^Errors7$/);
    });

    it('attaches a value tooltip to the value link rather than nesting a tab stop', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          stats={{
            label: 'Conversation stats',
            items: [
              {
                label: 'Errors',
                value: {
                  type: 'link',
                  content: 7,
                  to: '/explore/traces/?query=errors',
                  tooltip: 'From 2 tools',
                },
              },
            ],
          }}
        />
      );

      const link = screen.getByRole('link', {name: '7'});

      await userEvent.tab();
      expect(link).toHaveFocus();
      expect(await screen.findByText('From 2 tools')).toBeInTheDocument();

      await userEvent.tab();
      expect(document.body).toHaveFocus();
    });

    it('lets both halves link, visiting the label first', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {type: 'link', content: 'Errors', to: '/replays/1/?t_main=errors'},
                value: {type: 'link', content: 3, to: '/issues/?query=replay'},
              },
            ],
          }}
        />
      );

      const label = screen.getByRole('link', {name: 'Errors'});
      const value = screen.getByRole('link', {name: '3'});
      expect(label).toHaveAttribute('href', '/replays/1/?t_main=errors');
      expect(value).toHaveAttribute('href', '/issues/?query=replay');
      expect(label).not.toContainElement(value);

      await userEvent.tab();
      expect(label).toHaveFocus();
      await userEvent.tab();
      expect(value).toHaveFocus();
    });

    it('opens an external stat link in a new tab, on either half', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Build', value: '1.0.0'}}
          stats={{
            label: 'Build stats',
            items: [
              {
                label: {
                  type: 'link',
                  content: 'Install Size',
                  externalHref: 'https://docs.sentry.io/size/',
                },
                value: {
                  type: 'link',
                  content: '12 MB',
                  externalHref: 'https://github.com/getsentry/sentry/pull/1',
                },
              },
            ],
          }}
        />
      );

      const label = screen.getByRole('link', {name: 'Install Size'});
      expect(label).toHaveAttribute('href', 'https://docs.sentry.io/size/');
      expect(label).toHaveAttribute('target', '_blank');

      const value = screen.getByRole('link', {name: '12 MB'});
      expect(value).toHaveAttribute('href', 'https://github.com/getsentry/sentry/pull/1');
      expect(value).toHaveAttribute('target', '_blank');
    });

    it('calls each half its own click handler', async () => {
      const onLabelClick = jest.fn();
      const onValueClick = jest.fn();

      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {
                  type: 'link',
                  content: 'Errors',
                  to: '/replays/1/?t_main=errors',
                  onClick: onLabelClick,
                },
                value: {
                  type: 'link',
                  content: 3,
                  to: '/issues/?query=replay',
                  onClick: onValueClick,
                },
              },
            ],
          }}
        />
      );

      await userEvent.click(screen.getByRole('link', {name: 'Errors'}));
      expect(onLabelClick).toHaveBeenCalledTimes(1);
      expect(onValueClick).not.toHaveBeenCalled();

      await userEvent.click(screen.getByRole('link', {name: '3'}));
      expect(onValueClick).toHaveBeenCalledTimes(1);
      expect(onLabelClick).toHaveBeenCalledTimes(1);
    });

    it('calls the click handler of an external link half', async () => {
      const onClick = jest.fn();

      render(
        <EntityHeader
          title={{type: 'text', label: 'Build', value: '1.0.0'}}
          stats={{
            label: 'Build stats',
            items: [
              {
                label: 'Install Size',
                value: {
                  type: 'link',
                  content: '12 MB',
                  externalHref: 'https://github.com/getsentry/sentry/pull/1',
                  onClick,
                },
              },
            ],
          }}
        />
      );

      await userEvent.click(screen.getByRole('link', {name: '12 MB'}));
      expect(onClick).toHaveBeenCalledTimes(1);
    });

    it('passes the click event to a link half, so it can prevent navigation', async () => {
      const {router} = render(
        <EntityHeader
          title={{type: 'text', label: 'Investigation', value: 'Checkout errors'}}
          stats={{
            label: 'Investigation stats',
            items: [
              {
                label: 'Findings',
                value: {
                  type: 'link',
                  content: 4,
                  to: {hash: '#findings'},
                  onClick: event => event.preventDefault(),
                },
              },
            ],
          }}
        />,
        {initialRouterConfig: {location: {pathname: '/investigations/1/'}}}
      );

      await userEvent.click(screen.getByRole('link', {name: '4'}));
      expect(router.location.hash).toBe('');
    });

    it('passes the click event to an external link half', async () => {
      const onClick = jest.fn((event: React.MouseEvent<HTMLAnchorElement>) =>
        event.preventDefault()
      );

      render(
        <EntityHeader
          title={{type: 'text', label: 'Build', value: '1.0.0'}}
          stats={{
            label: 'Build stats',
            items: [
              {
                label: 'Install Size',
                value: {
                  type: 'link',
                  content: '12 MB',
                  externalHref: 'https://github.com/getsentry/sentry/pull/1',
                  onClick,
                },
              },
            ],
          }}
        />
      );

      await userEvent.click(screen.getByRole('link', {name: '12 MB'}));
      expect(onClick).toHaveBeenCalledWith(
        expect.objectContaining({defaultPrevented: true})
      );
    });

    it('keeps the same element when a value link receives its value', () => {
      const build = (content: number): EntityHeaderProps => ({
        title: {type: 'text', label: 'Replay user', value: 'Session'},
        stats: {
          label: 'Replay stats',
          items: [
            {
              label: 'Errors',
              value: {type: 'link', content, to: '/issues/?query=replay'},
            },
          ],
        },
      });

      const {rerender} = render(<EntityHeader {...build(0)} />);
      const before = screen.getByRole('link', {name: '0'});

      rerender(<EntityHeader {...build(3)} />);

      expect(screen.getByRole('link', {name: '3'})).toBe(before);
    });

    it('drops null entries so callers can inline conditionals', () => {
      const isVideoReplay = true;
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              isVideoReplay ? null : {label: 'Dead Clicks', value: 4},
              {label: 'Errors', value: 2},
            ],
          }}
          metadata={{
            label: 'Replay properties',
            items: [
              {label: 'Browser', type: 'text', value: 'Chrome 144'},
              isVideoReplay
                ? null
                : {label: 'Operating system', type: 'text', value: 'Windows >=10'},
            ],
          }}
        />
      );

      expect(screen.getByText('Errors')).toBeInTheDocument();
      expect(screen.getByText('Chrome 144')).toBeInTheDocument();
      expect(screen.queryByText('Dead Clicks')).not.toBeInTheDocument();
      expect(screen.queryByText('Windows >=10')).not.toBeInTheDocument();
    });

    it('keeps a later stat mounted when an earlier conditional stat appears', () => {
      function TestHeader({showViewers}: {showViewers: boolean}) {
        return (
          <EntityHeader
            title={{type: 'text', label: 'Replay user', value: 'Session'}}
            stats={{
              label: 'Replay stats',
              items: [
                showViewers ? {label: 'Seen By', value: 2} : null,
                {label: 'Note', value: 7},
              ],
            }}
          />
        );
      }

      const {rerender} = render(<TestHeader showViewers={false} />);

      // Keyed by position in the filtered array, the later stat's key would
      // shift from 0 to 1 when the earlier one appears, and React would
      // replace its node rather than move it.
      const noteBefore = screen.getByText('Note');

      rerender(<TestHeader showViewers />);

      expect(screen.getByText('Seen By')).toBeInTheDocument();
      expect(screen.getByText('Note')).toBe(noteBefore);
    });

    it('holds space for people while they load, then renders the avatars', () => {
      const users = [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})];

      const {rerender} = render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users: [], isLoading: true, label: 'Viewed by'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.getByTestId('loading-placeholder')).toBeInTheDocument();

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users, label: 'Viewed by'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.queryByTestId('loading-placeholder')).not.toBeInTheDocument();
      expect(screen.getByText('Errors')).toBeInTheDocument();
    });

    it('names the relationship rather than leaving the avatars unexplained', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})],
            label: 'Viewed by',
          }}
        />
      );

      // A bare stack of faces does not say what it represents.
      await userEvent.hover(screen.getByTestId('letter_avatar-avatar'));
      expect(await screen.findByText('Viewed by')).toBeInTheDocument();
      expect(screen.getByText('Alice (alice@example.com)')).toBeInTheDocument();
    });

    it('reads the people out by name rather than as a stack of initials', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [
              UserFixture({id: '1', name: 'Alice'}),
              UserFixture({id: '2', name: 'Bob'}),
            ],
            label: 'Viewed by',
          }}
        />
      );

      // Most people have no uploaded avatar, and a letter avatar reaches the
      // tree as initials with an unreliable name. The avatars are not focusable
      // either, so their tooltips are mouse-only. Naming everyone as text fixes
      // all of that, and does not rely on a `group` role being announced.
      expect(screen.getByText('Viewed by: Alice, Bob')).toBeInTheDocument();

      // And the stack itself is decorative now the names are spoken.
      const stack = screen
        .getAllByTestId('letter_avatar-avatar')[0]!
        .closest('[aria-hidden]');
      expect(stack).toBeInTheDocument();
    });

    it('names both rows, so neither is a run of loose strings', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          metadata={{
            label: 'Replay properties',
            items: [
              {
                label: 'Browser',
                type: 'text',
                value: 'Chrome',
                secondary: {label: 'version', value: '144'},
              },
            ],
          }}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.getByRole('list', {name: 'Replay properties'})).toBeInTheDocument();
      expect(screen.getByRole('list', {name: 'Replay stats'})).toBeInTheDocument();

      // A metadata item is one stop, named from everything in it. Marking the
      // label and value as a term and its definition made VoiceOver narrate
      // the pairing — "term", "selectable list item", "end of term" — before
      // ever reaching the value.
      expect(screen.queryByRole('term')).not.toBeInTheDocument();
      const [property] = screen.getAllByRole('listitem');
      expect(property).toHaveTextContent('Browser');
      expect(property).toHaveTextContent('Chrome');
    });

    it('keeps people beside the stats list rather than inside it', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users: [UserFixture({id: '1', name: 'Alice'})], label: 'Viewed by'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      // A list named for its stats cannot hold something that is not one.
      const statsList = screen.getByRole('list', {name: 'Replay stats'});
      expect(within(statsList).getAllByRole('listitem')).toHaveLength(1);
      expect(within(statsList).queryByText(/Viewed by/)).not.toBeInTheDocument();
      expect(screen.getByText('Viewed by: Alice')).toBeInTheDocument();
    });

    it('renders people with no stats, and stats with no people', () => {
      const users = [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})];

      const {rerender} = render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users, label: 'Viewed by'}}
        />
      );

      expect(screen.getByText('Viewed by: Alice')).toBeInTheDocument();

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.queryByText(/Viewed by/)).not.toBeInTheDocument();
      expect(screen.getByText('Errors')).toBeInTheDocument();
    });

    it('renders nothing for people once they resolve to nobody', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users: [], label: 'Viewed by'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.queryByTestId('loading-placeholder')).not.toBeInTheDocument();
      expect(screen.queryByText(/Viewed by/)).not.toBeInTheDocument();
    });

    it('reads each description after its name', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [
              UserFixture({id: '1', name: 'Alice'}),
              UserFixture({id: '2', name: 'Bob'}),
            ],
            label: 'Viewed by',
            getUserStatus: user =>
              user.id === '1'
                ? {description: 'viewing now'}
                : {variant: 'muted', description: 'viewed 2 hours ago'},
          }}
        />
      );

      // Muted avatars must not carry meaning on their own, so the difference is
      // read out as text.
      expect(
        screen.getByText('Viewed by: Alice (viewing now), Bob (viewed 2 hours ago)')
      ).toBeInTheDocument();
    });

    it('reads out the people who are not loaded', () => {
      const users = [
        UserFixture({id: '1', name: 'Alice'}),
        UserFixture({id: '2', name: 'Bob'}),
      ];

      const {rerender} = render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users, label: 'Viewed by', total: 5}}
        />
      );

      expect(screen.getByText('Viewed by: Alice, Bob, and 3 others')).toBeInTheDocument();

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users, label: 'Viewed by', total: 3}}
        />
      );

      expect(screen.getByText('Viewed by: Alice, Bob, and 1 other')).toBeInTheDocument();
    });

    it('reads no extra count when total equals the loaded people', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [
              UserFixture({id: '1', name: 'Alice'}),
              UserFixture({id: '2', name: 'Bob'}),
            ],
            label: 'Viewed by',
            total: 2,
          }}
        />
      );

      expect(screen.getByText('Viewed by: Alice, Bob')).toBeInTheDocument();
    });

    it('counts the people who are not loaded in the overflow chip', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [
              UserFixture({id: '1', name: 'Alice'}),
              UserFixture({id: '2', name: 'Bob'}),
              UserFixture({id: '3', name: 'Carol'}),
            ],
            label: 'Viewed by',
            maxVisibleAvatars: 2,
            total: 10,
          }}
        />
      );

      expect(screen.getByText('+8')).toBeInTheDocument();
    });

    it('asks for the status of each person it names and draws', () => {
      const users = [
        UserFixture({id: '1', name: 'Alice'}),
        UserFixture({id: '2', name: 'Bob'}),
      ];
      const getUserStatus = jest.fn(() => ({
        variant: 'muted' as const,
        description: 'viewed earlier',
      }));

      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users, label: 'Viewed by', getUserStatus}}
        />
      );

      expect(getUserStatus).toHaveBeenCalledWith(users[0]);
      expect(getUserStatus).toHaveBeenCalledWith(users[1]);
    });

    it('hands the callbacks the very user objects it was given', () => {
      const users = [
        UserFixture({id: '1', name: 'Alice'}),
        UserFixture({id: '2', name: 'Bob'}),
      ];
      const getUserStatus = jest.fn((_user: AvatarUser) => ({
        description: 'viewing now',
      }));
      const renderTooltip = jest.fn((_user: AvatarUser) => (
        <Tooltip.Row>Row</Tooltip.Row>
      ));

      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users, label: 'Viewed by', getUserStatus, renderTooltip}}
        />
      );

      for (const mock of [getUserStatus, renderTooltip]) {
        const received = mock.mock.calls.map(([user]) => user);
        expect(new Set(received.map(user => user.id))).toEqual(new Set(['1', '2']));
        for (const user of received) {
          expect(user).toBe(user.id === '1' ? users[0] : users[1]);
        }
      }
    });

    // Type-only: typecheck is the assertion.
    it('needs a description before a person can be muted', () => {
      type Status = NonNullable<
        ReturnType<NonNullable<EntityHeaderPeopleProps['getUserStatus']>>
      >;
      expectTypeOf<{description: string; variant: 'muted'}>().toExtend<Status>();
      expectTypeOf<{description: string}>().toExtend<Status>();
      expectTypeOf<{variant: 'default'}>().toExtend<Status>();
      // A fade alone says nothing to a screen reader.
      // @ts-expect-error a muted person needs a description
      expectTypeOf<{variant: 'muted'}>().toExtend<Status>();
    });

    it('shows a description under the name in the default tooltip', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})],
            label: 'Viewed by',
            getUserStatus: () => ({description: 'viewing now'}),
          }}
        />
      );

      // What a screen reader hears after the name is what a mouse user sees.
      await userEvent.hover(screen.getByTestId('letter_avatar-avatar'));
      expect(await screen.findByText('viewing now')).toBeInTheDocument();
      expect(screen.getByText('Viewed by')).toBeInTheDocument();
      expect(screen.getByText('Alice (alice@example.com)')).toBeInTheDocument();
    });

    it('lets a custom tooltip compose its own header and rows', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})],
            label: 'Viewed by',
            getUserStatus: () => ({description: 'viewed 2 hours ago'}),
            renderTooltip: user => (
              <Fragment>
                <Tooltip.Header trailingItems={<Text size="sm">2h</Text>}>
                  Viewer
                </Tooltip.Header>
                <Tooltip.Grid>
                  <Tooltip.Row>
                    <Text size="sm">{`${user.name} viewed a moment ago`}</Text>
                  </Tooltip.Row>
                </Tooltip.Grid>
              </Fragment>
            ),
          }}
        />
      );

      await userEvent.hover(screen.getByTestId('letter_avatar-avatar'));
      expect(await screen.findByText('Alice viewed a moment ago')).toBeInTheDocument();
      expect(screen.getByText('Viewer')).toBeInTheDocument();
      expect(screen.getByText('2h')).toBeInTheDocument();
      expect(screen.queryByText('Viewed by')).not.toBeInTheDocument();
      expect(screen.queryByText('Alice (alice@example.com)')).not.toBeInTheDocument();
      expect(screen.queryByText('viewed 2 hours ago')).not.toBeInTheDocument();
    });

    it('passes tooltip options through to the people tooltips', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})],
            label: 'Viewed by',
            tooltipOptions: {forceVisible: true},
          }}
        />
      );

      // Shown without a hover, so the option reached the avatar's tooltip.
      expect(screen.getByText('Alice (alice@example.com)')).toBeInTheDocument();
    });

    it('replaces the whole tooltip, label header included, with a custom one', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{
            users: [UserFixture({id: '1', name: 'Alice', email: 'alice@example.com'})],
            label: 'Viewed by',
            renderTooltip: user => `${user.name}, viewing now`,
          }}
        />
      );

      // The caller owns the tooltip: no label header unless it renders one.
      await userEvent.hover(screen.getByTestId('letter_avatar-avatar'));
      expect(await screen.findByText('Alice, viewing now')).toBeInTheDocument();
      expect(screen.queryByText('Viewed by')).not.toBeInTheDocument();
      expect(screen.queryByText('Alice (alice@example.com)')).not.toBeInTheDocument();
    });

    it('renders nothing for people when only the total is known', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users: [], label: 'Viewed by', total: 4}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.queryByText(/Viewed by/)).not.toBeInTheDocument();
      expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
    });

    it('names a metadata link from its key and its value', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Release', value: 'javascript-sdk'}}
          metadata={{
            label: 'Release properties',
            items: [
              {label: 'Version', type: 'link', value: '8.42.0', to: '/releases/8.42.0/'},
            ],
          }}
        />
      );

      // A links list showing "8.42.0" says nothing about what it leads to.
      // Unlike a stat, the key is hidden, so the link has to carry it.
      expect(screen.getByRole('link', {name: 'Version 8.42.0'})).toHaveAttribute(
        'href',
        '/releases/8.42.0/'
      );

      // And the key is not repeated beside it — the link already speaks it.
      const item = screen.getByRole('listitem');
      expect(item).toHaveTextContent(/^8\.42\.0$/);
    });

    it('opens an external metadata link in a new tab', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Branch', value: 'main'}}
          metadata={{
            label: 'Build properties',
            items: [
              {
                label: 'Commit',
                type: 'link',
                value: '169d99d',
                externalHref: 'https://github.com/getsentry/sentry/commit/169d99d',
              },
            ],
          }}
        />
      );

      const link = screen.getByRole('link', {name: 'Commit 169d99d'});
      expect(link).toHaveAttribute(
        'href',
        'https://github.com/getsentry/sentry/commit/169d99d'
      );
      expect(link).toHaveAttribute('target', '_blank');
    });

    it('names each metadata item, and the row they belong to', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          metadata={{
            label: 'Replay properties',
            items: [
              {
                label: 'Browser',
                type: 'text',
                value: 'Chrome',
                secondary: {label: 'version', value: '144.0.0'},
              },
              {
                label: 'Operating system',
                type: 'text',
                value: 'Windows',
                secondary: {label: 'version', value: '>=10'},
              },
            ],
          }}
        />
      );

      // The row says what these strings have to do with each other, and each
      // value says what it is — otherwise a screen reader meets "144.0.0" with
      // nothing to tie it to a browser version, or to the replay.
      const row = screen.getByRole('list', {name: 'Replay properties'});
      const items = within(row).getAllByRole('listitem');
      expect(items).toHaveLength(2);

      // A listitem takes no name from its content — a screen reader reads the
      // content as it traverses — so each key is text inside it, ahead of the
      // value it names. The child key is composed with the parent.
      expect(items[0]).toHaveTextContent(/^BrowserChromeBrowser version144\.0\.0$/);
      expect(items[1]).toHaveTextContent(
        /^Operating systemWindowsOperating system version>=10$/
      );
    });

    it('labels each value, and hides the keys unless asked', () => {
      const {rerender} = render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          metadata={{
            label: 'Replay properties',
            items: [
              {
                label: 'Browser',
                type: 'text',
                value: 'Chrome',
                secondary: {label: 'version', value: '144.0.0'},
              },
            ],
          }}
        />
      );

      expect(screen.getByText('Chrome')).toBeVisible();
      expect(screen.getByText('144.0.0')).toBeVisible();
      // Both keys are present for a screen reader, clipped out of the layout.
      expect(screen.getByText('Browser')).toHaveStyle({clipPath: 'inset(50%)'});
      expect(screen.getByText('Browser version')).toHaveStyle({clipPath: 'inset(50%)'});

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          metadata={{
            label: 'Replay properties',
            items: [
              {
                label: 'Browser',
                type: 'text',
                value: 'Chrome',
                secondary: {label: 'version', value: '144.0.0'},
                mode: 'full',
              },
            ],
          }}
        />
      );

      // Showing the parent key is a question of visibility only — what is read
      // is unchanged, and the child key stays hidden either way.
      const item = screen.getByRole('listitem');
      expect(screen.getByText('Browser')).not.toHaveStyle({clipPath: 'inset(50%)'});
      expect(screen.getByText('Browser version')).toHaveStyle({clipPath: 'inset(50%)'});
      expect(item).toHaveTextContent(/^BrowserChromeBrowser version144\.0\.0$/);
    });

    it.each<[string, EntityHeaderStatProps]>([
      [
        'a link label with a tooltip',
        {label: {type: 'link', content: 'Errors', to: '/e/', tooltip: 'Why'}, value: 3},
      ],
      [
        'a link label with a value tooltip',
        {
          label: {type: 'link', content: 'Errors', to: '/e/'},
          value: {type: 'text', content: 3, tooltip: 'Split'},
        },
      ],
      [
        'a link value with a tooltip',
        {label: 'Errors', value: {type: 'link', content: 3, to: '/e/', tooltip: 'Split'}},
      ],
      [
        'a link label and a link value, both with tooltips',
        {
          label: {type: 'link', content: 'Errors', to: '/e/', tooltip: 'Why'},
          value: {type: 'link', content: 3, to: '/e/', tooltip: 'Split'},
        },
      ],
      [
        'a text label and a text value, both with tooltips',
        {
          label: {type: 'text', content: 'Errors', tooltip: 'Why'},
          value: {type: 'text', content: 3, tooltip: 'Split'},
        },
      ],
      [
        'an empty value under a link label with a tooltip',
        {
          label: {type: 'link', content: 'Errors', to: '/e/', tooltip: 'Why'},
          value: null,
        },
      ],
      [
        'an empty link value with a tooltip',
        {
          label: 'Errors',
          value: {type: 'link', content: null, to: '/e/', tooltip: 'Not recorded'},
        },
      ],
      [
        'an empty text value with a tooltip',
        {label: 'Errors', value: {type: 'text', content: null, tooltip: 'Not recorded'}},
      ],
      [
        'an empty text value, both with tooltips',
        {
          label: {type: 'text', content: 'Errors', tooltip: 'Why'},
          value: {type: 'text', content: null, tooltip: 'Not recorded'},
        },
      ],
    ])('never hides a focusable element on %s', (_, stat) => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{label: 'Replay stats', items: [stat]}}
        />
      );

      // A tab stop that announces nothing is focus landing somewhere a screen
      // reader cannot follow.
      const tabStops = screen
        .getByRole('banner')
        .querySelectorAll('a[href], button, [tabindex]:not([tabindex="-1"])');

      expect(tabStops.length).toBeGreaterThan(0);
      expect([...tabStops].filter(isInaccessible)).toEqual([]);
    });

    describe('with no data', () => {
      it('shows a dash but reads the stat as having no data', () => {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{label: 'Build stats', items: [{label: 'Cost', value: null}]}}
          />
        );

        // The dash is for the eye only. Read aloud it would be "dash", which
        // sounds like a value.
        expect(screen.getByText('—')).toHaveAttribute('aria-hidden', 'true');
        expect(screen.getByText('No data')).toBeInTheDocument();

        // Still label first, then the value: "Cost", "No data".
        const item = within(screen.getByRole('list', {name: 'Build stats'})).getByRole(
          'listitem'
        );
        expect(item).toHaveTextContent(/^Cost—No data$/);
      });

      it('keeps an empty link stat a link, named by its label', () => {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Replay user', value: 'Session'}}
            stats={{
              label: 'Replay stats',
              items: [
                {
                  label: {
                    type: 'link',
                    content: 'Errors',
                    to: '/replays/1/?t_main=errors',
                  },
                  value: null,
                },
              ],
            }}
          />
        );

        // The type may not change once the data loads, so it links regardless.
        expect(screen.getByRole('link', {name: 'Errors'})).toHaveAttribute(
          'href',
          '/replays/1/?t_main=errors'
        );
        expect(screen.getByRole('listitem')).toContainElement(
          screen.getByText('No data')
        );
      });

      it('keeps an empty link value a link, read as no data', () => {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Replay user', value: 'Session'}}
            stats={{
              label: 'Replay stats',
              items: [
                {
                  label: 'Errors',
                  value: {type: 'link', content: null, to: '/replays/1/?t_main=errors'},
                },
              ],
            }}
          />
        );

        // Named by its own text, the same as any value link — the dash is
        // hidden and "No data" is read in its place.
        const link = screen.getByRole('link', {name: 'No data'});
        expect(link).toHaveAttribute('href', '/replays/1/?t_main=errors');
        expect(within(link).getByText('—')).toHaveAttribute('aria-hidden', 'true');
        expect(screen.getByRole('listitem')).toHaveTextContent(/^Errors—No data$/);
      });

      it('explains why there is no value from the value trigger', async () => {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{
              label: 'Build stats',
              items: [
                {
                  label: 'Cost',
                  value: {
                    type: 'text',
                    content: null,
                    tooltip: 'No cost is recorded for local builds',
                  },
                },
              ],
            }}
          />
        );

        await userEvent.tab();
        expect(document.activeElement).not.toHaveAttribute('aria-hidden');
        expect(document.activeElement).toContainElement(screen.getByText('No data'));
        expect(
          await screen.findByText('No cost is recorded for local builds')
        ).toBeInTheDocument();

        await userEvent.tab();
        expect(document.body).toHaveFocus();
      });

      it('still reads no data when the label carries the tooltip', async () => {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{
              label: 'Build stats',
              items: [
                {
                  label: {
                    type: 'text',
                    content: 'Install Size',
                    tooltip: 'Size on device',
                  },
                  value: null,
                },
              ],
            }}
          />
        );

        await userEvent.tab();
        expect(screen.getByText('Install Size')).toHaveFocus();
        expect(await screen.findByText('Size on device')).toBeInTheDocument();
        expect(screen.getByRole('listitem')).toContainElement(
          screen.getByText('No data')
        );
      });

      it('reads a zero as a zero, not as no data', () => {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Replay user', value: 'Session'}}
            stats={{label: 'Replay stats', items: [{label: 'Errors', value: 0}]}}
          />
        );

        expect(screen.getByText('0')).toBeInTheDocument();
        expect(screen.queryByText('No data')).not.toBeInTheDocument();
        expect(screen.queryByText('—')).not.toBeInTheDocument();
      });

      it('shows the skeleton rather than the dash while loading', () => {
        const warn = jest.spyOn(console, 'warn');

        render(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{
              label: 'Build stats',
              items: [{label: 'Cost', value: null, isLoading: true}],
            }}
          />
        );

        expect(screen.getByTestId('loading-placeholder')).toBeInTheDocument();
        expect(screen.queryByText('—')).not.toBeInTheDocument();
        expect(screen.queryByText('No data')).not.toBeInTheDocument();
        expect(warn).not.toHaveBeenCalled();

        warn.mockRestore();
      });

      it('warns once per label when a placeholder is passed as the value', () => {
        const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});

        // Labels are unique to this test: the warning is deduplicated for the
        // life of the module.
        const {rerender} = render(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{
              label: 'Build stats',
              items: [
                {label: 'Placeholder Size', value: '-'},
                {label: 'Real Size', value: '12 MB'},
              ],
            }}
          />
        );

        expect(warn).toHaveBeenCalledTimes(1);
        expect(warn).toHaveBeenCalledWith(expect.stringContaining('Placeholder Size'));
        expect(warn).toHaveBeenCalledWith(expect.stringContaining('value: null'));
        // A warning, not a correction: the value renders as given.
        expect(screen.getByText('-')).toBeInTheDocument();

        rerender(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{
              label: 'Build stats',
              items: [
                {label: 'Placeholder Size', value: '-'},
                {label: 'Real Size', value: '13 MB'},
              ],
            }}
          />
        );

        expect(warn).toHaveBeenCalledTimes(1);

        // Padding around a placeholder does not hide it.
        rerender(
          <EntityHeader
            title={{type: 'text', label: 'Build', value: '1.0.0'}}
            stats={{label: 'Build stats', items: [{label: 'Padded Size', value: ' — '}]}}
          />
        );

        expect(warn).toHaveBeenCalledTimes(2);
        expect(warn).toHaveBeenLastCalledWith(expect.stringContaining('Padded Size'));

        warn.mockRestore();
      });
    });

    describe('dates', () => {
      // 2025-06-09T04:05:09Z, which is the evening before in Los Angeles.
      const date = new Date('2025-06-09T04:05:09Z');

      function renderItems(items: EntityHeaderMetadataItemProps[]) {
        render(
          <EntityHeader
            title={{type: 'text', label: 'Replay', value: 'Session'}}
            metadata={{label: 'Replay properties', items}}
          />
        );
      }

      it.each([
        ['12', 'Jun 8, 2025 9:05:09 PM PDT'],
        ['24', 'Jun 8, 2025 21:05:09 PDT'],
      ] as const)(
        'draws an absolute date in the standard format on a %s hour clock',
        (clock, expected) => {
          render(
            <DateTimeProvider value={{timezone: 'America/Los_Angeles', clock}}>
              <EntityHeader
                title={{type: 'text', label: 'Replay', value: 'Session'}}
                metadata={{
                  label: 'Replay properties',
                  items: [{label: 'Started at', type: 'date', date}],
                }}
              />
            </DateTimeProvider>
          );

          expect(screen.getByText(expected)).toBeInTheDocument();
          expect(screen.getByText(expected).tagName).toBe('TIME');
        }
      );

      it('heads a relative date card with the item label, as one tab stop', async () => {
        renderItems([
          {
            label: 'Last seen',
            type: 'date',
            mode: 'full',
            date: new Date(Date.now() - 5 * 60 * 1000),
            format: 'relative',
          },
        ]);

        const trigger = screen.getByText('5min ago');
        expect(trigger.tagName).toBe('TIME');
        await userEvent.tab();
        expect(trigger).toHaveFocus();
        expect(await screen.findByText('UTC')).toBeInTheDocument();
        // The card reads label, relative time, then the timezone rows.
        expect(trigger).toHaveAccessibleDescription(/^Last seen\s*5min ago.*UTC/);
        await userEvent.tab();
        expect(document.body).toHaveFocus();
      });

      // Type-only: typecheck is the assertion. These calls check nothing at runtime.
      it('takes no tooltip or value on a date', () => {
        type DateItem = {date: Date; label: string; type: 'date'};
        expectTypeOf<DateItem>().toExtend<EntityHeaderMetadataItemProps>();
        // A date explains itself, so it takes no tooltip.
        expectTypeOf<
          DateItem & {tooltip: string}
        >().not.toExtend<EntityHeaderMetadataItemProps>();
        // A date takes `date`, not a formatted `value`.
        expectTypeOf<
          DateItem & {value: string}
        >().not.toExtend<EntityHeaderMetadataItemProps>();

        type DateEntry = {date: Date; key: string; type: 'date'};
        expectTypeOf<DateEntry>().toExtend<EntityHeaderMetadataListEntry>();
        // A date entry takes no tooltip either.
        expectTypeOf<
          DateEntry & {tooltip: string}
        >().not.toExtend<EntityHeaderMetadataListEntry>();
      });
    });

    it('renders a tooltip on a metadata item', async () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          metadata={{
            label: 'Page properties',
            items: [
              {
                label: 'Metric',
                type: 'text',
                value: 'TTFB',
                tooltip: 'Time to First Byte',
              },
            ],
          }}
        />
      );

      await userEvent.hover(screen.getByText('TTFB'));
      expect(await screen.findByText('Time to First Byte')).toBeInTheDocument();
    });
  });

  describe('metadata lists', () => {
    function toolEntries(names: string[]): EntityHeaderMetadataListEntry[] {
      return names.map(name => ({key: name, label: 'Tool', type: 'text', value: name}));
    }

    const tools = ['search', 'fetch', 'browse', 'summarize', 'translate'];

    function renderTools(
      list: Partial<Extract<EntityHeaderMetadataItemProps, {type: 'list'}>>,
      props: Partial<EntityHeaderProps> = {}
    ) {
      return render(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          metadata={{
            label: 'Conversation properties',
            items: [
              {label: 'Model', type: 'text', value: 'gpt-5'},
              {label: 'Tools', type: 'list', items: toolEntries(tools), ...list},
            ],
          }}
          {...props}
        />
      );
    }

    it('shows up to maxVisible entries, then a collapsed "+N more" button', () => {
      renderTools({maxVisible: 3});

      const list = screen.getByRole('list', {name: 'Tools'});
      const entries = within(list).getAllByRole('listitem');
      // Collapsed entries are not drawn; the button says how many remain.
      expect(entries.map(entry => entry.textContent)).toEqual([
        ...tools.slice(0, 3).map(tool => `Tool${tool}`),
        '+2 more',
      ]);
      expect(within(entries[3]!).getByRole('button', {name: '+2 more'})).toHaveAttribute(
        'aria-expanded',
        'false'
      );

      // The nested list is one item of the metadata row, beside the others.
      const row = screen.getByRole('list', {name: 'Conversation properties'});
      const items = [...row.children];
      expect(items).toHaveLength(2);
      expect(items[1]).toContainElement(list);
    });

    it('draws the label in full mode without reading it twice', () => {
      const {rerender} = renderTools({maxVisible: 3});
      expect(screen.queryByText('Tools')).not.toBeInTheDocument();

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          metadata={{
            label: 'Conversation properties',
            items: [
              {label: 'Tools', type: 'list', items: toolEntries(tools), mode: 'full'},
            ],
          }}
        />
      );

      expect(isInaccessible(screen.getByText('Tools'))).toBe(true);
      expect(screen.getByRole('list', {name: 'Tools'})).toBeInTheDocument();
    });

    it("keeps each entry's graphic beside its value, after the full mode label", () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          metadata={{
            label: 'Conversation properties',
            items: [
              {
                label: 'Tools',
                type: 'list',
                mode: 'full',
                items: ['search', 'fetch'].map(name => ({
                  key: name,
                  type: 'text',
                  value: name,
                  leadingGraphic: <IconStar data-test-id={`${name}-graphic`} />,
                })),
              },
            ],
          }}
        />
      );

      const [first, second] = within(
        screen.getByRole('list', {name: 'Tools'})
      ).getAllByRole('listitem');
      const label = within(first!).getByText('Tools');
      const graphic = within(first!).getByTestId('search-graphic');
      const value = within(first!).getByText('search');
      expect(label.compareDocumentPosition(graphic)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING
      );
      expect(graphic.compareDocumentPosition(value)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING
      );
      expect(within(second!).getByTestId('fetch-graphic')).toBeInTheDocument();
    });

    it.each([undefined, tools.length])(
      'shows every entry and no trigger when maxVisible is %s',
      maxVisible => {
        renderTools({maxVisible});

        const entries = within(screen.getByRole('list', {name: 'Tools'})).getAllByRole(
          'listitem'
        );
        expect(entries).toHaveLength(tools.length);
        expect(screen.queryByRole('button', {name: /more$/})).not.toBeInTheDocument();
      }
    );

    it('renders a skeleton while loading', () => {
      renderTools({maxVisible: 3}, {isLoading: true});

      // Title, the text item and the list item.
      expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(3);
      expect(screen.queryByRole('list', {name: 'Tools'})).not.toBeInTheDocument();
      expect(screen.queryByText('search')).not.toBeInTheDocument();
    });

    it('draws each entry as a metadata value, link and qualifiers included', () => {
      renderTools({
        items: [
          {
            key: 'search',
            label: 'Tool',
            type: 'link',
            value: 'search',
            to: '/tools/search/',
          },
          {
            key: 'fetch',
            label: 'Tool',
            type: 'text',
            value: 'fetch',
            secondary: {label: 'calls', value: '3'},
          },
        ],
      });

      const list = screen.getByRole('list', {name: 'Tools'});
      expect(within(list).getByRole('link', {name: 'Tool search'})).toHaveAttribute(
        'href',
        '/tools/search/'
      );
      expect(within(list).getByText('Tool calls')).toBeInTheDocument();
    });

    it('reads an entry without a label as its value only', () => {
      renderTools({
        items: [
          {key: 'search', type: 'link', value: 'search', to: '/tools/search/'},
          {
            key: 'fetch',
            type: 'text',
            value: 'fetch',
            secondary: {label: 'calls', value: '3'},
          },
        ],
      });

      // The list's name says what the entries are, so nothing repeats it.
      const entries = within(screen.getByRole('list', {name: 'Tools'})).getAllByRole(
        'listitem'
      );
      expect(entries.map(entry => entry.textContent)).toEqual(['search', 'fetchcalls3']);
      expect(screen.getByRole('link', {name: 'search'})).not.toHaveAttribute(
        'aria-label'
      );
    });

    describe('expanding', () => {
      const linkAndTooltipEntries: EntityHeaderMetadataListEntry[] = [
        {key: 'search', label: 'Tool', type: 'text', value: 'search'},
        {
          key: 'fetch',
          label: 'Tool',
          type: 'link',
          value: 'fetch',
          to: '/tools/fetch/',
          tooltip: 'Fetches a page',
        },
        {
          key: 'browse',
          label: 'Tool',
          type: 'text',
          value: 'browse',
          tooltip: 'Opens a browser',
          secondary: {label: 'calls', value: '3'},
        },
      ];

      const tabStops = () =>
        Array.from(
          screen
            .getByRole('banner')
            .querySelectorAll('a[href], button, [tabindex]:not([tabindex="-1"])'),
          stop => stop.textContent
        );

      it('reveals the collapsed entries in place, drawn as visible entries are', async () => {
        renderTools({maxVisible: 1, items: linkAndTooltipEntries});

        // Collapsed, the button is the list's only tab stop.
        expect(tabStops()).toEqual(['+2 more']);

        await userEvent.click(screen.getByRole('button', {name: '+2 more'}));

        const entries = within(screen.getByRole('list', {name: 'Tools'})).getAllByRole(
          'listitem'
        );
        expect(entries.map(entry => entry.textContent)).toEqual([
          'Toolsearch',
          // A link is named by its aria-label, so it draws no label of its own.
          'fetch',
          'ToolbrowseTool calls3',
        ]);
        expect(screen.getByRole('link', {name: 'Tool fetch'})).toHaveAttribute(
          'href',
          '/tools/fetch/'
        );
        expect(tabStops()).toEqual(['fetch', 'browse', '3']);
        await userEvent.hover(screen.getByText('browse'));
        expect(await screen.findByText('Opens a browser')).toBeInTheDocument();
      });

      it('moves focus to the first revealed entry, and Tab continues through them', async () => {
        renderTools({maxVisible: 1, items: linkAndTooltipEntries});

        await userEvent.tab();
        expect(screen.getByRole('button', {name: '+2 more'})).toHaveFocus();
        await userEvent.keyboard('{Enter}');

        const entries = within(screen.getByRole('list', {name: 'Tools'})).getAllByRole(
          'listitem'
        );
        expect(entries[1]).toHaveFocus();
        await userEvent.tab();
        expect(screen.getByRole('link', {name: 'Tool fetch'})).toHaveFocus();
        await userEvent.tab();
        expect(screen.getByText('browse')).toHaveFocus();
      });

      it('does not move focus again when the items change after expanding', async () => {
        function Page({names}: {names: string[]}) {
          return (
            <Fragment>
              <EntityHeader
                title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
                metadata={{
                  label: 'Conversation properties',
                  items: [
                    {
                      label: 'Tools',
                      type: 'list',
                      maxVisible: 1,
                      items: toolEntries(names),
                    },
                  ],
                }}
              />
              <input aria-label="Elsewhere" />
            </Fragment>
          );
        }

        const {rerender} = render(<Page names={['search', 'fetch', 'browse']} />);
        await userEvent.click(screen.getByRole('button', {name: '+2 more'}));
        await userEvent.click(screen.getByRole('textbox', {name: 'Elsewhere'}));

        // A different entry now sits where the first revealed one was.
        rerender(<Page names={['search', 'browse', 'fetch']} />);

        expect(screen.getByRole('textbox', {name: 'Elsewhere'})).toHaveFocus();
      });
    });

    it('resolves a responsive maxVisible against the header width', () => {
      render(
        <ContainerQueryContext.Provider value="md">
          <EntityHeader
            title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
            metadata={{
              label: 'Conversation properties',
              items: [
                {
                  label: 'Tools',
                  type: 'list',
                  items: toolEntries(tools),
                  maxVisible: {zero: 1, md: 3, lg: 4},
                },
              ],
            }}
          />
        </ContainerQueryContext.Provider>
      );

      expect(screen.getByText('+2 more')).toBeInTheDocument();
    });

    it('draws the label and graphic before "+N more" when maxVisible is 0', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          metadata={{
            label: 'Conversation properties',
            items: [
              {
                label: 'Tools',
                type: 'list',
                mode: 'full',
                leadingGraphic: <IconStar data-test-id="tools-graphic" />,
                items: toolEntries(tools),
                maxVisible: 0,
              },
              {label: 'Region', type: 'text', value: 'us'},
            ],
          }}
        />
      );

      const entries = within(screen.getByRole('list', {name: 'Tools'})).getAllByRole(
        'listitem'
      );
      expect(entries).toHaveLength(1);

      const trigger = entries[0]!;
      expect(trigger).toHaveTextContent(/^Tools\+5 more$/);
      expect(within(trigger).getByTestId('tools-graphic')).toBeInTheDocument();
      expect(within(trigger).getAllByTestId('metadata-divider')).toHaveLength(1);
      expect(screen.getAllByTestId('metadata-divider')).toHaveLength(1);
    });
  });

  describe('loading', () => {
    it('renders one skeleton per declared slot, preserving the slot count', () => {
      render(
        <EntityHeader
          isLoading
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          subtitle="A subtitle"
          stats={{
            label: 'Replay stats',
            items: [
              {label: 'Dead Clicks', value: 4},
              {label: 'Errors', value: 2},
            ],
          }}
          metadata={{
            label: 'Replay properties',
            items: [
              {label: 'Browser', type: 'text', value: 'Chrome 144'},
              {label: 'Operating system', type: 'text', value: 'Windows >=10'},
            ],
          }}
        />
      );

      expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(6);

      expect(screen.queryByText('Dead Clicks')).not.toBeInTheDocument();
      expect(screen.queryByText('Errors')).not.toBeInTheDocument();
      expect(screen.queryByText('A subtitle')).not.toBeInTheDocument();

      // The heading stays, so the page's structure does not change as the data
      // lands and heading navigation still finds the entity mid-load.
      // Named by the label alone while loading: the value is not known, and a
      // caller's fallback would otherwise be asserted as the entity's name.
      expect(screen.getByRole('heading', {level: 2, name: 'Replay user'})).toBeVisible();

      // And the region says it is in flux, which is the only signal a screen
      // reader gets that more is coming.
      expect(screen.getByRole('banner')).toHaveAttribute('aria-busy', 'true');
    });

    it('reserves loading placeholders for metadata that resolves late', () => {
      // What the replay consumer does: every item is gated on one request, so
      // the first paint has none of them.
      const build = (hasData: boolean): EntityHeaderProps => ({
        isLoading: !hasData,
        title: {type: 'text', label: 'Replay user', value: 'Session'},
        metadata: {
          label: 'Replay properties',
          items: [
            hasData ? {label: 'Started at', type: 'text', value: '2h ago'} : null,
            hasData ? {label: 'Browser', type: 'text', value: 'Chrome'} : null,
          ],
        },
        stats: {label: 'Replay stats', items: [{label: 'Errors', value: 0}]},
      });

      const {rerender} = render(<EntityHeader {...build(false)} />);

      // The declared metadata row holds its space rather than arriving with
      // the data: title + two metadata slots + one stat.
      expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(4);

      rerender(<EntityHeader {...build(true)} />);

      expect(screen.getByText('Chrome')).toBeInTheDocument();
    });

    it('shows the people skeleton alongside the stats, not after them', () => {
      const {rerender} = render(
        <EntityHeader
          isLoading
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users: [], label: 'Viewed by'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(3);

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          people={{users: [], isLoading: true, label: 'Viewed by'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(1);
      expect(screen.getByText('Errors')).toBeInTheDocument();
    });

    it('holds one stat while the rest of the header is live', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {label: 'Dead Clicks', value: 4},
              {label: 'Errors', value: 0, isLoading: true},
            ],
          }}
        />
      );

      // A count that arrives after the entity does would otherwise assert a
      // zero it has not confirmed.
      expect(screen.getByText('Dead Clicks')).toBeInTheDocument();
      expect(screen.queryByText('Errors')).not.toBeInTheDocument();
      expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(1);
    });

    it('reports busy while any one slot is still loading', () => {
      const {rerender} = render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [{label: 'Errors', value: 0, isLoading: true}],
          }}
        />
      );

      expect(screen.getByRole('banner')).toHaveAttribute('aria-busy', 'true');

      rerender(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 2}]}}
        />
      );

      expect(screen.getByRole('banner')).toHaveAttribute('aria-busy', 'false');
    });
  });

  describe('metadata dividers', () => {
    const pipesIn = (element: HTMLElement) =>
      within(element).queryAllByTestId('metadata-divider');

    const tools = (names: string[]): EntityHeaderMetadataListEntry[] =>
      names.map(name => ({key: name, label: 'Tool', type: 'text', value: name}));

    function renderRow(
      items: Array<EntityHeaderMetadataItemProps | null>,
      props: Partial<EntityHeaderProps> = {}
    ) {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          metadata={{label: 'Conversation properties', items}}
          {...props}
        />
      );
      return screen.getByRole('list', {name: 'Conversation properties'});
    }

    // The row's own items, not the entries of a list nested in it.
    const topLevelItems = (row: HTMLElement) =>
      within(row)
        .getAllByRole('listitem')
        .filter(item => item.parentElement === row);

    it('ends every property but the last with a pipe', () => {
      const row = renderRow([
        {label: 'Model', type: 'text', value: 'gpt-5'},
        {label: 'Release', type: 'link', value: '8.42.0', to: '/releases/8.42.0/'},
        {label: 'Region', type: 'text', value: 'us'},
      ]);

      expect(topLevelItems(row).map(item => pipesIn(item).length)).toEqual([1, 1, 0]);
    });

    it('puts no pipe between list entries, and ends the list on its last entry', () => {
      const row = renderRow([
        {label: 'Tools', type: 'list', items: tools(['search', 'fetch', 'browse'])},
        {label: 'Region', type: 'text', value: 'us'},
      ]);

      const entries = within(screen.getByRole('list', {name: 'Tools'})).getAllByRole(
        'listitem'
      );
      expect(entries.map(entry => pipesIn(entry).length)).toEqual([0, 0, 1]);
      expect(pipesIn(row)).toHaveLength(1);
    });

    it('ends a collapsed list on "+N more", and an expanded one on its last entry', async () => {
      renderRow([
        {
          label: 'Tools',
          type: 'list',
          items: tools(['search', 'fetch', 'browse', 'summarize']),
          maxVisible: 2,
        },
        {label: 'Region', type: 'text', value: 'us'},
      ]);

      const entries = () =>
        within(screen.getByRole('list', {name: 'Tools'})).getAllByRole('listitem');
      // Two shown, then the trigger.
      expect(entries().map(entry => pipesIn(entry).length)).toEqual([0, 0, 1]);
      expect(entries().at(-1)).toHaveTextContent('+2 more');

      await userEvent.click(screen.getByRole('button', {name: '+2 more'}));

      expect(entries().map(entry => pipesIn(entry).length)).toEqual([0, 0, 0, 1]);
      expect(entries().at(-1)).toHaveTextContent('summarize');
    });

    it('ends a list that closes the row without a pipe', () => {
      const row = renderRow([
        {label: 'Model', type: 'text', value: 'gpt-5'},
        {label: 'Tools', type: 'list', items: tools(['search', 'fetch']), maxVisible: 1},
      ]);

      expect(screen.getByText('+1 more')).toBeInTheDocument();
      expect(pipesIn(row)).toHaveLength(1);
      expect(pipesIn(topLevelItems(row)[0]!)).toHaveLength(1);
    });

    it('renders nothing for an empty list, and leaves no dangling pipe before it', () => {
      const row = renderRow([
        {label: 'Model', type: 'text', value: 'gpt-5'},
        null,
        {label: 'Tools', type: 'list', items: []},
      ]);

      expect(screen.queryByRole('list', {name: 'Tools'})).not.toBeInTheDocument();
      expect(within(row).getAllByRole('listitem')).toHaveLength(1);
      expect(row).toHaveTextContent(/^Modelgpt-5$/);
      expect(pipesIn(row)).toHaveLength(0);
    });

    describe('with an empty value', () => {
      it('leaves out a label-less link entry, and does not count it in "+N more"', () => {
        renderRow([
          {
            label: 'Linked Tools',
            type: 'list',
            maxVisible: 2,
            items: [
              {key: 'a', type: 'link', value: '', to: '/tools/a/'},
              {key: 'search', type: 'link', value: 'search', to: '/tools/search/'},
              {key: 'fetch', type: 'link', value: 'fetch', to: '/tools/fetch/'},
              {key: 'browse', type: 'link', value: 'browse', to: '/tools/browse/'},
            ],
          },
        ]);

        const list = screen.getByRole('list', {name: 'Linked Tools'});
        expect(
          within(list)
            .getAllByRole('link')
            .map(link => link.textContent)
        ).toEqual(['search', 'fetch']);
        expect(within(list).getAllByRole('listitem')).toHaveLength(3);
        expect(within(list).getByRole('button', {name: '+1 more'})).toBeInTheDocument();
      });

      it.each<[string, DistributedOmit<EntityHeaderMetadataItemProps, 'label'>]>([
        ['an empty string', {type: 'text', value: ''}],
        ['a blank string', {type: 'text', value: '  '}],
        // API data typed as `string` can still be missing at runtime.
        ['an undefined string', {type: 'text', value: undefined as unknown as string}],
        ['a null string', {type: 'text', value: null as unknown as string}],
        ['a date with an empty date', {type: 'date', date: ''}],
        ['a date that does not parse', {type: 'date', date: 'not a date'}],
        ['an invalid Date', {type: 'date', date: new Date(NaN), format: 'relative'}],
        ['a date with no offset', {type: 'date', date: '2025-06-09T04:05:09'}],
        ['a date with no time', {type: 'date', date: '2025-06-08', format: 'relative'}],
        ['an RFC 2822 date', {type: 'date', date: 'Mon, 09 Jun 2025 04:05:09 GMT'}],
      ])(
        'leaves out an item that is %s, with no dangling pipe before it',
        (name, item) => {
          const label = `Empty Region ${name}`;
          const row = renderRow([
            {label: 'Model', type: 'text', value: 'gpt-5'},
            {...item, label},
          ]);

          expect(topLevelItems(row)).toHaveLength(1);
          expect(row).toHaveTextContent(/^Modelgpt-5$/);
          expect(pipesIn(row)).toHaveLength(0);
        }
      );

      it('leaves out a blank secondary on its own and keeps the item', () => {
        const row = renderRow([
          {
            label: 'Undefined Secondary Browser',
            type: 'text',
            value: 'Chrome',
            // API data typed as `string` can still be missing at runtime.
            secondary: {label: 'version', value: undefined as unknown as string},
          },
        ]);

        expect(row).toHaveTextContent(/^Undefined Secondary BrowserChrome$/);
      });

      it('leaves out date entries the date formatter cannot read', () => {
        const row = renderRow([
          {
            label: 'Releases',
            type: 'list',
            items: [
              {key: 'a', type: 'date', date: '2025-06-09T04:05:09'},
              {key: 'b', type: 'date', date: '2025-06-08', format: 'relative'},
              {key: 'c', type: 'date', date: 'Mon, 09 Jun 2025 04:05:09 GMT'},
              // API data typed as a date can still be missing at runtime.
              {key: 'd', type: 'date', date: undefined as unknown as string},
              {key: 'e', type: 'date', date: new Date('2025-06-09T04:05:09Z')},
              {key: 'f', type: 'date', date: '2025-06-09T04:05:09Z'},
              {key: 'g', type: 'date', date: '2025-06-09T04:05:09+02:00'},
            ],
          },
        ]);

        const list = screen.getByRole('list', {name: 'Releases'});
        expect(within(list).getAllByRole('listitem')).toHaveLength(3);
        expect(row).not.toHaveTextContent('Invalid date');
        expect(pipesIn(row)).toHaveLength(0);
      });

      it('keeps a skeleton for an empty item while loading', () => {
        renderRow([{label: 'Loading Browser', type: 'text', value: ''}], {
          isLoading: true,
        });

        expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(2);
      });

      it('renders nothing for a list whose entries are all empty', () => {
        const row = renderRow([
          {label: 'Model', type: 'text', value: 'gpt-5'},
          {
            label: 'Blank Tools',
            type: 'list',
            items: [
              {key: 'a', type: 'link', value: '', to: '/tools/a/'},
              {key: 'b', type: 'text', value: ' '},
            ],
          },
        ]);

        expect(screen.queryByRole('list', {name: 'Blank Tools'})).not.toBeInTheDocument();
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(row).toHaveTextContent(/^Modelgpt-5$/);
        expect(pipesIn(row)).toHaveLength(0);
      });
    });

    it('ends every skeleton but the last with a pipe while loading', () => {
      const row = renderRow(
        [
          {label: 'Model', type: 'text', value: 'gpt-5'},
          null,
          {label: 'Region', type: 'text', value: 'us'},
        ],
        {isLoading: true}
      );

      expect(topLevelItems(row).map(item => pipesIn(item).length)).toEqual([1, 1, 0]);
    });

    it('keeps the pipes out of the accessibility tree', () => {
      const row = renderRow([
        {label: 'Model', type: 'text', value: 'gpt-5'},
        {label: 'Tools', type: 'list', items: tools(['search', 'fetch'])},
        {label: 'Region', type: 'text', value: 'us'},
      ]);

      const pipes = pipesIn(row);
      expect(pipes).toHaveLength(2);
      for (const pipe of pipes) {
        expect(pipe).toHaveAttribute('aria-hidden', 'true');
        expect(pipe).toBeEmptyDOMElement();
        expect(isInaccessible(pipe)).toBe(true);
      }
      // Model, Tools and Region, then the two tools inside the nested list.
      expect(within(row).getAllByRole('listitem')).toHaveLength(5);
      expect(row).toHaveTextContent(/^Modelgpt-5ToolsearchToolfetchRegionus$/);
    });
  });

  describe('layout', () => {
    it('reads in the order the narrow layout shows, so focus follows the eye', () => {
      render(
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'Session'}}
          stats={{
            label: 'Replay stats',
            items: [
              {
                label: {type: 'link', content: 'Errors', to: '/replays/1/?t_main=errors'},
                value: 3,
              },
            ],
          }}
          metadata={{
            label: 'Replay properties',
            items: [
              {
                label: 'Browser',
                type: 'text',
                value: 'Chrome 144',
                tooltip: 'The browser used',
              },
            ],
          }}
        />
      );

      // Below `xl` the grid stacks title, then metadata, then stats. Source
      // order has to agree, or a screen reader reads the numbers before the
      // facts above them, and Tab skips the middle row and comes back to it.
      const follows = (first: Element, second: Element) =>
        Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

      const title = screen.getByRole('heading', {level: 2});
      const metadata = screen.getByText('Chrome 144');
      const stat = screen.getByRole('link', {name: 'Errors'});

      expect(follows(title, metadata)).toBe(true);
      expect(follows(metadata, stat)).toBe(true);
    });
  });
});
