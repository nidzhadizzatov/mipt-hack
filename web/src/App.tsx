import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUpRight, Bookmark, Check, ChevronRight,
  CircleHelp, ExternalLink, GraduationCap, LoaderCircle, Mail, Menu, MessageCircle,
  Search, Send, Sparkles, Users, X,
} from 'lucide-react';
import { api } from './api';
import { stages, topics, type Answer, type Config, type Match, type Profile, type Program, type Stage, type Topic } from './types';

const categories = ['Все возможности', 'Акселерация', 'Гранты', 'Нетворкинг', 'Образование', 'Кейс-чемпионат'];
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

function Dialog({ title, children, onClose, wide = false }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { node.close(); document.body.style.overflow = previous; };
  }, []);
  return <dialog ref={ref} className={`dialog ${wide ? 'dialog-wide' : ''}`} aria-label={title}
    onCancel={e => { e.preventDefault(); onClose(); }} onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="dialog-panel"><button className="icon-button dialog-close" aria-label="Закрыть окно" onClick={onClose}><X size={21} /></button>{children}</div>
  </dialog>;
}

function ProgramCard({ program, featured, saved, toggleSave, onOpen, recommended }: {
  program: Program; featured: boolean; saved: boolean; toggleSave: () => void; onOpen: () => void; recommended: boolean;
}) {
  return <article className={`program-card ${featured ? 'program-featured' : ''}`}>
    <div className="program-image"><img src={program.image} alt="" loading="lazy" />
      <button className={`save-button ${saved ? 'is-saved' : ''}`} aria-label={`${saved ? 'Убрать из избранного' : 'Сохранить'}: ${program.short_title}`} aria-pressed={saved} onClick={toggleSave}><Bookmark size={18} fill={saved ? 'currentColor' : 'none'} /></button>
    </div>
    <div className="program-copy"><div className="program-topline"><span className="category-label">{program.category}</span>{recommended && <span className="recommended-tag"><Sparkles size={12} /> Для вас</span>}</div>
      <h3>{program.short_title}</h3><p>{program.description}</p>
      <div className="program-bottom"><span className="program-status"><span className={`status-dot ${program.status}`} />{program.status === 'closed' ? 'Сезон завершён' : 'По анонсам ОСП'}</span>
        <button className="card-link" onClick={onOpen} aria-label={`Подробнее: ${program.short_title}`}>Подробнее <ArrowUpRight size={17} /></button>
      </div>
    </div>
  </article>;
}

