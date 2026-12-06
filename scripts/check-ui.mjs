import {
  readFileSync
} from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const html = readFileSync(new URL('../app/web/index.html', import.meta.url), 'utf8');
const source = readFileSync(new URL('../app/web/app.js', import.meta.url), 'utf8');
new vm.Script(source);
const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, {
    classList: {
      add() {},
      remove() {},
      toggle() {},
      contains() {
        return true;
      }
    },
    innerHTML: '',
    textContent: '',
    style: {},
  });
  return elements.get(id);
};
const context = vm.createContext({
  window: {},
  document: {
    getElementById: element,
    querySelectorAll: () => [],
    documentElement: {
      classList: {
        add() {}
      }
    },
    addEventListener() {},
  },
  localStorage: {
    getItem: () => null,
    setItem() {}
  },
  Audio: class {
    paused = true;
    duration = NaN;
    currentTime = 0;
    addEventListener() {}
    pause() {}
    play() {
      return Promise.resolve();
    }
  },
  setTimeout,
  clearTimeout,
  console,
  assert,
});
vm.runInContext(source, context);
await vm.runInContext(`(async () => {
  setLevel(1); advance(); assert.equal(level, 2);
  advance(); assert.equal(level, 0); advance(); assert.equal(level, 1);
  assert.ok(!sources().includes('SoundCloud'));
  openSettings();
  assert.ok(document.getElementById('modal').innerHTML.includes('Открыть плеер'));
  assert.ok(document.getElementById('modal').innerHTML.includes('изменить'));
  assert.ok(document.getElementById('modal').innerHTML.includes('Скачать из SoundCloud'));
  const a = upsert({providerId:'1',title:'A',artist:'B',liked:true});
  const b = upsert({providerId:'1',title:'A2',artist:'B',liked:true});
  assert.equal(a.id,b.id); assert.equal(tracks.length,1);
  likesSort='newest'; view='Лайкнутые'; assert.equal(candidates().length,1);
  const original=JSON.stringify(settings.shortcut);
  nativeMessage=async () => ({ok:false,error:'Сочетание занято'});
  assert.equal(await applyShortcut({alt:true,ctrl:false,meta:false,shift:false,code:'KeyA',key:'a'}),false);
  assert.equal(JSON.stringify(settings.shortcut),original);
  clearTimeout(timer);
})()`, context);
assert.ok(!html.includes('setLevel(3)'));
assert.ok(!html.includes('Войти в SoundCloud'));
console.log('PASS UI: two states, source filters, settings, stable IDs, likes, shortcut conflict');
await vm.runInContext(`(async () => {
  window.lyapaNative=true;
  const messages=[];
  nativeMessage=async message => {messages.push(message);return {ok:true}};
  audio.play=()=>{throw Error('Native playback must not use HTML audio')};
  audio.pause=()=>{throw Error('Native playback must not pause HTML audio')};
  const second=upsert({providerId:'2',title:'Second',artist:'Artist'});
  queue=[second.id];
  await play(tracks[0].id);
  const command=messages.find(x=>x.command==='play');
  assert.equal(command.track.providerId,'1');
  assert.equal(command.queue[0].providerId,'2');
  nativePlaybackState({track:second,queue:[],paused:false,loading:false,time:12,duration:100,error:''});
  assert.equal(current.id,second.id);
  assert.equal(paused,false);
  assert.equal(nativeTime,12);
  assert.equal(queue.length,0);
  await togglePlayback(); next(); prev(); seekTrack(0.5);
  assert.ok(messages.some(x=>x.command==='toggle'));
  assert.ok(messages.some(x=>x.command==='next'));
  assert.ok(messages.some(x=>x.command==='previous'));
  assert.ok(messages.some(x=>x.command==='seek'&&x.time===50));
  setLevel(0);
  const hidden=messages.find(x=>x.action==='level'&&x.level===0);
  assert.equal(hidden.snapshot.tracks.length,2);
  assert.ok(hidden.snapshot.remoteIds.some(x=>x[0]==='yandex:2'));
  clearTimeout(timer);
})()`,context);
console.log('PASS native UI bridge: playback commands, progress, queue updates, hide snapshot');
await vm.runInContext(`(async () => {
  window.MUZYCHKA_KEY='fixture-loopback-key';
  source='Все'; query=''; view='Поиск'; current=tracks[0];
  const unrelated=upsert({providerId:'30',title:'Unrelated liked',artist:'Other',liked:true});
  api=async path => ({tracks:[{provider:'yandex',providerId:'40',title:'Catalogue discovery',artist:'B',liked:false}]});
  await loadRecommendations(true);
  assert.deepEqual(candidates().map(t=>t.providerId),['40']);
  assert.ok(!candidates().some(t=>t.id===unrelated.id));
  assert.equal(tracks.find(t=>t.providerId==='40').liked,false);
  let sameArtistPath='';
  api=async path => {sameArtistPath=path;return {tracks:[]}};
  settings.sameArtist=true;
  await loadRecommendations();
  assert.ok(sameArtistPath.includes('sameArtist=1'));
  settings.sameArtist=false;
  const deferred=[];
  api=() => new Promise(resolve=>deferred.push(resolve));
  current=tracks[0]; const oldRequest=loadRecommendations(true);
  current=tracks[1]; const newRequest=loadRecommendations(true);
  deferred[1]({tracks:[{provider:'yandex',providerId:'50',title:'New seed result',artist:'Artist'}]});
  await newRequest;
  deferred[0]({tracks:[{provider:'yandex',providerId:'60',title:'Stale seed result',artist:'B'}]});
  await oldRequest;
  assert.deepEqual(candidates().map(t=>t.providerId),['50']);
  delete window.MUZYCHKA_KEY;
  clearTimeout(timer);
})()`,context);
console.log('PASS recommendations UI: catalogue outside likes, same-artist query, stale result protection');
