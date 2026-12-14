/**
 * Tests for chatHandlers — the core event processing logic.
 *
 * These tests create a real Zustand-like state container, feed real event
 * sequences through the handlers, and assert the resulting state.
 * No React rendering, no browser — pure logic tests.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { createSendMessageHandler, createFixErrorHandler, setReplayMode, finalizeHistoryReplayState } from '../chatHandlers';
import {
  AGENT_PHASE,
  isAgentAlive,
  isAgentWorking,
  isAwaitingPlanApproval,
  isAwaitingInterview,
  isHistoryRunComplete,
} from '../chatAgentState';
import type { ChatState } from '../chat';
import type { WSMessage, PlanOverview, ProjectSummary, InterviewQuestion } from '../../types';
import { notifyAgentNeedsAttention, notifyBuildComplete } from '../../utils/notifications';

const sessionMock = vi.hoisted(() => ({
  applyProjectName: vi.fn(),
}));

const filesMock = vi.hoisted(() => ({
  openFiles: new Map<string, unknown>(),
  updateFileContent: vi.fn(),
  loadFileTree: vi.fn(),
  refreshOpenFiles: vi.fn(),
  saveVersion: 0,
}));

// Mock external stores — we don't want real file fetches or session lookups
vi.mock('../files', () => ({
  useFilesStore: {
    getState: () => filesMock,
    setState: vi.fn(),
  },
}));

vi.mock('../../utils/notifications', () => ({
  requestPermissionIfNeeded: vi.fn(),
  notifyAgentNeedsAttention: vi.fn(),
  notifyBuildComplete: vi.fn(),
}));

vi.mock('../session', () => ({
  useSessionStore: {
    getState: () => ({
      currentProject: { id: 'proj-1' },
      projectId: 'proj-1',
      updateProjectSummary: vi.fn(),
      applyProjectName: sessionMock.applyProjectName,
    }),
  },
}));

// ---------- Test helpers ----------

const MOCK_PLAN_OVERVIEW: PlanOverview = {
  summary: 'A todo app',
  features: [{ title: 'Add todos', description: 'User can add items' }],
  decisions: [{ id: 'd1', title: 'State management', chosen: 'useState', alternatives: ['useReducer'] }],
};

const MOCK_PROJECT_SUMMARY: ProjectSummary = {
  summary: 'A todo app with add/remove',
  tech_stack: ['React', 'TypeScript'],
  features: ['Add todos', 'Remove todos'],
  file_overview: { 'src/App.tsx': 'Main component' },
};

const INITIAL_STATE: ChatState = {
  messages: [],
  isStreaming: false,
  currentAssistantMessage: '',
  actions: [],
  agentPhase: 'idle',
  designProgress: { architecture: null, ux: null },
  planOverview: null,
  interviewQuestions: null,
  interviewMode: 'interview',
  executionTasks: [],
  followUpStepLimitReached: false,
  error: null,
  buildCompleted: false,
  agentAlive: null,
  agentAlivePollId: 0,
  aborting: false,
  queuedMessages: [],
  queueHeld: false,
  draft: '',
  draftFocusRequest: 0,
  appendToDraft: vi.fn() as unknown as ChatState['appendToDraft'],
  fixSteps: [],
  followUpSteps: [],
  fileDiffs: [],
  projectSummary: null,
  models: [],
  selectedModel: null,
  selectedDataSources: [],
  selectedElements: [],
  pendingAttachments: [],
  historyLoaded: true,
  setDraft: vi.fn() as unknown as ChatState['setDraft'],
  sendMessage: vi.fn() as unknown as ChatState['sendMessage'],
  queueMessage: vi.fn() as unknown as ChatState['queueMessage'],
  removeQueued: vi.fn() as unknown as ChatState['removeQueued'],
  sendQueued: vi.fn() as unknown as ChatState['sendQueued'],
  sendFixError: vi.fn() as unknown as ChatState['sendFixError'],
  rollbackTurn: vi.fn() as unknown as ChatState['rollbackTurn'],
  abortTurn: vi.fn() as unknown as ChatState['abortTurn'],
  reloadAfterAbort: vi.fn() as unknown as ChatState['reloadAfterAbort'],
  respondToPlan: vi.fn() as unknown as ChatState['respondToPlan'],
  respondToInterview: vi.fn() as unknown as ChatState['respondToInterview'],
  setInterviewMode: vi.fn() as unknown as ChatState['setInterviewMode'],
  addMessage: vi.fn() as unknown as ChatState['addMessage'],
  loadHistory: vi.fn() as unknown as ChatState['loadHistory'],
  clearMessages: vi.fn() as unknown as ChatState['clearMessages'],
  clearError: vi.fn() as unknown as ChatState['clearError'],
  setStreaming: vi.fn() as unknown as ChatState['setStreaming'],
  setSelectedModel: vi.fn() as unknown as ChatState['setSelectedModel'],
  addDataSource: vi.fn() as unknown as ChatState['addDataSource'],
  removeDataSource: vi.fn() as unknown as ChatState['removeDataSource'],
  clearDataSources: vi.fn() as unknown as ChatState['clearDataSources'],
  addSelectedElement: vi.fn() as unknown as ChatState['addSelectedElement'],
  removeSelectedElement: vi.fn() as unknown as ChatState['removeSelectedElement'],
  clearSelectedElements: vi.fn() as unknown as ChatState['clearSelectedElements'],
  addAttachments: vi.fn() as unknown as ChatState['addAttachments'],
  removeAttachment: vi.fn() as unknown as ChatState['removeAttachment'],
  loadModels: vi.fn() as unknown as ChatState['loadModels'],
};

/** Create a state container that behaves like Zustand's set/get. */
function createTestStore(initial: ChatState = { ...INITIAL_STATE }) {
  let state = { ...initial };
  const set = (partial: Partial<ChatState> | ((s: ChatState) => Partial<ChatState>)) => {
    const update = typeof partial === 'function' ? partial(state) : partial;
    state = { ...state, ...update };
  };
  const get = () => state;
  return { set, get, state: () => state };
}

