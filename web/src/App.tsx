import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ArrowUp, Bell, Bookmark, Check, LayoutGrid, LoaderCircle, Menu, MessageCircle, Sparkles, Search, X } from 'lucide-react';
import { api } from './api';
import Office from './Office';
import Reminders from './Reminders';
import { inTelegram } from './telegram';
import { stages, topics, type Answer, type Config, type Match, type Me, type Profile, type Program, type Stage, type Topic } from './types';

const categories = ['Все', 'Акселерация', 'Гранты', 'Нетворкинг', 'Образование', 'Кейс-чемпионат'];
const prompts = ['У меня есть идея. С чего начать?', 'Как получить грантовую поддержку?', 'Можно участвовать из другого вуза?', 'Что такое пицца-питч?'];

function safeRead<T>(storage: Storage, key: string, fallback: T): T {
  try { return JSON.parse(storage.getItem(key) || 'null') ?? fallback; } catch { return fallback; }
}
function saveLocal(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* Storage is optional. */ }
}
function initialProfile(): Profile | null {
  try {
    const p = safeRead<Profile | null>(sessionStorage, 'osp-profile', null);
    return p && stages.some(s => s.id === p.stage) && topics.some(t => t.id === p.topic) ? p : null;
  } catch { return null; }
}

function Dialog({ title, children, onClose, wide = false, className = '' }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean; className?: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { node.close(); document.body.style.overflow = previous; };
  }, []);
  return <dialog ref={ref} className={`dialog ${wide ? 'dialog-wide' : ''} ${className}`} aria-label={title}
    onCancel={e => { e.preventDefault(); onClose(); }} onClose={e => { if (!e.currentTarget.open) onClose(); }} onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
    <button className="icon-button dialog-close" aria-label="Закрыть окно" onClick={onClose}><X size={21} /></button>
    <div className="dialog-panel">{children}</div>
  </dialog>;
}

function ProgramCard({ program, featured, saved, toggleSave, onOpen, recommended }: {
  program: Program; featured: boolean; saved: boolean; toggleSave: () => void; onOpen: () => void; recommended: boolean;
}) {
  return <article className={`program-card ${featured ? 'program-featured' : ''}`}>
    <div className="program-image"><img src={program.image} alt="" loading="lazy" />
      <button className={`save-button ${saved ? 'is-saved' : ''}`} aria-label={`${saved ? 'Убрать из избранного' : 'Сохранить'}: ${program.short_title}`} aria-pressed={saved} onClick={toggleSave}><Bookmark size={18} fill={saved ? 'currentColor' : 'none'} /></button>
    </div>
    <div className="program-copy"><div className="program-topline"><span className="category-label">{program.category}</span>{recommended && <span className="recommended-tag">Для вас</span>}</div>
      <h3>{program.short_title}</h3><p>{program.description}</p>
      <div className="program-bottom"><span className="program-status"><span className={`status-dot ${program.status}`} />{program.status === 'closed' ? 'Набор закрыт' : 'Даты в анонсах ОСП'}</span>
        <button className="card-link" onClick={onOpen} aria-label={`Подробнее: ${program.short_title}`}>Подробнее</button>
      </div>
    </div>
  </article>;
}

