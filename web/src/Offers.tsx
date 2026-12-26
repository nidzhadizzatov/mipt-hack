import { useEffect, useState, type FormEvent } from 'react';
import { api } from './api';
import type { OfferDraft, OffersPage } from './types';

const kinds = { job: 'Вакансия', internship: 'Стажировка', task: 'Задача для команды' };
const formats = { hybrid: 'Гибрид', office: 'Офис', remote: 'Удалённо' };
const empty: OfferDraft = { company: '', title: '', kind: 'job', topic: 'any', students: '', work_format: 'hybrid', place: '', schedule: '', pay: '', duties: '', skills: '', terms: '' };
const example: OfferDraft = {
  company: 'Условная компания', title: 'ML-инженер', kind: 'job', topic: 'ai', students: '3–6 курс, технические направления',
  work_format: 'hybrid', place: 'Москва, 2 дня в неделю в офисе', schedule: '20 часов в неделю, с 11:00 до 18:00', pay: 'от 90 000 ₽ в месяц',
  duties: 'Обучать модели для поиска по документам\nГотовить данные и проверять качество ответов\nПередавать модели разработчикам и следить за ними в работе',
  skills: 'Python, PyTorch или scikit-learn\nЗнание статистики и основ машинного обучения\nSQL и Git\nУчебный или хакатонный проект по ML',
  terms: 'График подстраиваем под сессию\nНаставник на первые три месяца\nОфициальное оформление',
};
const lines = (text: string) => text.split('\n').map(l => l.replace(/^[\s•*—-]+|\s+$/g, '')).filter(Boolean);

/** Вакансия в том же виде, в каком её пришлёт бот. */
function Preview({ draft, topics }: { draft: OfferDraft; topics: Record<string, string> }) {
  const facts = [['Кого ищем', draft.students], ['Формат', [formats[draft.work_format].toLowerCase(), draft.place.trim()].filter(Boolean).join(', ')], ['График', draft.schedule], ['Оплата', draft.pay.trim() || 'не указана']];
  const blocks = [['Чем заниматься', draft.duties], ['Что нужно', draft.skills], ['Условия', draft.terms]].filter(([, text]) => text.trim());
  return <article className="offer-preview" aria-label="Так увидит студент"><small>Так увидит студент</small><h3>{draft.title}</h3><p>{draft.company}<br />{kinds[draft.kind]} · {topics[draft.topic] ?? 'Любая сфера'}</p>
    <p>{facts.map(([name, value]) => <span key={name}><b>{name}:</b> {value}</span>)}</p>
    {blocks.map(([name, text]) => <div key={name}><b>{name}</b><ul>{lines(text).map((l, i) => <li key={i}>{l}</li>)}</ul></div>)}</article>;
}

/** Предложение компании: сотрудник видит, скольким студентам оно подходит, и отправляет его через бота. */
export default function Offers({ code, topics }: { code: string; topics: Record<string, string> }) {
  const [page, setPage] = useState<OffersPage | null>(null);
  const [draft, setDraft] = useState(empty);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const load = () => api.offers(code).then(setPage).catch(e => setError((e as Error).message));
  useEffect(() => { void load(); }, []);
  const change = (part: Partial<OfferDraft>) => { setDraft({ ...draft, ...part }); setNote(''); setError(''); };
  const count = page?.audience[draft.topic] ?? 0;
  const onSubmit = (e: FormEvent) => { e.preventDefault(); setAsking(true); };
  const send = async () => {
    setBusy(true); setError('');
    try { const sent = await api.sendOffer(code, draft); setNote(`Отправлено. Получили: ${sent.sent}.`); setDraft(empty); setAsking(false); await load(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const line = (name: 'company' | 'title' | 'students' | 'place' | 'schedule' | 'pay', label: string, placeholder: string, required = true) =>
    <label>{label}<input value={draft[name]} required={required} minLength={required ? 2 : undefined} maxLength={150} placeholder={placeholder} onChange={e => change({ [name]: e.target.value })} /></label>;
  const block = (name: 'duties' | 'skills' | 'terms', label: string, required = true) =>
    <label>{label}<textarea rows={5} value={draft[name]} required={required} minLength={required ? 10 : undefined} maxLength={900} placeholder="Каждый пункт с новой строки" onChange={e => change({ [name]: e.target.value })} /></label>;
  return <section className="office-block" aria-busy={busy}><div className="office-title"><h2>Предложения компаний</h2><button className="button button-ghost" onClick={() => void load()}>Обновить</button></div>
    <p>Вакансию получат студенты, которые сами включили предложения в напоминаниях и подходят по сфере. Контакт придёт в служебный чат, когда студент нажмёт «Интересно».</p>
    {asking ? <><Preview draft={draft} topics={topics} />
      <div className="offer-send"><span>Получат: {count}</span><span className="offer-confirm"><button className="button button-ghost" disabled={busy} onClick={() => { setAsking(false); setError(''); }}>Изменить</button><button className="button button-primary" disabled={busy || !count} onClick={() => void send()}>{busy ? 'Отправляем…' : 'Отправить'}</button></span></div></>
    : <form className="offer-form" onSubmit={onSubmit}>
      {line('title', 'Должность или задача', 'ML-инженер')}{line('company', 'Компания', 'Название')}
      <label>Что это<select value={draft.kind} onChange={e => change({ kind: e.target.value as OfferDraft['kind'] })}>{Object.entries(kinds).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      {line('students', 'Кого ищем', '3–6 курс, технические направления')}
      <label>Сфера<select value={draft.topic} onChange={e => change({ topic: e.target.value })}>{Object.keys(page?.audience ?? { any: 0 }).map(id => <option key={id} value={id}>{topics[id] ?? 'Любая'}</option>)}</select></label>
      <label>Формат<select value={draft.work_format} onChange={e => change({ work_format: e.target.value as OfferDraft['work_format'] })}>{Object.entries(formats).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      {line('place', 'Где, если есть офис', 'Москва, 2 дня в неделю', false)}{line('schedule', 'График', '20 часов в неделю, с 11:00 до 18:00')}{line('pay', 'Оплата', 'от 90 000 ₽ в месяц', false)}
      {block('duties', 'Чем заниматься')}{block('skills', 'Что нужно')}{block('terms', 'Условия', false)}
      <div className="offer-send"><span aria-live="polite">{!page ? 'Считаем…' : count ? `Подходит студентов: ${count}` : 'В этой сфере пока никто не включил предложения.'}</span>
        <span className="offer-confirm"><button type="button" className="button button-outline" onClick={() => change(example)}>Заполнить примером</button><button className="button button-primary">Посмотреть</button></span></div>
    </form>}
    {error && <p role="alert" className="form-error">{error}</p>}{note && <p role="status" className="office-note">{note}</p>}
    {page && page.offers.length > 0 && <ul className="offer-list">{page.offers.map((o, i) => <li key={i}><span><strong>{o.title}</strong><small>{o.company} · {o.kind} · {o.topic} · {new Date(o.date).toLocaleDateString('ru-RU')}</small></span><span>Получили: {o.sent}<br />Интересно: <b>{o.interested}</b></span></li>)}</ul>}
  </section>;
}
