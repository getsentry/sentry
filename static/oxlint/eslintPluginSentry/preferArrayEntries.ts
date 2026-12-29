import {defineRule, type ESTree, type Variable} from '@oxlint/plugins';

function getIndexedLoop(node: ESTree.ForStatement) {
  const {init, test, update} = node;
  if (
    init?.type !== 'VariableDeclaration' ||
    init.kind !== 'let' ||
    init.declarations.length !== 1
  ) {
    return null;
  }
  const [counter] = init.declarations;
  if (
    counter?.id.type !== 'Identifier' ||
    counter.init?.type !== 'Literal' ||
    counter.init.value !== 0 ||
    test?.type !== 'BinaryExpression' ||
    test.operator !== '<' ||
    test.left.type !== 'Identifier' ||
    test.left.name !== counter.id.name ||
    test.right.type !== 'MemberExpression' ||
    test.right.computed ||
    test.right.optional ||
    test.right.object.type !== 'Identifier' ||
    test.right.property.name !== 'length' ||
    update?.type !== 'UpdateExpression' ||
    update.operator !== '++' ||
    update.argument.type !== 'Identifier' ||
    update.argument.name !== counter.id.name
  ) {
    return null;
  }
  return {counter, array: test.right.object};
}

// Oxlint's JS plugins have no type checker. Exclude known non-arrays and
// report without an autofix since an inferred value can still be array-like.
function isArrayCandidate(array: Variable) {
  const type = array.identifiers[0]?.typeAnnotation?.typeAnnotation;
  if (type) {
    const annotation = type.type === 'TSTypeOperator' ? type.typeAnnotation : type;
    return (
      annotation.type === 'TSArrayType' ||
      annotation.type === 'TSTupleType' ||
      annotation.type === 'TSIndexedAccessType' ||
      (annotation.type === 'TSTypeReference' &&
        annotation.typeName.type === 'Identifier' &&
        (annotation.typeName.name === 'Array' ||
          annotation.typeName.name === 'ReadonlyArray'))
    );
  }
  const declaration = array.defs[0]?.node;
  const init = declaration?.type === 'VariableDeclarator' ? declaration.init : null;
  return (
    init?.type !== 'Literal' &&
    init?.type !== 'TemplateLiteral' &&
    init?.type !== 'ObjectExpression'
  );
}

function isRead(member: ESTree.MemberExpression) {
  const value = member.parent.type === 'TSNonNullExpression' ? member.parent : member;
  const {parent} = value;
  return !(
    (parent.type === 'AssignmentExpression' && parent.left === value) ||
    parent.type === 'UpdateExpression' ||
    (parent.type === 'UnaryExpression' && parent.operator === 'delete') ||
    (parent.type === 'CallExpression' && parent.callee === value) ||
    (parent.type === 'TaggedTemplateExpression' && parent.tag === value) ||
    ((parent.type === 'ForInStatement' || parent.type === 'ForOfStatement') &&
      parent.left === value) ||
    parent.type === 'ArrayPattern' ||
    (parent.type === 'Property' && parent.parent.type === 'ObjectPattern') ||
    parent.type === 'AssignmentPattern' ||
    parent.type === 'RestElement'
  );
}

export const preferArrayEntries = defineRule({
  meta: {
    type: 'suggestion',
    docs: {
      description:
        'Prefer array.entries() when a loop needs both the index and the item.',
    },
    schema: [],
    messages: {
      preferEntries:
        'Use `for (const [{{index}}, item] of {{array}}.entries())` to read both the index and the item.',
    },
  },
  create({sourceCode, report}) {
    return {
      ForStatement(node) {
        const loop = getIndexedLoop(node);
        if (!loop) {
          return;
        }
        const [index] = sourceCode.getDeclaredVariables(loop.counter);
        const array = sourceCode
          .getScope(loop.array)
          .references.find(ref => ref.identifier === loop.array)?.resolved;
        if (!index || !array || index === array || !isArrayCandidate(array)) {
          return;
        }

        const inBody = (id: ESTree.Node) =>
          id.range[0] >= node.body.range[0] && id.range[1] <= node.body.range[1];
        const indexUses = new Set<ESTree.Node>();
        for (const ref of index.references) {
          if (inBody(ref.identifier)) {
            if (ref.isWrite()) {
              return;
            }
            indexUses.add(ref.identifier);
          }
        }

        // Only handle direct reads. Leave mutations, lookahead and deferred reads alone.
        let reads = 0;
        for (const ref of array.references) {
          if (!inBody(ref.identifier)) {
            continue;
          }
          const member = ref.identifier.parent;
          if (
            member.type !== 'MemberExpression' ||
            member.object !== ref.identifier ||
            ref.from.variableScope !== index.scope.variableScope ||
            !isRead(member)
          ) {
            return;
          }
          if (!member.computed && member.property.name === 'length') {
            continue;
          }
          if (!member.computed || !indexUses.delete(member.property)) {
            return;
          }
          reads++;
        }

        // typescript/prefer-for-of covers loops that only use the index to read the item.
        if (reads > 0 && indexUses.size > 0) {
          report({
            node: loop.counter,
            messageId: 'preferEntries',
            data: {index: index.name, array: array.name},
          });
        }
      },
    };
  },
});