function ProfileWizard({ programs, profile, onDone, onBrowse, onOpen, onClose }: {
  programs: Program[]; profile: Profile | null; onDone: (profile: Profile, matches: Match[]) => void; onBrowse: () => void; onOpen: (program: Program) => void; onClose: () => void;
}) {
  const [step, setStep] = useState(1);
  const [stage, setStage] = useState<Stage | null>(profile?.stage ?? null);
  const [topic, setTopic] = useState<Topic | null>(profile?.topic ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [matches, setMatches] = useState<Match[]>([]);
  const [mode, setMode] = useState('demo');
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => { bodyRef.current?.parentElement?.scrollTo({ top: 0, behavior: 'instant' }); }, [step]);  // на телефоне боком листается всё окно
  const submit = async () => {
    if (!stage || !topic || loading) return;
    setLoading(true); setError('');
    try {
      const result = await api.recommend({ stage, topic });
      setMatches(result.matches); setMode(result.mode); onDone({ stage, topic }, result.matches); setStep(3);
    } catch (e) { setError((e as Error).message); } finally { setLoading(false); }
  };
  return <Dialog title="Подбор программы" onClose={onClose} className="wizard-dialog">
    <div className="step-indicator"><span className={step >= 1 ? 'active' : ''} /><span className={step >= 2 ? 'active' : ''} /></div>
    <p className="step-caption">{step < 3 ? `Вопрос ${step} из 2` : 'Подбор завершён'}</p>
    <h2>{step === 1 ? 'На какой вы стадии?' : step === 2 ? 'Что вам интересно?' : matches.length ? 'Вам подойдут' : 'Ничего не подошло'}</h2>
    <p className="dialog-description">{step === 1 ? 'Рассказывать об идее не нужно.' : step === 2 ? 'Если ещё не определились, выберите последний вариант.' : matches.length ? 'Нажмите на программу, чтобы посмотреть условия.' : 'Посмотрите все программы или спросите сотрудника ОСП.'}</p>
    <div className="wizard-body" key={step} ref={bodyRef}>
    {step === 1 && <div className="stage-options">{stages.map((s, i) => <button key={s.id} className={`stage-option ${stage === s.id ? 'selected' : ''}`} onClick={() => setStage(s.id)} aria-pressed={stage === s.id}><span className="option-number">0{i + 1}</span><span><strong>{s.label}</strong><small>{s.description}</small></span><span className="radio-mark">{stage === s.id && <Check size={14} />}</span></button>)}</div>}
    {step === 2 && <div className="topic-options">{topics.map(t => <button className={`topic-option ${topic === t.id ? 'selected' : ''}`} key={t.id} onClick={() => setTopic(t.id)} aria-pressed={topic === t.id}>{t.label}{topic === t.id && <Check size={16} />}</button>)}</div>}
    {step === 3 && <div className="wizard-results">{matches.map(match => {
      const p = programs.find(p => p.id === match.program_id);
      return p && <button className="wizard-result" key={p.id} onClick={() => onOpen(p)}><img src={p.image} alt="" /><span><span className="category-label">{p.category}</span><strong>{p.short_title}</strong><span>{match.reason}</span><small>{p.status_label}</small></span></button>;
    })}{mode === 'demo' && <p className="demo-note">Демонстрационный подбор по каталогу программ.</p>}</div>}
    </div>
    {error && <p role="alert" className="form-error">{error}</p>}
    <div className="wizard-actions"><button className="button button-ghost wizard-back" disabled={loading || step === 1} onClick={() => { setStep(step - 1); setError(''); }}>Назад</button>
      <button className="button button-primary" disabled={step === 1 ? !stage : step === 2 ? !topic || loading : false} onClick={() => { if (step === 1) setStep(2); else if (step === 2) void submit(); else onBrowse(); }}>{loading ? <><LoaderCircle size={18} className="spin" /> Подбираем…</> : <>{step === 1 ? 'Дальше' : step === 2 ? 'Подобрать' : 'К программам'}</>}</button>
    </div>
    <p className="privacy-note">{inTelegram ? 'Бот запомнит ответы. Удалить: /delete в чате.' : 'Ответы хранятся только в этой вкладке.'}</p>
  </Dialog>;
}

interface ChatMessage { id: number; role: 'user' | 'assistant'; text: string; answer?: Answer; error?: boolean }

