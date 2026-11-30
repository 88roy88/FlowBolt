import type { WSMessage, Message, FollowUpStep, AgentPhase, ProjectSummary } from '../types';
import { throttle } from '../utils/debounce';
import { useFilesStore } from './files';
import { useSessionStore } from './session';
import { useErrorStore } from './errors';
import {
  requestPermissionIfNeeded,
  notifyAgentNeedsAttention,
  notifyBuildComplete,
} from '../utils/notifications';
import type { ChatState } from './chat';
import {
  ACTIVE_AGENT_PHASES,
  AGENT_PHASE,
  getTransientReset,
  isAwaitingPlanApproval,
  isAwaitingUserInput,
  isHistoryRunComplete,
} from './chatAgentState';

type GetState = () => ChatState;
type SetState = (
  partial: Partial<ChatState> | ((state: ChatState) => Partial<ChatState>),
) => void;

let _replaying = false;

export function setReplayMode(replay: boolean) {
  _replaying = replay;
}

export function isReplaying() {
  return _replaying;
}

let _lastEventTs = 0;

/**
 * After replaying history, decide whether to keep or clear in-progress UI.
 * If the last event is non-terminal the run may still be active — keep the
 * replayed transient state (tasks, steps, etc.) so the cards render immediately.
 * The alive poll will clear it if the agent turns out to be dead.
 */
export function finalizeHistoryReplayState(
  _set: SetState,
  get: GetState,
  events: Array<{ type?: string }>,
): boolean {
  if (isHistoryRunComplete(events)) return false;
  if (isAwaitingPlanApproval(get())) return false;
  // Keep replayed transient state — alive poll handles stale cleanup.
  return true;
}

export function getTimestamp(msg?: { _ts?: string }): number {
  if (msg?._ts) {
    _lastEventTs = new Date(msg._ts).getTime();
    return _lastEventTs;
  }
  return _lastEventTs || Date.now();
}

function generateId(): string {
  return crypto.randomUUID();
}

const _treeRefresh = throttle(() => void useFilesStore.getState().loadFileTree(), 1000);

function refreshFileTreeAfterAgentWrite() {
  if (_replaying) return;
  useFilesStore.setState((s) => ({ saveVersion: s.saveVersion + 1 }));
  _treeRefresh();
}

function refreshOpenFilesAfterAgentWrite() {
  if (_replaying) return;
  void useFilesStore.getState().refreshOpenFiles();
}

function endTurn(cleanup: () => void, isError = false) {
  if (_replaying) return;
  notifyBuildComplete(useSessionStore.getState().currentProject?.name, isError);
  if (!isError) useErrorStore.getState().clearErrors();
  cleanup();
}

function handleFileUpdate(msg: { path: string; content: string }, set: SetState) {
  set((state) => ({
    actions: [
      ...state.actions,
      { type: 'file', path: msg.path },
    ],
  }));
  if (_replaying) return;
  const filesStore = useFilesStore.getState();
  if (filesStore.openFiles.has(msg.path)) {
    filesStore.updateFileContent(msg.path, msg.content);
  }
  _treeRefresh();
}

function handleText(msg: { content: string }, set: SetState) {
  set((state) => ({
    currentAssistantMessage: state.currentAssistantMessage + msg.content,
  }));
}

function handleError(msg: { message: string }, set: SetState, get: GetState, cleanup: () => void) {
  const reset = isAwaitingUserInput(get()) ? { isStreaming: false } : getTransientReset();
  set({ ...reset, agentAlive: false, error: msg.message });
  endTurn(cleanup, true);
}

function handleFixStep(msg: WSMessage & { type: 'fix_step' }, set: SetState) {
  set((state) => {
    const existingIdx = state.fixSteps.findIndex((s) => s.step === msg.step);
    if (existingIdx >= 0) {
      const updated = [...state.fixSteps];
      updated[existingIdx] = {
        id: updated[existingIdx].id,
        step: msg.step,
        status: msg.status,
        message: msg.message,
      };
      return { fixSteps: updated };
    }
    return {
      fixSteps: [
        ...state.fixSteps,
        { id: generateId(), step: msg.step, status: msg.status, message: msg.message },
      ],
    };
  });
}

