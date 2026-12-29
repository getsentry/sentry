import {RuleTester} from 'oxlint/plugins-dev';

import {noDuplicateModalSections} from './noDuplicateModalSections';

const ruleTester = new RuleTester({languageOptions: {parserOptions: {lang: 'tsx'}}});

ruleTester.run('no-duplicate-modal-sections', noDuplicateModalSections, {
  valid: [
    {
      code: `openModal(({Header, Body, Footer}) => (
        <Fragment>
          <Header title="Delete" />
          <Body>Sure?</Body>
          <Footer>Buttons</Footer>
        </Fragment>
      ));`,
    },
    {
      code: `function Modal({Header, isLoading}) {
        return isLoading ? <Header title="Loading" /> : <Header title="Ready" />;
      }`,
    },
    {
      code: `function Modal({Header, Body, isLoading}) {
        if (isLoading) {
          return <Header title="Loading" />;
        }
        return (
          <Fragment>
            <Header title="Ready" />
            <Body />
          </Fragment>
        );
      }`,
    },
    {
      code: `function Modal({Header, error}) {
        return (
          <Fragment>
            {error ? <Header title="Error" /> : <Header title="Ready" />}
          </Fragment>
        );
      }`,
    },
    {
      code: `openModal(deps => (
        <Suspense fallback={<deps.Header title="Loading" />}>
          <deps.Header title="Ready" />
        </Suspense>
      ));`,
    },
    {
      code: `import {Header} from './eventListTable';
      function List() {
        return (
          <Fragment>
            <Header />
            <Header />
          </Fragment>
        );
      }`,
    },
    {
      code: `const Body = styled('div')\`\`;
      function Card() {
        return (
          <div>
            <Body />
            <Body />
          </div>
        );
      }`,
    },
    {
      code: `<PageOverlay
        text={({Header, Body}) => (
          <Fragment>
            <Header>Upgrade</Header>
            <Body>Description</Body>
            <Body>Plan</Body>
          </Fragment>
        )}
      />;`,
    },
    {
      code: `import styled from '@emotion/styled';
      import {Header} from './eventListTable';
      const StyledHeader = styled(Header)\`\`;
      function List() {
        return (
          <Fragment>
            <StyledHeader />
            <StyledHeader />
          </Fragment>
        );
      }`,
    },
    {
      code: `import styled from '@emotion/styled';
      function Modal({Header, isLoading}) {
        const StyledHeader = styled(Header)\`\`;
        return isLoading ? <Header title="Loading" /> : <StyledHeader title="Ready" />;
      }`,
    },
    {
      code: `function Modal({Body, items}) {
        return items.map(item => <Body key={item}>{item}</Body>);
      }`,
    },
    {
      code: `function Card({title: Header}) {
        return (
          <Fragment>
            <Header />
            <Header />
          </Fragment>
        );
      }`,
    },
    {
      code: `import {Header} from './eventListTable';
      function List() {
        const Title = Header;
        return (
          <Fragment>
            <Header />
            <Title />
          </Fragment>
        );
      }`,
    },
  ],
  invalid: [
    {
      code: `openModal(({Header}) => (
        <Fragment>
          <Header title="First" />
          <Header title="Second" />
        </Fragment>
      ));`,
      errors: [{messageId: 'duplicate', data: {name: 'Header'}}],
    },
    {
      code: `function Modal({Body, Footer, showMore}) {
        return (
          <Fragment>
            <Body />
            {showMore && <Body />}
            <Footer />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Body'}}],
    },
    {
      code: `function Modal(props) {
        const {Footer} = props;
        return (
          <div>
            <Footer />
            <Flex>
              <Footer />
            </Flex>
          </div>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Footer'}}],
    },
    {
      code: `function Modal(props) {
        return (
          <Fragment>
            <props.Header title="First" />
            {props.isOpen ? <props.Header title="Second" /> : null}
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Header'}}],
    },
    {
      code: `import styled from '@emotion/styled';
      function Modal({Header}) {
        const StyledHeader = styled(Header)\`
          padding: 0;
        \`;
        return (
          <Fragment>
            <Header title="First" />
            <StyledHeader title="Second" />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Header'}}],
    },
    {
      code: `import styled from '@emotion/styled';
      function Modal(props) {
        const StyledFooter = styled(props.Footer)({padding: 0});
        const PaddedFooter = styled(StyledFooter)\`\`;
        return (
          <Fragment>
            <StyledFooter />
            <PaddedFooter />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Footer'}}],
    },
    {
      code: `function Modal({Header: Title}) {
        return (
          <Fragment>
            <Title text="First" />
            <Title text="Second" />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Header'}}],
    },
    {
      code: `function Modal(props) {
        const {Footer: Actions = DefaultFooter} = props;
        return (
          <Fragment>
            <Actions />
            <props.Footer />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Footer'}}],
    },
    {
      code: `function Modal({Header}) {
        const Title = Header as ComponentType;
        return (
          <Fragment>
            <Header />
            <Title />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Header'}}],
    },
    {
      code: `function Modal(props) {
        const modal = props;
        const Content = modal.Body;
        return (
          <Fragment>
            <Content />
            <modal.Body />
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Body'}}],
    },
    {
      // Only one Header renders at a time, but the rule cannot tell that the
      // two conditions are opposites. One ternary passes.
      code: `function Modal({Header, isLoading}) {
        return (
          <Fragment>
            {isLoading ? <Header title="Loading" /> : null}
            {!isLoading && <Header title="Ready" />}
          </Fragment>
        );
      }`,
      errors: [{messageId: 'duplicate', data: {name: 'Header'}}],
    },
  ],
});
