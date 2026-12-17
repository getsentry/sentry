import {defineRule, type ESTree} from '@oxlint/plugins';

import {createImportTracker} from '../ast/tracker/imports.ts';

const SECTIONS = new Set(['Header', 'Body', 'Footer']);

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
        'This modal already renders a {{name}} here. Render one {{name}} per modal.',
    },
  },

  create(context) {
    const importTracker = createImportTracker(context);
    const sectionsByTree = new Map<ESTree.Node, Section[]>();

    /**
     * Modal sections come from the modal's render props, so they are bound by
     * destructuring (`({Header, Body}) =>`) or read off a props object
     * (`props.Header`). Imported or locally defined components are not.
     * Render props passed to another component as a JSX attribute, like
     * `<PageOverlay text={({Header, Body}) => ...} />`, are not modals.
     */
    function getSectionName(name: ESTree.JSXElementName): string | null {
      if (name.type === 'JSXIdentifier') {
        if (!SECTIONS.has(name.name)) {
          return null;
        }
        const definition = importTracker.resolveVariable(name)?.defs[0];
        if (
          definition?.name.parent?.type !== 'Property' ||
          definition.name.parent.parent?.type !== 'ObjectPattern' ||
          isJsxAttributeRenderProp(definition.name)
        ) {
          return null;
        }
        return name.name;
      }
      if (
        name.type === 'JSXMemberExpression' &&
        name.object.type === 'JSXIdentifier' &&
        SECTIONS.has(name.property.name)
      ) {
        const definition = importTracker.resolveVariable(name.object)?.defs[0];
        if (
          definition?.type !== 'Parameter' ||
          isJsxAttributeRenderProp(definition.name)
        ) {
          return null;
        }
        return name.property.name;
      }
      return null;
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