/** Cast to WSMessage without TS complaining about partial shapes. */
function msg(data: Record<string, unknown>): WSMessage {
  return data as unknown as WSMessage;
}

// ---------- Tests ----------

describe('createSendMessageHandler — build flow', () => {
  let store: ReturnType<typeof createTestStore>;
  let handler: (msg: WSMessage) => void;
  let cleanup: () => void;

  beforeEach(() => {
    store = createTestStore();
    cleanup = vi.fn();
    setReplayMode(false);
    handler = createSendMessageHandler(store.set, store.get, cleanup);
  });

  it('full build flow produces correct messages and state', () => {
    // 1. User message arrives (from replay)
    handler(msg({ type: 'user_message', content: 'Build a todo app' }));
    expect(store.state().messages).toHaveLength(1);
    expect(store.state().messages[0].role).toBe('user');
    expect(store.state().messages[0].content).toBe('Build a todo app');

    // 2. Design phase
    handler(msg({ type: 'phase', phase: 'designing' }));
    expect(store.state().agentPhase).toBe('designing');

    handler(msg({ type: 'design_progress', stream: 'architecture', content: 'complete' }));
    handler(msg({ type: 'design_progress', stream: 'ux', content: 'complete' }));
    expect(store.state().designProgress).toEqual({ architecture: 'complete', ux: 'complete' });

    // 3. Phase → planning (should create design_complete card)
    handler(msg({ type: 'phase', phase: 'planning' }));
    expect(store.state().agentPhase).toBe('planning');
    expect(store.state().messages).toHaveLength(2);
    expect(store.state().messages[1].agentCard?.type).toBe('design_complete');

    // 4. Plan overview
    handler(msg({ type: 'plan_overview', overview: MOCK_PLAN_OVERVIEW }));
    expect(store.state().planOverview).toEqual(MOCK_PLAN_OVERVIEW);
    expect(store.state().isStreaming).toBe(false);
    expect(store.state().agentAlive).toBe(false);

    // 5. Plan accepted
    handler(msg({ type: 'plan_accepted', overview: MOCK_PLAN_OVERVIEW }));
    expect(store.state().planOverview).toBeNull();
    expect(store.state().messages).toHaveLength(3);
    expect(store.state().messages[2].agentCard?.type).toBe('plan_overview');

    // 6. Execution
    handler(msg({ type: 'phase', phase: 'executing' }));
    expect(store.state().isStreaming).toBe(true);

    handler(msg({ type: 'task_list', tasks: [{ id: 't1', title: 'Types', status: 'pending' }] }));
    expect(store.state().executionTasks).toHaveLength(1);

    handler(msg({ type: 'task_update', taskId: 't1', status: 'running' }));
    expect(store.state().executionTasks[0].status).toBe('running');

    handler(msg({ type: 'task_update', taskId: 't1', status: 'completed' }));
    expect(store.state().executionTasks[0].status).toBe('completed');

    // 7. Completion
    handler(msg({ type: 'action_complete' }));
    expect(store.state().agentPhase).toBe('idle');
    expect(store.state().isStreaming).toBe(false);
    expect(store.state().executionTasks).toHaveLength(0);
    expect(cleanup).toHaveBeenCalledOnce();

    const taskProgressMsg = store.state().messages.find(m => m.agentCard?.type === 'task_progress');
    expect(taskProgressMsg).toBeDefined();
  });

  it('streaming text accumulates and finalizes on action_complete', () => {
    handler(msg({ type: 'text', content: 'Hello ' }));
    handler(msg({ type: 'text', content: 'world' }));
    expect(store.state().currentAssistantMessage).toBe('Hello world');

    handler(msg({ type: 'action_complete' }));
    expect(store.state().currentAssistantMessage).toBe('');
    const result = store.state().messages.find(m => m.role === 'assistant' && m.content === 'Hello world');
    expect(result).toBeDefined();
  });

  it('error event sets error and cleans up', () => {
    handler(msg({ type: 'phase', phase: 'executing' }));
    handler(msg({ type: 'error', message: 'LLM failed' }));

    expect(store.state().error).toBe('LLM failed');
    expect(store.state().isStreaming).toBe(false);
    expect(store.state().agentPhase).toBe('idle');
    expect(cleanup).toHaveBeenCalledOnce();
  });

  it('exploring phase sets isStreaming so follow-up progress is visible', () => {
    handler(msg({ type: 'phase', phase: 'exploring' }));
    expect(store.state().agentPhase).toBe('exploring');
    expect(store.state().isStreaming).toBe(true);
    expect(isAgentWorking(store.state())).toBe(true);
  });

  it('data_sources_fetched creates a card with data source info', () => {
    handler(msg({
      type: 'data_sources_fetched',
      data_sources: [{
        data_source_id: '42',
        data_source_name: 'Sales Data',
        data_schema: '{ revenue: number }',
        relevant_fields: 'revenue, date',
      }],
    }));

    const found = store.state().messages.find(m => m.agentCard?.type === 'data_sources_fetched');
    expect(found).toBeDefined();
    const card = found!.agentCard as { type: 'data_sources_fetched'; dataSources: { dataSourceName: string }[] };
    expect(card.dataSources).toHaveLength(1);
    expect(card.dataSources[0].dataSourceName).toBe('Sales Data');
  });

  it('user_message with data_sources attaches them', () => {
    handler(msg({
      type: 'user_message',
      content: 'Show me the data',
      data_sources: [{ id: 1, name: 'Sales' }],
    }));

    const result = store.state().messages[0];
    expect(result.role).toBe('user');
    expect(result.dataSources).toEqual([{ id: 1, name: 'Sales' }]);
  });

  it('user_message with selected_elements attaches them with ids', () => {
    const element = {
      tag: 'button', selector: 'main > button.cta', text: 'Sign up', classes: 'cta', html: '<button>Sign up</button>', components: ['App'],
    };
    handler(msg({ type: 'user_message', content: 'Make this red', selected_elements: [element] }));

    const result = store.state().messages[0];
    expect(result.content).toBe('Make this red');
    expect(result.selectedElements).toHaveLength(1);
    expect(result.selectedElements![0]).toMatchObject(element);
    expect(result.selectedElements![0].id).toEqual(expect.any(String));
  });

  it('unknown event type does not crash', () => {
    expect(() => {
      handler(msg({ type: 'totally_unknown_event' }));
    }).not.toThrow();
  });
});

