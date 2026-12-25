/** Сайт внутри Telegram. Скрипт telegram.org не подключаем: нужны только подпись и пара команд, а сайт не должен от него зависеть. */
const KEY = 'tg-init-data';

function readInitData(): string {
  const fresh = new URLSearchParams(location.hash.slice(1)).get('tgWebAppData');
  try {
    if (fresh) sessionStorage.setItem(KEY, fresh);  // после перехода по разделам в адресе её уже не будет
    return fresh ?? sessionStorage.getItem(KEY) ?? '';
  } catch { return fresh ?? ''; }
}

/** Подпись Telegram: по ней сервер узнаёт, кто открыл приложение. Пусто — обычный сайт. */
export const initData = readInitData();
export const inTelegram = initData !== '';

function post(eventType: string, eventData: object = {}) {
  const proxy = (window as { TelegramWebviewProxy?: { postEvent: (type: string, data: string) => void } }).TelegramWebviewProxy;
  const external = window.external as unknown as { notify?: (message: string) => void } | undefined;
  if (proxy) proxy.postEvent(eventType, JSON.stringify(eventData));
  else if (external && typeof external.notify === 'function') external.notify(JSON.stringify({ eventType, eventData }));
  else if (window.parent !== window) window.parent.postMessage(JSON.stringify({ eventType, eventData }), '*');
}

export function startTelegram() {
  if (!inTelegram) return;
  document.documentElement.classList.add('in-telegram');
  if (location.hash.includes('tgWebAppData')) history.replaceState(null, '', location.pathname + location.search);
  post('web_app_ready');
  post('web_app_expand');
  post('web_app_set_header_color', { color: '#ffffff' });
  post('web_app_setup_swipe_behavior', { allow_vertical_swipe: false });  // прокрутка списка не должна закрывать приложение
  document.addEventListener('click', event => {
    const link = (event.target as Element).closest<HTMLAnchorElement>('a[target="_blank"]');
    if (!link) return;
    event.preventDefault();
    if (link.hostname === 't.me') post('web_app_open_tg_link', { path_full: link.pathname + link.search });
    else post('web_app_open_link', { url: link.href });
  });
}
