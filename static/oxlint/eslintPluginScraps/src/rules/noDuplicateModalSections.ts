import {defineRule, type ESTree} from '@oxlint/plugins';

import {createImportTracker} from '../ast/tracker/imports.ts';
import {getStyledCallInfo} from '../ast/utils/styled.ts';

const SECTIONS = new Set(['Header', 'Body', 'Footer']);

/** How many aliases and `styled(...)` wrappers to follow back to a section. */
const MAX_DEPTH = 5;

/** Nodes that keep a JSX element in the same rendered tree as its parent. */
const JSX_TREE_NODES = new Set([
  'JSXElement',
  'JSXFragment',
  'JSXExpressionContainer',
  'ConditionalExpression',
  'LogicalExpression',
]);

type Section = {element: ESTree.JSXOpeningElement; name: string};

export const noDuplicateModalSections = defineRule({
  meta: {
    type: 'problem',
    docs: {description: 'Render at most one modal Header, Body, and Footer at a time.'},
    schema: [],
    messages: {
      duplicate:
        'This modal already renders a {{name}} here. Render one {{name}} per modal. If only one of them renders at a time, put them in the two arms of one ternary.',
    },
  },

  create(context) {
    const importTracker = createImportTracker(context);
    const sectionsByTree = new Map<ESTree.Node, Section[]>();

    /**
     * Modal sections come from the modal's render props, so they are bound by
     * destructuring (`({Header, Body}) =>`, also renamed as `({Header: Title})`)
     * or read off a props object (`props.Header`). Imported or locally defined
     * components are not, unless they alias a section (`const Title = Header`)
     * or wrap one with `styled(Header)`. Render props passed to another
     * component as a JSX attribute, like `<PageOverlay text={({Header, Body}) =>
     * ...} />`, are not modals.
     */
    function getSectionName(name: ESTree.JSXElementName): string | null {
      if (name.type === 'JSXIdentifier') {
        return getSectionFromIdentifier(name, 0);
      }
      if (name.type === 'JSXMemberExpression' && name.object.type === 'JSXIdentifier') {
        return getSectionFromMember(name.object, name.property.name, 0);
      }
      return null;
    }

    function getSectionFromIdentifier(node: ESTree.Node, depth: number): string | null {
      const definition = importTracker.resolveVariable(node)?.defs[0];
      if (!definition) {
        return null;
      }
      const key = getDestructuredKey(definition.name);
      if (key !== null) {
        return SECTIONS.has(key) && !isJsxAttributeRenderProp(definition.name)
          ? key
          : null;
      }
      return getSectionFromDeclarator(definition.node, depth);
    }

    function getSectionFromMember(
      object: ESTree.Node,
      property: string,
      depth: number
    ): string | null {
      if (!SECTIONS.has(property) || depth >= MAX_DEPTH) {
        return null;
      }
      const definition = importTracker.resolveVariable(object)?.defs[0];
      if (definition?.type === 'Parameter') {
        return isJsxAttributeRenderProp(definition.name) ? null : property;
      }
      // `const modalProps = props` passes the props object on under another name.
      const init =
        definition?.node.type === 'VariableDeclarator'
          ? unwrapTypeExpression(definition.node.init)
          : null;
      if (init?.type === 'Identifier') {
        return getSectionFromMember(init, property, depth + 1);
      }
      return null;
    }

    /** The property name a binding is destructured from, like `Header` in `{Header: Title}`. */
    function getDestructuredKey(binding: ESTree.Node): string | null {
      const target =
        binding.parent?.type === 'AssignmentPattern' && binding.parent.left === binding
          ? binding.parent
          : binding;
      const property = target.parent;
      if (
        property?.type !== 'Property' ||
        property.value !== target ||
        property.computed ||
        property.parent?.type !== 'ObjectPattern'
      ) {
        return null;
      }
      if (property.key.type === 'Identifier') {
        return property.key.name;
      }
      if (property.key.type === 'Literal' && typeof property.key.value === 'string') {
        return property.key.value;
      }
      return null;
    }

    /**
     * Follows `const Title = Header`, `const Title = props.Header`, and
     * `const StyledHeader = styled(Header)` back to the section they render.
     */
    function getSectionFromDeclarator(
      definition: ESTree.Node,
      depth: number
    ): string | null {
      if (depth >= MAX_DEPTH || definition.type !== 'VariableDeclarator') {
        return null;
      }
      const init = unwrapTypeExpression(definition.init);
      if (init?.type === 'TaggedTemplateExpression' || init?.type === 'CallExpression') {
        if (getStyledCallInfo(init, importTracker)?.kind !== 'component') {
          return null;
        }
        const styledCall =
          init.type === 'TaggedTemplateExpression' ? init.tag : init.callee;
        return styledCall.type === 'CallExpression'
          ? getSectionFromExpression(styledCall.arguments[0], depth + 1)
          : null;
      }
      return getSectionFromExpression(init, depth + 1);
    }

    function getSectionFromExpression(
      expression: ESTree.Node | null | undefined,
      depth: number
    ): string | null {
      const node = unwrapTypeExpression(expression);
      if (node?.type === 'Identifier') {
        return getSectionFromIdentifier(node, depth);
      }
      if (
        node?.type === 'MemberExpression' &&
        !node.computed &&
        node.object.type === 'Identifier' &&
        node.property.type === 'Identifier'
      ) {
        return getSectionFromMember(node.object, node.property.name, depth);
      }
      return null;
    }

    /** Strips `as`, `satisfies`, and `!`, which do not change what renders. */
    function unwrapTypeExpression(node: ESTree.Node | null = null): ESTree.Node | null {
      let current = node;
      while (
        current?.type === 'TSAsExpression' ||
        current?.type === 'TSSatisfiesExpression' ||
        current?.type === 'TSNonNullExpression'
      ) {
        current = current.expression;
      }
      return current;
    }

    function isJsxAttributeRenderProp(binding: ESTree.Node): boolean {
      let node: ESTree.Node | null = binding;
      while (
        node &&
        node.type !== 'ArrowFunctionExpression' &&
        node.type !== 'FunctionExpression' &&
        node.type !== 'FunctionDeclaration'
      ) {
        node = node.parent;
      }
      return (
        node?.parent?.type === 'JSXExpressionContainer' &&
        node.parent.parent?.type === 'JSXAttribute'
      );
    }

    /** The outermost node of the JSX tree the element renders in. */
    function getTreeRoot(element: ESTree.JSXElement): ESTree.Node {
      let node: ESTree.Node = element;
      while (node.parent && JSX_TREE_NODES.has(node.parent.type)) {
        node = node.parent;
      }
      return node;
    }

    function getAncestors(node: ESTree.Node, root: ESTree.Node): ESTree.Node[] {
      const ancestors = [node];
      let current = node;
      while (current !== root && current.parent) {
        current = current.parent;
        ancestors.push(current);
      }
      return ancestors;
    }

    /** True when the two elements sit in different arms of a branch. */
    function isExclusive(a: ESTree.Node, b: ESTree.Node, root: ESTree.Node): boolean {
      const ancestorsOfA = getAncestors(a, root);
      const ancestorsOfB = getAncestors(b, root);
      const shared = ancestorsOfB.find(node => ancestorsOfA.includes(node));
      if (!shared) {
        return false;
      }
      const childOfA = ancestorsOfA[ancestorsOfA.indexOf(shared) - 1];
      const childOfB = ancestorsOfB[ancestorsOfB.indexOf(shared) - 1];
      if (shared.type === 'ConditionalExpression') {
        return (
          childOfA !== childOfB && childOfA !== shared.test && childOfB !== shared.test
        );
      }
      if (shared.type === 'LogicalExpression' && shared.operator !== '&&') {
        return childOfA !== childOfB;
      }
      return false;
    }

    return {
      JSXOpeningElement(node) {
        const name = getSectionName(node.name);
        if (!name || node.parent?.type !== 'JSXElement') {
          return;
        }
        const root = getTreeRoot(node.parent);
        const sections = sectionsByTree.get(root) ?? [];
        const duplicate = sections.some(
          section =>
            section.name === name &&
            !isExclusive(section.element.parent, node.parent, root)
        );
        if (duplicate) {
          context.report({node, messageId: 'duplicate', data: {name}});
        }
        sections.push({element: node, name});
        sectionsByTree.set(root, sections);
      },
    };
  },
});