describe('createSendMessageHandler — interview flow', () => {
  let store: ReturnType<typeof createTestStore>;
  let handler: (msg: WSMessage) => void;

  const QUESTIONS: InterviewQuestion[] = [
    {
      id: 'q-1',
      header: 'Audience',
      question: 'Who is this for?',
      options: [{ label: 'Me', description: 'Personal use' }],
      multi_select: false,
    },
  ];

  beforeEach(() => {
    store = createTestStore();
    setReplayMode(false);
    handler = createSendMessageHandler(store.set, store.get, vi.fn() as unknown as () => void);
  });

  it.each([
    { replay: false, notified: 1 },
    { replay: true, notified: 0 },
  ])('interview_questions shows the questions (replay: $replay)', ({ replay, notified }) => {
    vi.mocked(notifyAgentNeedsAttention).mockClear();
    setReplayMode(replay);
    try {
      handler(msg({ type: 'interview_questions', questions: QUESTIONS }));
    } finally {
      setReplayMode(false);
    }

    expect(store.state()).toMatchObject({
      agentPhase: 'awaiting_interview',
      interviewQuestions: QUESTIONS,
      isStreaming: false,
      agentAlive: false,
    });
    expect(notifyAgentNeedsAttention).toHaveBeenCalledTimes(notified);
  });

  it('interview_answered adds a historical card and resumes planning', () => {
    const answers = [{ question_id: 'q-1', values: ['Me'] }];
    handler(msg({ type: 'interview_questions', questions: QUESTIONS }));
    handler(msg({ type: 'interview_answered', questions: QUESTIONS, answers }));

    expect(store.state()).toMatchObject({ interviewQuestions: null, agentPhase: 'interviewing' });
    const card = store.state().messages.find((m) => m.agentCard?.type === 'interview_answered')?.agentCard;
    expect(card).toEqual({ type: 'interview_answered', questions: QUESTIONS, answers });
  });

  it('an error while awaiting the interview keeps the questions and phase', () => {
    handler(msg({ type: 'interview_questions', questions: QUESTIONS }));
    handler(msg({ type: 'error', message: 'refused' }));

    expect(store.state()).toMatchObject({
      interviewQuestions: QUESTIONS,
      agentPhase: 'awaiting_interview',
      isStreaming: false,
      error: 'refused',
    });
  });

  it('an error while awaiting plan approval keeps the plan and phase', () => {
    handler(msg({ type: 'plan_overview', overview: MOCK_PLAN_OVERVIEW }));
    handler(msg({ type: 'error', message: 'refused' }));

    expect(store.state()).toMatchObject({
      planOverview: MOCK_PLAN_OVERVIEW,
      agentPhase: 'awaiting_approval',
      error: 'refused',
    });
  });
});