function handleUserMessage(msg: WSMessage & { type: 'user_message' }, set: SetState) {
  const userMsg: Message = {
    id: generateId(),
    role: 'user',
    content: msg.content || '',
    timestamp: getTimestamp(),
  };
  if (msg.data_sources && msg.data_sources.length > 0) {
    userMsg.dataSources = msg.data_sources;
  }
  if (msg.selected_elements && msg.selected_elements.length > 0) {
    userMsg.selectedElements = msg.selected_elements.map((e) => ({ ...e, id: generateId() }));
  }
  if (msg.error_fix_request) {
    userMsg.agentCard = { type: 'error_fix_request', ...msg.error_fix_request };
  }
  set((s) => ({
    messages: [...s.messages, userMsg],
    ...getTransientReset(),
    error: null,
    planOverview: null,
  }));
}

export function createFixErrorHandler(
  set: SetState,
  get: GetState,
  cleanup: () => void,
) {
  return (msg: WSMessage) => {
    getTimestamp(msg);
    switch (msg.type) {
      case 'phase':
        set({ agentPhase: msg.phase });
        break;

      case 'fix_step':
        handleFixStep(msg, set);
        break;

      case 'file_diffs':
        set({ fileDiffs: msg.diffs });
        break;

      case 'text':
        handleText(msg, set);
        break;

      case 'file':
        handleFileUpdate(msg, set);
        break;

      case 'error':
        handleError(msg, set, get, cleanup);
        break;

      case 'action_complete': {
        const state = get();
        if (state.fixSteps.length > 0) {
          const fixMessage: Message = {
            id: generateId(),
            role: 'assistant',
            content: state.currentAssistantMessage,
            timestamp: getTimestamp(),
            agentCard: { type: 'fix_progress', steps: [...state.fixSteps], diffs: state.fileDiffs },
          };
          set((s) => ({
            messages: [...s.messages, fixMessage],
            ...getTransientReset(),
            agentAlive: false,
            buildCompleted: true,
          }));
        } else {
          set({ ...getTransientReset(), agentAlive: false, buildCompleted: true });
        }
        endTurn(cleanup);
        refreshFileTreeAfterAgentWrite();
        refreshOpenFilesAfterAgentWrite();
        break;
      }
    }
  };
}

