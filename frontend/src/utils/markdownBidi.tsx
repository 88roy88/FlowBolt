import { createElement } from 'react';
import type { Components } from 'react-markdown';

// Each block picks its own direction from its first strong character (`dir="auto"`),
// so Hebrew paragraphs render RTL while English ones stay LTR, even within one message.
// List items get it too so bullets/numbers flip side with their text.
const auto =
  (tag: string) =>
  ({ node: _node, ...props }: { node?: unknown }) =>
    createElement(tag, { dir: 'auto', ...props });

export const bidiMarkdownComponents: Components = {
  p: auto('p'),
  li: auto('li'),
  h1: auto('h1'),
  h2: auto('h2'),
  h3: auto('h3'),
  h4: auto('h4'),
  h5: auto('h5'),
  h6: auto('h6'),
  blockquote: auto('blockquote'),
  th: auto('th'),
  td: auto('td'),
};