describe('createSendMessageHandler — followup flow', () => {
  let store: ReturnType<typeof createTestStore>;
  let handler: (msg: WSMessage) => void;

  beforeEach(() => {
    store = createTestStore();
    setReplayMode(false);
    handler = createSendMessageHandler(store.set, store.get, vi.fn() as unknown as () => void);
  });

  it('followup steps track running → completed', () => {
    handler(msg({
      type: 'followup_step', tool: 'grep',
      args: { pattern: 'useState' }, status: 'running', iteration: 1,
    }));
    expect(store.state().followUpSteps).toHaveLength(1);
    expect(store.state().followUpSteps[0].status).toBe('running');

    handler(msg({
      type: 'followup_step', tool: 'grep',
      args: { pattern: 'useState' }, status: 'completed',
      result_preview: '3 matches found', iteration: 1,
    }));
    expect(store.state().followUpSteps[0].status).toBe('completed');
    expect(store.state().followUpSteps[0].resultPreview).toBe('3 matches found');
  });

  it('action_complete with followup steps creates followup_progress card', () => {
    handler(msg({ type: 'followup_step', tool: 'read_file', args: {}, status: 'running', iteration: 1 }));
    handler(msg({ type: 'followup_step', tool: 'read_file', args: {}, status: 'completed', iteration: 1 }));
    handler(msg({ type: 'text', content: 'I found the issue.' }));
    handler(msg({ type: 'action_complete' }));

    const found = store.state().messages.find(m => m.agentCard?.type === 'followup_progress');
    expect(found).toBeDefined();
    const card = found!.agentCard as { type: 'followup_progress'; steps: unknown[]; answer?: string };
    expect(card.steps).toHaveLength(1);
    expect(card.answer).toBe('I found the issue.');
  });

  it('step_limit_reached marks the followup card and does not leak into the next turn', () => {
    handler(msg({ type: 'followup_step', tool: 'read_file', args: {}, status: 'running', iteration: 1 }));
    handler(msg({ type: 'followup_step', tool: 'read_file', args: {}, status: 'completed', iteration: 1 }));
    handler(msg({ type: 'step_limit_reached' }));
    handler(msg({ type: 'action_complete' }));

    const card = store.state().messages.find(m => m.agentCard?.type === 'followup_progress')!.agentCard;
    expect(card).toMatchObject({ stepLimitReached: true });
    expect(store.state().followUpStepLimitReached).toBe(false);
  });
});

