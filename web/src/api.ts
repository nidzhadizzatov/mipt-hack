import type { Answer, Config, Match, Me, OfferDraft, OffersPage, OfficeStats, Profile, Program, ScreeningResult, SentOffer } from './types';
import { initData } from './telegram';

export class ApiError extends Error {
  constructor(message: string, readonly status = 0) { super(message); }
}

async function request<T>(path: string, options?: RequestInit, timeout = 35000): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...options?.headers },
      signal: AbortSignal.timeout(timeout),
    });
  } catch {
    throw new ApiError('Не удалось связаться с сервисом. Проверьте соединение и попробуйте ещё раз.');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(typeof body?.detail === 'string' ? body.detail : 'Сервис временно недоступен. Попробуйте ещё раз.', response.status);
  }
  return response.json() as Promise<T>;
}

export const api = {
  programs: () => request<Program[]>('/programs'),
  config: () => request<Config>('/config'),
  recommend: (profile: Profile) => request<{ matches: Match[]; mode: 'demo' | 'live' }>('/recommendations', { method: 'POST', body: JSON.stringify(profile) }),
  answer: (question: string, profile: Profile | null, history: { question: string; answer: string }[]) => request<Answer>('/chat', { method: 'POST', body: JSON.stringify({ question, profile, history }) }),
  me: () => request<Me>('/me', { headers: { 'X-Telegram-Init-Data': initData } }),
  saveMe: (change: Partial<Me>) => request<Me>('/me', { method: 'PATCH', body: JSON.stringify(change), headers: { 'X-Telegram-Init-Data': initData } }),
  officeStats: (code: string) => request<OfficeStats>('/office/stats', { headers: { 'X-Office-Code': code } }),
  offers: (code: string) => request<OffersPage>('/office/offers', { headers: { 'X-Office-Code': code } }),
  sendOffer: (code: string, draft: OfferDraft) => request<SentOffer>('/office/offers', { method: 'POST', body: JSON.stringify(draft), headers: { 'X-Office-Code': code } }, 90000),
  /** Без файла — условные заявки для показа. */
  screen: (code: string, file: File | null) => request<ScreeningResult>(`/office/applications${file ? '' : '/sample'}`, { method: 'POST', body: file, headers: { 'X-Office-Code': code, 'Content-Type': 'text/csv' } }, 90000),
};
