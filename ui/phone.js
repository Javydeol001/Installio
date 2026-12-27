/* The Phone tab: connect the hidden inbox once, then set up the share button on the phone. */
const PhoneView = (() => {
  let root, api, toast, state = null, drawn = '', kind = localStorage.getItem('phone-kind') || 'iphone', address = null, timer, open = false;
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const btn = (text, run, cls = '') => el('button', {type: 'button', className: 'btn ' + cls, textContent: text, onclick: async e => {
    const b = e.currentTarget; b.disabled = true;
    try { await run(); } catch (err) { toast(err.message); } finally { b.disabled = false; }
  }});
  const b = text => el('b', {textContent: text});
  const code = text => el('code', {textContent: text});
  const step = (...kids) => el('li', {}, ...kids);
  const part = (title, ...steps) => el('section', {className: 'ph-part'}, el('h3', {textContent: title}), el('ol', {}, ...steps));

  const ago = t => { const m = Math.floor((Date.now() / 1000 - t) / 60); return m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.floor(m / 60) + ' h ago' : new Date(t * 1000).toLocaleDateString(); };
  const problem = () => state.problem ? el('p', {className: 'ph-problem', textContent: state.problem}) : '';

  function keyStep() {
    const input = el('input', {type: 'password', placeholder: 'Paste the bot key here', autocomplete: 'off', spellcheck: false});
    input.setAttribute('aria-label', 'Bot key');
    const go = btn('Connect', async () => { state = await api('phone_connect', {key: input.value}); input.value = ''; draw(true); }, 'primary');
    const form = el('form', {className: 'paste', onsubmit: e => { e.preventDefault(); go.click(); }}, input, go);
    return el('section', {className: 'ph-card'},
      el('h2', {textContent: '1 of 3: Make a key'}),
      el('p', {className: 'muted', textContent: 'Links wait in a private Discord channel until this app is open. You only set this up once and never need to open Discord for it.'}),
      problem(),
      el('ol', {},
        step('In Discord, press the ', b('+'), ' on the left, then ', b('Create My Own'), ' and ', b('For me and my friends'), '. Any name works.'),
        step('Press ', b('Open Discord bots'), ' below, then ', b('New Application'), '. Any name works.'),
        step('Open ', b('Bot'), ' on the left, press ', b('Reset Token'), ', then ', b('Copy'), '.'),
        step('Paste it here. It stays on this PC, locked to your Windows account. Never share it with anyone.')),
      el('div', {className: 'line start'}, btn('Open Discord bots', () => api('phone_page', {which: 'bot'}))),
      form);
  }

  function inviteStep() {
    return el('section', {className: 'ph-card'},
      el('h2', {textContent: '2 of 3: Add the bot to your server'}),
      el('p', {className: 'muted', textContent: 'The key works. Now let “' + state.bot + '” into the server you made.'}),
      problem(),
      el('ol', {},
        step('Press ', b('Add to my server'), ' and choose your server.'),
        step('Leave every box ticked and press ', b('Authorize'), '.')),
      el('div', {className: 'line start'}, btn('Add to my server', () => api('phone_page', {which: 'invite'}), 'primary'), btn('Use another key', disconnect, 'quiet')),
      el('p', {className: 'muted ph-wait', textContent: 'Waiting for the bot to join. This page moves on by itself.'}));
  }

  const GUIDES = {
    iphone: () => [
      part('Copy your address',
        step('Press ', b('Show the code'), ' here, then scan it with your iPhone’s camera and open the link.'),
        step('A page of plain text opens. That’s normal. Tap the address bar at the top and copy the whole address.')),
      part('Make the button',
        step('Open the ', b('Shortcuts'), ' app and tap ', b('+'), '.'),
        step('Search for ', b('Get Contents of URL'), ' and tap its name.'),
        step('Tap the ', b('i'), ' at the bottom of the screen. Not the ones beside the apps, those only explain things.'),
        step('Turn on ', b('Show in Share Sheet'), ', then tap ', b('Done'), '.')),
      part('Tell it where to send',
        step('Tap the faded word ', b('URL'), ' and paste your address. If it says ', b('Shortcut Input'), ' there, clear that first.'),
        step('Tap the small arrow in the same box.'),
        step('Next to ', b('Method'), ', change ', b('GET'), ' to ', b('POST'), '.')),
      part('Tell it what to send',
        step('Check that ', b('Request Body'), ' says ', b('JSON'), '.'),
        step('Tap ', b('Add new field'), ', then ', b('Text'), '.'),
        step('On the left, type ', code('content'), ' in small letters.'),
        step('On the right, type ', code('video'), ' and a space. Then tap ', b('Shortcut Input'), ' just above the keyboard.')),
      el('div', {className: 'ph-look'}, el('span', {className: 'muted', textContent: 'It should look like this'}),
        el('div', {}, code('Get contents of'), el('span', {textContent: 'https://discord.com/api/webhooks/…'})),
        el('div', {}, code('content'), el('span', {}, 'video ', el('i', {textContent: 'Shortcut Input'})))),
      part('Name it and try it',
        step('Tap the name at the top, choose ', b('Rename'), ' and type ', b('Video to PC'), '. Tap ', b('Done'), '.'),
        step('In Instagram, open a reel and tap ', b('Share'), ', then ', b('Share to…'), ', then ', b('Video to PC'), '. If your iPhone asks, tap ', b('Allow'), '.')),
      part('Make the audio button',
        step('Press and hold ', b('Video to PC'), ' and tap ', b('Duplicate'), '.'),
        step('Name the copy ', b('Audio to PC'), ' and change ', code('video'), ' to ', code('audio'), '.')),
      el('div', {className: 'ph-help'}, el('h3', {textContent: 'If it doesn’t work'}),
        el('p', {}, b('“No URL specified”: '), 'the address is missing. Paste it again where it says ', b('URL'), ' at the top of the box.'),
        el('p', {}, b('Can’t find the i: '), 'the list of actions is covering it. Swipe the list down first.'),
        el('p', {}, b('Not in the Share menu: '), 'open the shortcut, tap the ', b('i'), ' and check that ', b('Show in Share Sheet'), ' is on.'),
        el('p', {}, b('Nothing arrives: '), 'look at the top line on this page. It says whether anything reached your PC.'))],
    android: () => [el('ol', {},
      step('Install the free app ', b('HTTP Shortcuts'), ' from the Play Store.'),
      step('Scan the square with your camera and open the link. A page of plain text appears; copy its address from the address bar.'),
      step('In HTTP Shortcuts, open the menu, then ', b('Global Variables'), '. Add a ', b('Static Variable'), ' called ', code('link'), ' and tick ', b('Allow Receiving Value from Share Dialog'), '.'),
      step('Press ', b('+'), ', then ', b('Regular HTTP Shortcut'), '. Name it ', b('Video to PC'), '.'),
      step('Under ', b('Basic Request Settings'), ', set the method to ', b('POST'), ' and paste the address as the URL.'),
      step('Under ', b('Request Body / Parameters'), ', choose ', b('Parameters (form-data)'), '. Add a parameter called ', code('content'), ' with the value ', code('video'), ', a space, then the ', code('link'), ' variable from the ', b('{ }'), ' button.'),
      step('Under ', b('Response Handling'), ', choose ', b('Toast Popup'), ' with the message ', b('Sent to PC'), '.'),
      step('For audio, duplicate it, name it ', b('Audio to PC'), ' and change ', code('video'), ' to ', code('audio'), '.'))],
  };

  function phoneStep() {
    const pick = (k, name) => { const x = el('button', {type: 'button', textContent: name, onclick: () => { kind = k; localStorage.setItem('phone-kind', k); draw(true); }}); x.setAttribute('aria-pressed', k === kind); return x; };
    const guide = GUIDES[kind](); let n = 1;
    for (const x of guide) for (const list of x.matches('.ph-part') ? x.querySelectorAll('ol') : []) { list.start = n; n += list.children.length; }
    const qr = el('div', {className: 'ph-qr'});
    if (address) qr.append(el('img', {src: address.qr, alt: 'QR code with the address for your phone'}), btn('Hide code', () => { address = null; draw(true); }, 'quiet'));
    else qr.append(btn('Show the code', async () => { address = await api('phone_address'); draw(true); }, 'primary'));
    qr.append(el('p', {className: 'muted', textContent: 'Anyone with this code can send links to your PC, so keep it to yourself.'}));
    const done = state.count > 0;
    const body = el('div', {className: 'ph-setup'}, el('div', {className: 'ph-steps'},
      el('div', {className: 'folders', role: 'group', ariaLabel: 'Phone'}, pick('iphone', 'iPhone'), pick('android', 'Android')),
      ...guide,
      kind === 'iphone' ? '' : el('p', {className: 'muted'}, 'To use it: in Instagram, TikTok, YouTube or Spotify, press ', b('Share'), ', open your phone’s own share menu, then pick ', b('Video to PC'), '. The first time, your phone may ask you to allow it.')), qr);
    const title = done ? 'Phone setup' : '3 of 3: Add the button to your phone';
    if (!done) return el('section', {className: 'ph-card'}, el('h2', {textContent: title}), body);
    const more = el('details', {className: 'ph-card', open}, el('summary', {}, el('h2', {textContent: title})), body);
    more.ontoggle = () => { open = more.open; if (!open) address = null; };
    return more;
  }

  function status() {
    const text = !state.online ? 'Not connected right now' : state.count ? 'Ready for links from your phone' : 'Waiting for the first link from your phone';
    const last = !state.last_at ? '' : state.last_text === 'no-link' ? 'A message arrived ' + ago(state.last_at) + ', but there was no link in it. Check the content line in your phone’s shortcut.' : 'Last one: ' + state.last_text + ', ' + ago(state.last_at) + '. ' + state.count + (state.count === 1 ? ' link so far.' : ' links so far.');
    const card = el('section', {className: 'ph-card ph-status' + (state.online ? ' on' : '')},
      el('div', {className: 'line'}, el('div', {}, el('h2', {textContent: text}), last ? el('p', {className: 'muted', textContent: last}) : ''), btn('Disconnect', disconnect, 'quiet')), problem());
    return card;
  }

  function choices() {
    const save = more => async () => { state = await api('phone_settings', {folder: state.folder, res: state.res, audio: state.audio, ...more}); draw(true); };
    const pills = (label, key, list) => el('div', {className: 'ph-choice'}, el('span', {textContent: label}), el('div', {className: 'folders', role: 'group', ariaLabel: label}, ...list.map(([v, t]) => {
      const x = el('button', {type: 'button', textContent: t, onclick: () => save({[key]: v})().catch(e => toast(e.message))}); x.setAttribute('aria-pressed', state[key] === v); return x; })));
    return el('section', {className: 'ph-card'}, el('h2', {textContent: 'Links from your phone'}),
      pills('Save to', 'folder', [...state.folders.map(f => [f, f]), ['', 'No folder']]),
      pills('Video quality', 'res', [[720, '720p'], [1080, '1080p'], [1440, '1440p'], [2160, '4K']]),
      pills('Separate audio file with videos', 'audio', [[false, 'No'], [true, 'Yes, WAV']]));
  }

  async function disconnect() {
    if (state.stage === 'on' && !confirm('Disconnect your phone? You would need to do the setup again.')) return;
    state = await api('phone_disconnect'); address = null; draw(true);
  }

  function draw(force) {
    if (!state) return;
    const now = JSON.stringify([state, state.last_at && ago(state.last_at)]);
    if (!force && now === drawn) return;
    drawn = now;
    const typed = root.querySelector('input[type=password]')?.value;
    root.replaceChildren(...(state.stage === 'off' ? [keyStep()] : state.stage === 'invite' ? [inviteStep()] : [status(), choices(), phoneStep()]));
    const field = root.querySelector('input[type=password]');
    if (field && typed) field.value = typed;
  }
  async function refresh() { try { state = await api('phone'); draw(); } catch { /* the next round tries again */ } }
  return {
    mount(node, tools) { root = node; ({api, toast} = tools); },
    show(on) { clearInterval(timer); if (on) { refresh(); timer = setInterval(refresh, 1500); } else if (address) { address = null; draw(true); } },
  };
})();