describe('createSendMessageHandler — replay mode', () => {
  let store: ReturnType<typeof createTestStore>;
  let handler: (msg: WSMessage) => void;
  let cleanup: () => void;

  beforeEach(() => {
    vi.clearAllMocks();
    filesMock.openFiles = new Map([['src/App.tsx', {}]]);
    store = createTestStore();
    cleanup = vi.fn();
    handler = createSendMessageHandler(store.set, store.get, cleanup);
    setReplayMode(true);
  });

  afterEach(() => {
    setReplayMode(false);
    filesMock.openFiles = new Map();
  });

  it('uses _ts timestamps instead of Date.now()', () => {
    handler(msg({ type: 'user_message', content: 'Hello', _ts: '2026-01-15T10:30:00.000Z' }));
    expect(store.state().messages[0].timestamp).toBe(new Date('2026-01-15T10:30:00.000Z').getTime());
  });

  it('still rebuilds cards and messages', () => {
    handler(msg({ type: 'phase', phase: 'designing', _ts: '2026-01-15T10:30:00Z' }));
    handler(msg({ type: 'design_progress', stream: 'architecture', content: 'complete' }));
    handler(msg({ type: 'design_progress', stream: 'ux', content: 'complete' }));
    handler(msg({ type: 'phase', phase: 'planning' }));
    handler(msg({ type: 'text', content: 'Done!' }));
    handler(msg({ type: 'action_complete', _ts: '2026-01-15T10:31:00Z' }));

    const types = store.state().messages.map((m) => m.agentCard?.type ?? m.content);
    expect(types).toEqual(['design_complete', 'Done!']);
    expect(store.state().agentPhase).toBe('idle');
  });

  it('replayed turns do not notify, detach the live handler, or refetch files', () => {
    for (let turn = 0; turn < 3; turn++) {
      handler(msg({ type: 'plan_overview', overview: MOCK_PLAN_OVERVIEW }));
      handler(msg({ type: 'phase', phase: 'executing' }));
      handler(msg({ type: 'file', path: 'src/App.tsx', content: 'old content' }));
      handler(msg({ type: 'task_update', taskId: 't1', status: 'completed', file: 'src/App.tsx' }));
      handler(msg({ type: 'action_complete' }));
    }
    handler(msg({ type: 'error', message: 'boom' }));

    expect(notifyBuildComplete).not.toHaveBeenCalled();
    expect(notifyAgentNeedsAttention).not.toHaveBeenCalled();
    expect(cleanup).not.toHaveBeenCalled();
    expect(filesMock.updateFileContent).not.toHaveBeenCalled();
    expect(filesMock.refreshOpenFiles).not.toHaveBeenCalled();
    expect(filesMock.loadFileTree).not.toHaveBeenCalled();
  });

  it('a failed turn followed by a later turn leaves no error banner', () => {
    handler(msg({ type: 'user_message', content: 'Build it' }));
    handler(msg({ type: 'phase', phase: 'idle' }));
    handler(msg({ type: 'error', message: 'AI processing failed' }));
    handler(msg({ type: 'user_message', content: 'Try again' }));
    handler(msg({ type: 'text', content: 'Done!' }));
    handler(msg({ type: 'action_complete' }));

    expect(store.state().error).toBeNull();
  });

  it('a turn with no ending event does not leak into the next turn', () => {
    handler(msg({ type: 'user_message', content: 'First' }));
    handler(msg({ type: 'phase', phase: 'exploring' }));
    handler(msg({ type: 'followup_step', tool: 'read_file', status: 'running', iteration: 1 }));
    handler(msg({ type: 'text', content: 'Partial answer from a crashed run' }));
    handler(msg({ type: 'user_message', content: 'Second' }));
    handler(msg({ type: 'phase', phase: 'exploring' }));
    handler(msg({ type: 'followup_step', tool: 'edit_file', status: 'running', iteration: 1 }));
    handler(msg({ type: 'text', content: 'Done' }));
    handler(msg({ type: 'action_complete' }));

    const last = store.state().messages.at(-1)!;
    expect(last.content).toBe('Done');
    expect(last.agentCard).toMatchObject({ type: 'followup_progress' });
    const steps = (last.agentCard as { steps: { tool: string }[] }).steps;
    expect(steps.map((s) => s.tool)).toEqual(['edit_file']);
  });

  it('a failed last turn still shows its error', () => {
    handler(msg({ type: 'user_message', content: 'Build it' }));
    handler(msg({ type: 'error', message: 'AI processing failed' }));

    expect(store.state().error).toBe('AI processing failed');
  });

  it('live turns keep their side effects once replay ends', () => {
    setReplayMode(false);
    handler(msg({ type: 'file', path: 'src/App.tsx', content: 'new content' }));
    handler(msg({ type: 'action_complete' }));

    expect(filesMock.updateFileContent).toHaveBeenCalledWith('src/App.tsx', 'new content');
    expect(notifyBuildComplete).toHaveBeenCalledTimes(1);
    expect(cleanup).toHaveBeenCalledTimes(1);
    expect(filesMock.refreshOpenFiles).toHaveBeenCalledTimes(1);
  });
});

