import type { Components } from 'react-markdown';

export const AutoDirListItem: Components['li'] = ({ node: _node, ...props }) => <li dir="auto" {...props} />;
