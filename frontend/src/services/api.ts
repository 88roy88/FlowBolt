import { authSession, credentialsStore } from '../auth';
import type { AssignableRole, ChatAttachment, FileEntry, Project, AIModel, DataSourceSearchResult, ProjectDataSource, DataSourceUpdate, ProjectMember, ProjectGroupGrant, PlatformUser, PlatformGroup, UserStatus, AdUser, AdGroup, PublishDetails, PublishFormConfig, FeatureFlag, FlagTarget, FlagTargetType, DataSourceUsage } from '../types';
import type { LogEvent } from './logger';

const BASE = '/api';

function bearer(token: string): string {
  return token.startsWith('Bearer ') ? token : `Bearer ${token}`;
}

// Fetch with a Bearer token; on a 401, re-acquire credentials and retry once.
async function fetchWithAuth(path: string, options: RequestInit = {}, allowRetry = true): Promise<Response> {
  const token = await authSession.ensureFreshToken();
  const headers = new Headers(options.headers);
  if (token) {
    headers.set('Authorization', bearer(token));
  }

  const res = await fetch(`${BASE}${path}`, { ...options, headers });

  if (res.status === 401 && allowRetry) {
    await authSession.refreshCredentials();
    if (!authSession.hasValidSession()) {
      throw new Error('API error 401: authentication required');
    }
    return fetchWithAuth(path, options, false);
  }
  return res;
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly detail: unknown, text: string) {
    super(`API error ${status}: ${text}`);
  }
}

function apiError(status: number, text: string): ApiError {
  try {
    return new ApiError(status, JSON.parse(text).detail, text);
  } catch {
    return new ApiError(status, text, text);
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);
  const isFormDataBody = typeof FormData !== 'undefined' && options?.body instanceof FormData;
  // Only set JSON Content-Type when body is not FormData.
  if (options?.body && !isFormDataBody) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetchWithAuth(path, { ...options, headers });
  const text = await res.text();
  if (!res.ok) {
    throw apiError(res.status, text);
  }
  if (!text) return undefined as T; // 204 No Content or empty body
  return JSON.parse(text) as T;
}

export async function fetchFileTree(projectId: string): Promise<FileEntry[]> {
  return request<FileEntry[]>(`/files/${projectId}/tree`);
}

export async function fetchFileContent(projectId: string, path: string): Promise<string> {
  const data = await request<{ path: string; content: string }>(
    `/files/${projectId}/file/content?path=${encodeURIComponent(path)}`
  );
  return data.content;
}

export async function saveFileContent(projectId: string, path: string, content: string): Promise<void> {
  await request(`/files/${projectId}/file/content`, {
    method: 'PUT',
    body: JSON.stringify({ path, content }),
  });
}

export async function createFileEntry(projectId: string, path: string, content = ''): Promise<void> {
  await request(`/files/${projectId}/file`, {
    method: 'POST',
    body: JSON.stringify({ path, content }),
  });
}

export async function renameFileEntry(projectId: string, oldPath: string, newPath: string): Promise<void> {
  await request(`/files/${projectId}/file`, {
    method: 'PATCH',
    body: JSON.stringify({ old_path: oldPath, new_path: newPath }),
  });
}

export async function deleteFileEntry(projectId: string, path: string): Promise<void> {
  await request(`/files/${projectId}/file?path=${encodeURIComponent(path)}`, {
    method: 'DELETE',
  });
}

export async function uploadFileEntry(projectId: string, path: string, file: Blob): Promise<void> {
  const res = await fetchWithAuth(`/files/${projectId}/file/upload?path=${encodeURIComponent(path)}`, {
    method: 'POST',
    headers: { 'Content-Type': file.type || 'application/octet-stream' },
    body: file,
  });
  if (!res.ok) {
    throw apiError(res.status, await res.text());
  }
}

export interface AttachmentUploadOptions {
  name: string;
  onProgress?: (fraction: number) => void;
}

// XHR rather than fetch: fetch can't report upload progress.
function postWithProgress(url: string, body: Blob, token: string | undefined, onProgress?: (fraction: number) => void) {
  return new Promise<{ status: number; text: string }>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    if (token) xhr.setRequestHeader('Authorization', bearer(token));
    xhr.setRequestHeader('Content-Type', body.type || 'application/octet-stream');
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(e.loaded / e.total); };
    xhr.onload = () => resolve({ status: xhr.status, text: xhr.responseText });
    xhr.onerror = () => reject(new Error('Upload failed'));
    xhr.send(body);
  });
}