describe('createFixErrorHandler', () => {
  let store: ReturnType<typeof createTestStore>;
  let handler: (msg: WSMessage) => void;
  let cleanup: () => void;

  beforeEach(() => {
    store = createTestStore();
    cleanup = vi.fn();
    setReplayMode(false);
    handler = createFixErrorHandler(store.set, store.get, cleanup);
  });

  it('tracks fix steps and creates fix_progress card on complete', () => {
    handler(msg({ type: 'phase', phase: 'fixing' }));
    expect(store.state().agentPhase).toBe('fixing');

    handler(msg({ type: 'fix_step', step: 'discover', status: 'running', message: 'Finding files...' }));
    expect(store.state().fixSteps).toHaveLength(1);
    expect(store.state().fixSteps[0].status).toBe('running');

    handler(msg({ type: 'fix_step', step: 'discover', status: 'completed', message: 'Found 2 files' }));
    expect(store.state().fixSteps).toHaveLength(1);
    expect(store.state().fixSteps[0].status).toBe('completed');

    handler(msg({ type: 'fix_step', step: 'generate', status: 'running', message: 'Generating fix...' }));
    expect(store.state().fixSteps).toHaveLength(2);

    handler(msg({ type: 'fix_step', step: 'generate', status: 'completed', message: 'Fix applied' }));

    handler(msg({ type: 'action_complete' }));
    expect(store.state().agentPhase).toBe('idle');
    expect(store.state().fixSteps).toHaveLength(0);

    const found = store.state().messages.find(m => m.agentCard?.type === 'fix_progress');
    expect(found).toBeDefined();
    const card = found!.agentCard as { type: 'fix_progress'; steps: unknown[] };
    expect(card.steps).toHaveLength(2);
    expect(cleanup).toHaveBeenCalledOnce();
  });

  it('fix error handler processes file updates', () => {
    handler(msg({ type: 'file', path: 'src/App.tsx', content: 'fixed code' }));
    expect(store.state().actions).toHaveLength(1);
    expect(store.state().actions[0].path).toBe('src/App.tsx');
  });

  it('action_complete without fix steps still cleans up', () => {
    handler(msg({ type: 'text', content: 'No issues found' }));
    handler(msg({ type: 'action_complete' }));

    expect(store.state().agentPhase).toBe('idle');
    expect(store.state().currentAssistantMessage).toBe('');
    expect(cleanup).toHaveBeenCalledOnce();
  });
});

