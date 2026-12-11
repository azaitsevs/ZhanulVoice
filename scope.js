'use strict';
(() => {
  const scope = document.querySelector('#scope');
  const audio = document.querySelector('#sample');
  const canvas = scope.getContext('2d');
  const cache = document.createElement('canvas');
  const pen = cache.getContext('2d');
  const take = document.querySelector('#take');
  let recording, spectrum, pcm;
  function selectTake(){
    recording = voicePrints[take.value];
    spectrum = Uint8Array.from(atob(recording.spectrum), c => c.charCodeAt(0));
    pcm = Int8Array.from(atob(recording.pcm), c => c.charCodeAt(0));
    document.querySelector('#duration-label').textContent=recording.duration.toFixed(2)+' SEC';
  }
  selectTake();
  take.addEventListener('change',()=>{
    audio.pause();
    audio.src='media/'+take.value+'.wav';
    selectTake();
    rebuild();
    document.querySelector('#sample-play').click();
  });
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let yaw = -.48, pitch = .52, mode = 'spectrum', drag, w, h, frame = 0, projection;
  const amplitude = (t,b) => spectrum[t*recording.bands+b]/255;
  const times = Array.from({length:91},(_,i)=>Math.round(i*(recording.frames-1)/90));
  const bands = Array.from({length:33},(_,i)=>Math.round(i*(recording.bands-1)/32));
  function projector() {
    const ca=Math.cos(yaw), sa=Math.sin(yaw), cb=Math.cos(pitch), sb=Math.sin(pitch);
    function rotate(x,y,z) {
      const side=x*ca+z*sa, depth=-x*sa+z*ca;
      return [side, -y*cb+depth*sb, y*sb+depth*cb];
    }
    const corners=[];
    for(const x of [-1.6,1.6]) for(const y of [0,.82]) for(const z of [-.65,.65]) corners.push(rotate(x,y,z));
    const xs=corners.map(p=>p[0]),ys=corners.map(p=>p[1]);
    const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);
    const scale=Math.min(w*.98/(xmax-xmin),h*.99/(ymax-ymin));
    return (t,b,a)=>{
      const [x,y,z]=rotate(3.2*(t-.5),a*.82,1.3*(b-.5));
      return [w/2+(x-(xmin+xmax)/2)*scale,h/2+(y-(ymin+ymax)/2)*scale,z];
    };
  }
  function terrain() {
    projection=projector();
    const grid=bands.map(b=>times.map(t=>projection(t/(recording.frames-1),b/(recording.bands-1),amplitude(t,b))));
    const faces=[];
    for(let b=0;b<bands.length-1;b++) for(let t=0;t<times.length-1;t++){
      const p=grid[b][t], q=grid[b][t+1], r=grid[b+1][t+1], s=grid[b+1][t];
      faces.push({p,q,r,s,depth:p[2]+q[2]+r[2]+s[2],height:amplitude(times[t],bands[b]),band:b/32});
    }
    faces.sort((a,b)=>a.depth-b.depth);
    pen.lineWidth=Math.max(.78,w/960);pen.lineJoin='round';
    for(const {p,q,r,s,height,band} of faces){
      pen.beginPath();pen.moveTo(p[0],p[1]);pen.lineTo(q[0],q[1]);pen.lineTo(r[0],r[1]);pen.lineTo(s[0],s[1]);pen.closePath();
      pen.fillStyle='hsl('+Math.round(244+32*height)+' 40% '+Math.round(21+23*height)+'%)';pen.fill();
      pen.strokeStyle='hsla(252,63%,80%,.34)';pen.stroke();
      pen.beginPath();pen.moveTo(p[0],p[1]);pen.lineTo(q[0],q[1]);
      pen.strokeStyle='rgb('+Math.round(255-53*band)+','+Math.round(154+46*band+35*height)+','+Math.round(92+148*band)+')';pen.stroke();
    }
  }
  function traceEnvelope(index,color) {
    const bins=recording.env, mid=h*.34;
    pen.beginPath();
    for(let i=0;i<bins.length;i++){
      const x=w*(.025+.95*i/(bins.length-1)), y=mid-bins[i][index]*h*.44;
      if(!i)pen.moveTo(x,y);else pen.lineTo(x,y);
    }
    for(let i=bins.length-1;i>=0;i--){
      const bottom=index===2?-bins[i][2]:bins[i][0];
      pen.lineTo(w*(.025+.95*i/(bins.length-1)),mid-bottom*h*.44);
    }
    pen.closePath();pen.fillStyle=color;pen.fill();
  }
  function wave(){
    pen.strokeStyle='#b9a9dc45';pen.lineWidth=1;
    for(let i=0;i<=8;i++){const x=w*(.025+.95*i/8);pen.beginPath();pen.moveTo(x,h*.1);pen.lineTo(x,h*.62);pen.stroke()}
    traceEnvelope(1,'#ffb48c');traceEnvelope(2,'#ac78ce');
    pen.fillStyle='#cec9e4';pen.font='11px Consolas, monospace';pen.fillText('PEAK / RMS',w*.025,14);
    pen.fillText('20 ms  /  DETAIL',w*.025,h*.72);
  }
  function rebuild() {
    const rect=scope.getBoundingClientRect();w=Math.max(1,rect.width);h=Math.max(1,rect.height);
    const dpr=Math.min(devicePixelRatio||1,2), pw=Math.round(w*dpr),ph=Math.round(h*dpr);
    if(scope.width!==pw || scope.height!==ph){scope.width=cache.width=pw;scope.height=cache.height=ph}
    pen.setTransform(dpr,0,0,dpr,0,0);canvas.setTransform(dpr,0,0,dpr,0,0);
    pen.clearRect(0,0,w,h);
    if(mode==='spectrum')terrain();else wave();
    paint();
  }
  function paint() {
    if(!w || (mode==='spectrum' && !projection))return;
    const t=Math.min(audio.currentTime,recording.duration),live=t>0 && !audio.ended;
    document.querySelector('#clock').textContent=t.toFixed(2)+' / '+recording.duration.toFixed(2)+' s';
    canvas.clearRect(0,0,w,h);canvas.drawImage(cache,0,0,w,h);
    if(mode==='wave'){
      const at=live?t/recording.duration:.44;
      const x=w*(.025+.95*at);
      canvas.fillStyle='#fff4c53b';canvas.fillRect(x-2,h*.11,4,h*.48);
      const n=Math.round(recording.sampleRate*.02),offset=Math.max(0,Math.min(pcm.length-n,Math.round(at*pcm.length)-Math.floor(n/2)));
      canvas.beginPath();
      for(let i=0;i<n;i++){const px=w*(.025+.95*i/(n-1)),py=h*(.84-.18*pcm[offset+i]/127);if(i===0)canvas.moveTo(px,py);else canvas.lineTo(px,py)}
      canvas.strokeStyle='#a8ded6';canvas.lineWidth=1.5;canvas.stroke();
    }else if(live){
      const frac=t/recording.duration, ti=Math.min(recording.frames-1,Math.round(frac*(recording.frames-1)));
      canvas.beginPath();bands.forEach((b,i)=>{const [x,y]=projection(frac,b/(recording.bands-1),amplitude(ti,b));if(!i)canvas.moveTo(x,y);else canvas.lineTo(x,y)});
      canvas.strokeStyle='#fff7ca';canvas.lineWidth=2;canvas.stroke();
    }
  }
  function playback(){cancelAnimationFrame(frame);paint();if(!audio.paused&&!audio.ended)frame=requestAnimationFrame(playback)}
  ['play','pause','ended','seeked'].forEach(e=>audio.addEventListener(e,playback));
  let drawRequest=0;
  function refresh(){if(!drawRequest)drawRequest=requestAnimationFrame(()=>{drawRequest=0;rebuild()})}
  // Scale by viewport travel, then ease towards the requested angle without momentum.
  let aimYaw=yaw, aimPitch=pitch, followFrame=0, previousTime=0, userMoved=false;
  function follow(now){
    const dt=previousTime?Math.min(50,now-previousTime):16;
    previousTime=now;
    const blend=reduced.matches?1:1-Math.exp(-dt/86);
    yaw+=(aimYaw-yaw)*blend;pitch+=(aimPitch-pitch)*blend;
    const settled=Math.abs(aimYaw-yaw)+Math.abs(aimPitch-pitch)<.0008;
    if(settled){yaw=aimYaw;pitch=aimPitch}
    rebuild();
    followFrame=settled?0:requestAnimationFrame(follow);
  }
  function steer(dx,dy){
    if(!userMoved){aimYaw=yaw;aimPitch=pitch;userMoved=true}
    aimYaw+=dx;aimPitch+=dy;
    if(!followFrame){previousTime=0;followFrame=requestAnimationFrame(follow)}
  }
  scope.addEventListener('pointerdown',e=>{
    if(mode!=='spectrum'||e.button!==0||drag)return;
    steer(0,0);drag={id:e.pointerId,x:e.clientX,y:e.clientY};scope.setPointerCapture(e.pointerId);
  });
  scope.addEventListener('pointermove',e=>{
    if(drag?.id!==e.pointerId)return;
    steer((e.clientX-drag.x)*Math.PI*2/Math.max(1450,w*2.35),(e.clientY-drag.y)*Math.PI*2/Math.max(1750,h*4.5));
    drag.x=e.clientX;drag.y=e.clientY;
  });
  scope.addEventListener('lostpointercapture',()=>drag=null);
  function reset(){
    userMoved=true;cancelAnimationFrame(followFrame);followFrame=0;
    aimYaw=yaw=-.48;aimPitch=pitch=.52;refresh();
  }
  const resetButton=document.querySelector('#reset-view');resetButton.addEventListener('click',reset);
  scope.addEventListener('keydown',e=>{if(mode!=='spectrum')return;const steps={ArrowLeft:[-.14,0],ArrowRight:[.14,0],ArrowUp:[0,-.14],ArrowDown:[0,.14]};
    if(e.key==='Home'){e.preventDefault();reset()}else if(steps[e.key]){e.preventDefault();steer(steps[e.key][0]*.5,steps[e.key][1]*.5)}});
  document.querySelectorAll('[data-view]').forEach(btn=>btn.addEventListener('click',()=>{
    mode=btn.dataset.view;scope.dataset.mode=mode;scope.tabIndex=mode==='spectrum'?0:-1;
    document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',String(b===btn)));
    scope.setAttribute('aria-label',mode==='spectrum'?'Rotate the voice surface with arrow keys. Home resets the view.':'Waveform and a magnified twenty-millisecond segment of the voice');
    document.querySelector('#gesture-hint').textContent=mode==='spectrum'?'Drag to orbit · Arrow keys':'Amplitude over time';
    document.querySelector('.instrument figcaption span').textContent=mode==='spectrum'?'100 Hz — 5.8 kHz':'MONO · 24 kHz';
    resetButton.hidden=mode!=='spectrum';rebuild();
  }));
  new ResizeObserver(refresh).observe(scope);
  if(!reduced.matches && 'IntersectionObserver' in window){
    const observer=new IntersectionObserver(entries=>{
      if(!entries[0].isIntersecting)return;observer.disconnect();
      const start=performance.now(), initial=yaw;
      function settle(now){if(userMoved||drag||document.activeElement===scope||mode!=='spectrum'||reduced.matches)return;const p=Math.min(1,(now-start)/650);yaw=initial-.17*(1-p)**3;refresh();if(p<1)requestAnimationFrame(settle)}
      requestAnimationFrame(settle);
    });observer.observe(scope);
  }
})();