export function createSendMessageHandler(
  set: SetState,
  get: GetState,
  cleanup: () => void,
) {
  return (msg: WSMessage) => {
    getTimestamp(msg);
    switch (msg.type) {
      case 'phase':
        handlePhaseChange(msg, set, get);
        break;

      case 'design_progress':
        set((state) => ({
          designProgress: { ...state.designProgress, [msg.stream]: msg.content },
        }));
        break;

      case 'plan_overview':
        set({
          ...getTransientReset(),
          planOverview: msg.overview,
          agentPhase: AGENT_PHASE.awaiting_approval,
        });
        if (!_replaying) {
          notifyAgentNeedsAttention(useSessionStore.getState().currentProject?.name);
        }
        break;

      case 'interview_questions':
        set({
          ...getTransientReset(),
          interviewQuestions: msg.questions,
          agentPhase: AGENT_PHASE.awaiting_interview,
        });
        if (!_replaying) {
          notifyAgentNeedsAttention(useSessionStore.getState().currentProject?.name);
        }
        break;

      case 'interview_answered': {
        const answeredMsg: Message = {
          id: generateId(),
          role: 'assistant',
          content: '',
          timestamp: getTimestamp(),
          agentCard: { type: 'interview_answered', questions: msg.questions, answers: msg.answers },
        };
        set((s) => ({
          messages: [...s.messages, answeredMsg],
          isStreaming: true,
          agentAlive: true,
          agentPhase: AGENT_PHASE.interviewing,
          interviewQuestions: null,
        }));
        break;
      }

      case 'plan_accepted': {
        const acceptedMsg: Message = {
          id: generateId(),
          role: 'assistant',
          content: '',
          timestamp: getTimestamp(),
          agentCard: { type: 'plan_overview', overview: msg.overview },
        };
        set((s) => ({
          messages: [...s.messages, acceptedMsg],
          isStreaming: true,
          agentAlive: true,
          agentPhase: AGENT_PHASE.planning,
          planOverview: null,
        }));
        break;
      }


      case 'task_list':
        set({ executionTasks: msg.tasks });
        break;

      case 'task_update':
        handleTaskUpdate(msg, set);
        break;

      case 'project_summary':
        handleProjectSummary(msg, set);
        break;

      case 'project_renamed': {
        // Skip on history replay: the name may have been changed again since this event.
        const project = useSessionStore.getState().currentProject;
        if (!_replaying && project) useSessionStore.getState().applyProjectName(project.id, msg.name);
        break;
      }

      case 'followup_step':
        handleFollowUpStep(msg, set);
        break;

      case 'step_limit_reached':
        set({ followUpStepLimitReached: true });
        break;

      case 'fix_step':
        handleFixStep(msg, set);
        break;

      case 'file_diffs':
        set({ fileDiffs: msg.diffs });
        break;

      case 'text':
        handleText(msg, set);
        break;

      case 'file':
        handleFileUpdate(msg, set);
        break;

      case 'data_sources_fetched':
        handleDataSourcesFetched(msg, set);
        break;

      case 'user_message':
        handleUserMessage(msg, set);
        break;

      case 'data_source_error':
        console.warn(`Data source error: ${msg.message}`);
        break;

      case 'error':
        handleError(msg, set, get, cleanup);
        break;

      case 'action_complete':
        handleActionComplete(set, get, cleanup);
        break;
    }
  };
}

function handlePhaseChange(
  msg: { phase: AgentPhase },
  set: SetState,
  get: GetState,
) {
  const prevPhase = get().agentPhase;

  if (prevPhase === AGENT_PHASE.designing && msg.phase === AGENT_PHASE.planning) {
    const dp = get().designProgress;
    const designMsg: Message = {
      id: generateId(),
      role: 'assistant',
      content: '',
      timestamp: getTimestamp(),
      agentCard: {
        type: 'design_complete',
        architecture: dp.architecture === 'complete',
        ux: dp.ux === 'complete',
      },
    };
    set((s) => ({ messages: [...s.messages, designMsg] }));
  }

  set({
    agentPhase: msg.phase,
    ...(ACTIVE_AGENT_PHASES.includes(msg.phase) ? { isStreaming: true } : {}),
  });
  if (msg.phase === AGENT_PHASE.executing && !_replaying) {
    requestPermissionIfNeeded();
  }
}

function handleTaskUpdate(
  msg: { taskId: string; status: string; file?: string },
  set: SetState,
) {
  set((state) => ({
    executionTasks: state.executionTasks.map((t) =>
      t.id === msg.taskId ? { ...t, status: msg.status as 'running' | 'completed' | 'failed' } : t
    ),
  }));
  if (msg.file && useFilesStore.getState().openFiles.has(msg.file)) {
    refreshOpenFilesAfterAgentWrite();
  }
  // Task progress UI updates per task; refresh tree here so new files appear before the whole run ends.
  if (
    msg.status === 'completed' ||
    msg.status === 'failed' ||
    (msg.status === 'running' && msg.file)
  ) {
    refreshFileTreeAfterAgentWrite();
  }
}

function handleProjectSummary(
  msg: { summary: ProjectSummary },
  set: SetState,
) {
  // Store summary but don't add card yet — action_complete will add it after task progress
  set({ projectSummary: msg.summary });
  const currentProject = useSessionStore.getState().currentProject;
  if (currentProject) {
    useSessionStore.getState().updateProjectSummary(
      currentProject.id,
      JSON.stringify(msg.summary),
    );
  }
}