describe('chatAgentState helpers', () => {
  it('isAwaitingPlanApproval requires phase and overview', () => {
    expect(isAwaitingPlanApproval({ agentPhase: AGENT_PHASE.awaiting_approval, planOverview: MOCK_PLAN_OVERVIEW })).toBe(true);
    expect(isAwaitingPlanApproval({ agentPhase: AGENT_PHASE.awaiting_approval, planOverview: null })).toBe(false);
    expect(isAwaitingPlanApproval({ agentPhase: AGENT_PHASE.planning, planOverview: MOCK_PLAN_OVERVIEW })).toBe(false);
  });

  it('isAwaitingInterview requires phase and questions', () => {
    expect(isAwaitingInterview({
      agentPhase: AGENT_PHASE.awaiting_interview,
      interviewQuestions: [{ id: 'q-1', header: 'A', question: 'Q?', options: [], multi_select: false }],
    })).toBe(true);
    expect(isAwaitingInterview({ agentPhase: AGENT_PHASE.awaiting_interview, interviewQuestions: null })).toBe(false);
    expect(isAwaitingInterview({ agentPhase: AGENT_PHASE.planning, interviewQuestions: [] })).toBe(false);
  });

  it('isAgentAlive uses poll when known and WS while unknown', () => {
    expect(isAgentAlive({
      error: null,
      agentAlive: null,
      isStreaming: true,
      agentPhase: AGENT_PHASE.idle,
    })).toBe(true);
    expect(isAgentAlive({
      error: null,
      agentAlive: true,
      isStreaming: false,
      agentPhase: AGENT_PHASE.idle,
    })).toBe(true);
    expect(isAgentAlive({
      error: null,
      agentAlive: false,
      isStreaming: true,
      agentPhase: AGENT_PHASE.executing,
    })).toBe(false);
    expect(isAgentAlive({
      error: 'failed',
      agentAlive: true,
      isStreaming: true,
      agentPhase: AGENT_PHASE.executing,
    })).toBe(false);
    expect(isAgentAlive({
      error: null,
      agentAlive: null,
      isStreaming: false,
      agentPhase: AGENT_PHASE.idle,
    })).toBe(false);
  });

});