export async function uploadAttachment(
  projectId: string,
  body: Blob,
  options: AttachmentUploadOptions,
  allowRetry = true,
): Promise<ChatAttachment> {
  const params = new URLSearchParams({ name: options.name });
  const token = await authSession.ensureFreshToken();
  const { status, text } = await postWithProgress(
    `${BASE}/uploads/${projectId}/attachments?${params}`, body, token, options.onProgress,
  );
  if (status === 401 && allowRetry) {
    await authSession.refreshCredentials();
    if (!authSession.hasValidSession()) throw new Error('API error 401: authentication required');
    return uploadAttachment(projectId, body, options, false);
  }
  if (status < 200 || status >= 300) throw apiError(status, text);
  return JSON.parse(text) as ChatAttachment;
}

export function attachmentContentUrl(projectId: string, attachmentId: string): string {
  credentialsStore.ensureCookie();
  return `${BASE}/uploads/${projectId}/${attachmentId}/content`;
}

export type SearchHit = { line: number; column: number; preview: string };
export type SearchResult = { path: string; uri?: string; hits: SearchHit[] };

export async function searchFiles(
  sessionId: string,
  query: string,
  opts?: { caseSensitive?: boolean; wordMatch?: boolean; useRegex?: boolean; maxResults?: number; maxHitsPerFile?: number }
): Promise<SearchResult[]> {
  const data = await request<{ query: string; results: SearchResult[] }>(`/files/${sessionId}/search`, {
    method: 'POST',
    body: JSON.stringify({
      query,
      case_sensitive: opts?.caseSensitive ?? false,
      word_match: opts?.wordMatch ?? false,
      use_regex: opts?.useRegex ?? false,
      max_results: opts?.maxResults ?? 2000,
      max_hits_per_file: opts?.maxHitsPerFile ?? 200,
    }),
  });
  return data.results;
}

export type ProjectPage = { projects: Project[]; next_cursor: string | null };

export async function fetchProjects(opts?: { query?: string; cursor?: string; limit?: number }): Promise<ProjectPage> {
  const params = new URLSearchParams();
  if (opts?.query) params.set('q', opts.query);
  if (opts?.cursor) params.set('cursor', opts.cursor);
  if (opts?.limit) params.set('limit', String(opts.limit));
  const qs = params.toString();
  return request<ProjectPage>(qs ? `/projects?${qs}` : '/projects');
}

export async function fetchProject(id: string): Promise<Project> {
  return request<Project>(`/projects/${id}`);
}

