import { queryOptions, useQuery } from '@tanstack/react-query';
import { fetchClientConfig, type ClientConfig } from '../services/api';

export const CLIENT_CONFIG_QUERY_KEY = ['client-config'];

const STORAGE_KEY = 'client-config';

function readStoredConfig(): ClientConfig | undefined {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as ClientConfig) : undefined;
  } catch {
    return undefined;
  }
}

// The last config is kept in localStorage and shown while the fresh one loads,
// so flag-gated UI renders in its final state instead of popping in.
export const clientConfigQuery = queryOptions({
  queryKey: CLIENT_CONFIG_QUERY_KEY,
  queryFn: async () => {
    const config = await fetchClientConfig();
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
    } catch {
      /* storage unavailable */
    }
    return config;
  },
  placeholderData: readStoredConfig,
  staleTime: Infinity,
});

export function useClientConfig() {
  return useQuery(clientConfigQuery).data;
}

export function useFeatureFlag(key: string): boolean {
  return useClientConfig()?.features.includes(key) ?? false;
}

export function useFeatureFlagState(key: string): boolean | 'loading' {
  const { data, isPending } = useQuery(clientConfigQuery);
  if (isPending) return 'loading';
  return data?.features.includes(key) ?? false;
}
