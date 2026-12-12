import assert from 'node:assert/strict';
import { access, readFile, writeFile } from 'node:fs/promises';

const root = new URL('../', import.meta.url);
const read = path => readFile(new URL(path, root), 'utf8');
const games = JSON.parse(await read('games.json'));
const org = 'https://github.com/elves-ai-games';
const site = 'https://games.kenshi.top/';
const images = 'https://raw.githubusercontent.com/elves-ai-games/elves-games/main/assets';
const check = process.argv.includes('--check');

assert.ok(games.length > 0, '游戏列表为空');
assert.equal(new Set(games.map(game => game.repo)).size, games.length, '仓库名重复');
for (const game of games) {
  const { repo, name, genre, color, description, url } = game;
  assert.match(repo, /^[a-z0-9][a-z0-9-]*$/);
  assert.match(color, /^[a-z]+$/);
  for (const text of [name, genre, description]) assert.ok(text?.trim());
  assert.equal(new URL(url).protocol, 'https:', repo + ' 需要 HTTPS 地址');
  await access(new URL('assets/' + repo + '.webp', root));
}

function escape(value) {
  return value.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
    .replaceAll('<', '&lt;').replaceAll('>', '&gt;');
}

function card({ repo, name, genre, color, description, url }) {
  return `        <article class="game" data-game="${repo}">
          <div class="cover">
            <img src="assets/${repo}.webp" width="896" height="504" alt="">
          </div>
          <div class="details">
            <h3><span>${escape(name)}</span><small class="${color}">${escape(genre)}</small></h3>
            <p>${escape(description)}</p>
            <div class="actions">
              <a class="play" href="${escape(url)}" target="_blank" rel="noopener noreferrer" aria-label="开始游戏，在新标签页打开${escape(name)}">
                <svg class="icon" aria-hidden="true"><use href="#play"/></svg>开始游戏
              </a>
              <a class="source tool" href="${org}/${repo}" target="_blank" rel="noopener noreferrer" aria-label="查看${escape(name)}源码" title="在 GitHub 查看源码">
                <svg class="icon" aria-hidden="true"><use href="#github"/></svg>
              </a>
            </div>
          </div>
          <button class="favorite" type="button" hidden aria-label="收藏${escape(name)}" aria-pressed="false" title="加入收藏">
            <svg class="icon" aria-hidden="true"><use href="#heart"/></svg>
          </button>
        </article>`;
}

function profileCard({ repo, name, description, url }) {
  return `    <td width="33%" align="center" valign="top">
      <a href="${escape(url)}"><img src="${images}/${repo}.webp" alt="游玩${escape(name)}" width="100%"></a>
      <h3><a href="${escape(url)}">${escape(name)}</a></h3>
      <p>${escape(description)}</p>
      <p><a href="${escape(url)}"><strong>立即游玩</strong></a> · <a href="${org}/${repo}">查看源码</a></p>
    </td>`;
}

const rows = [];
for (let i = 0; i < games.length; i += 3) {
  rows.push('  <tr>\n' + games.slice(i, i + 3).map(profileCard).join('\n') + '\n  </tr>');
}

const profile = `<a href="${site}"><img src="${images}/arcade.webp" width="100%" alt="精灵游戏厅 · Elves Games"></a>

<p align="center">
  <a href="${site}"><strong>进入精灵游戏厅</strong></a> · <a href="${org}/elves-games">门户源码</a>
</p>

<table>
${rows.join('\n')}
</table>
`;

const template = await read('index.html');
const markers = /<!-- games:start -->[\s\S]*?<!-- games:end -->/;
assert.match(template, markers);
const page = template.replace(markers, () =>
  '<!-- games:start -->\n' + games.map(card).join('\n') + '\n        <!-- games:end -->');

for (const [path, content] of [['index.html', page], ['profile/README.md', profile]]) {
  if (check) assert.ok(content === await read(path), path + ' 与清单不一致，请执行 node scripts/render.mjs');
  else await writeFile(new URL(path, root), content);
}
