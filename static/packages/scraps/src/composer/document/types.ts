import type * as React from 'react';

import type {
  ComposerDocument,
  DocumentAttachment,
  DocumentMark,
  DocumentMention,
  DocumentReference,
} from './model';

export interface DocumentNodeActions<T> {
  remove(): void;
  replace(node: T): void;
}

export interface DocumentSuggestionSource<T extends DocumentMention | DocumentReference> {
  getSuggestions(query: string): readonly T[];
  renderSuggestion?(node: T): React.ReactNode;
}

export interface DocumentComposerHandle {
  focus(): void;
  formatText(mark: DocumentMark): void;
  insertAttachment(attachment: DocumentAttachment): void;
  insertMention(mention: DocumentMention): void;
  insertReference(reference: DocumentReference): void;
  setBlockType(type: 'paragraph' | 'quote' | 'codeBlock'): void;
}

export interface DocumentComposerProps extends Omit<
  React.HTMLAttributes<HTMLDivElement>,
  | 'children'
  | 'contentEditable'
  | 'defaultValue'
  | 'onChange'
  | 'onBeforeInput'
  | 'onCopy'
  | 'onPaste'
> {
  onChange(composerDocument: ComposerDocument): void;
  value: ComposerDocument;
  mentionSource?: DocumentSuggestionSource<DocumentMention>;
  onFilesDrop?(files: readonly File[]): void;
  ref?: React.Ref<DocumentComposerHandle>;
  referenceSource?: DocumentSuggestionSource<DocumentReference>;
  renderAttachment?(
    node: DocumentAttachment,
    actions: DocumentNodeActions<DocumentAttachment>
  ): React.ReactNode;
  renderMention?(
    node: DocumentMention,
    actions: DocumentNodeActions<DocumentMention>
  ): React.ReactNode;
  renderReference?(
    node: DocumentReference,
    actions: DocumentNodeActions<DocumentReference>
  ): React.ReactNode;
}
