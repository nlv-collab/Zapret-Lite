const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const html=fs.readFileSync(require('node:path').join(__dirname,'..','interface.html'),'utf8');
const ids={},sections=[];
function element(){
 return {children:[],dataset:{demo:'yes'},style:{setProperty(){}},classList:{toggle(){}},
  set id(id){ids[id]=this},setAttribute(key,v){this[key]=v},append(...nodes){this.children.push(...nodes)},
  replaceChildren(...v){this.children=v},textContent:''}
}
for(const match of html.matchAll(/ id="(\w+)"/g))element().id=match[1];
for(let i=0;i<4;i++)ids.tabs.append(element());
for(let i=0;i<3;i++)ids.modes.append(element());
for(let i=0;i<4;i++)sections.push(element());
const doc={documentElement:element(),getElementById:key=>ids[key],createElement:element,querySelectorAll:()=>sections};
const js=html.split('<script>')[1].split('</script>')[0];
const context=vm.createContext({document:doc,window:{scrollTo(){},addEventListener(){}},setTimeout(){},clearTimeout(){}});
vm.runInContext(js,context);
const click=key=>ids[key].onclick();
function stateProbe(){
 const state=vm.runInContext('s',context);
 state.results.Twitch={status:'ok',ms:7718,detail:'Twitch: поток загружается (xqc) · 7718 мс'};
 vm.runInContext('render',context)(true);
 const row=ids.services.children[1];
 const detail=row.children[1].children[0].textContent;
 assert.equal((detail.match(/мс/g)||[]).length,1);
 ids.logFilter.value='12:08';ids.logFilter.oninput();assert.equal(ids.journal.textContent,'12:08:45   Демонстрация интерфейса');
 ids.logFilter.value='';ids.logFilter.oninput();
}
assert.equal(ids.services.children.length,4);
assert.equal(ids.hide,undefined);
assert.ok(ids.theme);
assert.ok(ids.modes);
assert.ok(ids.logFilter);
assert.ok(ids.clear);
assert.equal(ids.headline.textContent,'Движок запущен');
assert.equal(ids.swgame,undefined);
assert.ok(ids.swinstagram);
assert.ok(ids.quick.children.some(r=>r.children.includes(ids.swinstagram)));
assert.ok(!ids.prefs.children.some(r=>r.children.includes(ids.swinstagram)));
const contains=(node,target)=>node===target||(node.children||[]).some(c=>contains(c,target));
assert.ok(contains(ids.services,ids.swdiscord));
assert.ok(!contains(ids.quick,ids.swdiscord));
click('action');assert.equal(ids.headline.textContent,'Остановлено');
click('swdiscord');assert.equal(ids.swdiscord['aria-checked'],true);
click('swinstagram');assert.equal(ids.swinstagram['aria-checked'],true);
click('theme');click('swmotion');
ids.modes.children[2].onclick();assert.equal(vm.runInContext('s.cfg.mode',context),'manual');
assert.equal(ids.modes.children.length,3);
click('auto');click('check');click('profiles');click('period');
ids.list.children[2].children[1].onclick();assert.equal(ids.activeName.textContent,'ALT5');
stateProbe();
click('power');ids.boost.value='my.example.org';click('save');
assert.equal(vm.runInContext('s.cfg.boost[0]',context),'my.example.org');
const state=vm.runInContext('s',context);
state.running='ALT5';state.unverified='ALT5';
const render=vm.runInContext('render',context);
render(true);
assert.equal(ids.headline.textContent,'Запущено, проверка неполная');
assert.equal(ids.kicker.textContent,'Zapret · не подтверждён');
state.unverified='';state.running='';
doc.documentElement.dataset.demo='no';
let sent;
const live=vm.createContext({document:doc,window:{scrollTo(){},addEventListener(){},pywebview:{api:{state:async()=>state,send:async(token,k,v)=>sent=[k,v]}}},setTimeout(){},clearTimeout(){}});
vm.runInContext(js,live);
setImmediate(()=>{click('action');assert.deepEqual(sent,['start','ALT5']);console.log('Demo and bridge UI checks passed')})
