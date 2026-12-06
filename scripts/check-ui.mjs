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
