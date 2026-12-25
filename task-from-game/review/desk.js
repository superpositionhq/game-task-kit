'use strict';
const $ = id => document.getElementById(id);
const make = (tag, text) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  return el;
};
const button = (label, action) => {
  const el = make('button', label);
  el.onclick = action;
  return el;
};
const statusText = text => { $('status').textContent = text; };
async function start() {
  const {clips, events, scores} = await (await fetch('state')).json();
  const locked = scores !== null;
  $('mode').textContent = locked ? 'Unblinded · read only' : 'Blind review · local session';
  $('editor').hidden = locked;
  if (locked) {
    $('scoreTab').disabled = false;
    $('scoreTab').textContent = 'Scores';
  }
  const players = [], picks = [];
  let edit = null, current = null;
  const label = i => [clips[i].scene, clips[i].label, clips[i].take].join(' · ');
  const index = side => Number(picks[side].value);
  const pause = () => players.forEach(v => v.pause());
  function tab(id) {
    pause();
    document.querySelectorAll('section').forEach(s => s.hidden = s.id !== id);
    document.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-pressed', b.dataset.tab === id));
  }
  document.querySelectorAll('[data-tab]').forEach(b => b.onclick = () => tab(b.dataset.tab));
  function time() {
    const v = players[Number($('side').value)];
    $('time').textContent = v.currentTime.toFixed(3) + ' s';
  }
  function draft() {
    const next = index($('side').value);
    if (next === current) return;
    current = next;
    edit = null;
    $('heading').textContent = 'New observation';
    const data = JSON.parse(sessionStorage.getItem(location.pathname + current) || '{}');
    $('note').value = data.note || '';
    $('choice').value = data.choice || 'noted';
    statusText(data.note ? 'Unsaved draft restored' : '');
    time();
  }
  $('side').onchange = draft;
  $('choice').onchange = $('note').oninput = () => {
    sessionStorage.setItem(location.pathname + current, JSON.stringify({note:$('note').value, choice:$('choice').value}));
    statusText('Unsaved draft');
  };
  $('cancel').onclick = () => {
    sessionStorage.removeItem(location.pathname + current);
    current = null;
    draft();
  };
  function load(side) {
    const i = index(side), video = players[side];
    video.src = String(i);
    video.muted = side !== 0;
    picks[side].parentElement.querySelectorAll('.step').forEach(b => b.disabled = !clips[i].pts.length);
    $('warning').textContent = [...new Set(picks.map((_,s) => clips[index(s)].warning).filter(Boolean))].join(' · ');
    draft();
  }
  for (const side of [0,1]) {
    const card = make('article'), pick = make('select'), video = make('video'), controls = make('div');
    pick.setAttribute('aria-label', side ? 'Right clip' : 'Left clip');
    picks.push(pick);
    players.push(video);
    video.controls = true;
    video.preload = 'metadata';
    video.onvolumechange = () => { if (!video.muted) players[1-side].muted = true; };
    video.ontimeupdate = time;
    pick.onchange = () => load(side);
    controls.className = 'line';
    for (const direction of [-1,1]) {
      const step = button(direction < 0 ? 'Previous frame' : 'Next frame', () => {
        pause();
        const pts = clips[index(side)].pts;
        const now = Math.round(video.currentTime * 1e6);
        const dest = direction < 0 ? pts.findLast(t => t < now) : pts.find(t => t > now);
        if (dest !== undefined) video.currentTime = dest / 1e6;
      });
      step.className = 'step';
      controls.append(step);
    }
    controls.append(button('Listen', () => {players[1-side].muted = true; video.muted = false;}),
                    button('Expand', () => card.classList.toggle('zoom')));
    card.append(pick,video,controls);
    $('players').append(card);
  }
  for (const scene of new Set(clips.map(c => c.scene))) $('scene').add(new Option(scene, scene));
  function choose(i, at=0) {
    tab('compare');
    $('scene').value = clips[i].scene;
    const options = clips.map((_,j) => j).filter(j => clips[j].scene === clips[i].scene);
    picks.forEach((pick,side) => {
      pick.replaceChildren(...options.map(j => new Option(label(j),j)));
      pick.value = side ? (options.find(j => j !== i) ?? i) : i;
    });
    $('side').value = '0';
    load(0); load(1);
    if (at) players[0].currentTime = at / 1e6;
    history.replaceState(null,'','#'+i+'-'+at);
  }
  $('scene').onchange = () => choose(clips.findIndex(c => c.scene === $('scene').value));
  $('play').onclick = () => Promise.all(players.map(v => v.play())).catch(() => {
    pause(); $('warning').textContent = 'Playback failed. Check both source clips.';
  });
  $('pause').onclick = pause;
  $('sync').onclick = () => {pause(); players[1].currentTime = players[0].currentTime;};
  $('swap').onclick = () => {
    const [a,b] = picks.map(p => p.value);
    picks[0].value = b; picks[1].value = a;
    load(0); load(1);
  };
  function render() {
    const replaced = new Set(events.map(e => e.supersedes));
    $('entries').replaceChildren();
    $('queue').replaceChildren();
    $('grades').replaceChildren();
    const pending = [];
    clips.forEach((_,i) => {
      const n = events.filter(e => e.clip === i && !replaced.has(e.id)).length;
      if (!n) pending.push(i);
      const row = make('div');
      row.className = 'box line';
      row.append(button(label(i), () => choose(i)),make('span',n+' observations'));
      $('queue').append(row);
      if (scores) {
        const card = make('article');
        card.append(make('h3',label(i)));
        for (const score of scores[i]) card.append(make('p', [score.verifier, score.status, score.reward ?? 'Unscored'].join(' · ')));
        if (!scores[i].length) card.append(make('p','No grade supplied'));
        $('grades').append(card);
      }
    });
    $('next').disabled = pending.length === 0;
    $('next').onclick = () => choose(pending.find(i => i > current) ?? pending[0]);
    for (const e of [...events].reverse()) {
      const card = make('article');
      card.append(make('h3',label(e.clip)+' · '+e.choice),make('p',e.note),
                  button((e.at/1e6).toFixed(3)+' s', () => choose(e.clip,e.at)));
      if (replaced.has(e.id)) card.append(make('small',' Superseded'));
      else if (!locked) card.append(button('Edit', () => {
        choose(e.clip,e.at);
        edit = e.id;
        $('heading').textContent = 'Revise observation';
        $('note').value = e.note;
        $('choice').value = e.choice;
      }));
      $('entries').append(card);
    }
  }
  $('editor').onsubmit = async event => {
    event.preventDefault();
    const payload = {clip:current, note:$('note').value, choice:$('choice').value,
                     at:Math.round(players[$('side').value].currentTime*1e6), supersedes:edit};
    $('save').disabled = true;
    statusText('Saving…');
    try {
      const res = await fetch('events',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if (!res.ok) throw Error();
      events.push(await res.json());
      if (current === payload.clip && $('note').value === payload.note && $('choice').value === payload.choice) {
        $('cancel').click(); statusText('Saved');
      }
      render();
    } catch {
      statusText('Save unconfirmed. Reload and check the journal before retrying.');
    } finally {
      $('save').disabled = false;
    }
  };
  render();
  const [i,at] = location.hash.slice(1).split('-').map(Number);
  choose(Number.isInteger(i) && clips[i] ? i : 0, Number.isSafeInteger(at) && at >= 0 ? at : 0);
}
start().catch(() => { $('warning').textContent = 'Could not open this review. Restart the local desk.'; });
