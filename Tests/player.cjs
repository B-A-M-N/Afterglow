// Run with Node 20+. Mock DOM events only. No browser or network calls.
const assert = require('node:assert/strict');
const {readFileSync}=require('node:fs');
const html=readFileSync(__dirname+'/../Afterglow.html','utf8');
const el={};
function stub(){
  return {children:[],value:'',hidden:false,paused:true,
    replaceChildren(...nodes){this.children=nodes},append(...nodes){this.children.push(...nodes)},
    setAttribute(k,value){this[k]=value}, removeAttribute(k){delete this[k]},
    pause(){this.paused=true},play(){this.paused=false;return Promise.resolve()},load(){},
    select(){this.selected=true},showModal(){this.open=true},close(){this.open=false},
    querySelector(){return {setAttribute(){}}},
    click(){this.onclick()},track:{}, classList:{add(){},remove(){}}
  };
}
for(const [,id] of html.matchAll(/\bid="([^"]+)"/g)){assert(!el[id]);el[id]=stub()}
const movie=stub(),form=stub(),sites=[...html.matchAll(/<a href="([^"]+)"/g)].map(m=>({href:m[1]}));
const document={getElementById:k=>{assert.ok(el[k],k);return el[k]}, createElement:stub,
  querySelector:s=>s==='video'?movie:s==='main form'?form:null,querySelectorAll:()=>sites};
const location={assign(href){this.href=href}};
const script=html.split('<script>')[1].split('</script>')[0];
let fakeFetch=()=>{throw new Error('Unexpected fetch')};
const fakeWin={openCalls:[],openReturn:{closed:false},open(h){fakeWin.openCalls.push(h);return fakeWin.openReturn;}};
const start=new Function('document','location','navigator','fetch','window',script+'\nreturn {classifyInput,parseList,publicLink,listable,asM3U,toggleItem,selected,getCatalog:()=>catalog,q,files,remove,position:()=>pos}');
const app=start(document,location,{},(...args)=>fakeFetch(...args),fakeWin);
const evt={preventDefault(){}};
const {q,position}=app;
for (const value of ['javascript:alert(1)','file:///bad','data:,a','http://example.org','https://user:pwd@example.org','invalid']){
 el.url.value=value;el.add.click();form.onsubmit(evt);assert.equal(q.length,0);assert.equal(location.href,undefined)
}
el.url.value='https://www.youtube.com/watch?v=test';el.add.click();assert.equal(q.length,0);form.onsubmit(evt);assert.equal(location.href,el.url.value);
// Arbitrary webpage URLs (not just hardcoded hostnames) are classified as websites
// and never queued as direct HTML video files.
assert.equal(app.classifyInput(new URL('https://streaming.example.org/watch/abc123')),'website');
assert.equal(app.classifyInput(new URL('https://example.org/movie.mp4')),'video');
assert.equal(app.classifyInput(new URL('https://example.org/live/index.m3u8')),'hls');
assert.equal(app.classifyInput(new URL('https://example.org/dir.m3u')),'playlist');
el.url.value='https://streaming.example.org/watch/abc123';el.add.click();assert.equal(q.length,0);assert(el.msg.textContent.includes('Afterglow Host'));
const f=new Blob(['test'],{type:'video/webm'}); f.name='<test>.webm';
app.files([f,f]);assert.equal(el.list.children[0].children[0].children[1].textContent,f.name);
assert.equal(position(),0);assert(el.copy.disabled);assert(!movie.paused);
el.captions.onchange({target:{files:[{name:'demo.vtt'}]}});assert.equal(movie.children[0].track.mode,'showing');
movie.onended();assert.equal(position(),1);assert.equal(movie.children.length,0);
el.prev.click();assert.equal(position(),0);assert.equal(movie.children[0].track.mode,'showing');
el.url.value='https://example.org/one.webm?test=1';el.add.click();assert.equal(q.length,3);
el.next.click();app.remove(0);assert.equal(position(),0);app.remove(0);assert.equal(position(),0);assert(!el.copy.disabled);assert.equal(q[0].name,'one.webm');
movie.error={};movie.onerror();assert.equal(el.idle.hidden,false);assert(el.big.disabled);el.choose.click();assert(!movie.hidden);
// Quick launch opens a new tab so the player, queue and playback survive.
const beforeHref=location.href;
sites[1].onclick(evt);assert.equal(fakeWin.openCalls.length,1);assert.equal(fakeWin.openCalls[0],sites[1].href);
assert(!el.leave.open);assert.equal(location.href,beforeHref);assert.equal(q.length,1);
// If a popup blocker refuses window.open, the explicit leave dialog protects the queue.
fakeWin.openReturn=null;
sites[1].onclick(evt);assert(el.leave.open);assert.equal(el.dest.textContent,'www.twitch.tv');
el.stay.click();assert(!el.leave.open);assert.equal(q.length,1);
sites[1].onclick(evt);el.go.click();assert.equal(location.href,sites[1].href);assert(movie.paused);
fakeWin.openReturn={closed:false};
el.clear.click();assert.equal(position(),-1);assert.equal(q.length,0);assert.equal(movie.src,undefined);
el.calibration.textContent=html.split('id="calibration">')[1].split('</script>')[0];
el.test.click();assert.equal(q[0].name,'Picture + sound test');assert(movie.src.startsWith('blob:'));el.clear.click();
el.help.click();assert(el.info.open);assert(el.details.hidden);el.about.click();assert(el.float.hidden);
console.log('PASS  URL checks, queue, labels, captions, advance, previous/next, removal, error, retry, leave, reset, help');

