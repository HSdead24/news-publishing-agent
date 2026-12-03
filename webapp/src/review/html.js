import DOMPurify from 'dompurify';
import { httpUrl } from '../ui.js';

const tags = ['a', 'b', 'blockquote', 'br', 'caption', 'code', 'dd', 'div', 'dl', 'dt', 'em', 'figure',
  'figcaption', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'i', 'iframe', 'img', 'li',
  'mark', 'ol', 'p', 'pre', 's', 'small', 'span', 'strong', 'sub', 'sup', 'table', 'tbody',
  'td', 'th', 'thead', 'tfoot', 'tr', 'u', 'ul'];

function safeVideo(src) {
  const url = httpUrl(src);
  if (!url) return false;
  const { hostname, pathname } = new URL(url);
  return (['www.youtube.com', 'www.youtube-nocookie.com', 'youtube.com'].includes(hostname) && pathname.startsWith('/embed/'))
    || (hostname === 'player.vimeo.com' && pathname.startsWith('/video/'));
}

export function cleanHtml(html) {
  const result = document.createElement('div');
  result.append(DOMPurify.sanitize(html ?? '', {
    RETURN_DOM_FRAGMENT: true,
    ALLOWED_TAGS: tags,
    ALLOWED_ATTR: ['alt', 'colspan', 'data-confirm-id', 'data-link', 'data-photo-id', 'height', 'href',
      'rowspan', 'src', 'start', 'title', 'width'],
    ALLOW_DATA_ATTR: false,
  }));

  for (const frame of result.querySelectorAll('iframe')) {
    if (!safeVideo(frame.getAttribute('src'))) frame.remove();
    else frame.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation');
  }
  for (const image of result.querySelectorAll('img')) {
    if (!httpUrl(image.getAttribute('src'))) image.removeAttribute('src');
  }
  for (const link of result.querySelectorAll('a')) {
    if (!httpUrl(link.getAttribute('href'))) link.removeAttribute('href');
    else {
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
    }
  }
  return result;
}

export function photoStructure(body) {
  return JSON.stringify([...body.querySelectorAll('figure[data-photo-id]')].map((figure) => ({
    id: figure.getAttribute('data-photo-id'),
    link: figure.getAttribute('data-link'),
    image: figure.querySelector('img')?.getAttribute('src') ?? null,
    captions: figure.querySelectorAll('figcaption').length,
  })));
}

export function linkPhotos(body) {
  for (const figure of body.querySelectorAll('figure[data-link]')) {
    const href = httpUrl(figure.getAttribute('data-link'));
    const image = figure.querySelector('img');
    if (!href || !image || image.closest('a')) continue;
    const link = document.createElement('a');
    link.href = href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.setAttribute('aria-label', '사진 링크 열기');
    image.replaceWith(link);
    link.append(image);
  }
}

export function markStructure(title, body, items) {
  const ids = new Set(items.map((item) => item.id));
  return [title, body].map((part) => [...part.querySelectorAll('mark[data-confirm-id]')]
    .map((element) => element.dataset.confirmId).filter((id) => ids.has(id)).sort().join(',')).join('|');
}
