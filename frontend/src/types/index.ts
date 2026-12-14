export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  actions?: Action[];
  timestamp: number;
  dataSources?: { id: number; name: string }[];
  selectedElements?: SelectedElement[];
  attachments?: ChatAttachment[];
  agentCard?: AgentCard;
  version?: string; // commit_sha
}

export interface ChatAttachment {
  id: string;
  name: string;
  content_type: string;
  width?: number | null;
  height?: number | null;
  text_truncated?: boolean;
  no_text?: boolean;
}

export interface SelectedElement {
  id: string;
  tag: string;
  selector: string;
  text: string;
  classes: string;
  html: string;
  /** Nearest React components, innermost first. */
  components: string[];
}

export type VersionAuthor = 'ai' | 'user' | 'system';
export type VersionErrorCode = 'run_active' | 'dirty_workspace' | 'previewing' | 'busy' | 'failed';

export interface ProjectSummary {
  summary: string;
  tech_stack: string[];
  features: string[];
  file_overview: Record<string, string>;
}

export type AgentCard =
  | { type: 'design_complete'; architecture: boolean; ux: boolean }
  | { type: 'plan_overview'; overview: PlanOverview }
  | { type: 'task_progress'; tasks: ExecutionTask[] }
  | { type: 'project_summary'; summary: ProjectSummary }
  | { type: 'error_fix_request'; errorMessage: string; errorFile?: string; errorLine?: number; errorStack?: string }
  | { type: 'user_edit'; diffs?: FileDiff[]; author?: VersionAuthor }
  | { type: 'fix_progress'; steps: FixStep[]; diffs?: FileDiff[] }
  | { type: 'data_sources_fetched'; dataSources: { dataSourceId: string; dataSourceName: string; dataSchema: string; relevantFields?: string }[] }

  | { type: 'followup_progress'; steps: FollowUpStep[]; answer?: string; filesChanged?: string[]; diffs?: FileDiff[]; stepLimitReached?: boolean }
  | { type: 'interview_answered'; questions: InterviewQuestion[]; answers: InterviewAnswer[] };

export interface Action {
  type: 'file' | 'shell';
  path?: string;
  command?: string;
  output?: string;
}

export interface FileEntry {
  name: string;
  path: string;
  is_directory: boolean;
  children?: FileEntry[];
}

export const ProjectRoles = {
  owner: 'owner',
  viewer: 'viewer',
  editor: 'editor',
  publisher: 'publisher',
  maintainer: 'maintainer',
  admin: 'admin',
} as const;

export type ProjectRole = (typeof ProjectRoles)[keyof typeof ProjectRoles];
export type AssignableRole = 'viewer' | 'editor' | 'publisher' | 'maintainer';

export const WRITE_ROLES: ReadonlySet<ProjectRole> = new Set([
  ProjectRoles.owner, ProjectRoles.editor, ProjectRoles.maintainer, ProjectRoles.admin,
]);
export const PUBLISH_ROLES: ReadonlySet<ProjectRole> = new Set([
  ProjectRoles.owner, ProjectRoles.publisher, ProjectRoles.maintainer, ProjectRoles.admin,
]);
export const MANAGE_ROLES: ReadonlySet<ProjectRole> = new Set([
  ProjectRoles.owner, ProjectRoles.maintainer, ProjectRoles.admin,
]);
export const DELETE_ROLES: ReadonlySet<ProjectRole> = new Set([
  ProjectRoles.owner, ProjectRoles.admin,
]);

export interface Project {
  id: string;
  name: string;
  created_at: string;
  user_id?: string;
  summary?: string;
  selected_model?: string;
  published_url?: string;
  app_type?: string | null;
  app_description?: string | null;
  publish_reason?: string | null;
  role?: ProjectRole;
}

export type PublishDetails = Pick<Project, 'app_type' | 'app_description' | 'publish_reason'>;

export interface AppType {
  id: string;
  name: string;
  examples: string[];
  icon: string;
}

export interface PublishFormConfig {
  app_types: AppType[];
  publish_reasons: string[];
}

export interface ProjectMember {
  user_id: string;
  display_name: string;
  role: AssignableRole;
  created_at: string;
  invited_by: string;
}

export interface ProjectGroupGrant {
  group_id: string;
  group_name: string;
  email: string;
  role: AssignableRole;
  created_at: string;
  invited_by: string;
}

export interface PlatformUser {
  user_id: string;
  display_name: string;
  invited_by: string;
  created_at: string;
}

export interface PlatformGroup {
  group_id: string;
  group_name: string;
  email: string;
  invited_by: string;
  created_at: string;
}

export type FlagTargetType = 'everyone' | 'admins' | 'user' | 'group';

export interface FlagTarget {
  target_type: FlagTargetType;
  target_id: string;
  display_name: string;
  email: string;
  added_by: string;
  created_at: string;
}

export interface FeatureFlag {
  key: string;
  description: string;
  enabled_for_all: boolean;
  enabled_for_admins: boolean;
  targets: FlagTarget[];
}

export interface UserStatus {
  user_id: string;
  is_admin: boolean;
  is_platform_user: boolean;
  can_use_terminal: boolean;
  terminal_admin_only: boolean;
}

export interface AIModel {
  id: string;
  name: string;
  provider: string;
  supports_vision?: boolean;
}

export interface ProjectDataSource {
  data_source_id: string;
  name: string;
  module_path: string;
  package_updated_date: string | null;
  params: ParamLabel[];
}

export interface ParamLabel {
  cube_id: string;
  name: string;
  label: string;
  type: string;
  required: boolean;
  description: string | null;
}