function ProfileWizard({ programs, profile, onDone, onBrowse, onClose }: {
  programs: Program[]; profile: Profile | null; onDone: (profile: Profile, matches: Match[]) => void; onBrowse: () => void; onClose: () => void;
}) {
  const [step, setStep] = useState(1);
  const [stage, setStage] = useState<Stage | null>(profile?.stage ?? null);
  const [topic, setTopic] = useState<Topic | null>(profile?.topic ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [matches, setMatches] = useState<Match[]>([]);
  const [mode, setMode] = useState('demo');
  const submit = async () => {
    if (!stage || !topic || loading) return;
    setLoading(true); setError('');
    try {
      const result = await api.recommend({ stage, topic });
      setMatches(result.matches); setMode(result.mode); onDone({ stage, topic }, result.matches); setStep(3);
    } catch (e) { setError((e as Error).message); } finally { setLoading(false); }
  };
  return <Dialog title="Подбор программы" onClose={onClose}>
    <span className="eyebrow">ВАШ СЛЕДУЮЩИЙ ШАГ</span>
    <div className="step-indicator"><span className={step >= 1 ? 'active' : ''} /><span className={step >= 2 ? 'active' : ''} /></div>
    {step < 3 && <p className="step-caption">Вопрос {step} из 2</p>}
    <h2>{step === 1 ? 'На какой вы стадии?' : step === 2 ? 'Что вам интересно?' : 'Вот с чего можно начать'}</h2>
    <p className="dialog-description">{step === 1 ? 'Подберём возможности под ваш следующий шаг. Раскрывать подробности идеи не нужно.' : step === 2 ? 'Выберите ближайшую сферу. Если ещё не определились — это тоже нормально.' : 'Изучите условия программ и задайте ассистенту уточняющий вопрос.'}</p>
    {step === 1 && <div className="stage-options">{stages.map((s, i) => <button key={s.id} className={`stage-option ${stage === s.id ? 'selected' : ''}`} onClick={() => setStage(s.id)} aria-pressed={stage === s.id}><span className="option-number">0{i + 1}</span><span><strong>{s.label}</strong><small>{s.description}</small></span><span className="radio-mark">{stage === s.id && <Check size={14} />}</span></button>)}</div>}
    {step === 2 && <div className="topic-options">{topics.map(t => <button className={`topic-option ${topic === t.id ? 'selected' : ''}`} key={t.id} onClick={() => setTopic(t.id)} aria-pressed={topic === t.id}>{t.label}{topic === t.id && <Check size={16} />}</button>)}</div>}
    {step === 3 && <div className="wizard-results">{matches.length ? matches.map(match => {
      const p = programs.find(p => p.id === match.program_id);
      return p && <article key={p.id}><img src={p.image} alt="" /><div><span className="category-label">{p.category}</span><h3>{p.short_title}</h3><p>{match.reason}</p><small>{p.status_label}</small></div></article>;
    }) : <p>Точного совпадения пока нет. Посмотрите все программы или уточните запрос у ОСП.</p>}{mode === 'demo' && <p className="demo-note">Демонстрационный подбор по каталогу программ.</p>}</div>}
    {error && <p role="alert" className="form-error">{error}</p>}
    <div className="wizard-actions">{step === 2 && <button className="button button-ghost" disabled={loading} onClick={() => { setStep(1); setError(''); }}><ArrowLeft size={17} /> Назад</button>}
      <button className="button button-primary" disabled={step === 1 ? !stage : step === 2 ? !topic || loading : false} onClick={() => { if (step === 1) setStep(2); else if (step === 2) void submit(); else onBrowse(); }}>{loading ? <><LoaderCircle size={18} className="spin" /> Подбираем…</> : <>{step === 1 ? 'Дальше' : step === 2 ? 'Подобрать программы' : 'Посмотреть программы'}<ArrowRight size={18} /></>}</button>
    </div>
    <p className="privacy-note">Профиль действует в этой вкладке. Уведомления автоматически не включаются.</p>
  </Dialog>;
}

interface ChatMessage { id: number; role: 'user' | 'assistant'; text: string; answer?: Answer; error?: boolean }
function Assistant({ profile, onProfile, onContact, onProgram, config }: {
  profile: Profile | null; onProfile: () => void; onContact: () => void; onProgram: () => void; config: Config | null;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (messages.length) end.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }, [messages, busy]);
  const send = async (text: string) => {
    const value = text.trim();
    if (!value || busy) return;
    setQuestion(''); setBusy(true);
    setMessages(m => [...m, { id: Date.now(), role: 'user', text: value }]);
    try {
      const answer = await api.answer(value, profile);
      setMessages(m => [...m, { id: Date.now() + 1, role: 'assistant', text: answer.text, answer }]);
    } catch (e) { setMessages(m => [...m, { id: Date.now() + 1, role: 'assistant', text: (e as Error).message, error: true }]); }
    finally { setBusy(false); }
  };
  const onSubmit = (e: FormEvent) => { e.preventDefault(); void send(question); };
  return <section className="assistant-layout" aria-label="Чат с ассистентом">
    <aside className="assistant-sidebar"><span className="eyebrow">ОСП · МФТИ</span><h2>Поговорим<br />о вашем старте</h2><p>Помогу разобраться в программах и найти следующий шаг.</p>
      <button className="profile-box" onClick={onProfile}><GraduationCap size={23} /><span><strong>{profile ? stages.find(s => s.id === profile.stage)?.label : 'Расскажите о себе'}</strong><small>{profile ? topics.find(t => t.id === profile.topic)?.label : 'Всего два вопроса для подбора'}</small></span><ChevronRight size={17} /></button>
      <div className="assistant-suggestions"><span className="eyebrow">МОЖНО СПРОСИТЬ</span>{prompts.map(p => <button key={p} disabled={busy} onClick={() => void send(p)}>{p}<ArrowUpRight size={16} /></button>)}</div>
      <button className="sidebar-contact" onClick={onContact}><Users size={19} /><span>Нужен ответ человека?<small>Связаться с командой ОСП</small></span><ArrowUpRight size={17} /></button>
    </aside>
    <div className="chat-panel"><div className="chat-topbar"><div className="assistant-avatar"><Sparkles size={21} /></div><div><strong>Навигатор ОСП</strong><small>Помощник по программам МФТИ</small></div><span className="chat-mode">{config?.mode === 'live' ? 'Ассистент' : 'Демо'}</span></div>
      <div className="chat-messages" role="log" aria-label="Переписка" aria-live="polite" aria-busy={busy}>
        {messages.length === 0 ? <div className="chat-welcome"><span className="welcome-icon"><MessageCircle size={34} strokeWidth={1.4} /></span><span className="eyebrow">ОТ ВОПРОСА — К ВОЗМОЖНОСТЯМ</span><h2>С чего начнём?</h2><p>Спросите про акселератор, гранты или встречи.<br />В ответе будет ссылка на материалы ОСП.</p><div className="chat-quick-prompts">{prompts.slice(0, 3).map(p => <button key={p} onClick={() => void send(p)}>{p}<ArrowUpRight size={16} /></button>)}</div></div> : messages.map(m => <article key={m.id} className={`chat-message ${m.role} ${m.error ? 'message-error' : ''}`}><span className="message-author">{m.role === 'user' ? 'Вы' : 'Навигатор ОСП'}</span><p>{m.text}</p>{m.answer?.sources.length ? <div className="message-sources">{m.answer.sources.map(s => <a href={s.url} target="_blank" rel="noreferrer" key={s.url}><ExternalLink size={13} />{s.title}<ArrowUpRight size={13} /></a>)}</div> : null}{(m.answer?.needs_handoff || m.error) && <button className="message-contact" onClick={onContact}>Задать вопрос сотруднику <ArrowUpRight size={15} /></button>}</article>)}
        {busy && <div className="typing-indicator" role="status"><LoaderCircle size={16} className="spin" /> Проверяю материалы ОСП…</div>}<div ref={end} />
      </div>
      <form className="chat-composer" onSubmit={onSubmit}><label className="sr-only" htmlFor="chat-question">Ваш вопрос ассистенту</label><textarea id="chat-question" value={question} onChange={e => setQuestion(e.target.value)} placeholder="Спросите о программах и возможностях…" maxLength={2000} rows={2} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(question); } }} /><button className="send-button" type="submit" disabled={!question.trim() || busy} aria-label="Отправить вопрос">{busy ? <LoaderCircle size={20} className="spin" /> : <ArrowRight size={21} />}</button></form>
      <div className="chat-footnote"><span>{config?.mode === 'live' ? 'Проверяйте актуальные условия по ссылке на источник.' : 'Демо: ответы из сохранённого каталога. Не вводите конфиденциальные данные.'}</span><button onClick={onProgram}>Открыть каталог <ArrowUpRight size={12} /></button></div>
    </div>
  </section>;
}

