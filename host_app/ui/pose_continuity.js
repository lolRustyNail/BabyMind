/* Visual-only continuity for the COCO-17 illustration. No detections, alerts or
 * camera controls are changed. Grey/rest geometry is not an observation.
 * A held pose is explicitly non-live, and never survives the freshness limit. */
(function (global) {
  'use strict';
  const FRESH_MS = 520, MAX_AGE_MS = 1000, HOLD_MS = 650;
  const POINT_MEMORY_MS = 520, CONFIRM_WINDOW_MS = 620;
  const HARD = new Set(['outside', 'empty', 'blocked', 'shift', 'dark', 'flat', 'frozen',
    'ambiguous', 'changed', 'acquiring', 'paused', 'offline']);
  const TEMP = new Set(['unclear', 'unavailable', 'stale', 'network', 'jitter']);
  const sub = (a,b) => [a[0]-b[0], a[1]-b[1]];
  const add = (a,b) => [a[0]+b[0], a[1]+b[1]];
  const mul = (a,k) => [a[0]*k, a[1]*k];
  const mid = (a,b) => mul(add(a,b),.5);
  const len = p => Math.hypot(...p);
  const dist = (a,b) => len(sub(a,b));
  const unit = p => mul(p,1/(len(p)||1));
  const dot = (a,b) => a[0]*b[0]+a[1]*b[1];
  const point = p => Array.isArray(p) && p.length===2 &&
    p.every(v => Number.isFinite(v) && v>=0 && v<640) ? p.slice() : null;

  function torso(pts) { return {center:mid(pts[5],pts[6]), axis:sub(pts[5],pts[6]), span:dist(pts[5],pts[6])}; }
  function compatible(a,b) {
    const x=torso(a), y=torso(b);
    return dist(x.center,y.center)<=Math.max(45,.85*x.span) &&
      dot(unit(x.axis),unit(y.axis))>.15 &&
      y.span/x.span>=.53 && y.span/x.span<=1.9;
  }

  function createPoseContinuity() {
    let display=null, slots=[], lastTick, lastGood=-Infinity, lossAt=null;
    let reason='waiting', pending=null, lastDown=null, stableBack=false, pendingBack=null;

    function discard(why, resetTick=false) {
      display=null; slots=[]; lastGood=-Infinity; lossAt=null; pending=null;
      lastDown=null; stableBack=false; pendingBack=null; reason=why;
      if (resetTick) lastTick=undefined;
    }
    function read(now) {
      // Run even when network requests are hanging or reporting the same tick.
      if (display && now-lastGood>=FRESH_MS && lossAt===null) {
        lossAt=lastGood+FRESH_MS; reason='stale'; pending=null;
      }
      if (display && (now-lastGood>=MAX_AGE_MS || (lossAt!==null && now-lossAt>=HOLD_MS))) {
        const candidate=pending;
        discard(reason==='waiting'?'stale':reason);
        // A fresh first recovery sample can still be the first of a new pair.
        if (candidate && now-candidate.at<CONFIRM_WINDOW_MS) pending=candidate;
      }
      if (!display && pending && now-pending.at>=CONFIRM_WINDOW_MS) { pending=null; reason='stale'; }
      let mode=display ? (lossAt!==null ? 'holding' : display.partial ? 'partial' : 'live')
        : pending ? 'recovering' : 'unknown';
      const nextAt=display ? (lossAt===null ? lastGood+FRESH_MS
        : Math.min(lastGood+MAX_AGE_MS,lossAt+HOLD_MS)) : pending ? pending.at+CONFIRM_WINDOW_MS : null;
      return {mode,reason,display,nextAt};
    }
    function interrupt(why,now,hard=false) {
      if (hard) discard(why);
      else {
        if (lossAt===null && display) lossAt=now;
        reason=why;
        pending=null;
      }
      return read(now);
    }

    function skeleton(seenAt) {
      // The default rest coordinates below are illustration-only geometry, not
      // estimates of missing joints. After the small memory window they replace
      // unobserved distal segments, which remain grey until confirmed again.
      const p=slots.map(s => s?.value && seenAt-s.seen<=POINT_MEMORY_MS ? s.value.slice() : null);
      const {center,span}=torso(p);
      const side=unit(sub(p[5],p[6]));
      const hips=p[11] && p[12] ? mid(p[11],p[12]) : p[11] || p[12];
      const face=p[1] && p[2] ? mid(p[1],p[2]) : p[0] || p[1] || p[2];
      let down=hips && dist(hips,center)>span*.25 ? unit(sub(hips,center))
        : face && dist(face,center)>span*.2 ? unit(sub(center,face)) : lastDown;
      if (!down) {
        down=[-side[1],side[0]];
        if (down[1]<0) down=mul(down,-1);
      }
      lastDown=down;
      const faceVisible=!!(p[0] || (p[1] && p[2]));
      // Keep an unobserved head in a neutral orientation without painting a
      // front-facing expression based on a made-up landmark.
      p[0] ||= add(center,mul(down,-span*.78));
      const hipCenter=add(center,mul(down,span*1.08));
      for (let i=0;i<2;i++) {
        const outward=mul(side,i===0?1:-1);
        p[11+i] ||= add(hipCenter,mul(outward,span*.34));
      }
      for (let i=0;i<2;i++) {
        const outward=mul(side,i===0?1:-1);
        const elbowDir=unit(add(mul(outward,.65),down));
        p[7+i] ||= add(p[5+i],mul(elbowDir,span*.64));
        p[9+i] ||= add(p[7+i],mul(unit(add(mul(outward,.12),down)),span*.62));
        p[13+i] ||= add(p[11+i],mul(unit(add(mul(outward,.22),down)),span*.81));
        p[15+i] ||= add(p[13+i],mul(down,span*.77));
      }
      return {p,faceVisible};
    }

    function accept(pts,sample,seenAt,prior,globalMove) {
      const span=torso(pts).span;
      const observed=[], raw=[];
      let jitter=false;
      for (let i=0;i<17;i++) {
        const v=pts[i];
        let s=slots[i] || (slots[i]={value:null,seen:-Infinity,streak:0,candidate:null});
        let okay=!!v;
        // Big single-joint leaps must agree with the next fresh observation.
        // Accept a coherent two-frame torso move as a whole to avoid mixing
        // two bodies/coordinate frames during a confirmed reposition.
        if (v && s.value && seenAt-s.seen<POINT_MEMORY_MS && !globalMove && i!==5 && i!==6 &&
            dist(v,s.value)>Math.max(50,span*1.06)) {
          const confirmed=s.candidate && seenAt-s.candidate.at<=CONFIRM_WINDOW_MS &&
            dist(v,s.candidate.v)<=Math.max(24,span*.44);
          if (!confirmed) {
            s.candidate={v:v.slice(),at:seenAt}; okay=false; jitter=true;
          }
        }
        if (okay) {
          // Shrink small deviations continuously outside a quiet zone.
          // Use the elapsed camera time so delayed samples do not change gain.
          if (s.value && !globalMove && seenAt-s.seen<=POINT_MEMORY_MS) {
            const d=dist(v,s.value), dead=Math.max(2.4,span*.024);
            if (d>dead) {
              const dt=Math.max(16,Math.min(180,seenAt-s.seen));
              const speed=Math.min(1,(d-dead)/Math.max(12,span*.16));
              const alpha=1-Math.exp(-dt/(146-94*speed));
              const distance=d-dead*(1-speed);
              s.value=add(s.value,mul(sub(v,s.value),alpha*distance/d));
            }
          } else s.value=v.slice();
          s.seen=seenAt; s.candidate=null;
          const pair=prior?.points[i] &&
            dist(v,prior.points[i])<=Math.max(30,span*.70);
          s.streak=prior ? (pair?2:1) : Math.min(2,s.streak+1);
        } else {
          s.streak=0;
          if (!v) s.candidate=null;
        }
        observed[i]=okay && s.streak>=2;
        raw[i]=observed[i]?v.slice():null;
      }
      const requestedBack=sample.back===true;
      if (!display) {
        stableBack=!!prior && prior.back===requestedBack && requestedBack;
        pendingBack=requestedBack!==stableBack ? requestedBack : null;
      } else if (requestedBack!==stableBack) {
        if (pendingBack===requestedBack) { stableBack=requestedBack; pendingBack=null; }
        else pendingBack=requestedBack;
      } else pendingBack=null;

      const geometry=skeleton(seenAt);
      const count=pts.filter(Boolean).length;
      const confirmed=observed.filter(Boolean).length;
      display={status:'ok', tick:sample.tick, demo:!!sample.demo, retained:!!sample.retained,
        back:stableBack, recordedBack:requestedBack, points:geometry.p,
        faceVisible:geometry.faceVisible, observed, raw, count, confirmed,
        partial:confirmed!==17 || jitter || pendingBack!==null, jitter:jitter || pendingBack!==null};
      lastGood=seenAt; lossAt=null; reason='ok'; pending=null;
    }

    function push(sample,now,latency=0) {
      const why=sample?.status;
      if (why==='busy') return read(now);
      if (why!=='ok') return interrupt(why || 'unavailable',now,HARD.has(why)||!TEMP.has(why));
      const pts=Array.isArray(sample.points) && sample.points.length===17 ? sample.points.map(point):null;
      const age=sample.age,tick=sample.tick;
      if (!pts || !pts[5] || !pts[6] || dist(pts[5],pts[6])<35 ||
          ![0,1,2,11,12].some(i=>pts[i]) ||
          !Number.isFinite(tick) || !Number.isFinite(age) || age<0 ||
          !Number.isFinite(latency) || age*1000+Math.max(0,latency)>=MAX_AGE_MS)
        return interrupt('unclear',now);
      if (lastTick===tick) return read(now);
      if (lastTick!==undefined && tick<lastTick) discard('changed',true);
      lastTick=tick;
      const seenAt=now-age*1000-Math.max(0,latency);
      // Do not resurrect an expired or invalid pose when a response arrives.
      read(now);
      // Fresh packet IDs do not guarantee timely camera data. A late
      // observation cannot move the mesh backwards or confirm a new body.
      if (now-seenAt>=FRESH_MS || seenAt<=lastGood || (pending && seenAt<=pending.seenAt))
        return read(now);
      let moved=!!display && !compatible(display.points,pts);
      if (!display || lossAt!==null || moved) {
        if (moved && lossAt===null) {lossAt=now;reason='jitter';}
        const previous=pending;
        const match=previous && now-previous.at<=CONFIRM_WINDOW_MS &&
          seenAt-previous.seenAt<=CONFIRM_WINDOW_MS &&
          compatible(previous.points,pts);
        if (!match) {
          pending={points:pts,back:sample.back===true,at:now,seenAt};
          if (!display && reason==='waiting') reason='acquiring';
          return read(now);
        }
        accept(pts,sample,seenAt,previous,moved);
      } else accept(pts,sample,seenAt,null,false);
      return read(now);
    }

    return {push,read,interrupt,reset(why='waiting'){discard(why,true);}};
  }
  if (typeof module==='object' && module.exports) module.exports={createPoseContinuity};
  if (global?.BM) global.BM.createPoseContinuity=createPoseContinuity;
})(typeof window==='undefined'?null:window);
