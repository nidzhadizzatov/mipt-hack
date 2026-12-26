import { useEffect, useState, type FormEvent } from 'react';
import { Download, LoaderCircle, Upload } from 'lucide-react';
import { api, ApiError } from './api';
import Offers from './Offers';
import type { Count, OfficeStats, Screening, ScreeningResult } from './types';

const CODE = 'osp-office-code';
const savedCode = () => { try { return sessionStorage.getItem(CODE) ?? ''; } catch { return ''; } };
const saveCode = (code: string) => { try { if (code) sessionStorage.setItem(CODE, code); else sessionStorage.removeItem(CODE); } catch { /* Optional. */ } };
const score = (value: number) => String(value).replace('.', ',');

function downloadTable(items: Screening[]) {
  const criteria = Object.keys(items.find(i => i.average !== null)?.scores ?? {});
  // Апостроф впереди не даёт Excel выполнить текст заявки как формулу.
  const cell = (value: unknown) => { const text = String(value ?? ''); return `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replace(/"/g, '""')}"`; };
  const rows = [['№ в таблице', 'Проект', 'Кратко', 'Трек', ...criteria, 'Средняя', 'Чего не хватает', 'Что спросить'],
    ...items.map(i => [i.number, i.title, i.summary, i.track, ...criteria.map(c => i.scores[c]), i.average === null ? '' : score(i.average), i.flags.join('; '), i.question])];
  const url = URL.createObjectURL(new Blob(['\ufeff' + rows.map(r => r.map(cell).join(';')).join('\r\n')], { type: 'text/csv' }));
  const link = document.createElement('a');
  link.href = url; link.download = 'applications.csv'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Counts({ title, items, empty }: { title: string; items: Count[]; empty: string }) {
  const max = Math.max(1, ...items.map(i => i.count));
  return <section className="office-counts"><h3>{title}</h3>{items.length ? <ul>{items.map(i => <li key={i.label}><span>{i.label}</span><strong>{i.count}</strong><i style={{ width: `${i.count / max * 100}%` }} /></li>)}</ul> : <p>{empty}</p>}</section>;
}

function Applications({ code }: { code: string }) {
  const [result, setResult] = useState<ScreeningResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = async (file: File | null) => {
    if (busy) return;
    setBusy(true); setError('');
    try { setResult(await api.screen(code, file)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return <section className="office-block" aria-busy={busy}><h2>Заявки</h2>
    <p>Загрузите таблицу CSV. Нужен столбец с описанием проекта, остальное по желанию. Имена и контакты не уходят в нейросеть, заявки мы не сохраняем.</p>
    <div className="office-actions">
      <label className={`button button-primary ${busy ? 'is-busy' : ''}`}>{busy ? <LoaderCircle size={18} className="spin" /> : <Upload size={18} />}{busy ? 'Читаю заявки…' : 'Загрузить таблицу'}<input className="sr-only" type="file" accept=".csv,text/csv" disabled={busy} onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void run(file); }} /></label>
      <button className="button button-outline" disabled={busy} onClick={() => void run(null)}>Показать на примере</button>
      {result && <button className="button button-ghost" onClick={() => downloadTable(result.items)}><Download size={18} />Скачать разбор</button>}
    </div>
    {error && <p role="alert" className="form-error">{error}</p>}
    {result && <><p className="office-note">{result.synthetic && 'Заявки условные, для показа. '}{result.scored === 0 ? 'Нейросеть сейчас занята, поэтому проверено только, всё ли заполнено.' : `Оценено ${result.scored} из ${result.items.length}. Оценки ставит нейросеть, решение принимаете вы.`}</p>
      <ol className="application-list">{result.items.map(i => <li key={i.number}>
        <div className="application-head"><h3>{i.title}</h3>{i.average !== null && <strong className="application-score">{score(i.average)} <small>из 10</small></strong>}</div>
        {i.track && <span className="category-label">{i.track}</span>}
        {i.summary && <p>{i.summary}</p>}
        {i.average !== null && <dl>{Object.entries(i.scores).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>}
        {i.flags.length > 0 && <div className="application-flags">{i.flags.map(f => <span key={f}>{f}</span>)}</div>}
        {i.question && <p className="application-question"><b>Спросить:</b> {i.question}</p>}
      </li>)}</ol></>}
  </section>;
}

export default function Office({ topics }: { topics: Record<string, string> }) {
  const [code, setCode] = useState(savedCode);
  const [draft, setDraft] = useState('');
  const [stats, setStats] = useState<OfficeStats | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const open = async (value: string) => {
    setBusy(true); setError('');
    try { setStats(await api.officeStats(value)); setCode(value); saveCode(value); }
    catch (e) { setError((e as Error).message); if (e instanceof ApiError && e.status === 403) { setCode(''); saveCode(''); } }
    finally { setBusy(false); }
  };
  useEffect(() => { if (code) void open(code); }, []);  // код уже вводили в этой вкладке
  const onSubmit = (e: FormEvent) => { e.preventDefault(); if (draft.trim() && !busy) void open(draft.trim()); };

  if (!stats && code && !error) return <section className="office-login" aria-busy="true"><h1>Раздел Офиса</h1><p>Загружаю…</p></section>;
  if (!stats) return <section className="office-login"><h1>Раздел Офиса</h1><p>Для сотрудников ОСП: разбор заявок, предложения компаний и сводка по боту. Код пришлёт бот по команде /office в служебном чате.</p>
    <form onSubmit={onSubmit}><label className="sr-only" htmlFor="office-code">Код доступа</label><input id="office-code" type="password" autoComplete="off" placeholder="Код доступа" value={draft} onChange={e => setDraft(e.target.value)} /><button className="button button-primary" disabled={busy || !draft.trim()}>{busy ? 'Проверяю…' : 'Войти'}</button></form>
    {error && <p role="alert" className="form-error">{error}</p>}</section>;

  const totals: [string, number][] = [['Людей в боте', stats.users], ['Подписаны на новости', stats.subscribed], ['Экспертов в базе', stats.experts], ['Ответов в базе знаний', stats.answers]];
  return <div className="office"><div className="office-title"><h1>Раздел Офиса</h1><button className="button button-ghost" onClick={() => { saveCode(''); setCode(''); setDraft(''); setStats(null); }}>Выйти</button></div>
    <Applications code={code} />
    <Offers code={code} topics={topics} />
    <section className="office-block"><div className="office-title"><h2>Сводка по боту</h2><button className="button button-ghost" disabled={busy} onClick={() => void open(code)}>Обновить</button></div>
      {error && <p role="alert" className="form-error">{error}</p>}
      <dl className="office-totals">{totals.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <div className="office-grid"><Counts title="Ждут набор" items={stats.waiting} empty="В листе ожидания пока никого." /><Counts title="Стадии" items={stats.stages} empty="Подбор пока никто не проходил." /><Counts title="Интересы" items={stats.interests} empty="Темы пока никто не выбирал." /></div>
      <section className="office-gaps"><h3>На что бот не ответил</h3>{stats.gaps.length ? <ul>{stats.gaps.map((q, i) => <li key={i}>{q}</li>)}</ul> : <p>Таких вопросов пока нет.</p>}</section>
    </section></div>;
}
