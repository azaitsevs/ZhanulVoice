'use strict';
document.querySelectorAll('.zv-window').forEach(root => {
const host=root.closest('.replica-host');
const status=host.querySelector('.rep-caption [role=status]'), download=host.querySelector('.rep-caption a');
const prefix=root.id==='zv'?'z':root.id;
const tabs=['Chat & Phrases','Soundboard (1-9)','Voice & Audio','Beat & Window','Appearance'];
const demoPhrase='Got a mic?';
const isWalkthrough=root.id==='zv-intro';
const lines={[demoPhrase]:'sample','On my way.':'on-my-way','Good game!':'good-game','I need backup.':'need-backup'};
const sounds=['Air horn','Fanfare','Drum roll'], slots=Array.from({length:9},(_,i)=>i<3?{name:sounds[i],url:'media/'+['air-horn','fanfare','drum-roll'][i]+'.wav'}:null);
const themes=['Neon Wave','Emerald Night','Cyber Violet','Warm Amber','Ruby Obsidian','Graphite Minimal','Studio Paper','Daylight'];
const colors=['#2563eb','#059669','#7c3aed','#ad6116','#bb3348','#49566d','#9f452b','#2860ad'];
const models=['Fast (Kokoro-RU 82M) · CPU / GPU','Fast (Piper ONNX · Irina/Dmitri) · CPU','Medium (xVibePocketTTS · Clone) · CPU / GPU · RECOMMENDED','Medium (Qwen3-TTS 0.6B · Clone) · CPU / GPU','Slow (Qwen3-TTS 1.7B · Top Clone) · CPU / GPU'];
const defaults={rate:100,pitch:-5,timbre:0,temp:50,gain:0,mic:100,monitorVol:100,padVol:100,beatVol:40,windowVol:100,dim:50,blur:0,opacity:88,overlayOpacity:97};
const values={...defaults}, selected={model:models[2],voice:'Male Deep (PocketTTS)',device:'CPU (0 VRAM)',source:'Demo game',font:'Normal',radius:'Normal',fit:'Fill Window (Cover)',hotkey:'Alt',key:'0'};
const checks={monitor:false,loop:true,duck:true,windowDuck:true,overlayKey:true,steam:true,autoHide:false};
Object.assign(lines,{'Hello!': 'hello', 'Yes': 'yes', 'No': 'no', 'Wait a second': 'wait', 'Thanks': 'thanks', 'All good': 'all-good', 'BRB, 2 mins': 'brb', "Let's go!": 'lets-go', 'One sec, typing': 'typing', 'Say that again?': 'say-again'});
const phrases=['Hello!', 'Yes', 'No', 'Wait a second', 'Thanks', 'All good', 'BRB, 2 mins', "Let's go!", 'One sec, typing', 'Say that again?'],log=[],pinned=new Set([0,1,2]),players=new Set();
if(isWalkthrough)phrases.unshift(demoPhrase);
let tab=isWalkthrough?2:1,overlay=false,collapsed=false,closed=false,help=false,theme=6,accent='',wall='',beatURL='',beatName='',draft=isWalkthrough?demoPhrase:'',muted=false,menu=false,slotForFile=0,fileKind='',currentVoice=null,bed=null,stream=null,raf=0;
const esc=v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const btn=(a,t,c='',extra='')=>'<button type="button" class="'+c+'" data-action="'+a+'" '+extra+'>'+t+'</button>';
const icon=(a,t,label)=>btn(a,t,'icon','aria-label="'+label+'" title="'+label+'"');
const tag=(name)=>'<b class="brand-mark" aria-hidden="true">╵╿╋╿╵</b> <b>'+name+'</b>';
const chk=(key,label)=>'<label class="check"><input type="checkbox" data-check="'+key+'" '+(checks[key]?'checked':'')+'>'+label+'</label>';
function select(key,opts,label){if(key==='model')return '<details class="model-picker"><summary aria-label="Model and mode">'+esc(selected.model)+'</summary><div>'+opts.map((v,i)=>btn('model:'+i,esc(v),'','aria-pressed="'+(v===selected.model)+'"')).join('')+'</div></details>';return '<select aria-label="'+label+'" data-choice="'+key+'">'+opts.map(v=>'<option '+(selected[key]===v?'selected':'')+'>'+esc(v)+'</option>').join('')+'</select>'}
function readout(id){const v=values[id];if(id==='rate')return (v/100).toFixed(2)+'x';if(id==='pitch')return (v>0?'+':'')+v.toFixed(1)+' st';if(id==='temp')return (v/100).toFixed(2);if(id==='timbre'||id==='gain')return (v>=0?'+':'')+v+(id==='gain'?' dB':'');return v+(id==='blur'?' px':'%')}
function slider(id,label,min,max,tail=''){return '<label class="slider"><span>'+label+'</span><input type="range" aria-label="'+label+'" data-slider="'+id+'" min="'+min+'" max="'+max+'" value="'+values[id]+'" style="--pct:'+100*(values[id]-min)/(max-min)+'%"><output>'+readout(id)+'</output></label>'+tail}
const row=(label,inside)=>'<div class="line"><span>'+label+'</span><div>'+inside+'</div></div>';
const card=(title,body,actions='',meta='')=>'<section class="pane"><div class="pane-head"><strong>'+title+'</strong><small>'+meta+'</small><div>'+actions+'</div></div>'+body+'</section>';
const say=(t,offer=false)=>{status.textContent=t;download.hidden=!offer};
const normal=s=>s.trim().toLowerCase().replace(/[.,!?]+$/,'').replace(/\s+/g,' ');
function level(a){const v=a===bed?values.beatVol:a===stream?values.windowVol:a===currentVoice?values.mic*10**(values.gain/20):values.padVol;
a.volume=muted?0:Math.min(1,v/100)*(currentVoice&&((a===bed&&checks.duck)||(a===stream&&checks.windowDuck))?.32:1)}
function halt(a){if(!a)return;a.pause();players.delete(a);if(currentVoice===a)currentVoice=null;if(bed===a)bed=null;if(stream===a)stream=null}
function stop(){for(const a of [...players])halt(a);displayAudio()}
function displayAudio(){for(const a of players)level(a);root.querySelectorAll('.ready-text').forEach(n=>n.textContent=players.size?'Playing':'Ready');draw()}
async function play(url,kind,name){
document.dispatchEvent(new CustomEvent('zv-playback',{detail:root}));
document.querySelector('#sample').pause();
if(kind==='voice')halt(currentVoice);if(kind==='bed')halt(bed);if(kind==='stream')halt(stream);
if(kind==='pad'&&!checks.overlap)for(const other of [...players])if(other.dataset.kind==='pad')halt(other);
const a=new Audio(url);a.dataset.kind=kind;players.add(a);
if(kind==='voice'){currentVoice=a;a.playbackRate=values.rate/100*2**((values.pitch+5)/12);a.preservesPitch=values.pitch===-5}
if(kind==='bed'){bed=a;a.loop=checks.loop}if(kind==='stream'){stream=a;a.loop=true}
a.onended=()=>{halt(a);displayAudio();if(!players.size)say('Ready')};displayAudio();
try{await a.play();if(players.has(a)){say('Playing · '+name);draw()}}catch(error){if(players.has(a)){halt(a);displayAudio();say(error.name==='NotAllowedError'?'Press Speak to hear the line.':'This audio could not be played.')}}}
function speak(str=draft,withBeat=false){
  if(!str.trim()){root.querySelector('.composer input')?.focus();return}
  const phrase=Object.keys(lines).find(line=>normal(line)===normal(str));
  if(!phrase){
    stop();
    say('Ready');
    message('Generate your own speech','This preview plays recorded phrases. Download ZhanulVoice for Windows to turn your own text into speech on your PC.',true);
    return;
  }
  if(withBeat)beat();
log.unshift(phrase);play('media/'+lines[phrase]+'.wav','voice',phrase);if(overlay&&checks.autoHide)overlay=false;render()}
function draw(){cancelAnimationFrame(raf);const canvas=root.querySelector('canvas');if(!canvas)return;const w=canvas.clientWidth,h=canvas.clientHeight;if(!w||!h)return;
const ratio=Math.min(2,devicePixelRatio||1);if(canvas.width!==Math.round(w*ratio)||canvas.height!==Math.round(h*ratio)){canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio)}
const g=canvas.getContext('2d');g.setTransform(ratio,0,0,ratio,0,0);g.clearRect(0,0,w,h);
const a=[...players].find(a=>!a.paused);const env=a&&window.previewEnvelopes[a.src.split('/').pop().replace('.wav','')];const amp=env?env[Math.min(99,Math.floor(100*(a.currentTime%a.duration)/a.duration))]/255||0:0;
for(let k=0;k<3;k++){g.fillStyle=['#a693aa65','#bc857154','#71668d59'][k];g.beginPath();g.moveTo(0,h);for(let i=0;i<=150;i++){const x=i/150;g.lineTo(x*w,h*(.78-Math.sin(Math.PI*x)*(.11+.075*Math.sin(x*11+k+(a?.currentTime||0)*4)+amp*.48)))}g.lineTo(w,h);g.fill()}
if(a&&!document.hidden)raf=requestAnimationFrame(draw)}
function voiceTab(){return card('Model &amp; Voice',
row('Model &amp; Mode:',select('model',models,'Model and mode')+select('device',['GPU (CUDA)','CPU (0 VRAM)'],'Compute device'))+
row('Voice:',select('voice',['Male Deep (PocketTTS)','Female (PocketTTS)','Male (PocketTTS)'],'Voice')+btn('test','▷ Test Voice'))+
slider('rate','Speech speed:',60,160)+slider('pitch','Pitch:',-12,12)+slider('timbre','Timbre (dull ↔ bright):',-5,5)+slider('temp','Temperature (clear ↔ lively):',10,120)+'<div class="gain">'+slider('gain','Voice gain:',-12,30)+btn('reset-fx','Reset')+'</div>',
btn('clone','＋ Clone')+btn('delete-clones','♧ Delete All Clones','danger')+btn('folder','▱ Folder')+icon('rescan','⟳','Rescan models'))+
card('Audio Devices &amp; Volume',row('Virtual mic output:',select('output',['Auto (ZhanulMicro / KokoroMicro)'],'Virtual mic output'))+slider('mic','Mic volume:',20,300)+chk('monitor','Hear yourself in headphones (monitor)')+slider('monitorVol','Monitor volume:',10,300)+row('Headphones:',select('phones',['Default playback device'],'Headphones')))}
function chatTab(){return card('Quick Phrases','<div class="phrases">'+phrases.map((p,i)=>btn('phrase:'+i,esc(p))).join('')+'</div>',btn('add-phrase','＋ Add'),'click to speak · right-click to delete')+
card('Steam Chat &amp; Overlay',chk('steam','Speak Steam chat messages')+'<div class="split">'+chk('overlayKey','Game overlay on ` (tilde) key')+btn('overlay','Open Overlay')+'</div><details><summary>Reading Rules</summary>'+chk('commands','Read commands')+chk('links','Read links')+'</details>')+
card('Session History','<div class="history">'+(log.length?log.map((s,i)=>btn('history:'+i,esc(s))).join(''):'No messages yet.')+'</div>','','in RAM only · double-click to replay')}
function soundTab(){return card('Soundboard','<p>Press &#96; in-game — overlay opens without pausing or stealing focus — then press 1–9 to play sounds to mic.</p><div class="pad-options">'+slider('padVol','Volume:',10,300)+chk('overlap','Overlap sounds')+btn('silence','Silence Mic','danger')+'</div><div class="inline">Stop hotkey: '+select('hotkey',['Alt','Ctrl','Shift'],'Hotkey modifier')+' + '+select('key',['0','1','2','3','4','5','6','7','8','9'],'Hotkey digit')+'</div>','','in-game: ` → play 1–9, 0 to stop')+
card('Sound Slots','<div class="slots">'+slots.map((s,i)=>'<div class="slot '+(!s?'empty':'')+'"><div><b>'+(i+1)+'</b>'+esc(s?s.name:'Empty slot')+'</div><div>'+btn('pad:'+i,'▷','','aria-label="Play slot '+(i+1)+'" '+(!s?'disabled':''))+btn('file:'+i,s?'Replace':'Add')+btn('pin:'+i,'↗','','aria-label="Pin slot '+(i+1)+'" aria-pressed="'+pinned.has(i)+'" '+(!s?'disabled':''))+btn('clear:'+i,'×','','aria-label="Clear slot '+(i+1)+'" '+(!s?'disabled':''))+'</div></div>').join('')+'</div>')}
const chan=()=>select('source',['Demo game','Beat loop'],'Window source');
function windowTab(){return card('Background Beat to Mic','<p>Play any audio file standalone or choose “With Beat” next to Speak.</p><div class="flex"><span class="field">'+esc(beatName||'No file selected')+'</span>'+btn('choose-beat','Choose file…')+btn('remove-beat','Remove')+'</div><div class="inline">'+btn('beat','▷ Play Beat')+btn('stop-beat','■ Stop Beat')+'</div>'+slider('beatVol','Beat volume:',5,250)+chk('autoBeat','Start beat with next phrase')+chk('loop','Loop continuously')+chk('duck','Duck beat while speaking'),'','MP3, WAV, FLAC, OGG')+
card('Window Audio Broadcast','<p>Pick a sample window to preview its audio in this browser.</p><div class="flex">Window: '+chan()+icon('scan','⟳','Refresh windows')+'</div><div class="inline">'+btn('start','▷ Start','primary')+btn('stop-window','■ Stop')+btn('listen','♧ Listen Mic')+'</div><canvas aria-label="Window audio level"></canvas>'+slider('windowVol','Window volume:',10,200)+chk('windowDuck','Duck window audio while speaking'),'','no headphone echo')}
function appearanceTab(){return card('Theme &amp; Accent Color','<div class="themes">'+themes.map((s,i)=>btn('theme:'+i,'<i style="color:'+colors[i]+'">●</i> '+s,'','aria-pressed="'+(i===theme)+'"')).join('')+'</div><div class="split"><span>Custom accent: '+esc(accent||colors[theme])+'</span><div><label class="color-pick">Pick Color…<input type="color" aria-label="Custom accent" value="'+(accent||colors[theme])+'"></label> '+btn('default-accent','Theme Default')+'</div></div>','','applies live to all windows')+
card('Background Image (Wallpaper)','<div class="flex"><span class="field">'+(wall?'Image selected':'No image selected — using theme color')+'</span>'+btn('wall','Choose Image…')+btn('clear-wall','Remove')+'</div>'+row('Fit mode:',select('fit',['Fill Window (Cover)','Fit (Contain)','Stretch'],'Wallpaper fit'))+slider('dim','Backdrop dim:',0,95)+slider('blur','Backdrop blur:',0,24)+slider('opacity','Panel opacity:',40,100)+chk('wallOverlay','Also show wallpaper in game overlay'))+
card('Interface &amp; Overlay',row('Font size:',select('font',['Compact','Normal','Large'],'Font size'))+row('Corner style:',select('radius',['Sharp','Normal','Rounded'],'Corner style'))+slider('overlayOpacity','Overlay opacity:',65,100),btn('reset-look','Reset Appearance'))}
function composer(compact=false){return '<form class="composer"><input aria-label="Phrase to speak" maxlength="240" autocomplete="off" placeholder="'+(compact?'Text → Enter, or press 1–9 for sound (0 — stop)…':'Type a phrase and press Enter to speak…')+'" value="'+esc(draft)+'">'+(compact?btn('beat','♫'):'')+'<button class="primary" type="submit">✧ Speak</button>'+(compact?'':btn('stop','Stop')+btn('with-beat','With Beat'))+'</form>'}
function overlayBody(){return '<div class="overlay-box"><div class="inline ov-top">'+tag('ZhanulMicro')+'<small>1–9 SFX · '+esc(selected.hotkey+'+'+selected.key)+' stop</small>'+select('voice',['Male Deep (PocketTTS)','Female (PocketTTS)','Male (PocketTTS)'],'Voice')+btn('beat','▷ Beat')+btn('stop','■ Stop','danger')+icon('back','×','Close overlay')+'</div><canvas aria-label="Voice level"></canvas><div class="flex">Window to mic: '+chan()+icon('scan','⟳','Refresh windows')+btn('start','▷ Start')+btn('listen','♧ Listen')+'</div><div class="ov-pads">'+[...pinned].filter(i=>slots[i]).map(i=>btn('pad:'+i,'['+(i+1)+'] '+esc(slots[i].name))).join('')+'</div>'+composer(true)+'<div class="inline">'+chk('monitor','Hear myself')+chk('autoHide','Auto-hide after Enter / SFX')+'<span class="ready-text">'+(players.size?'Playing':'Ready')+'</span></div></div>'}
function applyStyle(){
host.querySelector('.rep-caption span').textContent=(isWalkthrough?'Live app preview':'Interactive app')+' · '+themes[theme];
root.dataset.dark=String(theme<6);root.dataset.theme=theme;root.style.setProperty('--ac',accent||colors[theme]);
root.style.setProperty('--rad',({Sharp:'4px',Normal:'9px',Rounded:'14px'})[selected.radius]);
root.style.setProperty('--fs',({Compact:'12px',Normal:'13px',Large:'14px'})[selected.font]);
root.style.setProperty('--wall',wall?'url("'+wall+'")':'none');root.style.setProperty('--fit',({'Fit (Contain)':'contain','Fill Window (Cover)':'cover',Stretch:'100% 100%'})[selected.fit]);root.style.setProperty('--wall-dim',values.dim/100);root.style.setProperty('--blur',values.blur+'px');root.style.setProperty('--panel',values.opacity+'%');root.style.setProperty('--ov',values.overlayOpacity/100);
}
const quick=root.closest('.record-layout').querySelector('.selector'), jump={soundboard:1,window:3,voice:2};
quick?.addEventListener('click',e=>{const target=e.target.closest('button')?.dataset.feature;if(!target)return;if(target==='overlay'){closed=collapsed=false;overlay=true;render()}else changeTab(jump[target])});
function render(keep=false){for(const b of quick?.querySelectorAll('button')||[])b.setAttribute('aria-pressed',String(!closed&&!collapsed&&(overlay?b.dataset.feature==='overlay':jump[b.dataset.feature]===tab)));const prev=keep?root.querySelector('.panels')?.scrollTop||0:0;applyStyle();
if(closed){root.innerHTML=btn('restore','Open ZhanulVoice');return}
if(overlay){root.innerHTML=overlayBody();draw();return}
const bar='<div class="titlebar">'+tag('ZhanulVoice')+btn('overlay','Overlay')+btn('tab:4','Appearance')+btn('mute',muted?'Unmute Mic':'Mute Mic')+btn('language','English')+'<div class="window-btns">'+icon('min','−','Minimize preview')+icon('max','□','Maximize preview')+icon('close','×','Close preview')+'</div></div>';
if(collapsed){root.innerHTML=bar+btn('restore','Restore window');return}
root.innerHTML=bar+'<div class="mic-strip"><span>●</span> Demo output · Browser audio<div>'+btn('help','How to connect '+(help?'▲':'▼'),'flat')+btn('refresh','Refresh')+btn('configure','Configure')+'</div></div>'+(help?'<div class="help">Choose ZhanulMicro as your microphone in your game, Steam or Discord.</div>':'')+composer()+
'<div class="tabs" role="tablist">'+tabs.map((s,i)=>btn('tab:'+i,s,'','role="tab" id="'+prefix+'-tab-'+i+'" aria-controls="'+prefix+'-panel" aria-selected="'+(i===tab)+'" tabindex="'+(i===tab?0:-1)+'"')).join('')+'</div><div id="'+prefix+'-panel" role="tabpanel" aria-labelledby="'+prefix+'-tab-'+tab+'" class="panels">'+[chatTab,soundTab,voiceTab,windowTab,appearanceTab][tab]()+'</div>'+
'<div class="statusbar"><span class="led">●</span> xVibePocketTTS ready (CPU)<span class="ready-text">'+(players.size?'Playing':'Ready')+'</span><span class="meter">▥</span>'+btn('beat','▷ Beat')+btn('min','Tray')+btn('menu','Menu ⌄')+'</div>'+(menu?'<div class="popup">'+btn('overlay','Open Overlay')+btn('tab:4','Appearance')+btn('stop','Stop audio')+btn('close','Close')+'</div>':'');
root.querySelector('.panels').scrollTop=prev;draw()}

const picker=document.createElement('input');picker.type='file';picker.hidden=true;root.after(picker);
const dialog=document.createElement('dialog');dialog.className='z-dialog';root.after(dialog);
function message(title,body,desktop=false){
dialog.setAttribute('aria-label',title);
dialog.innerHTML='<form method="dialog"><strong>'+esc(title)+'</strong><p>'+esc(body)+'</p>'+(desktop?'<a href="'+esc(download.href)+'">Download ZhanulVoice for Windows ↓</a>':'')+'<button autofocus>Close</button></form>';dialog.showModal()}
function files(kind,i){fileKind=kind;slotForFile=i;picker.accept=kind==='wall'?'image/*':'audio/*';picker.value='';picker.click()}
function release(url){if(url?.startsWith('blob:'))URL.revokeObjectURL(url)}
picker.addEventListener('change',()=>{const f=picker.files[0];if(!f)return;
if(fileKind==='wall'){if(!f.type.startsWith('image/'))return;release(wall);wall=URL.createObjectURL(f)}
else if(fileKind==='beat'){halt(bed);release(beatURL);beatURL=URL.createObjectURL(f);beatName=f.name}
else{release(slots[slotForFile]?.url);slots[slotForFile]={url:URL.createObjectURL(f),name:f.name}}
render(true);say('Loaded · '+f.name)});
function pad(i){if(!slots[i])return;play(slots[i].url,'pad',slots[i].name);if(overlay&&checks.autoHide){overlay=false;render()}}
function beat(){play(beatURL||'media/demo-beat.wav','bed',beatName||'Demo beat')}
function changeTab(i){tab=i;overlay=menu=false;collapsed=closed=false;render()}
function restore(){closed=collapsed=overlay=false;render()}
function resizePreview(on){root.classList.toggle('maximized',on);document.documentElement.classList.toggle('z-max',on)}
root.addEventListener('submit',e=>{e.preventDefault();speak(draft,checks.autoBeat)});
root.addEventListener('input',e=>{const el=e.target;
if(el.matches('.composer input'))draft=el.value;
if(el.type==='color'){accent=el.value;applyStyle()}
const k=el.dataset.slider;if(!k)return;
values[k]=Number(el.value);el.style.setProperty('--pct',(values[k]-el.min)*100/(el.max-el.min)+'%');el.nextElementSibling.textContent=readout(k);
if(currentVoice){currentVoice.playbackRate=values.rate/100*2**((values.pitch+5)/12);currentVoice.preservesPitch=values.pitch===-5}
for(const a of players)level(a);applyStyle();
if(['temp','timbre'].includes(k))say('This synthesis setting applies to new speech in the Windows app.',true)
});
root.addEventListener('change',e=>{const el=e.target;
if(el.type==='color'){render(true);return}
if(el.dataset.check){checks[el.dataset.check]=el.checked;if(bed)bed.loop=checks.loop;displayAudio();return}
const k=el.dataset.choice;if(!k)return;selected[k]=el.value;applyStyle();
if(k==='source'&&stream)play('media/'+(selected.source==='Demo game'?'fanfare':'demo-beat')+'.wav','stream',selected.source);
if(['voice','model','device'].includes(k))say('Preview takes use Male Deep. Download the app to synthesize with this selection.',true);
});
root.addEventListener('click',e=>{const b=e.target.closest('[data-action]');if(!b)return;
const [a,arg]=b.dataset.action.split(':'),i=Number(arg);if(a!=='menu')menu=false;
switch(a){
 case 'tab':changeTab(i);root.querySelector('[aria-selected=true]')?.focus({preventScroll:true});break;
 case 'model':selected.model=models[i];render(true);root.querySelector('.model-picker summary')?.focus({preventScroll:true});say('The preview uses Male Deep. Download the app to synthesize with this model.',true);break;
 case 'overlay':overlay=true;render();break;
 case 'back':overlay=false;render();break;
 case 'mute':muted=!muted;displayAudio();render(true);break;
 case 'min':collapsed=!collapsed;resizePreview(false);render();break;
 case 'max':resizePreview(!root.classList.contains('maximized'));collapsed=false;render(true);break;
 case 'close':closed=true;resizePreview(false);stop();render();break;
 case 'restore':restore();break;
 case 'help':help=!help;render(true);break;
 case 'refresh':case 'scan':say(a==='scan'?'Demo game and Beat loop are available.':'Preview devices refreshed.');break;
 case 'rescan':say('Preview model available · xVibePocketTTS');break;
 case 'configure':message('Microphone configuration','This browser plays through your speakers. Configure ZhanulMicro and select real Windows audio devices in the desktop app.',true);break;
 case 'language':message('Language','This interactive preview uses the English interface. More interface languages are available in ZhanulVoice.',true);break;
 case 'clone':case 'folder':message(a==='clone'?'Voice Cloner':'Model folder',a==='clone'?'Create a voice from a reference clip in ZhanulVoice for Windows.':'Open the installed models folder in the Windows app.',true);break;
 case 'delete-clones':message('Delete All Clones','There are no cloned voices in this preview.');break;
 case 'stop':case 'silence':stop();say('Playback stopped.');break;
 case 'beat':beat();break;case 'with-beat':speak(draft,true);break;
 case 'test':speak('Got a mic?');break;case 'phrase':draft=phrases[i];root.querySelector('.composer input').value=draft;speak(draft);break;case 'history':draft=log[i];speak(draft);break;
 case 'add-phrase':dialog.setAttribute('aria-label','Add quick phrase');dialog.innerHTML='<form><strong>Add quick phrase</strong><input maxlength="240" required aria-label="New phrase" autofocus><button type="submit">Add</button><button type="button">Cancel</button></form>';dialog.querySelector('form').onsubmit=evt=>{evt.preventDefault();const p=dialog.querySelector('input').value.trim();if(p&&!phrases.includes(p))phrases.push(p);dialog.close();render(true)};dialog.querySelector('[type=button]').onclick=()=>dialog.close();dialog.showModal();break;
 case 'file':files('pad',i);break;case 'pad':pad(i);break;case 'clear':stop();release(slots[i]?.url);slots[i]=null;pinned.delete(i);render(true);break;
 case 'pin':if(pinned.has(i))pinned.delete(i);else pinned.add(i);render(true);break;
 case 'choose-beat':files('beat');break;case 'remove-beat':halt(bed);release(beatURL);beatName=beatURL='';displayAudio();render(true);break;case 'stop-beat':halt(bed);displayAudio();break;
 case 'start':play('media/'+(selected.source==='Demo game'?'fanfare':'demo-beat')+'.wav','stream',selected.source);break;
 case 'listen':speak('Got a mic?');break;case 'stop-window':halt(stream);displayAudio();break;
 case 'theme':theme=i;accent='';render(true);break;case 'default-accent':accent='';render(true);break;
 case 'wall':files('wall');break;case 'clear-wall':release(wall);wall='';render(true);break;
 case 'reset-fx':Object.assign(values,{rate:100,pitch:0,timbre:0,temp:50,gain:0});render(true);break;
 case 'reset-look':theme=6;accent='';release(wall);wall='';Object.assign(selected,{font:'Normal',radius:'Normal',fit:'Fill Window (Cover)'});for(const k of ['dim','blur','opacity','overlayOpacity'])values[k]=defaults[k];render(true);break;
 case 'menu':menu=!menu;render(true);break;
}
});
document.addEventListener('pointerdown',e=>{const el=root.querySelector('.model-picker[open]');if(el&&!el.contains(e.target))el.open=false});
root.addEventListener('contextmenu',e=>{const b=e.target.closest('[data-action^="phrase:"]');if(!b)return;e.preventDefault();phrases.splice(Number(b.dataset.action.split(':')[1]),1);render(true)});
root.addEventListener('keydown',e=>{if(e.key==='Escape'){const model=root.querySelector('.model-picker[open]');if(model){model.open=false;model.querySelector('summary').focus();return}if(overlay){overlay=false;render()}else if(menu){menu=false;render(true)}else resizePreview(false);return}
if(e.target.getAttribute('role')==='tab'&&['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();changeTab(e.key==='Home'?0:e.key==='End'?4:(tab+(e.key==='ArrowRight'?1:4))%5);root.querySelector('[aria-selected=true]').focus();return}
if(e.key===selected.key&&e.getModifierState(selected.hotkey==='Ctrl'?'Control':selected.hotkey)){e.preventDefault();stop();return}
if(e.target.matches('input,select,textarea'))return;
if(e.key==='\u0060'&&checks.overlayKey){e.preventDefault();overlay=!overlay;render()}
else if((overlay||tab===1)&&/^[1-9]$/.test(e.key))pad(Number(e.key)-1);else if(e.key==='0')stop()
});
document.addEventListener('zv-playback',e=>{if(e.detail!==root)stop()});
document.querySelector('#sample').addEventListener('play',stop);
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});window.addEventListener('pagehide',stop);
new ResizeObserver(draw).observe(root);render();
if(isWalkthrough)startWalkthrough();
function startWalkthrough(){
  const form=root.querySelector('.composer');
  const field=form.querySelector('input');
  const button=form.querySelector('[type=submit]');
  const phrase=demoPhrase;
  let index=0, timer, visible=false, finished=false;
  const listeners=new AbortController();
  const options={signal:listeners.signal,capture:true};
  const observer=new IntersectionObserver(([entry])=>{
    visible=entry.intersectionRatio>=0.65;
    schedule();
  },{threshold:[0,0.65]});
  function finish(){
    finished=true;
    clearTimeout(timer);
    observer.disconnect();
    listeners.abort();
    button.classList.remove('guided-press');
  }
  function takeOver(){
    if(index>0 && index<phrase.length && field.value===phrase.slice(0,index))field.value=draft;
    finish();
  }
  function schedule(){
    clearTimeout(timer);
    if(finished||!visible||document.hidden)return;
    timer=setTimeout(step,index===0?550:index===phrase.length?320:100);
  }
  function step(){
    if(document.hidden||!visible||finished)return;
    if(index<phrase.length){
      index=matchMedia('(prefers-reduced-motion: reduce)').matches?phrase.length:index+1;
      field.value=phrase.slice(0,index);
      if(index===phrase.length)button.classList.add('guided-press');
      schedule();
    }else{
      finish();
      button.click();
    }
  }
  for(const name of ['pointerdown','keydown','focusin','beforeinput','input','click'])root.addEventListener(name,takeOver,options);
  document.addEventListener('visibilitychange',schedule,options);
  document.addEventListener('zv-playback',event=>{if(event.detail!==root)takeOver()},options);
  document.querySelector('#sample').addEventListener('play',()=>{if(visible)takeOver()},options);
  observer.observe(form);
}
});
