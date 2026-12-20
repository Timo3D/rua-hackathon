import {DoubleTap,measure} from './gesture.mjs';

const el=id=>document.getElementById(id);
const video=el('webcam');
const device=el('webcamDevice');
const laptop=el('laptopFeed');
const startLaptop=el('startLaptop');
let controller;
fetch('/laptop-camera').then(r=>r.ok && r.json()).then(info=>{
  if(!info.available)return;
  startLaptop.hidden=el('laptopNote').hidden=false;
  el('startHand').textContent='Start browser webcam';
}).catch(()=>{});
const canvas=el('handOverlay');
const ctx=canvas.getContext('2d');
const tap=new DoubleTap();
const practiceResult=el('practiceResult');
let practiceCount=0;
const marks=new Map();
let stream, model, tick, generation=0, lastFrame=-1, noticeUntil=0;
let scene={}, available=false, updated=0;
const props={
  small_box:['Red box','#ff5542'],long_box:['Green box','#23d890'],
  tape_roll:['Tape roll','#efcc84'],t_piece:['T-piece','#eb63db']
};
const notice=(text,duration=0)=>{
  el('handStatus').textContent=text;
  noticeUntil=performance.now()+duration;
};
function resetPractice(){
  practiceCount=0;
  practiceResult.hidden=!el('practice').checked || !el('startHand').disabled;
  practiceResult.classList.remove('detected');
  practiceResult.textContent='Practice · Waiting for a double tap';
}
function showDetection(id){
  practiceCount++;
  practiceResult.classList.add('detected');
  practiceResult.textContent='✓ Double tap detected · '+props[id][0]+' · Practice #'+practiceCount;
}
async function refreshDevices(){
  if(!navigator.mediaDevices?.enumerateDevices)return;
  const devices=await navigator.mediaDevices.enumerateDevices().catch(()=>[]);
  const cameras=devices.filter(d=>d.kind==='videoinput' && d.deviceId && d.label);
  // The IPU6 driver exposes dozens of raw capture nodes for one sensor.
  const usable=cameras.filter(d=>!(/ipu6/i.test(d.label)));
  const selected=device.value;
  device.replaceChildren(new Option('Default camera',''),
    ...usable.map(d=>new Option(d.label,d.deviceId)));
  device.hidden=!usable.length;
  if(usable.some(d=>d.deviceId===selected))device.value=selected;
  else if(usable.length && usable.length<cameras.length)device.value=usable[0].deviceId;
}
function cameraError(error){
  const message={
    NotAllowedError:'Allow camera access for this site and try again.',
    NotFoundError:'No camera found. Connect a webcam and try again.',
    NotReadableError:startLaptop.hidden
      ? 'The browser could not start video. Close other camera apps or try a USB webcam.'
      : 'The browser could not start video. Click Start built-in camera for the Intel IPU6 sensor.',
    OverconstrainedError:'The selected camera is unavailable. Choose another camera.'
  }[error.name] || 'Video failed to start.';
  return message+' ('+error.name+' · '+error.message+')';
}
window.addEventListener('deskstate',({detail})=>{
  const old=scene[tap.id], next=detail.state[tap.id];
  if(old && (!next || old.x!==next.x || old.y!==next.y))tap.reset();
  scene=detail.state;
  available=!detail.busy && !detail.vision.busy && !detail.vision.paused;
  updated=performance.now();
});
const overhead=()=>el('viewAngle').value==='overhead';
function targets(){
  const radius=Math.min(canvas.width,canvas.height)*.125;
  return Object.entries(scene).map(([id,obj])=>{
    const [u,v]=marks.get(id)??[(260-obj.y)/520,(390-obj.x)/360];
    return {id,x:u*canvas.width,y:v*canvas.height,radius,
      eligible:obj.seconds!==null && obj.seconds>0 && !obj.phase};
  });
}
function draw(all,hand){
  ctx.clearRect(0,0,canvas.width,canvas.height);
  for(const t of all){
    const [label,color]=props[t.id];
    ctx.beginPath();
    ctx.arc(t.x,t.y,t.radius,0,2*Math.PI);
    ctx.fillStyle=color+'40';ctx.fill();
    ctx.lineWidth=t.id===tap.id?6:3;
    ctx.strokeStyle=t.id===tap.id?'white':color;
    ctx.stroke();
    ctx.font='bold '+Math.round(t.radius*.23)+'px system-ui';
    ctx.textAlign='center';
    const y=t.y+t.radius*.65;
    ctx.fillStyle='#122321de';
    ctx.fillRect(t.x-t.radius*.79,y-t.radius*.26,t.radius*1.58,t.radius*.35);
    ctx.fillStyle='white';ctx.fillText(label,t.x,y);
  }
  for(const p of hand?.points??[]){
    ctx.beginPath();ctx.arc(p.x,p.y,8,0,Math.PI*2);
    ctx.fillStyle=hand.valid?'#94ffd3':'#fff';ctx.fill();
    ctx.strokeStyle='#172e31';ctx.lineWidth=2;ctx.stroke();
  }
}
async function home(id) {
  const {x,y}=scene[id];
  try {
    const response=await fetch('/move',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({name:id,home:true,gesture:[x,y]})});
    const reply=await response.json();
    notice(reply.error||props[id][0]+' · Home requested',2400);
  } catch { notice('Home request failed. Check simulator status.',2400); }
}
function loop(){
  if(!stream)return;
  if(video.readyState>=2 && video.currentTime!==lastFrame){
    lastFrame=video.currentTime;
    processFrame(video);
  }
  if(stream)tick=requestAnimationFrame(loop);
}
function processFrame(source){
  const now=performance.now();
  const all=targets();
  const practice=el('practice').checked;
  const allowed=practice||(available&&now-updated<1000);
  let hand;
  try {
    const result=model.detectForVideo(source,now);
    hand=measure(result,canvas.width,canvas.height,overhead(),all);
  } catch {stop('Hand tracking stopped. Restart the webcam.');return;}
  draw(all,hand);
  if(!allowed||now<noticeUntil){
    tap.reset();
    if(now>=noticeUntil)notice('Waiting for a fresh, idle simulator view.');
  } else {
    const target=all.find(t=>t.id===(tap.id||hand?.id));
    if(!practice && target && !target.eligible){
      tap.reset();notice('Choose a displaced object with a running timer.');
    }else{
      const id=tap.update(hand,now,practice?showDetection:undefined);
      notice(practice && tap.phase==='Clear'?'Move your hand out of view to try again.':tap.message);
      if(!practice && id && all.some(t=>t.id===id&&t.eligible)){
        notice('Requesting Home…',2400);
        home(id);
      }
    }
  }
}
async function laptopPreview(session){
  notice('Opening the built-in camera through Linux…');
  controller=new AbortController();
  const response=await fetch('/laptop-camera',{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action:'preview'}),signal:controller.signal
  });
  if(!response.ok)throw Error(response.status===409
    ? 'Built-in camera already open. Stop it in the other tab first.'
    : 'Built-in camera failed to start. Close other camera apps and retry.');
  const reader=response.body.getReader();
  let chunk=new Uint8Array();
  // Each JPEG has a four-byte big-endian length. HTTP chunks can split either.
  async function read(size){
    const bytes=new Uint8Array(size);
    for(let pos=0;pos<size;){
      if(!chunk.length){
        const {value,done}=await reader.read();
        if(done)throw Error('Built-in camera disconnected. Try starting it again.');
        chunk=value;
      }
      const count=Math.min(chunk.length,size-pos);
      bytes.set(chunk.subarray(0,count),pos);
      pos+=count;
      chunk=chunk.subarray(count);
    }
    return bytes;
  }
  const paint=laptop.getContext('2d');
  // Drain the stream while decoding. Never queue old gestures behind inference.
  let latest;
  async function render(){
    try{
      if(latest){
        const image=latest;
        latest=null;
        const frame=await createImageBitmap(image);
        try{
          if(session!==generation)return;
          if(el('preview').hidden){
            canvas.width=laptop.width=frame.width;
            canvas.height=laptop.height=frame.height;
            el('preview').hidden=false;
          }
          paint.drawImage(frame,0,0);
        }finally{frame.close();}
        processFrame(laptop);
      }
      if(session===generation)tick=requestAnimationFrame(render);
    }catch(e){
      if(session===generation)stop('Built-in camera preview failed. '+e.message);
    }
  }
  tick=requestAnimationFrame(render);
  while(session===generation){
    const size=new DataView((await read(4)).buffer).getUint32(0);
    if(!size || size>4000000)throw Error('Invalid built-in camera frame.');
    latest=new Blob([await read(size)],{type:'image/jpeg'});
  }
}
function stop(text='Webcam off'){
  generation++;
  cancelAnimationFrame(tick);
  controller?.abort();controller=null;
  laptop.width=0;canvas.width=0;
  stream?.getTracks().forEach(track=>track.stop());
  video.srcObject=null;stream=null;lastFrame=-1;
  model?.close();model=null;
  tap.reset();marks.clear();
  el('practice').checked=true;
  el('preview').hidden=true;
  startLaptop.disabled=el('startHand').disabled=false;
  resetPractice();
  device.disabled=false;
  el('stopHand').hidden=true;
  notice(text);
}
async function start(builtIn){
  video.hidden=builtIn;
  laptop.hidden=!builtIn;
  const session=++generation;
  startLaptop.disabled=el('startHand').disabled=true;
  resetPractice();
  device.disabled=true;
  el('stopHand').hidden=false;
  notice('Loading local hand tracking…');
  try {
    const {HandLandmarker,FilesetResolver}=await import('/hand/vision_bundle.mjs');
    const files=await FilesetResolver.forVisionTasks('/hand/wasm');
    const tracker=await HandLandmarker.createFromOptions(files,{
      baseOptions:{modelAssetPath:'/hand/hand_landmarker.task',delegate:'CPU'},
      runningMode:'VIDEO',numHands:2,minHandDetectionConfidence:.65,
      minHandPresenceConfidence:.65,minTrackingConfidence:.6
    });
    if(session!==generation){tracker.close();return;}
    model=tracker;
    if(builtIn)return await laptopPreview(session);
    if(!navigator.mediaDevices?.getUserMedia){
      stop('Camera access requires a supported browser at http://127.0.0.1:8793.');
      return;
    }
    notice('Starting video… Allow camera access if prompted.');
    const camera=await navigator.mediaDevices.getUserMedia({
      video:{width:{ideal:960},height:{ideal:720},
        ...(device.value?{deviceId:{exact:device.value}}:{})},audio:false
    });
    if(session!==generation){camera.getTracks().forEach(t=>t.stop());return;}
    stream=camera;
    refreshDevices();
    video.srcObject=camera;
    camera.getVideoTracks()[0].onended=()=>{if(session===generation)stop('Webcam disconnected.')};
    await video.play();
    if(session!==generation)return;
    canvas.width=video.videoWidth;canvas.height=video.videoHeight;
    el('preview').hidden=false;
    loop();
  }catch(e){
    if(session===generation){
      if(!model)stop('Hand tracking unavailable. Run scripts/setup-hand.sh and reload. '+e.message);
      else stop(builtIn?e.message:cameraError(e));
      refreshDevices();
    }
  }
}
el('startHand').onclick=()=>start(false);
startLaptop.onclick=()=>start(true);
el('stopHand').onclick=()=>stop();
el('viewAngle').onchange=()=>{
  tap.reset();marks.clear();
  laptop.style.transform=video.style.transform=overhead()?'none':'scaleX(-1)';
};
el('practice').onchange=()=>{tap.reset();resetPractice()};
el('resetMarks').onclick=()=>{marks.clear();tap.reset()};
canvas.onclick=e=>{
  const id=el('markTarget').value;
  if(!id)return;
  const box=canvas.getBoundingClientRect();
  marks.set(id,[(e.clientX-box.left)/box.width,(e.clientY-box.top)/box.height]);
  el('markTarget').value='';
  tap.reset();
};
window.addEventListener('pagehide',()=>stop());
document.addEventListener('visibilitychange',()=>{if(document.hidden&&el('startHand').disabled)stop()});
el('handPanel').ontoggle=()=>{if(el('handPanel').open)refreshDevices();else stop()};
navigator.mediaDevices?.addEventListener('devicechange',refreshDevices);
