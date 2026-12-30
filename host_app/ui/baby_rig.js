/* Local, fixed-length pose rig. All kinematics and contacts are solved in the
 * torso frame. Z is an illustration aid only, never a camera measurement. */
(function (BM) {
  'use strict';
  const rad=Math.PI/180, clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
  const add=(a,b)=>[a[0]+b[0],a[1]+b[1],a[2]+b[2]];
  const sub=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]];
  const mul=(a,k)=>[a[0]*k,a[1]*k,a[2]*k];
  const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const unit=a=>mul(a,1/(Math.sqrt(dot(a,a))||1));
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const mid=(a,b)=>[(a[0]+b[0])*.5,(a[1]+b[1])*.5,0];
  const Z=[0,0,1],Y=[0,1,0];
  const angle=(a,b)=>Math.acos(clamp(dot(a,b),-1,1));
  const sq=x=>x*x;
  // Artistic joint stops for this padded avatar, in degrees. A camera
  // observation supplies positions only, never an anatomical angle.
  const arm={start:[49,-34,11],upper:54,lower:47,end:25,
    swing:[-19,157],lift:[-8,84],twist:[-80,78],flex:[8,132]};
  const leg={start:[32,51,9],upper:51,lower:45,end:29,
    swing:[-10,48],lift:[4,117],twist:[-22,60],flex:[7,124]};
  const limit=(v,[lo,hi])=>clamp(v,lo*rad,hi*rad);
  function direction(side,swing,lift) {
    const c=Math.cos(lift);
    return [side*Math.sin(swing)*c,Math.cos(swing)*c,Math.sin(lift)];
  }
  function rotate(frame,p) {
    return add(add(mul(frame[0],p[0]),mul(frame[1],p[1])),mul(frame[2],p[2]));
  }
  function goals(p,observed,frame,side,i,isArm) {
    const def=isArm?arm:leg, k=(isArm?5:11)+i;
    const known=j=>!!p[j] && (!observed || !!observed[j]);
    const upper=known(k) && known(k+2), lower=upper && known(k+4);
    const root=def.start.slice();
    root[0]*=side;
    const span=Math.max(42,Math.hypot(p[5][0]-p[6][0],p[5][1]-p[6][1]));
    function segment(index,fallback) {
      if (!p[index] || !p[index+2]) return fallback;
      const v=[p[index+2][0]-p[index][0],p[index+2][1]-p[index][1],0];
      const l=Math.sqrt(dot(v,v));
      if (l<4) return fallback;
      return [Math.atan2(side*dot(v,frame[0]),dot(v,frame[1])),clamp(l/(span*.57),.43,1)];
    }
    const [s0,m0]=segment(k,[isArm ? .56 : .26,1]);
    const [s1,m1]=segment(k+2,[isArm?-.18:0,1]);
    const u=direction(side,s0,0), v=direction(side,s1,0);
    const joint=add(root,mul(u,def.upper*m0));
    const tip=add(joint,mul(v,def.lower*m1));
    const fold=clamp((1-u[1])*.68+(1-m0)*.8,0,1);
    const inward=clamp((64-Math.abs(tip[0]))/52,0,1);
    const lift=isArm?clamp((.55-u[0]*side)*.6+inward*.55+.22+(1-m0)*.5,.09,.99)
      :clamp(.31+fold*.68,.26,.99);
    joint[2]=root[2]+lift*def.upper;
    tip[2]=isArm?clamp(18+inward*65+Math.max(0,-tip[1]-38)*.65,17,115)
      :clamp(14+fold*18+(1-m1)*20,10,44);
    let swing=s0, pitch=Math.asin(lift);
    if (!isArm) {
      swing=Math.asin(clamp(u[0]*side*m0,-.18,.74));
      pitch=Math.acos(clamp(u[1]*m0/Math.cos(swing),-.45,.97));
      joint[1]=Math.max(joint[1],root[1]-22);
      tip[1]=Math.max(tip[1],root[1]+25);
      tip[2]=Math.min(joint[2],tip[2]+fold*14);
    }
    // Seed the hinge from the desired distal segment in the parent frame.
    // An almost straight limb gives little information about axial rotation.
    const parent=upperFrame(side,isArm,limit(swing,def.swing),limit(pitch,def.lift));
    const distal=unit(sub(tip,joint)), sign=isArm?1:-1;
    const f=sign*dot(distal,parent.front), r=sign*dot(distal,parent.out);
    const twist=Math.hypot(f,r)<.18?0:Math.atan2(r,f);
    const seed=[swing,pitch,twist,angle(parent.a,distal)];
    return {root,joint,tip,upper,lower,def,isArm,side,seed};
  }

  // Local front and outward directions rotate with the shoulder or hip.
  // No camera-relative cross product or arbitrary fallback at a vertical limb.
  function upperFrame(side,isArm,swing,pitch) {
    const s=Math.sin(swing), c=Math.cos(swing), u=Math.sin(pitch), v=Math.cos(pitch);
    if(isArm)return {a:[side*s*v,c*v,u],front:[-side*s*u,-c*u,v],out:[side*c,-s,0]};
    return {a:[side*s,c*v,c*u],front:[0,-u,v],out:[side*c,-s*v,-s*u]};
  }

  // q = shoulder/hip swing, lift, axial rotation, elbow/knee flexion.
  // Solve all four together, including during contact projection and tweening.
  function forward(g,q) {
    const {root,def,side,isArm}=g;
    q[0]=limit(q[0],def.swing);
    q[1]=limit(q[1],def.lift);
    q[2]=limit(q[2],def.twist);
    q[3]=limit(q[3],def.flex);
    const {a,front,out}=upperFrame(side,isArm,q[0],q[1]);
    const anterior=add(mul(front,Math.cos(q[2])),mul(out,Math.sin(q[2])));
    // Elbows fold toward the local front, knees away from it. The entire
    // chain shares one transverse axis so the hinge cannot bend sideways.
    const phi=isArm?q[3]:-q[3];
    const b=add(mul(a,Math.cos(phi)),mul(anterior,Math.sin(phi)));
    const bend=add(root,mul(a,def.upper)),tip=add(bend,mul(b,def.lower));
    const lateral=cross(a,anterior);
    // A small wrist curl / boot centre offset in the lower bone's frame.
    const curl=(isArm?5:15)*rad;
    const endDir=add(mul(b,Math.cos(curl)),mul(cross(lateral,b),Math.sin(curl)));
    const end=add(tip,mul(endDir,def.end));
    return {origin:root,bend,tip,end,a,b,lateral,endDir,q,arm:isArm,s:side,upper:g.upper,lower:g.lower};
  }
  function ellipsoid(x,y,z,c,r,w) {
    const u=x-c[0],v=y-c[1],t=z-c[2];
    const d=sq(u/(r[0]+w))+sq(v/(r[1]+w))+sq(t/(r[2]+w));
    return d>=1?0:(1-Math.sqrt(d))*(r[2]+w);
  }
  const chest=[0,-14,0],chestR=[54,49,44],belly=[0,29,0],bellyR=[64,54,53];
  const hoodR=[81,77,80],faceR=[60,53,48];
  const samples=[.25,.5,.75,1];
  // Sweep the entire garment, including the palm beyond the wrist and the
  // toes beyond the ankle. Only the sewn attachment has a contact allowance.
  function penetration(part,env,record) {
    const {origin,bend,tip,end,arm}=part, w=arm?19:23;
    let sum=0, deepest=0;
    function ball(x,y,z,r,seam) {
      let depth=Math.max(0,
        ellipsoid(x,y,z,env.hood,hoodR,r)-seam*.5,
        ellipsoid(x,y,z,env.face,faceR,r)-seam*.5,
        ellipsoid(x,y,z,chest,chestR,r)-seam,
        ellipsoid(x,y,z,belly,bellyR,r)-seam);
      for (const other of env.balls) {
        const limit=r+other[3]+1;
        const dx=x-other[0];
        if (Math.abs(dx)>=limit) continue;
        const d=dx*dx+sq(y-other[1])+sq(z-other[2]);
        if(d<limit*limit) depth=Math.max(depth,limit-Math.sqrt(d));
      }
      deepest=Math.max(deepest,depth);
      sum+=depth*depth;
      if (record) record.push([x,y,z,r]);
    }
    function between(a,b,f,r,seam=0) {
      ball(a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f,a[2]+(b[2]-a[2])*f,r,seam);
    }
    for (const t of samples) between(origin,bend,t,w+(1-t)*3,(1-t)*(arm?31:53));
    for (const t of samples) between(bend,tip,t,w-t*1.5);
    between(tip,end,.45,arm?16:20);
    ball(...end,arm?19:28,0);
    // A tight curl can return a fist to its own shoulder.
    const d=sub(end,origin);
    const own=Math.max(0,(arm?39:49)-Math.sqrt(dot(d,d)));
    part.clearanceError=Math.max(own,deepest);
    return sum+own*own;
  }

  function solveChain(g,env,prior,delta) {
    const error=(p,t,z)=>sq(p[0]-t[0])+sq(p[1]-t[1])+z*sq(p[2]-t[2]);
    const comparable=prior && g.side===prior.s;
    function evaluate(q) {
      const p=forward(g,q);
      const penalty=penetration(p,env);
      let cost=error(p.bend,g.joint,.21)+1.45*error(p.tip,g.tip,.12)+
        110*penalty+sq(p.clearanceError)*160;
      // Prefer a relaxed axial rotation when the 2D fit is ambiguous.
      const rest=g.isArm?-.12:.15+.28*p.q[0];
      cost+=(60+80*sq(Math.cos(p.q[3])))*sq(p.q[2]-rest);
      if(comparable) cost+=.14*error(p.tip,prior.tip,1)+.18*error(p.bend,prior.bend,1)+
        150*sq(p.q[2]-prior.q[2])+65*sq(p.q[3]-prior.q[3]);
      p.cost=cost;
      return p;
    }
    let best=evaluate(g.seed.slice());
    function offer(q) {
      const p=evaluate(q);
      if (p.cost<best.cost) best=p;
    }
    if(comparable)offer(prior.q.slice());
    const raised=g.tip[1]<g.root[1];
    if(g.isArm) {
      offer([.69,.2,-.55,.35]);
      offer([.7,.7,-.95,1.55]);
      offer([raised?1.95:.92,.55,raised?.55:-.28,1]);
      offer([raised?1.72:.65,1.08,-.35,1.7]);
      if(g.side*g.tip[0]<10)offer([.13,.81,-1.32,.98]);
    } else {
      offer([.35,.55,.25,.72]);
      offer([.75,1.45,.6,1.75]);
      if(g.tip[0]*g.side<14) {
        offer([.08,.84,1.03,1.24]);
        offer([.02,1.45,1.04,1.41]);
      }
    }
    // Coarse to fine angular IK. Re-evaluating contact after every trial
    // preserves the length and hinge invariants even for impossible targets.
    for(const step of [.52,.27,.135,.066,.033,.016]) {
      for(let j=0;j<4;j++) {
        const base=best.q;
        for(const sign of [-1,1]) {
          const q=base.slice();
          q[j]+=step*sign;
          offer(q);
        }
      }
      for(const sign of [-1,1]) {
        const q=best.q.slice();
        q[1]+=step*sign; q[3]+=(g.isArm?-1:1)*step*sign;
        offer(q);
      }
    }
    if (best.clearanceError>1) {
      // Unreachable occlusions prefer a clear, slightly separated silhouette.
      for(const swing of (g.isArm?[.75,1.15,1.6]:[.45,.7,1.05])) {
        for(const lift of [.38,.85,1.2])offer([swing,lift,g.isArm?-.15:.22,g.isArm?.32:.69]);
      }
    }
    if(comparable && delta!==null) {
      const goal=best, limit=clamp(delta*.008,.045,.32);
      const arc=Math.max(angle(prior.a,goal.a),angle(prior.b,goal.b),
        Math.abs(goal.q[3]-prior.q[3]),angle(prior.lateral,goal.lateral));
      if(arc>limit) {
        const step=limit/arc;
        const desired=forward(g,prior.q.map((v,i)=>v+(goal.q[i]-v)*step));
        best=penetration(desired,env)>.08?projectContact(g,desired,prior,env,delta,goal):desired;
        best.adjusting=true;
      }
    }
    // A final small projection removes the residual tolerance of the
    // angular search. Evaluate the entire limb when rotating either joint.
    if(best.clearanceError>.075) {
      const target=best;
      const residual=q=>{
        const p=forward(g,q);
        const overlap=penetration(p,env);
        p.cost=error(p.end,target.end,1)+error(p.bend,target.bend,1)+
          2400*overlap+3500*sq(p.clearanceError);
        return p;
      };
      best=residual(target.q.slice());
      for(const size of [.034,.017,.0085,.00425,.0021,.001]) {
        if(best.clearanceError<=.025)break;
        for(let j=0;j<4;j++) {
          const base=best.q;
          for(const sign of [-1,1]){
            const q=base.slice();
            q[j]+=size*sign;
            const test=residual(q);
            if(test.cost<best.cost)best=test;
          }
        }
      }
      best.adjusting=target.adjusting;
    }
    return finishChain(best,env);
  }

  function finishChain(best,env) {
    const balls=[];
    penetration(best,env,balls);
    env.balls.push(...balls);
    return best;
  }

  function headFrame(body,roll,yaw,visible) {
    const u=[Math.cos(roll),Math.sin(roll),0];
    const localHead=[add(mul(u,Math.cos(yaw)),mul(Z,-Math.sin(yaw))),cross(Z,u),
      add(mul(u,Math.sin(yaw)),mul(Z,Math.cos(yaw)))];
    const head=localHead.map(v=>rotate(body,v)), hood=[roll*32,-125,9];
    const env={hood,face:add(hood,rotate(localHead,[0,7,visible?45:28])),balls:[]};
    return {head,hood,env};
  }

  function createBabyRig() {
    let previous=[],prevSide,prevBack;
    function solve(p,back,observed,faceVisible,delta=16) {
      const shoulders=mid(p[5],p[6]),span=[p[5][0]-p[6][0],p[5][1]-p[6][1],0];
      const hips=p[11] && p[12] && mid(p[11],p[12]);
      let down=hips && sub(hips,shoulders);
      if(!down || dot(down,down)<225)down=p[0]?[shoulders[0]-p[0][0],shoulders[1]-p[0][1],0]:Y;
      const y=dot(down,down)>1?unit(down):Y,x=cross(y,Z),body=[x,y,Z];
      const root=[clamp((shoulders[0]-320)*.085,-15,15),clamp((shoulders[1]-260)*.075,-13,13),0];
      const side=dot(span,x)>0?1:-1;
      const eyes=p[1] && p[2] && mid(p[1],p[2]);
      const visible=(faceVisible===undefined?!!(p[0]||eyes):faceVisible) && !back;
      const face=eyes || p[0];
      const yaw=visible && eyes && p[0]?clamp(((p[0][0]-eyes[0])*x[0]+(p[0][1]-eyes[1])*x[1])/
        Math.max(Math.hypot(p[1][0]-p[2][0],p[1][1]-p[2][1]),12),-.58,.58):0;
      const roll=face?clamp(((face[0]-shoulders[0])*x[0]+(face[1]-shoulders[1])*x[1])/
        Math.max(Math.sqrt(dot(span,span)),45),-.35,.35):0;
      const {head,hood,env}=headFrame(body,roll,yaw,visible);
      if(side!==prevSide || prevBack!==back)previous=[];
      prevSide=side;prevBack=back;
      const parts=[];
      // Knees take priority. Forearms may pass in front of them.
      for(const isArm of [false,true]) {
        const pair=[side,-side].map((s,i)=>goals(p,observed,body,s,i,isArm));
        // Reserve room for BOTH sleeves when the wrists cross. Fade the
        // separation in as they approach, without changing the hinge limits.
        if(isArm && pair.every(g=>g.lower)) {
          const overlap=clamp((16-Math.max(...pair.map(g=>g.side*g.tip[0])))/18,0,1);
          const dy=pair[1].tip[1]-pair[0].tip[1];
          const gap=clamp(24-Math.abs(dy)*.5,0,24)*overlap*clamp(1+dy/16,-1,1);
          pair[0].tip[1]-=gap;
          pair[1].tip[1]+=gap;
        }
        for(const target of pair)parts.push(solveChain(target,env,previous[parts.length],delta));
      }
      previous=parts;
      return {root,body,head,hood,parts,visible,back,roll,yaw,adjusting:parts.some(p=>p.adjusting)};
    }
    return {solve, reset(){previous=[];}};
  }
  // Sampled IK and display time are separate clocks. Each observation creates
  // one target. The renderer advances critically damped rotations, without
  // running another global IK search on every repaint of the same observation.
  function createBabyMotion() {
    const rig=createBabyRig();
    let target=null,shown=null,previous=null;
    const channels=[];
    let cursor=0, moving=false,elapsedSinceTarget=0;
    function reset() {
      rig.reset();
      channels.length=0;
      target=shown=previous=null;
    }
    function set(data) {
      if(previous && data.tick<previous.tick)reset();
      const p=data.points;
      const same=previous && previous.back===data.back && previous.faceVisible===data.faceVisible &&
        p.every((v,i)=>v?.[0]===previous.points[i]?.[0] && v?.[1]===previous.points[i]?.[1]);
      previous=data;
      if(!same) {
        elapsedSinceTarget=0;
        target=rig.solve(p,data.back,data.observed,data.faceVisible,null);
        if(shown && shown.parts[0].s!==target.parts[0].s) {
          channels.length=0;shown=null;
        }
      } else {
        // Visibility changes are immediate even with identical coordinates.
        for(const part of target.parts) {
          const i=(part.arm?5:11)+(part.s===target.parts[0].s?0:1);
          const valid=j=>data.observed?!!data.observed[j]:!!p[j];
          part.upper=valid(i)&&valid(i+2);
          part.lower=part.upper&&valid(i+4);
        }
      }
    }
    function frame(elapsed) {
      if(!target)return null;
      const dt=clamp(elapsed,1,48);
      elapsedSinceTarget+=dt;
      cursor=0;moving=false;
      function follow(goal,rate,periodic=false,epsilon=.0006) {
        const i=cursor++;
        const state=channels[i]||(channels[i]={value:goal,speed:0});
        let x=state.value-goal;
        if(periodic)x=Math.atan2(Math.sin(x),Math.cos(x));
        const decay=Math.exp(-rate*dt), b=state.speed+rate*x;
        const offset=(x+b*dt)*decay, velocity=(state.speed-rate*b*dt)*decay;
        if(Math.abs(offset)<epsilon && Math.abs(velocity)<epsilon*rate) {
          state.value=goal;state.speed=0;
        } else {
          state.value=goal+offset;state.speed=velocity;moving=true;
        }
        return state.value;
      }
      const root=target.root.map(x=>follow(x,.022,false,.025));
      const tilt=follow(Math.atan2(target.body[1][0],target.body[1][1]),.022,true);
      const y=[Math.sin(tilt),Math.cos(tilt),0],body=[cross(y,Z),y,Z];
      const roll=follow(target.roll,.021),yaw=follow(target.yaw,.021);
      const {visible,back}=target;
      const {head,hood,env}=headFrame(body,roll,yaw,visible);
      const parts=[];
      for(const dest of target.parts) {
        const before=shown?.parts[parts.length];
        const def=dest.arm?arm:leg;
        const g={root:dest.origin,isArm:dest.arm,side:dest.s,def,upper:dest.upper,lower:dest.lower};
        const q=dest.q.map(v=>follow(v,dest.arm ? .024 : .022));
        let part=forward(g,q);
        if(before) {
          // During uncrossing, keep the first hand from pinning the second
          // against a rising knee before it gets its own turn to move.
          const otherHand=parts.length===2 && shown.parts[3];
          const count=env.balls.length;
          if(otherHand){
            // Only reserve space near a leg. In open space the two hands
            // can move together without dragging the leading wrist back.
            let radius=0;
            for(const ball of env.balls) {
              const d=sub(ball,otherHand.end);
              radius=Math.max(radius,ball[3]+51-Math.sqrt(dot(d,d)));
            }
            if(radius>0)env.balls.push([...otherHand.end,Math.min(19,radius)]);
          }
          // A projected arm can remain on one side of an obstacle for several
          // frames. When the target clears it, move from the last displayed
          // joint rather than teleporting to the already advanced spring.
          const aim=part;
          const diff=part.q.map((v,i)=>v-before.q[i]);
          const span=Math.max(Math.hypot(diff[0],diff[1]),Math.hypot(diff[2],diff[3]));
          // A confirmed lift can cover a large arc. Keep the more restrictive
          // speed near contacts, where occlusion makes direction ambiguous.
          const rate=dest.arm && Math.abs(dest.tip[0])>78 && Math.abs(before.tip[0])>73 ? .0108 : .006;
          const progress=Math.min(1,dt*rate/Math.max(.0001,span));
          if(progress<1) {
            part=forward(g,before.q.map((v,i)=>v+progress*diff[i]));
            moving=true;
          }
          if(penetration(part,env)>.08)part=projectContact(g,part,before,env,dt,aim);
          env.balls.length=count;
        }
        finishChain(part,env);
        parts.push(part);
      }
      // A constrained channel may finish at a contact instead of its goal.
      // Do not keep requesting repaints for an immobile or expired target.
      shown={root,body,head,hood,visible,back,parts,adjusting:moving && elapsedSinceTarget<490};
      return shown;
    }
    return {set,frame,reset};
  }

  function projectContact(g,desired,prior,env,dt,aim) {
    const delta=(a,b)=>sq(a[0]-b[0])+sq(a[1]-b[1])+sq(a[2]-b[2]);
    const reach=Math.sqrt(delta(aim.end,prior.end));
    const drive=Math.min(.8,dt*.38/Math.max(1,reach));
    const cost=p=>.35*(delta(p.tip,desired.tip)+delta(p.bend,desired.bend))+
      drive*(delta(p.tip,aim.tip)+delta(p.bend,aim.bend)+.5*delta(p.end,aim.end))+
      .2*(delta(p.tip,prior.tip)+delta(p.bend,prior.bend))+200*penetration(p,env)+
      8*sq(Math.max(0,Math.sqrt(delta(p.end,prior.end))-dt*.44));
    let best=desired,score=cost(best);
    function trial(q) {
      const next=forward(g,q);
      const value=cost(next);
      if(value<score){best=next;score=value;}
    }
    trial(prior.q.slice());
    const range=desired.clearanceError>1?[.065,.032,.016,.008,.004,.002]:[.021,.01,.005,.0025];
    for(const step of range) {
      for(let i=0;i<4;i++) {
        const base=best.q;
        for(const sign of [-1,1]){
          const q=base.slice();
          q[i]+=sign*step;
          trial(q);
          if(i===1) {
            // Counterrotate the distal bone to slide along an obstacle.
            const alt=q.slice();
            alt[3]+=(g.isArm?-1:1)*sign*step;
            trial(alt);
          }
        }
      }
    }
    return best;
  }

  BM.createBabyMotion=createBabyMotion;
  BM.createBabyRig=createBabyRig;
})(window.BM);