/** Живёт в App, а не в чате: переписка не пропадает, когда человек уходит в каталог и возвращается. */
function useChat(profile: Profile | null) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);  // два быстрых нажатия приходят раньше, чем обновится busy
  const nextId = useRef(0);
  const add = (message: Omit<ChatMessage, 'id'>) => setMessages(m => [...m, { ...message, id: nextId.current++ }]);
  const send = async (text: string) => {
    const value = text.trim();
    if (!value || sending.current) return;
    sending.current = true;
    // Прошлые вопросы с ответами: без них «а в пицца-питче?» не понять.
    const history = messages.flatMap((m, i) => m.role === 'user' ? [{ question: m.text.slice(0, 300), answer: messages[i + 1]?.answer && !messages[i + 1].answer!.needs_handoff ? messages[i + 1].text.slice(0, 500) : '' }] : []).slice(-3);
    setQuestion(''); setBusy(true); add({ role: 'user', text: value });
    try {
      const answer = await api.answer(value, profile, history);
      add({ role: 'assistant', text: answer.text, answer });
    } catch (e) { add({ role: 'assistant', text: (e as Error).message, error: true }); }
    finally { sending.current = false; setBusy(false); }
  };
  return { messages, question, setQuestion, busy, send };
}

function Assistant({ chat, profile, onProfile, onContact, onProgram, config }: {
  chat: ReturnType<typeof useChat>; profile: Profile | null; onProfile: () => void; onContact: () => void; onProgram: () => void; config: Config | null;
}) {
  const { messages, question, setQuestion, busy, send } = chat;
  const messagesRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const container = messagesRef.current;
    if (!messages.length || !container) return;
    const last = container.lastElementChild!;  // длинный ответ читают с начала, а не с последней строки
    if (messages[messages.length - 1].role === 'user' || busy) container.scrollTop = container.scrollHeight;
    else container.scrollTop += last.getBoundingClientRect().top - container.getBoundingClientRect().top - 14;
  }, [messages, busy]);
  const onSubmit = (e: FormEvent) => { e.preventDefault(); void send(question); };
  return <section className="assistant-layout" aria-label="Чат с ассистентом">
    <aside className="assistant-sidebar"><h1>Вопрос о&nbsp;программах</h1><p>Ответ придёт со ссылкой на материалы ОСП. Если его там нет, подскажем, как спросить сотрудника.</p>
      <button className="profile-box" onClick={onProfile}><span><strong>{profile ? stages.find(s => s.id === profile.stage)?.label : 'Укажите стадию и сферу'}</strong><small>{profile ? topics.find(t => t.id === profile.topic)?.label : 'Ответы станут точнее'}</small></span></button>
      <div className="assistant-suggestions"><h2>Частые вопросы</h2>{prompts.map(p => <button key={p} disabled={busy} onClick={() => { void send(p); panelRef.current?.scrollIntoView({ block: 'nearest', behavior: 'instant' }); }}>{p}</button>)}</div>
      <button className="sidebar-contact" onClick={onContact}><span>Спросить сотрудника<small>Написать в ОСП</small></span></button>
    </aside>
    <div className="chat-panel" ref={panelRef}><div className="chat-topbar"><img className="assistant-avatar" src="/brand/osp-icon.webp" alt="" /><div><strong>Навигатор ОСП</strong><small>Помощник по программам МФТИ</small></div>{config && config.mode !== 'live' && <span className="chat-mode">Демо</span>}</div>
      <div ref={messagesRef} className="chat-messages" role="log" aria-label="Переписка" aria-live="polite" aria-busy={busy}>
        {messages.length === 0 ? <div className="chat-welcome"><h2>О чём хотите узнать?</h2><p>Например:</p><div className="chat-quick-prompts">{prompts.slice(0, inTelegram ? 4 : 3).map(p => <button key={p} onClick={() => void send(p)}>{p}</button>)}</div></div> : messages.map(m => <article key={m.id} className={`chat-message ${m.role} ${m.error ? 'message-error' : ''}`}><span className="message-author">{m.role === 'user' ? 'Вы' : 'Навигатор ОСП'}</span><p>{m.text}</p>{m.answer?.sources.length ? <div className="message-sources">{m.answer.sources.map(s => <a href={s.url} target="_blank" rel="noreferrer" key={s.url}>{s.title}</a>)}</div> : null}{(m.answer?.needs_handoff || m.error) && <button className="message-contact" onClick={onContact}>Задать вопрос сотруднику</button>}</article>)}
        {busy && <div className="typing-indicator" role="status"><LoaderCircle size={16} className="spin" /> Ищу в материалах ОСП…</div>}
      </div>
      <form className="chat-composer" onSubmit={onSubmit}><label className="sr-only" htmlFor="chat-question">Ваш вопрос ассистенту</label><textarea id="chat-question" value={question} onChange={e => setQuestion(e.target.value)} placeholder="Спросите о программах и возможностях…" maxLength={2000} rows={2} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(question); } }} /><button className="send-button" type="submit" disabled={!question.trim() || busy} aria-label="Отправить вопрос">{busy ? <LoaderCircle size={20} className="spin" /> : <ArrowUp size={21} />}</button></form>
      <div className="chat-footnote"><span>{!config ? 'Проверяйте условия по ссылке и не пишите секретное.' : config.mode === 'live' ? `Отвечает ИИ${config.ai_service ? ` через ${config.ai_service}` : ''}. Сверяйте условия, не пишите секретное.` : 'Демо: ответы из сохранённого каталога. Не вводите конфиденциальные данные.'}</span>{inTelegram ? <button onClick={onContact}>Спросить сотрудника</button> : <button onClick={onProgram}>Открыть каталог</button>}</div>
    </div>
  </section>;
}

