/** Shared mock data used across API mocks and assertions. */

import type { FileEntry } from '../../src/types';

export const PROJECT_ID = 'e2e-test-project-001';

export const MOCK_PROJECT = {
  id: PROJECT_ID,
  name: 'E2E Test Project',
  created_at: new Date().toISOString(),
  model: 'mock/test-model',
  published_url: '',
};

/** A second mock project used to simulate a taken slug in publish tests. */
export const MOCK_PROJECT_WITH_SLUG = {
  id: 'e2e-test-project-002',
  name: 'Published Project',
  created_at: new Date().toISOString(),
  model: 'mock/test-model',
  published_url: 'taken-slug',
};

/** Matches backend `FileEntry` shape (`is_directory`, leading `/` on paths). */
export const MOCK_FILE_TREE: FileEntry[] = [
  {
    name: 'src',
    path: '/src',
    is_directory: true,
    protected: true,
    read_only: false,
    create_upload_blocked: false,
    children: [
      {
        name: 'api',
        path: '/src/api',
        is_directory: true,
        protected: true,
        read_only: false,
        create_upload_blocked: true,
        children: [
          { name: 'client.ts', path: '/src/api/client.ts', is_directory: false, protected: true, read_only: true, create_upload_blocked: false },
        ],
      },
      { name: 'App.tsx', path: '/src/App.tsx', is_directory: false, protected: false, read_only: false, create_upload_blocked: false },
      { name: 'types.ts', path: '/src/types.ts', is_directory: false, protected: false, read_only: false, create_upload_blocked: false },
      { name: 'main.tsx', path: '/src/main.tsx', is_directory: false, protected: true, read_only: true, create_upload_blocked: false },
      { name: 'index.css', path: '/src/index.css', is_directory: false, protected: false, read_only: false, create_upload_blocked: false },
    ],
  },
  { name: 'package.json', path: '/package.json', is_directory: false, protected: true, read_only: false, create_upload_blocked: false },
  { name: 'index.html', path: '/index.html', is_directory: false, protected: true, read_only: false, create_upload_blocked: false },
];

export const MOCK_APP_TSX = `import { Todo } from './types';

export default function App() {
  const _sample: Todo = { id: 'e2e' };
  return <h1>Hello from E2E</h1>;
}
`;

export const MOCK_TYPES_TS = `export interface Todo {
  id: string;
}
// E2E_TYPES_MARKER
`;

export const MOCK_MAIN_TSX = `import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';

ReactDOM.createRoot(document.getElementById('root')!).render(<App />);
`;

/** Minimal replay so ClassicLayout leaves "new project" mode and shows Preview/Code. */
export const CHAT_SEED_EVENTS = [
  { type: 'user_message', content: 'E2E bootstrap' },
  { type: 'text', content: 'Initial assistant response' },
  { type: 'action_complete' },
];

/** Path keys without leading slash — matches API ?path= after normalization. */
export const MOCK_FILE_CONTENTS: Record<string, string> = {
  'src/App.tsx': MOCK_APP_TSX,
  'src/types.ts': MOCK_TYPES_TS,
  'src/main.tsx': MOCK_MAIN_TSX,
  'src/index.css': '/* e2e */',
  'src/api/client.ts': 'export const client = {};\n',
  'package.json': '{"name":"e2e"}',
  'index.html': '<!DOCTYPE html><html><body><div id="root"></div></body></html>',
};

const MOCK_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="9"/></svg>';

export const MOCK_CLIENT_CONFIG = {
  chat_message_max_chars: 100_000,
  app_description_max_chars: 500,
  publish_form: {
    app_types: [
      { id: 'game', name: 'Game', examples: ['Trivia quiz'], icon: MOCK_ICON },
      { id: 'portal', name: 'Portal', examples: ['Team home page'], icon: MOCK_ICON },
      { id: 'dashboard', name: 'Dashboard', examples: ['KPI overview'], icon: MOCK_ICON },
    ],
    publish_reasons: ['To prototype an idea', 'Other'],
  },
  data_source_package_url: null,
  data_source_trace_url: null,
};

export const MOCK_MODELS = [{ id: 'mock/test-model', name: 'Test Model' }];

/** A scripted build sequence — the events the chat WebSocket sends during a build. */
export const BUILD_EVENT_SEQUENCE = [
  { type: 'user_message', content: 'Build a todo app' },
  { type: 'phase', phase: 'designing' },
  { type: 'design_progress', stream: 'architecture', content: 'complete' },
  { type: 'design_progress', stream: 'ux', content: 'complete' },
  { type: 'phase', phase: 'planning' },
  {
    type: 'plan_overview',
    overview: {
      summary: 'A simple todo app with add, remove, and toggle functionality.',
      tasks: [
        { id: 'task-1', title: 'Create types', description: 'TypeScript interfaces', files: ['src/types.ts'], depends_on: [] },
        { id: 'task-2', title: 'Create App', description: 'Main app component', files: ['src/App.tsx'], depends_on: ['task-1'] },
      ],
    },
  },
  // After plan approval:
  { type: 'phase', phase: 'executing' },
  { type: 'task_start', task_id: 'task-1', title: 'Create types' },
  { type: 'task_complete', task_id: 'task-1', title: 'Create types' },
  { type: 'task_start', task_id: 'task-2', title: 'Create App' },
  { type: 'task_complete', task_id: 'task-2', title: 'Create App' },
  { type: 'phase', phase: 'idle' },
  { type: 'action_complete', summary: 'Built a todo app with 2 tasks.' },
];
