import {test} from 'node:test';
import assert from 'node:assert/strict';
import {DoubleTap,correctPose,hit,measure} from './gesture.mjs';

const point = (x,y,z=0)=>({x,y,z});
function hand(){
  const finger=x=>[1,1.3,1.6,1.9].map(y=>point(x,y));
  return [point(0,0),point(-.3,.3),point(-.5,.4),point(-.75,.5),point(-1,.6),
    ...finger(-.25),...finger(0),point(.25,1),point(.25,1.3),point(.25,1.1),point(.25,.8),...finger(.5)];
}
test('thumb, index, middle and little extended, ring folded',()=>{
  const h=hand();
  assert.ok(correctPose(h));
  for(const i of [4,8,12,20]){
    const wrong=hand();
    wrong[i]=point(0,.7);
    assert.ok(!correctPose(wrong));
  }
  h[15]=point(.25,1.6);
  h[16]=point(.25,1.9);
  assert.ok(!correctPose(h));
});

test('two tips must match an unambiguous single target',()=>{
  const a={id:'red',x:0,y:0,radius:20};
  const b={id:'green',x:20,y:0,radius:20};
  assert.equal(hit([point(-10,0),point(-5,0)],[a,b]),'red');
  assert.equal(hit([point(-5,0),point(25,0)],[a,b]),null);
  assert.equal(hit([point(5,0),point(10,0)],[a,b]),null);
});

const red=(i=0,m=i)=>({id:'red',tips:[i,m],palm:100,valid:true});
const presses=[[0,red()],[150,red()],[220,red(23)],[320,red()],[460,red(23)],[540,red()]];
const clear=[[650,null],[850,null],[1050,null],[1250,null],[1450,null]];
const run=events=>{
  const tap=new DoubleTap();
  return events.map(([t,h])=>tap.update(h,t)).filter(Boolean);
};
test('practice detects once at the second release, before hand withdrawal',()=>{
  const tap=new DoubleTap();
  const detections=[];
  const step=([t,h])=>tap.update(h,t,id=>detections.push(id));
  presses.slice(0,-1).forEach(step);
  assert.deepEqual(detections,[]);
  assert.equal(step(presses.at(-1)),undefined);
  assert.deepEqual(detections,['red']);
  step([600,red()]);
  clear.forEach(step);
  assert.deepEqual(detections,['red']);
});
test('one request only after two releases and a clear view',()=>{
  assert.deepEqual(run([...presses,...clear]),['red']);
  assert.deepEqual(run([...presses,...clear.slice(0,3)]),[]);
  assert.deepEqual(run([...presses,[650,null],[1000,null],...clear.slice(3)]),[]);
  assert.deepEqual(run([...presses,...clear.map(([t])=>[t,{valid:false}])]),[]);
});
test('reject wrong finger, wrong pose, changed target, slow and held taps',()=>{
  for(const wrong of [red(23,0),red(0,23),{...red(23),id:'green'},{...red(23),valid:false},red()]){
    assert.deepEqual(run([...presses.slice(0,4),[460,wrong],[540,red()],...clear]),[]);
  }
  assert.deepEqual(run([...presses.slice(0,3),[320,red(23)],...presses.slice(4),...clear]),[]);
  assert.deepEqual(run([...presses.slice(0,4),[500,red()],[700,red()],[800,red(23)],[900,red()],[1000,null],[1200,null],[1400,null],[1600,null]]),[]);
});
test('overhead detects a depth stroke, front view detects downward motion',()=>{
  for(const overhead of [true,false]){
    const frames=presses.map(([t,h])=>{
      const lm=hand().map(p=>point(.5+p.x*.15,.65-p.y*.15));
      for(const i of [8,12]){
        lm[i][overhead?'z':'y']+=h.tips[0]*.0015;
      }
      const input={landmarks:[lm],worldLandmarks:[hand()]};
      return [t,measure(input,640,640,overhead,[{id:'red',x:320,y:240,radius:65}])];
    });
    assert.deepEqual(run([...frames,...clear]),['red']);
  }
});
