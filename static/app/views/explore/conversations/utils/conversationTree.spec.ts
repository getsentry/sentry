import {getSubConversationsQuery, parseConversationTree} from './conversationTree';

describe('parseConversationTree', () => {
  it('reads the ancestors of a sub-conversation', () => {
    expect(parseConversationTree('root~parent~child', 'child')).toEqual({
      tree: 'root~parent~child',
      ancestorIds: ['root', 'parent'],
    });
  });

  it('reads a root conversation', () => {
    expect(parseConversationTree('root', 'root')).toEqual({
      tree: 'root',
      ancestorIds: [],
    });
  });

  it('decodes `~` and `%` inside IDs', () => {
    expect(parseConversationTree('a%7Eb~100%25~c%7ed', 'c~d')).toEqual({
      tree: 'a%7Eb~100%25~c%7ed',
      ancestorIds: ['a~b', '100%'],
    });
  });

  it('accepts IDs encoded with encodeURIComponent', () => {
    const id = 'session:1/2';
    const tree = `root~${encodeURIComponent(id)}`;
    expect(parseConversationTree(tree, id)?.ancestorIds).toEqual(['root']);
  });

  it('keeps IDs with a stray `%` as they are', () => {
    expect(parseConversationTree('root~50%off', '50%off')?.ancestorIds).toEqual(['root']);
  });

  it.each([
    ['missing', undefined, 'child'],
    ['empty', '', 'child'],
    ['for another conversation', 'root~other', 'child'],
    ['with an empty ID', 'root~~child', 'child'],
    ['with a trailing delimiter', 'root~child~', 'child'],
  ])('ignores a tree that is %s', (_, tree, conversationId) => {
    expect(parseConversationTree(tree, conversationId)).toBeNull();
  });
});

describe('getSubConversationsQuery', () => {
  it('finds direct children', () => {
    expect(getSubConversationsQuery('root~parent')).toBe(
      'gen_ai.conversation.tree:"root~parent~*" !gen_ai.conversation.tree:"root~parent~*~*"'
    );
  });

  it('escapes search syntax in the tree', () => {
    expect(getSubConversationsQuery('a*"b\\c')).toBe(
      'gen_ai.conversation.tree:"a\\*\\"b\\\\c~*" !gen_ai.conversation.tree:"a\\*\\"b\\\\c~*~*"'
    );
  });
});
