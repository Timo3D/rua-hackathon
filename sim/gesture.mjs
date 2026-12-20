// MediaPipe landmark indices. Work in hand-relative units for either hand.
const distance = (a, b) => Math.hypot(a.x-b.x, a.y-b.y, a.z-b.z);
function straight(hand, start, end) {
  let length = 0;
  for (let i=start; i<end; i++) length += distance(hand[i], hand[i+1]);
  return distance(hand[start], hand[end]) / length;
}

export function correctPose(hand) {
  if (hand?.length !== 21) return false;
  const palm = distance(hand[0], hand[9]);
  const extended = i => straight(hand, i, i+3) > .88 &&
    distance(hand[0], hand[i+3]) > distance(hand[0], hand[i+1]);
  return palm > 0 && extended(5) && extended(9) && extended(17) &&
    (straight(hand, 13, 16) < .80 || distance(hand[0],hand[16]) < distance(hand[0],hand[13])) &&
    straight(hand, 1, 4) > .87 && distance(hand[4], hand[5]) > .55*palm &&
    distance(hand[4],hand[17]) > 1.05*palm;
}

// Each target is a circle in preview pixels. Both tips must agree. Reject
// ambiguous overlaps rather than picking the nearest object by default.
export function hit(points, targets) {
  const hits = targets.filter(t => points.every(p => Math.hypot(p.x-t.x, p.y-t.y) <= t.radius));
  return hits.length === 1 ? hits[0].id : null;
}

export function measure(result, width, height, overhead, targets) {
  if (!result.landmarks.length) return null;
  if (result.landmarks.length !== 1) return {valid:false};
  const hand = result.landmarks[0];
  const pixel = i => ({
    x: (overhead ? hand[i].x : 1-hand[i].x) * width,
    y: hand[i].y * height, z: hand[i].z * width,
  });
  const points = [pixel(8),pixel(12)];
  const palm = distance(pixel(0),pixel(9));
  const valid = palm > .08*height && correctPose(result.worldLandmarks[0]);
  return {points, valid, id:hit(points,targets), palm,
    // Overhead depth is relative to the wrist. A tap flexes the two
    // straight fingers down at the knuckles, away from the lens.
    tips:points.map(p => overhead ? p.z : p.y)};
}

export class DoubleTap {
  constructor() { this.reset(); }
  reset() {
    this.single = this.id = this.first = this.clearSince = this.last = null;
    this.phase = 'Aim';
    this.message = 'Show the hand sign over one target.';
  }
  begin(hand,now) {
    this.id=hand.id;
    this.start=now;
    this.base=hand.tips;
    this.scale=hand.palm;
    this.phase='Set';
    this.message='Hold both fingertips steady.';
  }
  update(hand,now,onDetected) {
    // Lost frames or a hidden tab cannot demonstrate a clear camera.
    if (this.last !== null && now-this.last > 250) this.reset();
    this.last=now;
    if (this.phase==='Clear') {
      if (now-this.start > 3500) {this.reset();return;}
      if (hand) {this.clearSince=null;return;}
      this.clearSince ??= now;
      if (now-this.clearSince >= 600) {
        const id=this.id;
        this.reset();
        return id;
      }
      return;
    }
    if (!hand?.valid || !hand.id) {
      this.reset();
      if (hand?.valid) this.message='Move both fingertips inside one target.';
      return;
    }
    if (this.id !== hand.id || (this.first !== null && now-this.first > 500 && this.phase!=='Release')) {
      this.reset();
      this.begin(hand,now);
      return;
    }
    const delta=hand.tips.map((v,i)=>(v-this.base[i])/this.scale);
    const down=delta.every(x=>x>=.17);
    const up=delta.every(x=>x<=.075);
    if (this.phase==='Set') {
      if (delta.some(x=>Math.abs(x)>.08)) this.begin(hand,now);
      else if (now-this.start>=120) {
        this.phase='Ready';
        this.message='Ready · tap twice with both fingers.';
      }
      return;
    }
    // A pair of separate finger strikes must not add up to one tap.
    if (delta.some(x=>x>=.17) && !down) this.single ??= now;
    if (this.single!==null && now-this.single>75) {this.reset();return;}
    if (up || down) this.single=null;
    if (Math.abs(delta[0]-delta[1])>.17) {this.reset();return;}
    if (this.phase==='Ready' && down) {
      this.first=now;
      this.phase='Lift';
      this.message='One tap · lift and tap again.';
    } else if (this.phase==='Lift' && up) {
      this.phase='Second';
    } else if (this.phase==='Second' && down) {
      if (now-this.first<120) {this.reset();return;}
      this.phase='Release';
      this.start=now;
      this.message='Two taps · lift both fingers.';
    } else if (this.phase==='Release') {
      if (now-this.start>400) {this.reset();return;}
      if (up) {
        this.phase='Clear';
        this.start=now;
        this.message='Remove your hand from view to request Home.';
        // Recognition is complete. Home still requires a clear view.
        onDetected?.(this.id);
      }
    }
  }
}