export default function App() {
  const [programs, setPrograms] = useState<Program[]>([]);
  const [config, setConfig] = useState<Config | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [reload, setReload] = useState(0);
  const [view, setView] = useState(location.hash === '#assistant' ? 'assistant' : location.hash === '#office' ? 'office' : inTelegram && location.hash === '#reminders' ? 'reminders' : 'programs');
  const [mobileMenu, setMobileMenu] = useState(false);
  const [category, setCategory] = useState('Все');
  const [search, setSearch] = useState('');
  const [onlySaved, setOnlySaved] = useState(false);
  const [onlyRecommended, setOnlyRecommended] = useState(false);
  const [saved, setSaved] = useState<string[]>(() => {
    try { const value = safeRead<unknown>(localStorage, 'osp-saved', []); return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []; } catch { return []; }
  });
  const [profile, setProfile] = useState<Profile | null>(initialProfile);
  const [matches, setMatches] = useState<Match[]>([]);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [activeProgram, setActiveProgram] = useState<Program | null>(null);
  const [contactOpen, setContactOpen] = useState(false);
  const [telegramOpen, setTelegramOpen] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true); setLoadError('');
    Promise.all([api.programs(), api.config()]).then(([p, c]) => { if (active) { setPrograms(p); setConfig(c); } }).catch(e => { if (active) setLoadError((e as Error).message); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [reload]);
  useEffect(() => {
    const onHash = () => {
      setMobileMenu(false);
      if (location.hash === '#assistant') setView('assistant');
      else if (location.hash === '#office') setView('office');
      else if (inTelegram && location.hash === '#reminders') setView('reminders');
      else if (['', '#programs', '#how-it-works'].includes(location.hash)) setView('programs');  // #main — ссылка внутри текущей страницы
    };
    addEventListener('hashchange', onHash);
    return () => removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => {
    if (!mobileMenu) return;
    const close = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !(e.target as Element).closest('.header')) setMobileMenu(false); };
    addEventListener('keydown', close); addEventListener('pointerdown', close);
    return () => { removeEventListener('keydown', close); removeEventListener('pointerdown', close); };
  }, [mobileMenu]);

  const tabsRef = useRef<HTMLDivElement>(null);
  useEffect(() => {  // на телефоне ряд листается вбок, выбранная категория должна быть на виду
    const row = tabsRef.current, tab = row?.querySelector<HTMLElement>('.selected');
    if (row && tab) row.scrollTo({ left: tab.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2, behavior: 'smooth' });
  }, [category]);

  const shownView = useRef(view);
  useLayoutEffect(() => {  // новый раздел сразу открывается с нужного места, без проезда через всю страницу
    const target = view === 'programs' && location.hash.length > 1 ? document.getElementById(location.hash.slice(1)) : null;
    if (target) target.scrollIntoView({ behavior: 'instant' });
    else if (shownView.current !== view) window.scrollTo({ top: 0, behavior: 'instant' });
    shownView.current = view;
  }, [view, loading]);
  const chat = useChat(profile);

  // В Telegram напоминания, лист ожидания и профиль общие с ботом.
  const [me, setMe] = useState<Me | null>(null);
  const [meError, setMeError] = useState('');
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  const applyMe = (value: Me) => { setMe(value); setMeError(''); };
  useEffect(() => {
    if (inTelegram) api.me().then(value => { applyMe(value); if (value.profile) setProfile(p => p ?? value.profile); }).catch(e => setMeError((e as Error).message));
  }, []);
  const changeMe = (change: Partial<Me>) => {
    setMe(value => value && { ...value, ...change });  // показываем сразу, сохраняем по очереди
    saving.current = saving.current.then(() => api.saveMe(change)).then(() => setMeError(''))
      .catch(e => api.me().then(setMe, () => undefined).finally(() => setMeError(`Не сохранилось. ${(e as Error).message}`)));
  };

  const openAssistant = () => { location.hash = 'assistant'; setView('assistant'); if (view === 'assistant') window.scrollTo({ top: 0, behavior: 'smooth' }); };
  const openCatalog = () => { location.hash = 'programs'; setView('programs'); if (view === 'programs') requestAnimationFrame(() => document.getElementById('programs')?.scrollIntoView({ behavior: 'smooth' })); };
  const toggleSave = (id: string) => setSaved(previous => { const next = previous.includes(id) ? previous.filter(s => s !== id) : [...previous, id]; saveLocal('osp-saved', next); return next; });
  const setUserProfile = (p: Profile, m: Match[]) => { setProfile(p); if (inTelegram) changeMe({ profile: p }); setMatches(m); try { sessionStorage.setItem('osp-profile', JSON.stringify(p)); } catch { /* Optional. */ } };
  const recommendedIds = matches.map(m => m.program_id);
  const filtered = programs.filter(p => (category === 'Все' || p.category === category) && (!onlySaved || saved.includes(p.id)) && (!onlyRecommended || recommendedIds.includes(p.id)) && `${p.title} ${p.description} ${p.category}`.toLowerCase().includes(search.toLowerCase().trim()));
  const clearFilters = () => { setCategory('Все'); setSearch(''); setOnlySaved(false); setOnlyRecommended(false); };
  const telegramButton = (className: string, children: ReactNode) => config?.telegram_url ? <a className={className} href={config.telegram_url} target="_blank" rel="noreferrer">{children}</a> : <button className={className} onClick={() => setTelegramOpen(true)}>{children}</button>;

  return <>
    <a className="skip-link" href="#main">Перейти к содержимому</a>
    <div className={`hero-shell ${view !== 'programs' ? 'compact-shell' : ''}`}>
      <header className="header"><a className="brand" href="#" aria-label="Навигатор ОСП МФТИ — главная"><img src="/brand/osp-logo.svg" width="229" height="58" alt="Офис студенческого предпринимательства МФТИ" /></a>
        <nav className={mobileMenu ? 'nav mobile-open' : 'nav'} aria-label="Основная навигация" onClick={() => setMobileMenu(false)}><a href="#programs" className={view === 'programs' ? 'active' : ''}>Программы</a><a href="#assistant" className={view === 'assistant' ? 'active' : ''} onClick={openAssistant}>Задать вопрос</a><a href="#how-it-works">Как это работает</a></nav>
        <div className="header-actions">{telegramButton('header-telegram', 'Telegram-бот')}<button className="button button-primary header-ask" onClick={() => setWizardOpen(true)}>Подобрать программу</button><button className="icon-button mobile-toggle" onClick={() => setMobileMenu(!mobileMenu)} aria-label={mobileMenu ? 'Закрыть меню' : 'Открыть меню'} aria-expanded={mobileMenu}>{mobileMenu ? <X size={23} /> : <Menu size={23} />}</button></div>
      </header>
      {view === 'programs' && <section className="hero" aria-labelledby="hero-title"><div className="hero-copy"><h1 id="hero-title">Программы для&nbsp;студенческих стартапов</h1><p>Акселератор, гранты, питчи и обучение от Офиса студенческого предпринимательства МФТИ. Для студентов любых вузов.</p><div className="hero-actions"><button className="button button-primary" onClick={() => setWizardOpen(true)}>Подобрать программу</button><button className="button button-dark" onClick={openAssistant}>Задать вопрос</button></div></div></section>}
    </div>

    <main id="main" tabIndex={-1}>
      {view === 'assistant' ? <div className="content-container"><div className="assistant-breadcrumb"><a href="#programs">Программы</a><span aria-hidden="true">/</span><span>Вопрос</span></div><Assistant chat={chat} profile={profile} onProfile={() => setWizardOpen(true)} onContact={() => setContactOpen(true)} onProgram={openCatalog} config={config} /></div> : view === 'office' ? <div className="content-container"><Office topics={config?.topics ?? {}} /></div> : view === 'reminders' ? <div className="content-container"><Reminders me={me} topics={config?.topics ?? {}} programs={programs} error={meError || (loadError && !config ? loadError : '')} onChange={changeMe} /></div> : <>
        <section className="catalog content-container" id="programs" aria-labelledby="catalog-title"><div className="section-heading"><h2 id="catalog-title">Программы</h2></div>
          {profile && <div className="profile-strip"><span>Ваш профиль: <strong>{stages.find(s => s.id === profile.stage)?.label}</strong> · {topics.find(t => t.id === profile.topic)?.label}</span><button onClick={() => setWizardOpen(true)}>Изменить</button></div>}
          <div className="catalog-toolbar"><div className="category-tabs" ref={tabsRef} role="group" aria-label="Категория программы">{categories.map(c => <button key={c} className={category === c ? 'selected' : ''} aria-pressed={category === c} onClick={() => setCategory(c)}>{c}</button>)}</div><label className="catalog-search"><Search size={18} /><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Найти программу" aria-label="Поиск программ" />{search && <button className="icon-button" onClick={() => setSearch('')} aria-label="Очистить поиск"><X size={15} /></button>}</label></div>
          <div className="catalog-meta"><span aria-live="polite">{loading ? 'Загружаем программы…' : `${filtered.length} ${filtered.length === 1 ? 'программа' : filtered.length > 1 && filtered.length < 5 ? 'программы' : 'программ'}`}</span><div>{matches.length > 0 && <button className={onlyRecommended ? 'filter-active' : ''} aria-pressed={onlyRecommended} onClick={() => setOnlyRecommended(!onlyRecommended)}>Подходят вам</button>}<button className={onlySaved ? 'filter-active' : ''} aria-pressed={onlySaved} onClick={() => setOnlySaved(!onlySaved)}><Bookmark size={14} />Избранное{saved.length ? ` · ${saved.length}` : ''}</button></div></div>
          {loading ? <div className="program-grid skeleton-grid" aria-label="Загрузка программ">{Array.from({ length: 5 }, (_, i) => <div key={i} className={`skeleton ${i === 0 ? 'program-featured' : ''}`} />)}</div> : loadError ? <div className="empty-state" role="alert"><h3>Не удалось загрузить программы</h3><p>{loadError}</p><button className="button button-primary" onClick={() => setReload(n => n + 1)}>Попробовать ещё раз</button></div> : filtered.length === 0 ? <div className="empty-state"><h3>{onlySaved ? 'Здесь будут сохранённые программы' : 'Пока ничего не нашлось'}</h3><p>{onlySaved ? 'Нажмите на закладку в карточке, чтобы вернуться к программе позже.' : 'Попробуйте другой запрос или посмотрите все возможности.'}</p><button className="button button-outline" onClick={clearFilters}>Показать все программы</button></div> : <div className="program-grid">{filtered.map((program, i) => <ProgramCard key={program.id} program={program} featured={i === 0 && category === 'Все' && !onlySaved && !search} saved={saved.includes(program.id)} toggleSave={() => toggleSave(program.id)} onOpen={() => setActiveProgram(program)} recommended={recommendedIds.includes(program.id)} />)}
            <article className="navigator-card"><h3>Не знаете, что выбрать?</h3><p>Ответьте на два вопроса, и мы покажем подходящие программы.</p><button className="button button-white" onClick={() => setWizardOpen(true)}>Подобрать программу</button></article>
          </div>}
          <p className="catalog-disclaimer">Условия и даты могут измениться. Проверяйте их на странице программы.</p>
        </section>

        <section className="how-section content-container" id="how-it-works"><h2>Как это работает</h2><ol className="how-grid"><li><h3>Ответьте на два вопроса</h3><p>На какой стадии проект и какая сфера вам ближе. Рассказывать об идее не нужно.</p></li><li><h3>Посмотрите программы</h3><p>Покажем одну или две подходящие. Об условиях можно спросить в чате.</p></li><li><h3>Не пропустите набор</h3><p>Если набор закрыт, встаньте в лист ожидания в Telegram-боте. Он напишет, когда приём откроется.</p></li></ol></section>

        <section className="telegram-section content-container"><div className="telegram-copy"><h2>Бот напомнит о наборе</h2><p>Выберите темы и частоту. Бот пришлёт только подходящие новости: сразу, раз в неделю или за 3 дня до дедлайна. В нём же можно разобрать идею или презентацию и передать вопрос сотруднику.</p>{telegramButton('button button-primary', 'Открыть Telegram-бота')}</div><div className="telegram-preview" aria-label="Пример общения с ботом"><div className="telegram-preview-header"><img src="/brand/osp-icon.webp" alt="" /><span><strong>Навигатор ОСП</strong><small>помощник по программам МФТИ</small></span><span className="preview-badge">Пример</span></div><div className="telegram-bubble">Два вопроса, и покажу программы.<br />На какой стадии ваш проект?</div><div className="telegram-preview-buttons">{stages.map(s => <button key={s.id} onClick={() => setWizardOpen(true)}>{s.label}</button>)}</div></div></section>
      </>}
    </main>

    {(!inTelegram || view === 'programs') && <footer className="footer content-container"><div className="footer-top"><div className="footer-logos"><img src="/brand/osp-white.webp" width="754" height="192" alt="Офис студенческого предпринимательства" /><img src="/brand/mipt-white.webp" width="543" height="168" alt="МФТИ" /></div><button className="button button-white" onClick={() => setContactOpen(true)}>Написать в ОСП</button></div><div className="footer-bottom"><span>Долгопрудный, Институтский переулок, 9</span><a href="mailto:inc@mipt.ru">inc@mipt.ru</a><a href="https://inc.mipt.ru/" target="_blank" rel="noreferrer">Сайт ОСП</a><a href="#office">Для сотрудников</a><span className="footer-demo">Прототип · хакатон 2026</span></div></footer>}

    {inTelegram && <nav className="app-tabs" aria-label="Разделы">
      <a href="#programs" className={view === 'programs' ? 'active' : ''}><LayoutGrid size={22} />Программы</a>
      <button onClick={() => setWizardOpen(true)}><Sparkles size={22} />Подбор</button>
      <a href="#reminders" className={view === 'reminders' ? 'active' : ''}><Bell size={22} />Напоминания</a>
      <a href="#assistant" className={view === 'assistant' ? 'active' : ''}><MessageCircle size={22} />Вопрос</a>
    </nav>}
    {wizardOpen && <ProfileWizard profile={profile} programs={programs} onClose={() => setWizardOpen(false)} onDone={setUserProfile} onBrowse={() => { setWizardOpen(false); clearFilters(); setOnlyRecommended(matches.length > 0); openCatalog(); }} onOpen={program => { setWizardOpen(false); setActiveProgram(program); }} />}
    {activeProgram && <Dialog title={activeProgram.title} onClose={() => setActiveProgram(null)} wide><div className="program-detail-image"><img src={activeProgram.image} alt="" /><span className="detail-category">{activeProgram.category}</span></div><div className="program-detail-copy"><h2>{activeProgram.title}</h2><p className="detail-description">{activeProgram.details}</p><dl className="detail-facts"><div><dt>Для кого</dt><dd>{activeProgram.audience}</dd></div><div><dt>Формат</dt><dd>{activeProgram.format}</dd></div><div><dt>Набор</dt><dd>{activeProgram.status_label}</dd></div></dl><div className="detail-actions"><a className="button button-primary" href={activeProgram.source.url} target="_blank" rel="noreferrer">На сайт программы</a><button className="button button-outline" onClick={() => { setActiveProgram(null); openAssistant(); }}>Задать вопрос</button>{activeProgram.status === 'closed' && (me ? <button className="button button-outline" aria-pressed={me.waitlist.includes(activeProgram.id)} onClick={() => changeMe({ waitlist: me.waitlist.includes(activeProgram.id) ? me.waitlist.filter(id => id !== activeProgram.id) : [...me.waitlist, activeProgram.id] })}>{me.waitlist.includes(activeProgram.id) ? '✓ Вы ждёте набор' : 'Сообщить о наборе'}</button> : config?.telegram_url ? <a className="button button-outline" href={`${config.telegram_url}?start=wait_${activeProgram.id}`} target="_blank" rel="noreferrer">Сообщить о наборе</a> : <button className="button button-outline" onClick={() => { setActiveProgram(null); setTelegramOpen(true); }}>Сообщить о наборе</button>)}</div><p className="privacy-note">По данным ОСП на 24 декабря 2026</p></div></Dialog>}
    {contactOpen && <Dialog title="Связаться с ОСП" onClose={() => setContactOpen(false)}><h2>Написать в ОСП</h2><p className="dialog-description">Сотрудники помогут, если в материалах нет ответа или вопрос касается вашего проекта.</p>{config?.telegram_url && <a className="button button-primary contact-bot" href={`${config.telegram_url}?start=human`} target="_blank" rel="noreferrer">Спросить через Telegram-бота</a>}<a className="contact-email" href="mailto:inc@mipt.ru"><span>inc@mipt.ru</span></a><p className="contact-address">МФТИ, Долгопрудный<br />Институтский переулок, д. 9</p><p className="privacy-note">{config?.telegram_url ? 'Бот передаст вопрос сотруднику и пришлёт ответ. ' : ''}Переписка отсюда не передаётся, поэтому напишите вопрос заново.</p></Dialog>}
    {telegramOpen && <Dialog title="ОСП в Telegram" onClose={() => setTelegramOpen(false)}><h2>ОСП в Telegram</h2><p className="dialog-description">{config?.telegram_url ? 'Откройте бота, чтобы пройти подбор и задать вопрос о программах.' : 'Telegram-бот прототипа ещё не подключён. Анонсы программ и встреч уже можно читать в канале ОСП.'}</p>{config?.telegram_url && <a className="button button-primary" href={config.telegram_url} target="_blank" rel="noreferrer">Открыть бота</a>}<a className={`button ${config?.telegram_url ? 'button-outline' : 'button-primary'} telegram-channel-link`} href="https://t.me/phystech_accelerators" target="_blank" rel="noreferrer">Канал ОСП</a><p className="privacy-note">Напоминания в боте по умолчанию выключены.</p></Dialog>}
  </>;
}