export default function App() {
  const [programs, setPrograms] = useState<Program[]>([]);
  const [config, setConfig] = useState<Config | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [reload, setReload] = useState(0);
  const [view, setView] = useState(location.hash === '#assistant' ? 'assistant' : 'programs');
  const [mobileMenu, setMobileMenu] = useState(false);
  const [category, setCategory] = useState('Все возможности');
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
    const onHash = () => { setView(location.hash === '#assistant' ? 'assistant' : 'programs'); setMobileMenu(false); };
    addEventListener('hashchange', onHash);
    return () => removeEventListener('hashchange', onHash);
  }, []);

  const openAssistant = () => { location.hash = 'assistant'; setView('assistant'); window.scrollTo({ top: 0, behavior: 'smooth' }); };
  const openCatalog = () => { location.hash = 'programs'; setView('programs'); requestAnimationFrame(() => document.getElementById('programs')?.scrollIntoView({ behavior: 'smooth' })); };
  const toggleSave = (id: string) => setSaved(previous => { const next = previous.includes(id) ? previous.filter(s => s !== id) : [...previous, id]; saveLocal('osp-saved', next); return next; });
  const setUserProfile = (p: Profile, m: Match[]) => { setProfile(p); setMatches(m); try { sessionStorage.setItem('osp-profile', JSON.stringify(p)); } catch { /* Optional. */ } };
  const recommendedIds = matches.map(m => m.program_id);
  const filtered = programs.filter(p => (category === 'Все возможности' || p.category === category) && (!onlySaved || saved.includes(p.id)) && (!onlyRecommended || recommendedIds.includes(p.id)) && `${p.title} ${p.description} ${p.category}`.toLowerCase().includes(search.toLowerCase().trim()));
  const clearFilters = () => { setCategory('Все возможности'); setSearch(''); setOnlySaved(false); setOnlyRecommended(false); };
  const telegramButton = (className: string, children: ReactNode) => config?.telegram_url ? <a className={className} href={config.telegram_url} target="_blank" rel="noreferrer">{children}</a> : <button className={className} onClick={() => setTelegramOpen(true)}>{children}</button>;

  return <>
    <a className="skip-link" href="#main">Перейти к содержимому</a>
    <div className={`hero-shell ${view === 'assistant' ? 'compact-shell' : ''}`}>
      <header className="header"><a className="brand" href="#" aria-label="Навигатор ОСП МФТИ — главная"><img src="/brand/osp-blue.png" alt="Офис студенческого предпринимательства МФТИ" /><span className="brand-divider" /><span className="brand-product">Навигатор<br /><strong>возможностей</strong></span></a>
        <nav className={mobileMenu ? 'nav mobile-open' : 'nav'} aria-label="Основная навигация"><a href="#programs" className={view === 'programs' ? 'active' : ''} onClick={() => setView('programs')}>Программы</a><a href="#assistant" className={view === 'assistant' ? 'active' : ''} onClick={openAssistant}>ИИ-ассистент</a><a href="#how-it-works" onClick={() => setView('programs')}>Как это работает</a></nav>
        <div className="header-actions">{telegramButton('header-telegram', <><Send size={17} /><span>В Telegram</span></>)}<button className="button button-primary header-ask" onClick={openAssistant}>Задать вопрос <ArrowUpRight size={17} /></button><button className="icon-button mobile-toggle" onClick={() => setMobileMenu(!mobileMenu)} aria-label={mobileMenu ? 'Закрыть меню' : 'Открыть меню'} aria-expanded={mobileMenu}>{mobileMenu ? <X size={23} /> : <Menu size={23} />}</button></div>
      </header>
      {view === 'programs' && <section className="hero" aria-labelledby="hero-title"><div className="hero-copy"><span className="hero-eyebrow"><span /> ВОЗМОЖНОСТИ ДЛЯ ВАШЕГО ПРОЕКТА</span><h1 id="hero-title">Большие идеи<br />начинаются здесь<span className="hero-period">.</span></h1><p>От первого «а что, если» — до своего стартапа.<br className="desktop-break" /> Найдите программу и поддержку вместе с ОСП МФТИ.</p><div className="hero-actions"><button className="button button-primary" onClick={() => setWizardOpen(true)}>Подобрать программу <ArrowUpRight size={19} /></button><button className="hero-secondary" onClick={openCatalog}>Все возможности <ArrowDown size={17} /></button></div><div className="hero-note"><GraduationCap size={17} />Для студентов МФТИ и других вузов</div></div><span className="hero-corner">ИДЕЯ. КОМАНДА. СТАРТ.</span></section>}
    </div>

    <main id="main">
      {view === 'assistant' ? <div className="content-container"><div className="assistant-breadcrumb"><a href="#programs" onClick={openCatalog}>Возможности ОСП</a><ChevronRight size={14} /><span>ИИ-ассистент</span></div><Assistant profile={profile} onProfile={() => setWizardOpen(true)} onContact={() => setContactOpen(true)} onProgram={openCatalog} config={config} /></div> : <>
        <section className="quick-start content-container" aria-label="С чего начать"><button onClick={() => setWizardOpen(true)}><span className="quick-icon"><GraduationCap size={23} strokeWidth={1.5} /></span><span><strong>Найдите свою программу</strong><small>Два вопроса — и понятный следующий шаг</small></span><ArrowUpRight size={19} /></button><button onClick={openAssistant}><span className="quick-icon"><Sparkles size={23} strokeWidth={1.5} /></span><span><strong>Спросите ассистента</strong><small>Разберитесь в условиях и возможностях</small></span><ArrowUpRight size={19} /></button><button onClick={() => setTelegramOpen(true)}><span className="quick-icon"><Send size={22} strokeWidth={1.5} /></span><span><strong>Оставайтесь на связи</strong><small>Анонсы и новые наборы в Telegram</small></span><ArrowUpRight size={19} /></button></section>

        <section className="catalog content-container" id="programs" aria-labelledby="catalog-title"><div className="section-heading"><div><span className="eyebrow">ПРОГРАММЫ ОСП МФТИ</span><h2 id="catalog-title">Найдите свою<br />точку роста</h2></div><p>Есть идея, команда или только интерес?<br />Здесь найдётся возможность для каждого этапа.</p></div>
          {profile && <div className="profile-strip"><Sparkles size={18} /><span>Ваш профиль: <strong>{stages.find(s => s.id === profile.stage)?.label}</strong> · {topics.find(t => t.id === profile.topic)?.label}</span><button onClick={() => setWizardOpen(true)}>Изменить <ArrowUpRight size={14} /></button></div>}
          <div className="catalog-toolbar"><div className="category-tabs" role="group" aria-label="Категория программы">{categories.map(c => <button key={c} className={category === c ? 'selected' : ''} aria-pressed={category === c} onClick={() => setCategory(c)}>{c}</button>)}</div><label className="catalog-search"><Search size={18} /><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Найти программу" aria-label="Поиск программ" />{search && <button className="icon-button" onClick={() => setSearch('')} aria-label="Очистить поиск"><X size={15} /></button>}</label></div>
          <div className="catalog-meta"><span aria-live="polite">{loading ? 'Загружаем возможности…' : `${filtered.length} ${filtered.length === 1 ? 'возможность' : filtered.length > 1 && filtered.length < 5 ? 'возможности' : 'возможностей'}`}</span><div>{matches.length > 0 && <button className={onlyRecommended ? 'filter-active' : ''} aria-pressed={onlyRecommended} onClick={() => setOnlyRecommended(!onlyRecommended)}><Sparkles size={14} />Подходят вам</button>}<button className={onlySaved ? 'filter-active' : ''} aria-pressed={onlySaved} onClick={() => setOnlySaved(!onlySaved)}><Bookmark size={14} />Избранное{saved.length ? ` · ${saved.length}` : ''}</button></div></div>
          {loading ? <div className="program-grid skeleton-grid" aria-label="Загрузка программ">{Array.from({ length: 5 }, (_, i) => <div key={i} className={`skeleton ${i === 0 ? 'program-featured' : ''}`} />)}</div> : loadError ? <div className="empty-state" role="alert"><CircleHelp size={32} /><h3>Не удалось загрузить программы</h3><p>{loadError}</p><button className="button button-primary" onClick={() => setReload(n => n + 1)}>Попробовать ещё раз <ArrowRight size={17} /></button></div> : filtered.length === 0 ? <div className="empty-state"><Search size={32} /><h3>{onlySaved ? 'Здесь будут сохранённые программы' : 'Пока ничего не нашлось'}</h3><p>{onlySaved ? 'Нажмите на закладку в карточке, чтобы вернуться к программе позже.' : 'Попробуйте другой запрос или посмотрите все возможности.'}</p><button className="button button-outline" onClick={clearFilters}>Показать все программы <ArrowRight size={17} /></button></div> : <div className="program-grid">{filtered.map((program, i) => <ProgramCard key={program.id} program={program} featured={i === 0 && category === 'Все возможности' && !onlySaved && !search} saved={saved.includes(program.id)} toggleSave={() => toggleSave(program.id)} onOpen={() => setActiveProgram(program)} recommended={recommendedIds.includes(program.id)} />)}
            <article className="navigator-card"><div className="navigator-card-icon"><Sparkles size={27} strokeWidth={1.5} /></div><span className="eyebrow">ПОМОЖЕМ ВЫБРАТЬ</span><h3>Возможностей много.<br />Ваш шаг — один.</h3><p>Ответьте на два вопроса.<br />Начнём с того, что подходит вам.</p><button className="button button-white" onClick={() => setWizardOpen(true)}>Подобрать программу <ArrowUpRight size={18} /></button></article>
          </div>}
          <p className="catalog-disclaimer">Условия и даты наборов меняются. Актуальная информация — на странице каждой программы.</p>
        </section>

        <section className="how-section content-container" id="how-it-works"><div className="section-heading"><div><span className="eyebrow">ПРОЩЕ, ЧЕМ КАЖЕТСЯ</span><h2>От интереса<br />к первому шагу</h2></div><button className="text-link" onClick={() => setWizardOpen(true)}>Начнём? <ArrowUpRight size={21} /></button></div><div className="how-grid"><article><span className="how-number">01</span><h3>Немного о вас</h3><p>Выберите стадию проекта и сферу интересов. Делиться подробностями идеи не нужно.</p></article><article><span className="how-number">02</span><h3>Подходящие возможности</h3><p>Посмотрите программы, изучите условия и задайте ассистенту свои вопросы.</p></article><article><span className="how-number">03</span><h3>Поддержка рядом</h3><p>Следите за анонсами ОСП и обращайтесь к команде, когда нужен совет человека.</p></article></div></section>

        <section className="telegram-section content-container"><div className="telegram-copy"><span className="eyebrow">ВОЗМОЖНОСТИ — ПОД РУКОЙ</span><h2>Следующий набор?<br />Узнайте о нём вовремя.</h2><p>Программы, встречи и новости ОСП —<br />там, где вы уже общаетесь.</p>{telegramButton('button button-primary', <>Открыть Telegram-бота <Send size={18} /></>)}</div><div className="telegram-preview" aria-label="Пример общения с ботом"><div className="telegram-preview-header"><img src="/brand/osp-symbol.png" alt="" /><span><strong>Навигатор ОСП</strong><small>помощник по программам МФТИ</small></span><span className="preview-badge">Пример</span></div><div className="telegram-bubble">Привет! Найдём возможность для вашего следующего шага?<br /><br />На какой стадии ваш проект?</div><div className="telegram-preview-buttons">{stages.map(s => <button key={s.id} onClick={() => setWizardOpen(true)}>{s.label}</button>)}</div><span className="telegram-preview-caption">Начните с двух простых вопросов</span></div></section>
      </>}
    </main>

    <footer className="footer content-container"><div className="footer-top"><div className="footer-logos"><img src="/brand/osp-white.png" alt="ОСП МФТИ" /><span /><img src="/brand/mipt-white.png" alt="МФТИ" /></div><p>Помогаем идеям становиться<br />технологическими компаниями.</p><button onClick={() => setContactOpen(true)}>Есть вопрос? Напишите нам <ArrowUpRight size={19} /></button></div><div className="footer-bottom"><span>МФТИ · Офис студенческого предпринимательства</span><a href="mailto:inc@mipt.ru">inc@mipt.ru</a><a href="https://inc.mipt.ru/" target="_blank" rel="noreferrer">Сайт ОСП <ArrowUpRight size={13} /></a><span className="footer-demo">Прототип · хакатон 2026</span></div></footer>

    {wizardOpen && <ProfileWizard profile={profile} programs={programs} onClose={() => setWizardOpen(false)} onDone={setUserProfile} onBrowse={() => { setWizardOpen(false); clearFilters(); setOnlyRecommended(matches.length > 0); openCatalog(); }} />}
    {activeProgram && <Dialog title={activeProgram.title} onClose={() => setActiveProgram(null)} wide><div className="program-detail-image"><img src={activeProgram.image} alt="" /><span className="detail-category">{activeProgram.category}</span></div><div className="program-detail-copy"><span className="eyebrow">ПРОГРАММА ОСП МФТИ</span><h2>{activeProgram.title}</h2><p className="detail-description">{activeProgram.details}</p><dl className="detail-facts"><div><dt>Для кого</dt><dd>{activeProgram.audience}</dd></div><div><dt>Формат</dt><dd>{activeProgram.format}</dd></div><div><dt>Набор</dt><dd>{activeProgram.status_label}</dd></div></dl><div className="detail-actions"><a className="button button-primary" href={activeProgram.source.url} target="_blank" rel="noreferrer">На сайт программы <ArrowUpRight size={18} /></a><button className="button button-outline" onClick={() => { setActiveProgram(null); openAssistant(); }}>Спросить ассистента <MessageCircle size={17} /></button>{activeProgram.status === 'closed' && (config?.telegram_url ? <a className="button button-outline" href={`${config.telegram_url}?start=wait_${activeProgram.id}`} target="_blank" rel="noreferrer">Сообщить о наборе <Send size={17} /></a> : <button className="button button-outline" onClick={() => { setActiveProgram(null); setTelegramOpen(true); }}>Сообщить о наборе <Send size={17} /></button>)}</div><p className="privacy-note">Источник: сайт ОСП · Снимок каталога от 23 декабря 2026</p></div></Dialog>}
    {contactOpen && <Dialog title="Связаться с ОСП" onClose={() => setContactOpen(false)}><div className="contact-icon"><Users size={27} /></div><span className="eyebrow">КОМАНДА РЯДОМ</span><h2>Давайте разберёмся вместе</h2><p className="dialog-description">Если вопрос касается вашей ситуации или в материалах не нашлось ответа, напишите сотрудникам ОСП.</p><a className="contact-email" href="mailto:inc@mipt.ru"><Mail size={21} /><span>inc@mipt.ru</span><ArrowUpRight size={20} /></a><p className="contact-address">МФТИ, Долгопрудный<br />Институтский переулок, д. 9</p><p className="privacy-note">Письмо откроется в вашем почтовом приложении. Переписка с ассистентом автоматически не отправляется.</p></Dialog>}
    {telegramOpen && <Dialog title="ОСП в Telegram" onClose={() => setTelegramOpen(false)}><div className="contact-icon"><Send size={26} /></div><span className="eyebrow">ОСП В TELEGRAM</span><h2>Будем на связи</h2><p className="dialog-description">{config?.telegram_url ? 'Откройте бота, чтобы пройти подбор и задать вопрос о программах.' : 'Telegram-бот прототипа ещё не подключён. Анонсы программ и встреч уже можно читать в канале ОСП.'}</p>{config?.telegram_url && <a className="button button-primary" href={config.telegram_url} target="_blank" rel="noreferrer">Открыть бота <ArrowUpRight size={18} /></a>}<a className={`button ${config?.telegram_url ? 'button-outline' : 'button-primary'} telegram-channel-link`} href="https://t.me/phystech_accelerators" target="_blank" rel="noreferrer">Канал ОСП <ArrowUpRight size={18} /></a><p className="privacy-note">Вы сами выбираете, на что подписаться.</p></Dialog>}
  </>;
}