async function externalTests(){
  const {parseList,publicLink,listable,asM3U}=app;
  const bare='https://media.example.org/stream.m3u8';
  const sample='#EXTM3U\r\n#EXTINF:-1 tvg-id="foo",Film, One\r\n'+bare+'\n'+bare+
      '\n#EXTINF:-1,Do not import\n#EXTVLCOPT:http-referrer=abc\nhttps://example.com/ref\n'+
      '#EXTINF:-1,Skip\nhttp://example.org/no\n#EXTINF:-1,Second\nhttps://example.org/vid.mp4';
  const list=parseList(sample);
  assert.deepEqual(list,[{name:'Film, One',src:bare},{name:'Second',src:'https://example.org/vid.mp4'}]);
  assert.deepEqual(parseList(asM3U(list)),list);
  assert.throws(()=>parseList('  #EXTM3U\n#EXT-X-TARGETDURATION:6\n'+bare));
  assert.throws(()=>parseList('x'.repeat(4194305)));
  assert.throws(()=>parseList('<html>Error</html>'));
  for(const s of ['data:,hi','javascript:alert(1)','https://u:***@example.org/1','https://localhost/l','https://127.1/x','https://[::1]/x','https://example.com:8888/x','https://example.com/a?access_token=secret','https://example.com/a?X-Amz-Signature=s','https://example.com/a?%74oken=secret','https://example.org/a\nother','https://example.com/playlist.m3u','https://example.org/a|Cookie=abc'])
    assert.equal(publicLink(s),null,s);
  // A web page address is an ordinary external link. It is not
  // special-cased, and it is not listable, which is the actual protection.
  assert(publicLink('https://streaming.example.org/watch/x'));
  assert(publicLink('https://watch.hyperbeam.com/room'));
  assert.equal(listable({src:'https://watch.hyperbeam.com/room'}),false);
  assert(publicLink('https://www.youtube.com/watch?v=123'));
  assert(publicLink('https://twitch.tv/example'));assert(publicLink('https://vimeo.com/123'));
  // No third-party search-by-rank path exists any more.
  assert.equal(typeof app.searchURL,'undefined');
  assert.equal(el.query,undefined);assert.equal(el.generate,undefined);assert.equal(el.token,undefined);
  // A webpage address is an ordinary link: no pane, no silent submit.
  el.url.value='https://streaming.example.org/watch/x';el.sendLink.click();
  assert(!el.sources.open);assert(!el.options.open);assert.equal(q.length,0);
  // A world list takes explicit media forms only, so a page that merely links
  // to a video can never become a playable entry for a room.
  assert.equal(listable({src:'https://streaming.example.org/watch/x'}),false);
  assert.equal(listable({src:'https://example.org/a.mp4'}),true);
  assert.equal(listable({src:'https://example.org/a.m3u8'}),true);
  app.toggleItem({name:'page',src:'https://streaming.example.org/watch/x'});assert.equal(app.selected.length,0);
  el.browse.click();assert.equal(el.cards.children.length,4);
  const labels=i=>el.cards.children[i].children.map(c=>c.textContent);
  assert(!labels(0).includes('+ List'),'a page link is not listable');
  assert(!labels(1).includes('+ List'),'a second page link is not listable');
  assert(labels(2).includes('+ List')&&labels(3).includes('+ List'),'direct media is listable');
  el.cards.children[2].children.find(c=>c.textContent==='+ List').click();
  assert.equal(app.selected.length,1);
  el.mylist.click();assert.equal(el.cards.children.length,1);
  el.address.value='https://example.org/movie.mp4';el.label.value='<i>Test</i>\n#EXTINF:-1';el.pin.click();el.pin.click();
  assert.equal(app.selected.length,2);assert(!app.selected[1].name.includes('<'));
  el.browse.click();
  // No third-party directory is bundled or fetched. The only built-in list is
  // the licensed test clips, and a category with no built-in list is empty
  // rather than a network request. Both are asserted here, because a fetch
  // appearing again is the regression this test exists to catch.
  let fetched=0;
  fakeFetch=async()=>{fetched++;return new Response(sample)};
  el.category.value='shorts';el.category.onchange();
  await el.fetchList.onclick();
  assert.equal(fetched,0,'the built-in list must not fetch');
  assert.ok(app.getCatalog().length>0,'the licensed clips are installed');
  el.category.value='movies';await el.fetchList.onclick();
  assert.deepEqual(app.getCatalog(),[]);
  assert.equal(fetched,0,'an unknown category must not fetch');
  let loads=0;
  fakeFetch=async(url,options)=>{loads++;assert.equal(url,'https://example.org/list.m3u');assert.equal(options.redirect,'error');return new Response('#EXTM3U\n#EXTINF:-1,Music\n/a.m3u8')};
  el.remote.value='https://127.0.0.1/feed.m3u';await el.loadRemote.onclick();assert.equal(loads,0);
  el.url.value='https://example.org/list.m3u';el.add.click();assert.equal(el.remote.value,el.url.value);
  await el.loadRemote.onclick();assert.equal(loads,1);assert.equal(app.getCatalog()[0].src,'https://example.org/a.m3u8');
  // The built-in list is local. A failing network cannot affect it, and this
  // control no longer has a fetch-failure path at all.
  el.category.value='shorts';el.category.onchange();
  fakeFetch=async()=>{throw new Error('the built-in list must not fetch')};
  await el.fetchList.onclick();
  assert.ok(app.getCatalog().length>0,'the licensed clips are installed');
  assert.equal(el.fetchList.disabled,false);
  const data=Array.from({length:18},(_,i)=>'https://example.org/a'+i+'.mp4').join('\n');
  await el.listfile.onchange({target:{files:[new Blob([data])]}});
  assert.equal(el.cards.children.length,5);el.forwardPage.click();assert.equal(el.pages.textContent.trim(),'2 / 4');
  el.filter.value='a17';el.filter.oninput();assert.equal(el.cards.children.length,1);
  el.cards.children[0].children[1].click();assert.equal(q.at(-1).src,'https://example.org/a17.mp4');
  el.clear.click();
  el.browse.click();for(let i=0;i<300;i++)app.toggleItem({name:'x',src:'https://example.org/movie'+i+'.mp4'});
  assert.equal(app.selected.length,256);
  console.log('PASS  External URL checks, M3U round trip, HLS separation, media-form gate, world routing, copy fallback, selection, paging, stale response, error recovery, queue and limits');
}
externalTests().catch(e=>{console.error(e);process.exitCode=1});