export async function createProject(name: string): Promise<Project> {
  return request<Project>('/projects', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
}

export async function deleteProject(id: string): Promise<void> {
  await request(`/projects/${id}`, { method: 'DELETE' });
}

export async function renameProject(projectId: string, name: string): Promise<void> {
  await request(`/projects/${projectId}/name`, {
    method: 'PATCH',
    body: JSON.stringify({ name }),
  });
}

export async function updateProjectModel(projectId: string, model: string): Promise<void> {
  await request(`/projects/${projectId}/model`, {
    method: 'PATCH',
    body: JSON.stringify({ model }),
  });
}

export async function reapProject(projectId: string): Promise<void> {
  await request(`/projects/${projectId}/debug/reap`, { method: 'POST' });
}

export async function fetchPreviewPort(projectId: string): Promise<number> {
  const data = await request<{ port: number }>(`/preview/${projectId}/port`);
  return data.port;
}

export async function fetchChatHistory(projectId: string): Promise<{ id: string; role: string; content: string; created_at: string }[]> {
  return request(`/chat/${projectId}/history`);
}

export async function fetchAgentEvents(projectId: string): Promise<Record<string, unknown>[]> {
  return request(`/chat/${projectId}/events`);
}

export type AgentAliveResponse = {
  alive: boolean;
  phase: string | null;
};

export async function fetchAgentAlive(projectId: string): Promise<AgentAliveResponse> {
  return request<AgentAliveResponse>(`/iaagent/${projectId}/alive`);
}

export async function fetchModels(): Promise<AIModel[]> {
  return request<AIModel[]>('/models');
}

export async function fetchDefaultModel(): Promise<string> {
  const data = await request<{ model: string }>('/models/default');
  return data.model;
}

export interface ClientConfig {
  chat_message_max_chars: number;
  app_description_max_chars: number;
  upload_max_attachment_bytes: number;
  upload_max_image_bytes: number;
  max_attachments_per_message: number;
  max_attachment_text_chars: number;
  attachment_image_types: string[];
  attachment_text_extensions: string[];
  attachment_document_extensions: string[];
  publish_form: PublishFormConfig;
  features: string[];
  data_source_package_url: string | null;
  data_source_trace_url: string | null;
}

export async function fetchClientConfig(): Promise<ClientConfig> {
  return request<ClientConfig>('/config');
}

export async function searchDataSources(queryOrId: string): Promise<DataSourceSearchResult[]> {
  // Backend strips the Bearer prefix before forwarding to FLAPI, so the shared helper is safe here.
  return request<DataSourceSearchResult[]>(`/data-source/search/${encodeURIComponent(queryOrId)}`);
}

export async function fetchProjectDataSources(projectId: string): Promise<ProjectDataSource[]> {
  return request<ProjectDataSource[]>(`/projects/${projectId}/data-sources`);
}

export async function fetchDataSourceUpdates(projectId: string): Promise<DataSourceUpdate[]> {
  return request<DataSourceUpdate[]>(`/projects/${projectId}/data-sources/updates`);
}

export async function fetchDataSourceUsages(projectId: string, dataSourceId: string): Promise<DataSourceUsage[]> {
  return request<DataSourceUsage[]>(`/projects/${projectId}/data-sources/${encodeURIComponent(dataSourceId)}/usages`);
}

export async function deleteProjectDataSource(projectId: string, dataSourceId: string): Promise<void> {
  await request(`/projects/${projectId}/data-sources/${encodeURIComponent(dataSourceId)}`, { method: 'DELETE' });
}

export function downloadZip(projectId: string): void {
  credentialsStore.ensureCookie();
  window.open(`${BASE}/export/${projectId}/zip`, '_blank');
}

export function downloadSingleHtml(projectId: string): void {
  credentialsStore.ensureCookie();
  window.open(`${BASE}/export/${projectId}/html`, '_blank');
}

export async function publishToS3(
  projectId: string,
  details: PublishDetails,
  slug?: string,
): Promise<{ url: string; handle: string }> {
  return request<{ url: string; handle: string }>(`/export/${projectId}/publish`, {
    method: 'POST',
    body: JSON.stringify({ ...details, slug: slug ?? null }),
  });
}

export async function checkSlugAvailability(
  projectId: string,
  slug: string,
  options?: RequestInit
): Promise<{ available: boolean }> {
  return request<{ available: boolean }>(
    `/export/${projectId}/slug/check?slug=${encodeURIComponent(slug)}`,
    options
  );
}

export async function checkBackendHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/health`);
    return res.ok;
  } catch {
    return false;
  }
}

// --- User status & platform ---

export async function fetchMe(): Promise<UserStatus> {
  return request<UserStatus>('/projects/me');
}

// --- Project members ---

export async function fetchProjectMembers(projectId: string): Promise<ProjectMember[]> {
  return request<ProjectMember[]>(`/projects/${projectId}/members`);
}

export async function addProjectMember(
  projectId: string,
  userId: string,
  role: AssignableRole,
  displayName = ''
): Promise<ProjectMember> {
  return request<ProjectMember>(`/projects/${projectId}/members`, {
    method: 'POST',
    body: JSON.stringify({ user_id: userId, display_name: displayName, role }),
  });
}

export async function updateProjectMemberRole(projectId: string, userId: string, role: AssignableRole): Promise<ProjectMember> {
  return request<ProjectMember>(`/projects/${projectId}/members/${encodeURIComponent(userId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ role }),
  });
}

export async function removeProjectMember(projectId: string, userId: string): Promise<void> {
  await request(`/projects/${projectId}/members/${encodeURIComponent(userId)}`, { method: 'DELETE' });
}

// --- Project group grants (share a project with a whole directory group) ---

export async function fetchProjectGroups(projectId: string): Promise<ProjectGroupGrant[]> {
  return request<ProjectGroupGrant[]>(`/projects/${projectId}/members/groups`);
}

