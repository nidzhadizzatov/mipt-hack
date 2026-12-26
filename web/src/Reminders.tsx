import type { Me, Program } from './types';

const frequencies = [['instant', 'Сразу'], ['weekly', 'Раз в неделю'], ['deadline', 'За 3 дня до дедлайна']] as const;

export default function Reminders({ me, topics, programs, error, onChange }: {
  me: Me | null; topics: Record<string, string>; programs: Program[]; error: string; onChange: (change: Partial<Me>) => void;
}) {
  if (!me) return <section className="reminders"><h1>Напоминания</h1>{error ? <p role="alert" className="form-error">{error}</p> : <p className="reminders-status">Загружаю…</p>}</section>;
  const waiting = programs.filter(p => me.waitlist.includes(p.id));
  const status = me.topics.length && me.frequency ? 'Включены. Бот напишет в чат.' : me.topics.length ? 'Осталось выбрать, как часто писать.' : me.frequency ? 'Осталось отметить хотя бы одну тему.' : 'Выключены. Выберите темы и частоту.';
  const toggle = (id: string) => onChange({ topics: me.topics.includes(id) ? me.topics.filter(t => t !== id) : [...me.topics, id] });
  return <section className="reminders"><h1>Напоминания</h1><p className="reminders-status" aria-live="polite">{status}</p>
    {error && <p role="alert" className="form-error">{error}</p>}
    <h2>О чём писать</h2><div className="reminder-topics">{Object.entries(topics).map(([id, label]) => <button key={id} className={me.topics.includes(id) ? 'selected' : ''} aria-pressed={me.topics.includes(id)} onClick={() => toggle(id)}>{label}</button>)}</div>
    <h2>Как часто</h2><div className="reminder-frequency">{frequencies.map(([id, label]) => <button key={id} className={me.frequency === id ? 'selected' : ''} aria-pressed={me.frequency === id} onClick={() => onChange({ frequency: id })}>{label}</button>)}</div>
    <label className="reminder-similar"><input type="checkbox" checked={me.similar} onChange={e => onChange({ similar: e.target.checked })} /><span>Присылать похожее из других тем</span></label>
    <h2>Компании</h2><label className="reminder-similar reminder-offers"><input type="checkbox" checked={me.offers} onChange={e => onChange({ offers: e.target.checked })} /><span>Предложения от компаний<small>{me.offers && !me.topics.length && !me.profile ? 'Отметьте темы выше или пройдите подбор, чтобы мы знали вашу сферу.' : 'Задачи и вакансии по вашей сфере. Контакт передадим, только если нажмёте «Интересно».'}</small></span></label>
    {waiting.length > 0 && <><h2>Ждёте набор</h2><ul className="reminder-waiting">{waiting.map(p => <li key={p.id}><span>{p.short_title}</span><button onClick={() => onChange({ waitlist: me.waitlist.filter(id => id !== p.id) })}>Не ждать</button></li>)}</ul></>}
    {(me.topics.length > 0 || me.frequency || me.offers || waiting.length > 0) && <button className="button button-outline reminders-off" onClick={() => onChange({ topics: [], frequency: null, similar: false, offers: false, waitlist: [] })}>Выключить всё</button>}
  </section>;
}
