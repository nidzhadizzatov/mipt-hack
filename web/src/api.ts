import type { Answer, Config, Match, Profile, Program } from './types';

export class ApiError extends Error {}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...options?.headers },
      signal: AbortSignal.timeout(16000),
    });
  } catch {
    throw new ApiError('Не удалось связаться с сервисом. Проверьте соединение и попробуйте ещё раз.');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(typeof body?.detail === 'string' ? body.detail : 'Сервис временно недоступен. Попробуйте ещё раз.');
  }
  return response.json() as Promise<T>;
}

export const api = {
  programs: () => request<Program[]>('/programs'),
  config: () => request<Config>('/config'),
  recommend: (profile: Profile) => request<{ matches: Match[]; mode: 'demo' | 'live' }>('/recommendations', { method: 'POST', body: JSON.stringify(profile) }),
  answer: (question: string, profile: Profile | null) => request<Answer>('/chat', { method: 'POST', body: JSON.stringify({ question, profile }) }),
};