export async function addProjectGroup(
  projectId: string,
  groupId: string,
  groupName: string,
  role: AssignableRole,
  email = ''
): Promise<ProjectGroupGrant> {
  return request<ProjectGroupGrant>(`/projects/${projectId}/members/groups`, {
    method: 'POST',
    body: JSON.stringify({ group_id: groupId, group_name: groupName, email, role }),
  });
}

export async function updateProjectGroupRole(
  projectId: string,
  groupId: string,
  role: AssignableRole
): Promise<ProjectGroupGrant> {
  return request<ProjectGroupGrant>(`/projects/${projectId}/members/groups/${encodeURIComponent(groupId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ role }),
  });
}

export async function removeProjectGroup(projectId: string, groupId: string): Promise<void> {
  await request(`/projects/${projectId}/members/groups/${encodeURIComponent(groupId)}`, { method: 'DELETE' });
}

// --- Admin: platform user management ---

export async function fetchPlatformUsers(): Promise<PlatformUser[]> {
  return request<PlatformUser[]>('/admin/users');
}

export async function invitePlatformUser(userId: string, displayName = ''): Promise<PlatformUser> {
  return request<PlatformUser>('/admin/users', {
    method: 'POST',
    body: JSON.stringify({ user_id: userId, display_name: displayName }),
  });
}

export async function revokePlatformUser(userId: string): Promise<void> {
  await request(`/admin/users/${encodeURIComponent(userId)}`, { method: 'DELETE' });
}

export async function fetchPublishedApps(): Promise<{
  project_id: string;
  name: string;
  owner_id: string;
  project_url: string;
  public_path: string;
  created_at: string;
  published_at: string;
  app_type: string | null;
  production_views: number;
  preview_views: number;
}[]> {
  return request('/admin/published-apps');
}

export async function fetchPlatformGroups(): Promise<PlatformGroup[]> {
  return request<PlatformGroup[]>('/admin/groups');
}

export async function invitePlatformGroup(groupId: string, groupName: string, email = ''): Promise<PlatformGroup> {
  return request<PlatformGroup>('/admin/groups', {
    method: 'POST',
    body: JSON.stringify({ group_id: groupId, group_name: groupName, email }),
  });
}

export async function revokePlatformGroup(groupId: string): Promise<void> {
  await request(`/admin/groups/${encodeURIComponent(groupId)}`, { method: 'DELETE' });
}

// --- Admin: feature flags ---

export async function fetchFeatureFlags(): Promise<FeatureFlag[]> {
  return request<FeatureFlag[]>('/admin/flags');
}

export async function addFlagTarget(
  key: string,
  target: { target_type: FlagTargetType; target_id?: string; display_name?: string; email?: string },
): Promise<FlagTarget> {
  return request<FlagTarget>(`/admin/flags/${encodeURIComponent(key)}/targets`, {
    method: 'POST',
    body: JSON.stringify(target),
  });
}

export async function removeFlagTarget(key: string, targetType: FlagTargetType, targetId: string): Promise<void> {
  await request(
    `/admin/flags/${encodeURIComponent(key)}/targets/${targetType}/${encodeURIComponent(targetId)}`,
    { method: 'DELETE' },
  );
}

// --- Directory (users & groups) search ---
// Proxied through the backend (/api/directory/*) rather than hitting the directory
// service directly: in production the directory service is internal-only and
// doesn't serve CORS, so the browser can only reach it via our own authenticated backend.

// The backend matches the term against sAMAccountName, displayName and mail.
export async function searchAdUsers(query: string): Promise<AdUser[]> {
  return request<AdUser[]>(`/directory/users?q=${encodeURIComponent(query)}`);
}

export async function searchAdGroups(query: string): Promise<AdGroup[]> {
  return request<AdGroup[]>(`/directory/groups?q=${encodeURIComponent(query)}`);
}

// --- Logging ---

export async function sendLogs(events: LogEvent[], options?: { keepalive?: boolean }): Promise<void> {
  try {
    const version = import.meta.env.VITE_APP_VERSION || 'unknown';
    await request('/bi/events', {
      method: 'POST',
      headers: { 'X-Client-Version': version },
      body: JSON.stringify(events),
      keepalive: options?.keepalive,
    });
  } catch (error) {
    console.warn('Log send failed:', error);
  }
}
