export type Stage = 'exploring' | 'idea' | 'prototype' | 'customers';
export type Topic = 'ai' | 'gametech' | 'energytech' | 'biotech' | 'fintech' | 'edtech' | 'other';
export interface Profile { stage: Stage; topic: Topic }
export interface Source { title: string; url: string }
export interface Program {
  id: string; title: string; short_title: string; category: string;
  description: string; details: string; audience: string; format: string;
  status: 'closed' | 'check'; status_label: string; stages: Stage[]; topics: Topic[];
  image: string; source: Source; updated_at: string;
}
export interface Match { program_id: string; reason: string }
export interface Answer {
  text: string; sources: Source[]; confidence: number;
  needs_handoff: boolean; mode: 'demo' | 'live';
}
export interface Config { mode: 'demo' | 'live'; telegram_url: string | null; contact_email: string; ai_service: string | null }
export const stages: { id: Stage; label: string; description: string }[] = [
  { id: 'exploring', label: 'Ищу идею', description: 'Хочу понять, с чего начать' },
  { id: 'idea', label: 'Есть идея', description: 'Хочу проверить и развить её' },
  { id: 'prototype', label: 'Есть прототип', description: 'Нужны команда и первые клиенты' },
  { id: 'customers', label: 'Есть клиенты', description: 'Пора расти и искать партнёров' },
];
export const topics: { id: Topic; label: string }[] = [
  { id: 'ai', label: 'Искусственный интеллект' }, { id: 'gametech', label: 'GameTech' },
  { id: 'energytech', label: 'EnergyTech' }, { id: 'biotech', label: 'BioTech' },
  { id: 'fintech', label: 'FinTech' }, { id: 'edtech', label: 'EdTech' },
  { id: 'other', label: 'Другая сфера / пока не знаю' },
];
