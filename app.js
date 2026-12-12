(() => {
  'use strict';

  const grid = document.querySelector('.grid');
  const cards = new Map([...grid.children].map(card => [card.dataset.game, card]));
  const ids = [...cards.keys()];
  const nav = document.querySelector('nav');
  const random = document.querySelector('.random');
  const count = document.querySelector('#count');
  const empty = document.querySelector('.empty');
  const status = document.querySelector('[role=status]');
  const sections = {
    '#all': ['全部游戏', '#tiles'],
    '#favorites': ['我的收藏', '#heart', '还没有收藏游戏', '点击游戏封面上的爱心，就能把它收藏到这里。'],
    '#recent': ['最近玩过', '#history', '还没有游玩记录', '打开过的游戏会按时间顺序出现在这里。']
  };

  // Keep the launcher functional when storage is unavailable or from an older catalog.
  const key = 'elves-games:library:v1';
  function load() {
    let data;
    try { data = JSON.parse(localStorage.getItem(key)); } catch { /* Session only */ }
    const valid = list => new Set(Array.isArray(list) ? list.filter(id => cards.has(id)) : []);
    return { favorites: valid(data?.favorites), recent: valid(data?.recent) };
  }

  let { favorites, recent } = load();
  function save() {
    try {
      localStorage.setItem(key, JSON.stringify({ favorites: [...favorites], recent: [...recent] }));
    } catch {
      status.textContent = '浏览器没有开放本地存储，收藏和记录仅在当前页面有效。';
    }
  }

  function section() {
    return Object.hasOwn(sections, location.hash) ? location.hash : '#all';
  }

  function render() {
    const view = section();
    const [title, icon, message, hint] = sections[view];
    const visible = view === '#favorites' ? [...favorites] : view === '#recent' ? [...recent] : ids;
    for (const link of nav.children) {
      if (link.hash === view) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }

    document.getElementById('list-title').textContent = title;
    document.getElementById('list-icon').setAttribute('href', icon);
    count.textContent = visible.length;
    count.hidden = false;
    for (const [id, card] of cards) {
      const favorite = card.querySelector('.favorite');
      favorite.hidden = false;
      favorite.setAttribute('aria-pressed', favorites.has(id));
      favorite.title = favorites.has(id) ? '取消收藏' : '加入收藏';
      card.hidden = !visible.includes(id);
    }
    // Match keyboard order to the order displayed, without disrupting focus on toggles.
    visible.forEach((id, index) => {
      const card = cards.get(id);
      if (grid.children[index] !== card) grid.insertBefore(card, grid.children[index]);
    });

    empty.hidden = visible.length > 0;
    if (!empty.hidden) {
      empty.querySelector('use').setAttribute('href', icon);
      empty.querySelector('h3').textContent = message;
      empty.querySelector('p').textContent = hint;
    }
    random.hidden = visible.length < 2;
    if (!random.hidden) {
      const id = visible[Math.floor(Math.random() * visible.length)];
      random.dataset.id = id;
      random.href = cards.get(id).querySelector('.play').href;
    }
  }

  function record(event) {
    if (event.type === 'auxclick' && event.button !== 1) return;
    const id = event.currentTarget.dataset.id || event.currentTarget.closest('.game').dataset.game;
    recent = new Set([id, ...recent]);
    save();
    // Let the browser follow the original URL before choosing the next random game.
    setTimeout(render, 0);
  }

  async function showVisits() {
    if (location.protocol === 'file:') return;
    try {
      const response = await fetch('/api/visits', { method: 'POST' });
      if (!response.ok) return;
      const { today, total } = await response.json();
      if (!Number.isSafeInteger(today) || !Number.isSafeInteger(total) || today < 1 || total < today) return;
      document.getElementById('visits-today').textContent = today.toLocaleString('zh-CN');
      document.getElementById('visits-total').textContent = total.toLocaleString('zh-CN');
      document.querySelector('.visits').hidden = false;
    } catch { /* The launcher also works on static hosts without a counter. */ }
  }

  for (const link of document.querySelectorAll('.play, .random')) {
    link.addEventListener('click', record);
    link.addEventListener('auxclick', record);
  }

  for (const [id, card] of cards) {
    const button = card.querySelector('.favorite');
    button.addEventListener('click', () => {
      const removing = favorites.delete(id);
      if (!removing) favorites.add(id);
      const index = [...grid.children].indexOf(card);
      const name = card.querySelector('h3 span').textContent;
      status.textContent = name + (removing ? '已取消收藏' : '已加入收藏');
      save();
      render();
      if (card.hidden) {
        const next = grid.children[Math.min(index, favorites.size - 1)];
        (next ? next.querySelector('.favorite') : empty.querySelector('a')).focus({ preventScroll: true });
      }
    });
  }

  window.addEventListener('hashchange', () => {
    render();
    status.textContent = sections[section()][0] + '，' + count.textContent + ' 款游戏';
  });
  window.addEventListener('storage', event => {
    if (event.key !== key && event.key !== null) return;
    ({ favorites, recent } = load());
    render();
  });
  document.querySelector('.skip').addEventListener('click', event => {
    event.preventDefault();
    document.getElementById('library').focus();
  });
  nav.hidden = false;
  render();
  showVisits();
})();
