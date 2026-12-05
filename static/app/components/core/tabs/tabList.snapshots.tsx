import {Tabs} from '@sentry/scraps/tabs';

const TABS = [
  {key: 'details', label: 'Details'},
  {key: 'activity', label: 'Activity'},
  {key: 'user-feedback', label: 'User Feedback'},
  {key: 'attachments', label: 'Attachments'},
] as const;

const allVariants = ['flat', 'floating'] as const;
const allSizes = ['md', 'sm', 'xs'] as const;

describe('TabList', () => {
  function Wrapper({children}: {children: React.ReactNode}) {
    return <div style={{padding: 8}}>{children}</div>;
  }

  describe.each(allVariants)('variant %s', variant => {
    describe.each(allSizes)('size %s', size => {
      it.snapshot(
        'horizontal',
        () => (
          <Wrapper>
            <Tabs aria-label="Issue details" size={size} defaultValue="activity">
              {({TabList}) => (
                <TabList variant={variant}>
                  {TABS.map(tab => (
                    <TabList.Item key={tab.key}>{tab.label}</TabList.Item>
                  ))}
                </TabList>
              )}
            </Tabs>
          </Wrapper>
        ),
        {tags: {variant: String(variant), size: String(size), area: 'core'}}
      );
    });
  });

  describe.each(allVariants)('vertical variant %s', variant => {
    it.snapshot(
      'vertical',
      () => (
        <Wrapper>
          <Tabs aria-label="Issue details" orientation="vertical" defaultValue="activity">
            {({TabList}) => (
              <TabList variant={variant}>
                {TABS.map(tab => (
                  <TabList.Item key={tab.key}>{tab.label}</TabList.Item>
                ))}
              </TabList>
            )}
          </Tabs>
        </Wrapper>
      ),
      {tags: {variant: String(variant), orientation: 'vertical', area: 'core'}}
    );
  });

  it.snapshot(
    'disabled',
    () => (
      <Wrapper>
        <Tabs aria-label="Issue details" disabled defaultValue="activity">
          {({TabList}) => (
            <TabList>
              {TABS.map(tab => (
                <TabList.Item key={tab.key}>{tab.label}</TabList.Item>
              ))}
            </TabList>
          )}
        </Tabs>
      </Wrapper>
    ),
    {tags: {state: 'disabled', area: 'core'}}
  );

  it.snapshot(
    'single disabled tab',
    () => (
      <Wrapper>
        <Tabs aria-label="Issue details" defaultValue="details">
          {({TabList}) => (
            <TabList>
              {TABS.map(tab => (
                <TabList.Item key={tab.key} disabled={tab.key === 'user-feedback'}>
                  {tab.label}
                </TabList.Item>
              ))}
            </TabList>
          )}
        </Tabs>
      </Wrapper>
    ),
    {tags: {state: 'single-disabled', area: 'core'}}
  );
});
