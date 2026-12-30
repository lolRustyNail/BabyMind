/* Local pose illustration. Axes are camera-plane X/Y and an illustrative Z
 * toward the viewer. No depth or facial expression is estimated from video. */
(function () {
  'use strict';
  const add=(a,b)=>a.map((v,i)=>v+b[i]);
  const sub=(a,b)=>a.map((v,i)=>v-b[i]);
  const mul=(a,k)=>a.map(v=>v*k);
  const mix=(a,b,t)=>add(mul(a,1-t),mul(b,t));
  const sq=x=>x*x;
  const len=a=>Math.hypot(...a);
  const unit=a=>mul(a,1/(len(a)||1));
  const dot=(a,b)=>a.reduce((n,v,i)=>n+v*b[i],0);
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const clamp=(a,l,h)=>Math.max(l,Math.min(h,a));
  const smooth=t=>{ t=clamp(t,0,1); return t*t*(3-2*t); };
  const X=[1,0,0],Y=[0,1,0],Z=[0,0,1];
  const rotate=([x,y,z],v)=>add(add(mul(x,v[0]),mul(y,v[1])),mul(z,v[2]));
  const compose=(a,b)=>b.map(v=>rotate(a,v));
  const cream=[255,232,193], trim=[255,247,226], mint=[121,195,171], rib=[80,150,134];
  const skin=[255,203,168], apricot=[244,165,111], muted=[174,183,177];
  const tau=2*Math.PI;

  // Paint on the actual curved surfaces. Details cannot separate from the
  // skin or be clipped by a neighbouring sphere when the head rotates.
  function artwork(kind) {
    const image=document.createElement('canvas');
    image.width=image.height=512;
    const c=image.getContext('2d');
    c.translate(256,256);
    c.scale(3.2,3.2);
    c.lineCap=c.lineJoin='round';
    function oval(x,y,w,h,color,angle=0) {
      c.fillStyle=color; c.beginPath(); c.ellipse(x,y,w,h,angle,0,tau); c.fill();
    }
    function path(d,fill,stroke,width=1) {
      const p=new Path2D(d);
      if (fill) { c.fillStyle=fill; c.fill(p); }
      if (stroke) { c.strokeStyle=stroke; c.lineWidth=width; c.stroke(p); }
    }
    function halo(x,y,w,h,color) {
      c.save(); c.translate(x,y); c.scale(w,h);
      const g=c.createRadialGradient(0,0,0,0,0,1);
      g.addColorStop(0,color); g.addColorStop(1,color.slice(0,7)+'00');
      oval(0,0,1,1,g); c.restore();
    }
    if (kind==='face') {
      c.fillStyle='#ffd0b1'; c.fillRect(-80,-80,160,160);
      halo(0,-14,76,68,'#fff1dc95');
      for (const s of [-1,1]) {
        c.save(); c.scale(s,1);
        halo(39,19,20,14,'#ff7969c0');
        oval(42,17,2,1,'#fff2d8c0',-.25);
        halo(26,5,15,16,'#c7705850');
        path('M18 -11 Q25 -16 31 -11',null,'#915b46',2.7);
        oval(26,5,7.9,9.9,'#512f2b');
        const eye=c.createLinearGradient(0,-3,0,14);
        eye.addColorStop(0,'#281e26'); eye.addColorStop(.6,'#462b27'); eye.addColorStop(1,'#bd7338');
        oval(26,5.5,7,8.7,eye);
        oval(26,4,5.1,6.2,'#291f24');
        oval(26-2.3*s,1.4,2.8,2.8,'#fffdf8');
        oval(26+3.1*s,8.5,1.2,1.2,'#fff6d5');
        path('M30 -1 Q34 1 35 -2',null,'#512f2b',1.65);
        c.restore();
      }
      halo(0,16,8,4,'#db7668ae');
      halo(0,13,6,4,'#ffc29ecc');
      oval(-.8,12.8,1.7,.85,'#ffefcd');
      path('M-9 23 Q0 27 9 23 C7 35 -7 35 -9 23Z','#743833','#743833',1.4);
      path('M-5.5 29 Q0 25 5.5 29 Q0 34 -5.5 29','#fa9081');
      // The hairline sits under the raised curls.
      path('M-68 -60 L68 -60 L61 -6 Q53 -12 49 -26 Q36 -25 26 -32 Q1 -28 -22 -32 Q-45 -26 -51 -22 L-61 -7 Z','#73412e');
    } else if (kind==='bib') {
      // Stitched bib and sprig embroidery on the raised romper panel.
      for (let j=-3;j<4;j++) for (let i=-3;i<4;i++) {
        const x=i*22+(j%2)*11, y=j*21;
        path('M'+(x-2)+' '+y+' q0 3 2 3 q2 -1 2 -3',null,'#e5f6d9ae',1.5);
      }
      const bib='M-43 -62 Q-46 -36 -37 -23 Q-42 -6 -25 -5 Q-19 7 -9 3 Q0 11 9 3 Q21 7 25 -5 Q42 -6 37 -23 Q46 -36 43 -62 Z';
      c.save(); c.translate(0,2.5);
      path(bib,'#4278678a','#45857155',3.8);
      c.restore();
      path(bib,'#fff3d7','#fff8e5',1.5);
      c.setLineDash([2,3]); path('M-36 -54 Q-37 -3 0 -2 Q37 -3 36 -54',null,'#d5af82',1.4); c.setLineDash([]);
      for (const s of [-1,1]) oval(s*12,-35,6,6,'#bb7546');
      oval(0,-26,17,14,'#d68a51');
      for (const s of [-1,1]) oval(s*7,-27,1.8,2.3,'#4e3126');
      oval(0,-21,7,5,'#ffe9bd');
      oval(0,-23,2.8,1.9,'#5b3928');
      path('M-3 -20 Q0 -17 3 -20',null,'#724533',1.1);
      path('M0 11 V62',null,'#5496808c',1.7);
      for (const y of [20,42]) {
        oval(0,y+1,5,5,'#559781'); oval(0,y,4.4,4.4,'#ffefbd');
        for (const x of [-1.5,1.5]) oval(x,y,1,1,'#a77c4e');
      }
    }
    return image;
  }
  const plain=0, fabric=1, knitted=2, facePaint=3, bibPaint=4, sole=5, edging=6;
  // A ring is a cross section. The entire sleeve, cuff and mitten (or
  // trouser and boot) shares vertices, including on the inside of a bend.
  function ring(c,x,z,color,mat=fabric,d=0) { return {c,x,z,color,mat,d}; }
  function lathe(rows,color,mat=fabric,front=false) {
    return rows.map(([h,a,b=a])=>front ?
      ring([0,0,h],mul(X,a),mul(Y,-b),color,mat,h) :
      ring([0,h,0],mul(X,a),mul(Z,b),color,mat,h));
  }
  const sides=72;
  const cos=[],sin=[];
  for (let i=0;i<sides;i++) { cos.push(Math.cos(tau*i/sides)); sin.push(Math.sin(tau*i/sides)); }
  function meshData(rows,reuse) {
    const size=rows.length*sides*12;
    const data=reuse?.length===size?reuse:new Float32Array(size);
    let k=0;
    for (let i=0;i<rows.length;i++) {
      const {c,x,z,color,d}=rows[i];
      const a=rows[Math.max(0,i-1)], b=rows[Math.min(rows.length-1,i+1)];
      const dc=sub(b.c,a.c), dx=sub(b.x,a.x), dz=sub(b.z,a.z);
      for (let j=0;j<sides;j++) {
        const u=cos[j], v=sin[j];
        for (let m=0;m<3;m++) data[k++]=c[m]+x[m]*u+z[m]*v;
        const l0=dc[0]+dx[0]*u+dz[0]*v,l1=dc[1]+dx[1]*u+dz[1]*v,l2=dc[2]+dx[2]*u+dz[2]*v;
        const t0=z[0]*u-x[0]*v,t1=z[1]*u-x[1]*v,t2=z[2]*u-x[2]*v;
        data[k++]=l1*t2-l2*t1; data[k++]=l2*t0-l0*t2; data[k++]=l0*t1-l1*t0;
        for (let m=0;m<3;m++) data[k++]=color[m]/255;
        data[k++]=u; data[k++]=v; data[k++]=d;
      }
    }
    return data;
  }

  function sculpt(data,rows,face) {
    // Displace the cheek, nose, eye sockets and chin or the embroidered bib,
    // then compute area-weighted normals from the deformed neighbouring rings.
    const stride=sides*12;
    for(let j=0;j<data.length;j+=12) {
      const x=Math.abs(data[j]), y=data[j+1];
      if(!face) {
        if(data[j+2]>0){
          const edge=Math.sqrt(sq(x/41)+sq((y+40)/44));
          data[j+2]+=2.6*(1-smooth((edge-.915)/.13));
          data[j+2]+=.75*Math.exp(-sq((edge-.978)/.032));
          data[j+2]+=.75*Math.exp(-sq(x/2.2))*smooth((y-6)/5)*(1-smooth((y-55)/7));
        }
        continue;
      }
      const lobe=(a,b,w,h)=>Math.exp(-sq((x-a)/w)-sq((y-b)/h));
      const weight=smooth((data[j+2]-50)/17);
      data[j+2]+=weight*(4.1*lobe(34,18,16,13)+3.1*lobe(0,34,17,10)+
        6.1*lobe(0,13,6.9,5)+1.5*lobe(0,6,5.5,11)-2.2*lobe(26,4,12,12)+
        3.2*lobe(26,5,7.9,9.8)+1.5*lobe(0,23,11,3.8)-1.5*lobe(0,28,7,3));
    }
    for(let i=1;i<rows-1;i++) for(let j=0;j<sides;j++) {
      const k=i*stride+j*12;
      const a=i*stride+((j+sides-1)%sides)*12,b=i*stride+((j+1)%sides)*12;
      const u=[0,1,2].map(c=>data[k+stride+c]-data[k-stride+c]);
      const v=[0,1,2].map(c=>data[b+c]-data[a+c]);
      data.set(unit(cross(u,v)),k+3);
    }
  }

  function renderer(canvas) {
    const gl=canvas.getContext('webgl',{alpha:true,antialias:true});
    if (!gl) return null;
    const program=gl.createProgram();
    function shader(type,source) {
      const sh=gl.createShader(type);
      gl.shaderSource(sh,source);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh,gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
      gl.attachShader(program,sh);
      gl.deleteShader(sh);
    }
    shader(gl.VERTEX_SHADER,`
      attribute vec3 vertex, norm, tint, polar;
      uniform mat3 basis;
      uniform vec3 center;
      varying vec3 n, rgb, local, uv, world;
      void main(){
        world=center+basis*vertex;
        gl_Position=vec4(world.x/247.,-world.y/247.,-world.z/512.,1.);
        n=basis*normalize(norm);
        rgb=tint;
        local=vertex;
        uv=polar;
      }`);
    shader(gl.FRAGMENT_SHADER,`
      precision highp float;
      varying vec3 n, rgb, local, uv, world;
      uniform float material;
      uniform sampler2D faceTex, bibTex;
      uniform vec3 hood, belly, spine;
      uniform vec3 fingers[2], pivots[4], feet[2];
      float shade(vec3 c, float radius, float blur) {
        vec3 v=world-c;
        return (1.-smoothstep(radius,radius+blur,length(v)))*smoothstep(-10.,25.,-v.z);
      }
      float capsuleShade(vec3 a,vec3 b,float radius){
        vec3 p=world-a, ab=b-a;
        float t=clamp(dot(p,ab)/max(1.,dot(ab,ab)),0.,1.);
        vec3 d=p-ab*t;
        float depth=-d.z;
        float separation=length(d.xy-max(depth,0.)*vec2(.18,.24));
        return smoothstep(2.,29.,depth)*(1.-smoothstep(radius*.64,radius+18.+max(depth,0.)*.12,separation));
      }
      float disc(vec2 p, vec2 r){
        return 1.-smoothstep(.92,1.05,length(p/r));
      }
      void main(){
        vec3 normal=normalize(n);
        vec3 col=rgb;
        vec2 tex=local.xy/160.+.5;
        if(material==3.) col=texture2D(faceTex,tex).rgb;
        if(material==4. && local.z>0.){
          vec4 art=texture2D(bibTex,tex);
          col=mix(col,art.rgb,art.a);
        }
        if(material==5. && uv.y>0.){
          vec2 p=vec2(uv.x*24.,uv.z-29.);
          float paw=disc(p-vec2(0.,3.),vec2(9.,6.7));
          paw+=disc(p+vec2(0.,8.),vec2(3.6,4.));
          paw+=disc(vec2(abs(p.x)-9.,p.y+5.),vec2(3.1,3.7));
          float welt=smoothstep(40.,42.,uv.z);
          col=mix(col,vec3(.94,.68,.42),clamp(paw,0.,1.));
          col=mix(col,vec3(.95,.72,.46),welt*.95);
          col*=1.-.15*disc(vec2(0.,uv.z-41.4),vec2(1.,.65));
        }
        if(material==7. && local.z>0.){
          // Crown seam on the back of the hood.
          float seam=abs(local.x-.08*local.y);
          col*=1.-.095*(1.-smoothstep(.25,1.45,seam));
          col+=.035*(1.-smoothstep(.12,1.2,abs(seam-2.)));
        }
        if(material==2. || material==6.) {
          float ribs=cos(atan(uv.y,uv.x)*(material==2. ? 32. : 72.));
          col*=.97+.058*ribs;
        }
        if(material!=0. && material!=3.) {
          float fiber=sin(2.75*local.x+sin(local.y*2.1))*sin(local.y*2.7+local.z);
          col*=1.+.033*fiber;
        }
        // Blend shading normals only in the sewn part of the shoulder and
        // hip sockets. A hand in front of the body keeps its own silhouette.
        if(material==4. || material==8. || material==9. || material==10.){
          bool sleeveUpper=material==9. || ((material==4. || material==8.) && local.y<0.);
          vec3 right=vec3(spine.y,-spine.x,0.);
          vec3 trunk=belly+spine*(sleeveUpper?-30.:12.);
          vec3 scale=sleeveUpper?vec3(56.,48.,46.):vec3(65.,57.,54.);
          vec3 sock=belly+spine*(sleeveUpper?-50.:35.)+vec3(0.,0.,sleeveUpper?11.:9.);
          vec3 rel=world-trunk;
          vec3 bodyCoord=vec3(dot(rel,right),dot(rel,spine),rel.z)/scale;
          float bodyGap=(length(bodyCoord)-1.)*scale.z;
          vec3 bodyN=normalize(right*bodyCoord.x+spine*bodyCoord.y+vec3(0.,0.,bodyCoord.z));
          for(int i=0;i<2;i++){
            vec3 joint=sleeveUpper?pivots[i+2]:pivots[i];
            float side=sign(dot(joint-belly,right));
            vec3 seam=sock+right*side*(sleeveUpper?49.:32.);
            vec3 bone=joint-seam;
            vec3 offset=world-seam;
            float along=dot(offset,bone)/max(dot(bone,bone),1.);
            vec3 v=offset-bone*clamp(along,0.,1.);
            float gap=length(v)-(sleeveUpper?21.:25.);
            float strength=(1.-smoothstep(.44,.98,along))*(1.-smoothstep(1.,12.,max(abs(bodyGap),abs(gap))));
            normal=normalize(mix(normal,normalize(bodyN+normalize(v)),strength));
          }
        }
        vec3 light=normalize(vec3(-.55,-.75,1.12));
        float lambert=clamp(.52+.48*dot(normal,light),0.,1.);
        float rim=pow(1.-max(0.,normal.z),3.);
        float satin=pow(max(0.,dot(normal,normalize(light+vec3(0.,0.,1.)))),16.);
        vec3 tone=mix(vec3(.51,.43,.415),vec3(1.08,1.055,1.04),lambert);
        float ao=.32*shade(hood+vec3(4.,7.,9.),85.,36.)+.14*shade(belly,60.,30.);
        for(int i=0;i<2;i++) {
          ao+=.22*shade(fingers[i],22.,24.)+.16*shade(feet[i],25.,28.);
        }
        for(int i=0;i<4;i++) ao+=.14*shade(pivots[i],19.,27.);
        float shadow=0.;
        for(int i=0;i<2;i++) {
          shadow=max(shadow,capsuleShade(pivots[i],feet[i],21.));
          shadow=max(shadow,capsuleShade(pivots[i+2],fingers[i],17.));
        }
        ao+=.24*shadow;
        if(material==4. || material==8.) {
          vec3 right=vec3(spine.y,-spine.x,0.);
          for(int i=0;i<2;i++){
            float side=sign(dot(pivots[i+2]-belly,right));
            shadow=capsuleShade(belly+right*side*48.-spine*48.+vec3(0.,0.,11.),pivots[i+2],19.);
            ao+=.20*shadow;
          }
          ao+=.32*capsuleShade(hood,hood,74.);
          ao+=.08*smoothstep(43.,62.,abs(local.x));
        }
        ao=min(ao,.48);
        if(material==3.){
          float cavity=smoothstep(.77,1.06,length(local.xy/vec2(61.,55.)));
          ao+=.23*cavity;
          tone=mix(tone,vec3(1.,.83,.77),.17);
          float eye=disc(vec2(abs(local.x)-26.,local.y-5.),vec2(8.,10.));
          satin*=1.+eye*1.6;
        }
        vec3 result=col*tone+vec3(.075*rim+.052*satin);
        result+=vec3(.035,.021,.012)*max(0.,normal.y);
        gl_FragColor=vec4(result*(1.-ao*vec3(.82,1.,1.02)),1.);
      }`);
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)) throw new Error('Avatar shader');
    gl.useProgram(program);
    const loc=k=>gl.getUniformLocation(program,k);
    const center=loc('center'),basis=loc('basis'),material=loc('material');
    const hood=loc('hood'),belly=loc('belly'),fingers=loc('fingers[0]');
    const spine=loc('spine');
    const pivots=loc('pivots[0]'), feet=loc('feet[0]');
    const textures=['face','bib'].map((name,i)=>{
      const texture=gl.createTexture();
      gl.activeTexture(gl.TEXTURE0+i);
      gl.bindTexture(gl.TEXTURE_2D,texture);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,artwork(name));
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.uniform1i(loc(name+'Tex'),i);
      return texture;
    });
    const indices=[];
    for(let i=0;i<96;i++) for(let j=0;j<sides;j++) {
      const a=i*sides+j, b=i*sides+(j+1)%sides;
      indices.push(a,b,a+sides,a+sides,b,b+sides);
    }
    const index=gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,index);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),gl.STATIC_DRAW);
    const attrs=['vertex','norm','tint','polar'].map(name=>gl.getAttribLocation(program,name));
    for (const attr of attrs) gl.enableVertexAttribArray(attr);
    gl.enable(gl.DEPTH_TEST);
    gl.viewport(0,0,canvas.width,canvas.height);
    const buffers=new Map();
    function draw(name,origin,rotation,rows) {
      let entry=buffers.get(name);
      if (!entry) {
        entry={buf:gl.createBuffer()};
        buffers.set(name,entry);
      }
      gl.bindBuffer(gl.ARRAY_BUFFER,entry.buf);
      if (!entry.groups || Array.isArray(rows)) {
        const rings=typeof rows==='function'?rows():rows;
        const data=meshData(rings,entry.vertices);
        if(name==='face' || name==='romper')sculpt(data,rings.length,name==='face');
        if(entry.vertices===data)gl.bufferSubData(gl.ARRAY_BUFFER,0,data);
        else {
          gl.bufferData(gl.ARRAY_BUFFER,data,Array.isArray(rows)?gl.DYNAMIC_DRAW:gl.STATIC_DRAW);
          if(Array.isArray(rows))entry.vertices=data;
        }
        entry.groups=[];
        for (let i=1;i<rings.length;i++) {
          const group=entry.groups[entry.groups.length-1];
          if (!group || group.mat!==rings[i].mat) entry.groups.push({mat:rings[i].mat,start:i-1,count:1});
          else group.count++;
        }
      }
      attrs.forEach((attr,i)=>gl.vertexAttribPointer(attr,3,gl.FLOAT,false,48,i*12));
      gl.uniform3fv(center,origin);
      gl.uniformMatrix3fv(basis,false,rotation.flat());
      for (const part of entry.groups) {
        gl.uniform1f(material,part.mat);
        gl.drawElements(gl.TRIANGLES,part.count*sides*6,gl.UNSIGNED_SHORT,part.start*sides*12);
      }
    }
    return {
      draw(pose) {
        gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        gl.uniform3fv(spine,pose.body[1]);
        model(pose,draw,(head,body,hands,joints,boots)=>{
          gl.uniform3fv(hood,head);
          gl.uniform3fv(belly,body);
          gl.uniform3fv(fingers,hands.flat());
          gl.uniform3fv(pivots,joints.flat());
          gl.uniform3fv(feet,boots.flat());
        });
      },
      close() {
        buffers.forEach(part=>gl.deleteBuffer(part.buf));
        textures.forEach(tex=>gl.deleteTexture(tex));
        gl.deleteBuffer(index); gl.deleteProgram(program);
      }
    };
  }
  function faceDetails(h,head,draw,sphere) {
    // Locks are tapered swept meshes rooted under the hood. The surface depth
    // follows the same forehead profile as the face.
    const hair=[117,65,43];
    const locks=[
      [[-25,-41],[-20,-45],[-10,-7],[7,-19],9],
      [[-15,-43],[5,-46],[11,-22],[32,-24],9.2],
      [[4,-42],[29,-44],[34,-26],[47,-19],8.4],
      [[-21,-41],[-29,-40],[-31,-19],[-49,-18],6]
    ];
    locks.forEach(([a,b,c,d,w],i)=>draw('lock'+i,h([0,5,0]),head,()=>{
      const rows=[];
      function path(f) {
        const k=1-f;
        const [x,y]=a.map((v,j)=>v*k*k*k+3*b[j]*f*k*k+3*c[j]*f*f*k+d[j]*f*f*f);
        return [x,y,41+52*Math.sqrt(Math.max(.05,1-sq(x/63)-sq(y/56)))];
      }
      for(let j=0;j<=23;j++) {
        const t=j/23, pos=path(t), dir=unit(sub(path(t+.003),path(t-.003)));
        const axis=unit(cross(dir,Z)), front=cross(axis,dir);
        const r=w*Math.max(.006,Math.sin(Math.PI*t)**.64)*(1.32-.65*t);
        rows.push(ring(pos,mul(axis,r),mul(front,r*.72),hair,plain));
      }
      return rows;
    }));
    for(const s of [-1,1]) {
      // Small flush highlights along the inner edge of the hood.
      sphere('hood-knot',h([s*52,46,54]),head,[4.1,4.1,3.2],trim,knitted);
    }
  }

  // Bind cross sections of a single sleeve/trouser mesh to the two bones.
  // Interpolate the bind frames along a circular fillet, shortening only the
  // inner seam on very tight curls. A shared ring has a single surface normal.
  function garment(part) {
    const {origin,bend,tip,arm,upper,lower,a,b,endDir}=part;
    const top=upper?mint:muted, bottom=lower?mint:muted;
    const theta=Math.acos(clamp(dot(a,b),-.999999,.999999));
    const w=arm?19.5:23.5;
    const normal=unit(cross(a,b)), turn=cross(normal,a);
    const tangent=Math.min((w+2)*Math.tan(theta/2),len(sub(bend,origin))*.68,len(sub(tip,bend))*.67);
    const radius=tangent/Math.tan(theta/2);
    const base=sub(bend,mul(a,tangent)), end=add(bend,mul(b,tangent));
    const rings=[];
    // Rotation-minimizing frame; the thumb and boot decoration inherit the
    // same frame as the cuff, even when a forearm points at the viewer.
    const lateral=part.lateral;
    const n=dot(lateral,normal),t=dot(lateral,cross(normal,b));
    function bind(center,dir,r,color,mat=fabric,d=0,depth=r,shrink=0) {
      const inward=cross(normal,dir);
      const side=unit(add(mul(normal,n),mul(inward,t)));
      const narrow=v=>sub(v,mul(inward,dot(v,inward)*shrink*.5));
      rings.push(ring(sub(center,mul(inward,r*shrink*.5)),narrow(mul(side,r)),
        narrow(mul(cross(side,dir),depth)),color,mat,d));
    }
    const tuck=clamp((w-radius+1.2)/w,0,.65);
    for(const [f,r] of [[-1,.002],[-.94,.36],[-.78,.66],[-.52,.91],[-.23,1.08],[0,1.13],
        [.19,1.15],[.43,1.13],[.66,1.08],[.82,1.035],[1,1]]) {
      const center=f<0?add(origin,mul(a,f*w)):mix(origin,base,f);
      bind(center,a,r*w,top,arm?9:10,0,r*w,tuck*smooth((f-.25)/.75));
    }
    for(let j=1;j<=16;j++) {
      const weight=j/16, phi=weight*theta;
      const dir=add(mul(a,Math.cos(phi)),mul(turn,Math.sin(phi)));
      const c=add(base,add(mul(a,radius*Math.sin(phi)),mul(turn,radius*(1-Math.cos(phi)))));
      bind(c,dir,w,mix(top,bottom,smooth((weight-.24)/.52)),fabric,0,w,tuck);
    }
    const edge=lower?rib:muted, light=lower?trim:muted;

    for(const [f,r] of [[.16,1.01],[.35,1.055],[.53,1.08],[.63,1.065],[.69,1.04],
        [.74,1.025],[.81,1.045],[.89,1.02],[.94,.96],[1,.85]]) {
      bind(mix(end,tip,f),b,w*r,bottom,fabric,0,w*r,tuck*(1-smooth(f/.72)));
    }
    let axis=lateral;
    function along(d,r,color,mat=fabric,zr=r,forward=0) {
      const dir=unit(mix(b,endDir,smooth(d/14)));
      axis=unit(sub(axis,mul(dir,dot(axis,dir))));
      const front=cross(axis,dir);
      const c=add(add(tip,mul(dir,d)),mul(front,forward));
      rings.push(ring(c,mul(axis,r),mul(front,zr),color,mat,d));
    }
    for(const [d,r,col] of [[.3,.86,edge],[1.1,.9,edge],[2,.91,edge],[3,.9,edge],
        [3.5,.895,light],[5,.895,light],[5.5,.895,edge],[9,.89,edge],[10,.88,edge],
        [11,.83,edge],[11.4,.76,edge]])along(d,w*r,col,knitted);

    if(arm) {
      const hand=lower?skin:muted;
      for(const [d,r,zr] of [[11.7,11,11],[14,12.1,11.8],[17,13.6,12.6],[21,15,13.7],
          [26,15.5,13.7],[30,14.8,12.5],[33,13.2,10.5],[35,10,8],[37,6,5],[38,.1,.1]])
        along(d,r,hand,plain,zr);
    } else {
      for(const [d,r,zr,f] of [[11.9,16,16,0],[14,18,20,.6],[16,18.5,23,1],[19,19,24,2],
          [22,20.4,25,3],[26,21.8,26,4],[31,22.5,27,5],[36,22.3,27,5],[39,21.6,25.8,5],
          [41,21,24.4,5],[42,21.4,23.5,5],[43.3,21.3,22.5,5],[45,20,21,5],
          [47,16.5,18,4],[48,12,14,4],[48.6,7,8,4],[49,.1,.1,4]])along(d,r,light,lower?sole:plain,zr,f);
    }
    part.handBasis=[axis,endDir,unit(cross(axis,endDir))];
    return rings;
  }

  // Static meshes are generated only on the first draw. Splines give the
  // stuffed hood, cheeks and soft clothes smooth contours at maximum zoom.
  function rounded(profile,color,material=fabric,front=false,steps=3) {
    const q=profile.map(([z,x,y=x])=>[z,x,y]);
    const rows=[];
    for(let i=0;i<q.length-1;i++) {
      const a=q[Math.max(0,i-1)],b=q[i],c=q[i+1],d=q[Math.min(i+2,q.length-1)];
      for(let k=0;k<steps;k++) {
        const t=k/steps;
        rows.push(b.map((v,j)=>.5*(2*v+(c[j]-a[j])*t+
          (2*a[j]-5*v+4*c[j]-d[j])*t*t+(-a[j]+3*v-3*c[j]+d[j])*t*t*t)));
      }
    }
    rows.push(q[q.length-1]);
    return lathe(rows,color,material,front);
  }
  function oval(rx,ry,rz,color,material=plain) {
    const rows=[];
    for(let i=0;i<=18;i++) {
      const phi=Math.PI*i/18;
      rows.push([-rz*Math.cos(phi),rx*Math.max(.001,Math.sin(phi)),ry*Math.max(.001,Math.sin(phi))]);
    }
    return lathe(rows,color,material,true);
  }

  function model(rig,draw,lighting) {
    const {root,body,head,hood,parts,visible,back}=rig;
    const at=v=>add(root,rotate(body,v));
    const origin=at(hood), h=v=>add(origin,rotate(head,v));
    // The rig's +Z always means the baby's front. Reflect the full limb
    // frame in a rear view, including the cuff, fingers and shadow positions.
    const limbFrame=back?[body[0],body[1],mul(body[2],-1)]:body;
    const onLimb=v=>add(root,rotate(limbFrame,v));
    const hands=parts.filter(part=>part.arm).map(part=>onLimb(part.end));
    lighting(origin,at([0,16,0]),hands,parts.map(part=>onLimb(part.bend)),parts.slice(0,2).map(part=>onLimb(part.end)));
    const sphere=(key,c,basis,r,col,mat)=>draw(key,c,basis,()=>oval(...r,col,mat));
    const outer=[[-72,.1],[-69,24],[-60,47],[-44,65],[-22,78],[1,83,80],[20,82,78],[36,78,73]];
    if(visible)draw('bonnet',origin,head,()=>rounded([...outer,[47,72,68],[53,65,61],[53,61,57],
        [47,56,53],[40,53,52]],cream,fabric,true));
    for (const s of [-1,1]) {
      const ear=h([s*59,-58,-4]);
      draw('ear',ear,head,()=>rounded([[-19,.1],[-17,13],[-10,21],[0,24],[8,23],[13,20.2],
        [16,16],[16,13],[14,11],[10,10]],cream,fabric,true));
      draw('lining',ear,head,()=>rounded([[10,13],[12.5,11],[12,7],[11.5,.1]],apricot,fabric,true));
    }
    if (visible) {
      const opening=h([0,5,0]);
      draw('rim',opening,head,()=>rounded([[36,69,64],[44,72,66],[50,71,65],[55,68,62],
        [57,65,59],[56,62,56],[51,59,53],[43,57,51]],trim,edging,true));
      draw('face',opening,head,()=>rounded([[39,61,54],[50,62,55],[60,60,53],[68,56,50],[76,49,44],
        [82,40,36],[87,30,27],[90,20,18],[91.7,10,9],[92,.05]],skin,facePaint,true,6));
      faceDetails(h,head,draw,sphere);
    } else {
      draw('crown',origin,head,()=>rounded([...outer,[51,65,61],[63,47,42],[70,27,24],[73,.1]],cream,7,true));
    }
    draw(back?'back':'romper',root,body,()=>rounded([[-66,.1],[-61,26,23],[-55,40,33],[-43,51,40],
      [-26,56,45],[-10,58,48],[13,63,52],[30,65,54],[45,63,51],[59,58,46],[74,43,35],[82,22,20],[85,.1]],
      mint,back?8:bibPaint,false,5));
    if(!back) {
      for(const [y,z] of [[20,53],[42,51]]) {
        sphere('button-rim',at([0,y,z]),body,[5.7,5.7,2.3],rib);
        sphere('button',at([0,y,z+1.4]),body,[4.6,4.6,2.2],cream);
        for(const s of [-1,1])sphere('button-hole',at([s*1.55,y,z+3.45]),body,[.78,.82,.32],[142,102,75]);
      }
    }
    for (const part of parts) {
      const key=(part.arm?'arm':'leg')+part.s;
      draw(key,root,limbFrame,garment(part));
      const palm=compose(limbFrame,part.handBasis);
      const local=p=>onLimb(add(part.tip,rotate(part.handBasis,p)));
      if(part.arm) {
        const col=part.lower?skin:muted, suffix=part.lower?'':'-grey';
        const inside=-part.s;
        const a=inside*.51;
        const thumbBasis=compose(palm,[[Math.cos(a),-Math.sin(a),0],[Math.sin(a),Math.cos(a),0],Z]);
        sphere('thumb'+suffix,local([inside*11.5,21,5.8]),thumbBasis,[6.1,9.2,6.8],col);
        for(let i=0;i<4;i++) {
          const dx=(i-1.5)*6.35;
          const edge=Math.abs(i-1.5)>1;
          sphere('finger'+i+suffix,local([dx,edge?30.2:33,edge?4.6:5.5]),palm,
            [edge?4.45:4.6,edge?6.7:7.2,edge?5.8:6.5],col);
        }
      }
    }
  }

  window.BM.createAvatar = canvas => {
    let gpu;
    try { gpu=renderer(canvas); } catch (err) { console.warn('3D renderer unavailable',err.message);gpu=null; }
    if (!gpu) return null;
    const motion=BM.createBabyMotion();
    let request=0,last=null;
    function animate(t) {
      request=0;
      const pose=motion.frame(last===null?16.67:t-last);
      if(!pose)return;
      gpu.draw(pose);
      if(pose.adjusting) {
        last=t;
        request=requestAnimationFrame(animate);
      } else last=null;
    }
    function freeze() {
      cancelAnimationFrame(request);
      request=0;
      last=null;
    }
    function stop() {
      freeze();
      motion.reset();
    }
    return {
      update(data) {
        motion.set(data);
        if (!request) request=requestAnimationFrame(animate);
      },
      freeze,
      stop,
      close() { stop(); gpu.close(); }
    };
  };
})();
