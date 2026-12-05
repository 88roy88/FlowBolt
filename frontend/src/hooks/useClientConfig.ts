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

const clientConfigQuery = queryOptions({
  queryKey: CLIENT_CONFIG_QUERY_KEY,
  queryFn: async () => {
    const config = await fetchClientConfig();
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
    } catch {}
    return config;
  },
  placeholderData: readStoredConfig,
  staleTime: Infinity,
});

export function useClientConfigQuery() {
  return useQuery(clientConfigQuery);
}

export function useClientConfig() {
  return useClientConfigQuery().data;
}

export function useFeatureFlag(key: string): boolean {
  return useClientConfig()?.features.includes(key) ?? false;
}

export function useFeatureFlagState(key: string): boolean | 'loading' {
  const { data, isPending } = useQuery(clientConfigQuery);
  if (isPending) return 'loading';
  return data?.features.includes(key) ?? false;
}
