'use strict';
const audio = document.querySelector('#sample');
const samplePlay = document.querySelector('#sample-play');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
reducedMotion.addEventListener('change',()=>{if(reducedMotion.matches)document.getAnimations().forEach(animation=>animation.cancel())});
function motion(target, keyframes, ms=260) {
  if (!reducedMotion.matches && target.animate) target.animate(keyframes,{duration:ms,easing:'cubic-bezier(.2,.8,.2,1)'});
}
function label(button, text) {
  button.title=text;
  button.setAttribute('aria-label',text);
}
async function toggle(media, status) {
  if (!media.paused) { media.pause(); return; }
  try { await media.play(); status.textContent=''; }
  catch { status.textContent='Playback is unavailable in this browser.'; }
}
samplePlay.addEventListener('click',()=>toggle(audio,document.querySelector('#sound-status')));
function sampleState(){
  const playing=!audio.paused;
  document.querySelector('#play-icon').textContent=playing?'Ⅱ':'▶';
  document.querySelector('#play-label').textContent=playing?'Pause':audio.ended?'Play again':'Hear the line';
  label(samplePlay,playing?'Pause voice sample':'Play voice sample');
  document.querySelector('.console').classList.toggle('speaking',playing);
}
['play','pause','ended'].forEach(e=>audio.addEventListener(e,sampleState));
if('IntersectionObserver' in window){
  const reveal=new IntersectionObserver(entries=>entries.forEach(entry=>{
    if(!entry.isIntersecting)return;
    motion(entry.target,[{opacity:.45,transform:'translateY(12px)'},{opacity:1,transform:'none'}],440);
    const heading=entry.target.closest('.sec-head');
    if(heading){
      heading.classList.add('traced');
    }
    reveal.unobserve(entry.target);
  }),{threshold:.35});
  document.querySelectorAll('.sec-head h2, .setup li').forEach(el=>reveal.observe(el));
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)audio.pause()});