function handleFollowUpStep(msg: WSMessage & { type: 'followup_step' }, set: SetState) {
  set((state) => {
    if (msg.status === 'running') {
      return {
        followUpSteps: [
          ...state.followUpSteps,
          {
            id: generateId(),
            tool: msg.tool as FollowUpStep['tool'],
            args: msg.args,
            status: 'running',
            iteration: msg.iteration,
          },
        ],
      };
    }
    const steps = [...state.followUpSteps];
    const idx = steps.findLastIndex(
      (s) => s.tool === msg.tool && s.iteration === msg.iteration && s.status === 'running',
    );
    if (idx >= 0) {
      steps[idx] = {
        ...steps[idx],
        status: msg.status as FollowUpStep['status'],
        resultPreview: msg.result_preview,
      };
    }
    return { followUpSteps: steps };
  });
}

function handleDataSourcesFetched(
  msg: { data_sources: { data_source_id: string; data_source_name: string; data_schema: string; relevant_fields?: string }[] },
  set: SetState,
) {
  const dsMsg: Message = {
    id: generateId(),
    role: 'assistant',
    content: '',
    timestamp: getTimestamp(),
    agentCard: {
      type: 'data_sources_fetched',
      dataSources: msg.data_sources.map((ds) => ({
        dataSourceId: ds.data_source_id,
        dataSourceName: ds.data_source_name,
        dataSchema: ds.data_schema,
        relevantFields: ds.relevant_fields,
      })),
    },
  };
  set((s) => ({ messages: [...s.messages, dsMsg] }));
}

function handleActionComplete(set: SetState, get: GetState, cleanup: () => void) {
  const state = get();
  const newMessages: Message[] = [];

  if (state.fixSteps.length > 0) {
    newMessages.push({
      id: generateId(),
      role: 'assistant',
      content: state.currentAssistantMessage,
      timestamp: getTimestamp(),
      agentCard: { type: 'fix_progress', steps: [...state.fixSteps], diffs: state.fileDiffs },
    });
  } else if (state.followUpSteps.length > 0) {
    const filesChanged = state.actions
      .filter((a) => a.type === 'file' && a.path)
      .map((a) => a.path!);
    newMessages.push({
      id: generateId(),
      role: 'assistant',
      content: state.currentAssistantMessage,
      actions: state.actions.length > 0 ? [...state.actions] : undefined,
      timestamp: getTimestamp(),
      agentCard: {
        type: 'followup_progress',
        steps: [...state.followUpSteps],
        answer: state.currentAssistantMessage || undefined,
        filesChanged: filesChanged.length > 0 ? filesChanged : undefined,
        diffs: [...state.fileDiffs],
        stepLimitReached: state.followUpStepLimitReached || undefined,
      },
    });
  } else if (state.currentAssistantMessage) {
    newMessages.push({
      id: generateId(),
      role: 'assistant',
      content: state.currentAssistantMessage,
      actions: state.actions.length > 0 ? [...state.actions] : undefined,
      timestamp: getTimestamp(),
    });
  }

  if (state.executionTasks.length > 0) {
    newMessages.push({
      id: generateId(),
      role: 'assistant',
      content: '',
      actions: state.actions.length > 0 ? [...state.actions] : undefined,
      timestamp: getTimestamp(),
      agentCard: {
        type: 'task_progress',
        tasks: [...state.executionTasks],
      },
    });
  }

  // Add project summary card after task progress
  if (state.projectSummary) {
    newMessages.push({
      id: generateId(),
      role: 'assistant',
      content: '',
      timestamp: getTimestamp(),
      agentCard: { type: 'project_summary', summary: state.projectSummary },
    });
  }

  set((s) => ({
    messages: [...s.messages, ...newMessages],
    ...getTransientReset(),
    agentAlive: false,
    planOverview: null,
    projectSummary: null,
    buildCompleted: true,
  }));
  endTurn(cleanup);
  refreshFileTreeAfterAgentWrite();
  refreshOpenFilesAfterAgentWrite();
}