describe('finalizeHistoryReplayState', () => {
  it('detects completed runs from terminal events', () => {
    expect(isHistoryRunComplete([{ type: 'action_complete' }])).toBe(true);
    expect(isHistoryRunComplete([{ type: 'plan_overview' }])).toBe(true);
    expect(isHistoryRunComplete([{ type: 'followup_step' }])).toBe(false);
  });

  it('keeps replayed state for in-progress run (alive poll handles cleanup)', () => {
    const store = createTestStore();
    const handler = createSendMessageHandler(store.set, store.get, vi.fn() as unknown as () => void);
    const events = [
      { type: 'user_message', content: 'fix product page' },
      { type: 'phase', phase: 'exploring' },
      { type: 'followup_step', tool: 'glob', args: {}, status: 'running', iteration: 0 },
      { type: 'followup_step', tool: 'glob', args: {}, status: 'completed', iteration: 0 },
    ] as Record<string, unknown>[];

    for (const evt of events) {
      handler(evt as WSMessage);
    }
    expect(store.state().agentPhase).toBe('exploring');

    const didReset = finalizeHistoryReplayState(store.set, store.get, events);
    expect(didReset).toBe(true);
    // State is preserved — alive poll will clear if agent is dead
    expect(store.state().agentPhase).toBe('exploring');
    expect(store.state().followUpSteps).toHaveLength(1);
  });

  it('keeps awaiting approval state when plan overview is pending', () => {
    const store = createTestStore({
      ...INITIAL_STATE,
      agentPhase: AGENT_PHASE.awaiting_approval,
      planOverview: MOCK_PLAN_OVERVIEW,
    });
    const events = [{ type: 'plan_overview' }];
    const didReset = finalizeHistoryReplayState(store.set, store.get, events);
    expect(didReset).toBe(false);
    expect(store.state().agentPhase).toBe(AGENT_PHASE.awaiting_approval);
    expect(store.state().planOverview).toEqual(MOCK_PLAN_OVERVIEW);
  });
});

describe('project summary handling', () => {
  it('project_summary is included in action_complete messages', () => {
    const store = createTestStore();
    setReplayMode(false);
    const handler = createSendMessageHandler(store.set, store.get, vi.fn() as unknown as () => void);

    handler(msg({ type: 'project_summary', summary: MOCK_PROJECT_SUMMARY }));
    expect(store.state().projectSummary).toBeDefined();

    handler(msg({ type: 'action_complete' }));

    const found = store.state().messages.find(m => m.agentCard?.type === 'project_summary');
    expect(found).toBeDefined();
    const card = found!.agentCard as { type: 'project_summary'; summary: ProjectSummary };
    expect(card.summary.summary).toBe('A todo app with add/remove');
    expect(store.state().projectSummary).toBeNull();
  });
});

describe('project_renamed handling', () => {
  beforeEach(() => sessionMock.applyProjectName.mockClear());
  afterEach(() => setReplayMode(false));

  it('applies the new name to the current project', () => {
    const store = createTestStore();
    setReplayMode(false);
    const handler = createSendMessageHandler(store.set, store.get, vi.fn() as unknown as () => void);
    handler(msg({ type: 'project_renamed', name: 'Recipe Organizer' }));
    expect(sessionMock.applyProjectName).toHaveBeenCalledWith('proj-1', 'Recipe Organizer');
    expect(store.state().messages).toHaveLength(0);
  });

  it('ignores the event during history replay', () => {
    const store = createTestStore();
    setReplayMode(true);
    const handler = createSendMessageHandler(store.set, store.get, vi.fn() as unknown as () => void);
    handler(msg({ type: 'project_renamed', name: 'Old Name' }));
    expect(sessionMock.applyProjectName).not.toHaveBeenCalled();
  });
});