export interface DataSourceUpdate {
  data_source_id: string;
  updated_date: string;
}

export interface DataSourceUsage {
  file: string;
  line: number;
}

export interface DataSourceSearchResult {
  id: number;
  name: string;
  description?: string | null;
}

export interface AdUser {
  cn: string;
  displayName: string;
  distinguishedName: string;
  mail: string;
  sAMAccountName: string;
  uniqueId: string;
}

export interface AdGroup {
  cn: string;
  displayName: string;
  distinguishedName: string;
  description: string;
  mail: string;
  sAMAccountName: string;
  objectGUID: string;
}

// Agent types
export type AgentPhase =
  | 'idle'
  | 'fetching_data_sources'
  | 'interviewing'
  | 'awaiting_interview'
  | 'designing'
  | 'planning'
  | 'awaiting_approval'
  | 'executing'
  | 'fixing'
  | 'exploring'
  | 'complete';

export type AgentPhaseConstMap = { readonly [K in AgentPhase]: K };

// User-facing plan overview (shown during approval)
export interface PlanFeature {
  title: string;
  description: string;
}

export interface PlanDecision {
  id: string;
  title: string;
  chosen: string;
  alternatives: string[];
}

export interface PlanOverview {
  summary: string;
  features: PlanFeature[];
  decisions: PlanDecision[];
}

// Interview (clarifying questions before planning)
export interface InterviewOption {
  label: string;
  description: string;
}

export interface InterviewQuestion {
  id: string;
  header: string;
  question: string;
  options: InterviewOption[];
  multi_select: boolean;
}

export interface InterviewAnswer {
  question_id: string;
  values: string[];
}

export type InterviewMode = 'interview' | 'build';

// Execution tasks (shown during build progress, title-only)
export interface ExecutionTask {
  id: string;
  title: string;
  status: 'pending' | 'running' | 'completed' | 'failed';
}

export interface FixStep {
  id: string;
  step: 'discover' | 'generate' | 'write' | 'validate' | 'retry';
  status: 'running' | 'completed' | 'failed';
  message: string;
}

export interface FileDiff {
  path: string;
  diff: string;
  is_new?: boolean;
  is_deleted?: boolean;
}

export interface FollowUpStep {
  id: string;
  tool: 'grep' | 'glob' | 'read_file' | 'write_file' | 'edit_file' | 'delete_file';
  args: Record<string, string>;
  status: 'running' | 'completed' | 'failed';
  resultPreview?: string;
  iteration: number;
}

export type WSMessage = { _ts?: string } & (
  | { type: 'message'; content: string; model?: string; dataSourceIds?: number[]; mode?: InterviewMode }
  | { type: 'text'; content: string }
  | { type: 'file'; path: string; content: string }
  | { type: 'shell_output'; command: string; output: string }
  | { type: 'action_complete' }
  | { type: 'error'; message: string }
  | { type: 'phase'; phase: AgentPhase }
  | { type: 'design_progress'; stream: 'architecture' | 'ux'; content: string }
  | { type: 'plan_overview'; overview: PlanOverview }
  | { type: 'task_list'; tasks: ExecutionTask[] }
  | { type: 'task_update'; taskId: string; status: 'running' | 'completed' | 'failed'; file?: string }
  | { type: 'plan_response'; action: 'accept' | 'modify'; feedback?: string }
  | { type: 'interview_questions'; questions: InterviewQuestion[] }
  | { type: 'interview_answered'; questions: InterviewQuestion[]; answers: InterviewAnswer[] }
  | { type: 'interview_response'; action: 'submit' | 'skip'; answers?: InterviewAnswer[] }
  | { type: 'project_summary'; summary: ProjectSummary }
  | { type: 'project_renamed'; name: string }
  | { type: 'fix_step'; step: 'discover' | 'generate' | 'write' | 'validate' | 'retry'; status: 'running' | 'completed' | 'failed'; message: string }
  | { type: 'fix_error'; error_message: string; error_file?: string; error_line?: number; error_stack?: string; model?: string }
  | { type: 'data_sources_fetched'; data_sources: { data_source_id: string; data_source_name: string; data_schema: string; relevant_fields?: string }[] }
  | { type: 'data_source_error'; message: string }

  | { type: 'step_limit_reached' }
  | { type: 'followup_step'; tool: string; args: Record<string, string>; status: string; result_preview?: string; iteration: number }
  | { type: 'file_diffs'; diffs: FileDiff[] }
  | { type: 'user_message'; content: string; data_sources?: { id: number; name: string }[]; selected_elements?: Omit<SelectedElement, 'id'>[]; attachments?: ChatAttachment[]; error_fix_request?: { errorMessage: string; errorFile?: string; errorLine?: number; errorStack?: string } }
  | { type: 'plan_accepted'; overview: PlanOverview }
  | { type: 'version_committed'; commit_sha: string; author?: VersionAuthor; diffs?: FileDiff[] }
  | { type: 'version_preview_active'; commit_sha: string; is_latest: boolean }
  | { type: 'version_restored'; commit_sha: string }
  | { type: 'version_error'; message: string; code: VersionErrorCode; files?: string[] }
  | { type: 'workspace_dirty'; files: string[] }
  | { type: 'workspace_reset' }
  | { type: 'turn_aborted' }
  | { type: 'run_released' }
  | { type: 'preview_version'; commit_sha: string }
  | { type: 'exit_preview' }
  | { type: 'restore_version'; commit_sha: string }
  | { type: 'save_version' }
  | { type: 'discard_edits' }
  | { type: 'abort' }
);
