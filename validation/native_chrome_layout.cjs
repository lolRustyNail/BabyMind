// Synthetic demo only. Checks the WebView2-specific HTML drag/reservation layout;
// operating-system caption hits are tested independently by the native host QA.
'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const url=fs.readFileSync(0,'utf8').trim();
assert.match(url,/^http:\/\/127\.0\.0\.1:\d+\//);

function setupNative() {
  function apply() {
    const root=document.documentElement;
    if(!root) return false;
    root.classList.add('bm-native-window');
    root.style.setProperty('--bm-caption-width','150px');
    root.style.setProperty('--bm-caption-height','32px');
    return true;
  }
  if(!apply()) {
    const observer=new MutationObserver(()=>{if(apply()) observer.disconnect();});
    observer.observe(document,{childList:true,subtree:true});
  }
}

async function captionSafety(page, width=150, height=32) {
  const geometry=await page.evaluate(({width,height})=>{
    const intersects=(r,s)=>r.right>s.left+.5 && r.left<s.right-.5 &&
      r.bottom>s.top+.5 && r.top<s.bottom-.5;
    const caption={left:innerWidth-width,right:innerWidth,top:0,bottom:height};
    const elements=[...document.querySelectorAll('a,button,input,select,textarea,summary,[role=button],[tabindex]')];
    const collisions=elements.filter(el=>{
      if(!el.getClientRects().length||getComputedStyle(el).visibility==='hidden')return false;
      let b=el.getBoundingClientRect();
      let r={left:b.left,right:b.right,top:b.top,bottom:b.bottom};
      // A scrolled content child may have geometry outside its scrollport;
      // intersect it with all clipping ancestors before assessing visibility.
      for(let p=el.parentElement;p;p=p.parentElement){
        const st=getComputedStyle(p), box=p.getBoundingClientRect();
        if(/auto|scroll|hidden|clip/.test(st.overflowX)){
          r.left=Math.max(r.left,box.left);r.right=Math.min(r.right,box.right);
        }
        if(/auto|scroll|hidden|clip/.test(st.overflowY)){
          r.top=Math.max(r.top,box.top);r.bottom=Math.min(r.bottom,box.bottom);
        }
      }
      return r.right>r.left&&r.bottom>r.top&&intersects(r,caption);
    }).map(el=>el.id||el.getAttribute('data-route')||el.tagName);
    const app=document.querySelector('.app'), main=document.querySelector('.main');
    return {
      collisions,
      viewportWidth:innerWidth,
      bodyWidth:document.body.scrollWidth,
      appWidth:app.scrollWidth,
      mainWidth:main.clientWidth,
      headerTop:Math.round(document.querySelector('.topbar').getBoundingClientRect().top),
    };
  },{width,height});
  assert.deepEqual(geometry.collisions,[],'HTML control(s) overlap native caption '+JSON.stringify(geometry));
  assert.ok(geometry.bodyWidth<=geometry.viewportWidth,'body overflows');
  assert.ok(geometry.appWidth<=geometry.viewportWidth,'native app overflows');
  return geometry;
}
async function region(page, selector) {
  return page.locator(selector).first().evaluate(el=>{
    const style=getComputedStyle(el);
    return style.getPropertyValue('app-region')||style.getPropertyValue('-webkit-app-region')||style.webkitAppRegion||'none';
  });
}

(async()=>{
  const browser=await chromium.launch({headless:true,args:['--mute-audio'],
    executablePath:process.env.BABYMIND_QA_BROWSER||'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const native=await browser.newPage({viewport:{width:1320,height:860}});
    native.setDefaultTimeout(10000);
    const errors=[], forbidden=[];
    native.on('pageerror',e=>errors.push(e.message));
    native.on('request',r=>{
      if(/\/api\/(frame|audio\/)/.test(r.url()) ||
        (r.url().startsWith('http')&&!r.url().startsWith(new URL(url).origin+'/')))forbidden.push(r.url().split('?')[0]);
    });
    await native.addInitScript(setupNative);
    await native.goto(url+'#/system');
    await native.waitForSelector('html.bm-native-window');
    assert.ok(await native.evaluate(async()=> (await BM.api('/api/system')).demo),'must run only against demo');
    assert.equal(await region(native,'.brand'),'drag');
    assert.equal(await region(native,'.topbar'),'drag');
    assert.equal(await region(native,'#themeSel'),'no-drag');
    assert.equal(await region(native,'#bell'),'no-drag');
    if(await native.locator('#deskOpen').isVisible()) assert.equal(await region(native,'#deskOpen'),'no-drag');
    assert.notEqual(await region(native,'.nav-btn'),'drag');
    for(const [w,h,caption] of [[1320,860,150],[1100,750,166],[980,660,180],[740,820,200],[600,720,150],[480,640,150]]){
      await native.setViewportSize({width:w,height:h});
      await native.evaluate(n=>document.documentElement.style.setProperty('--bm-caption-width',n+'px'),caption);
      const before=await captionSafety(native,caption,32);
      // Scrolling the app cannot move the header (or nav) under the sysbuttons.
      await native.locator('#view').evaluate(el=>{el.scrollTop=el.scrollHeight});
      const after=await captionSafety(native,caption,32);
      assert.equal(after.headerTop,before.headerTop);
      await native.locator('#view').evaluate(el=>{el.scrollTop=0});
      if(w===740){
        assert.ok(await native.locator('.native-caption-drag').isVisible());
        assert.equal(await region(native,'.native-caption-drag'),'drag');
        await native.locator('.side').evaluate(el=>{el.scrollTop=el.scrollHeight});
        await captionSafety(native,caption,32);
        await native.locator('.side').evaluate(el=>{el.scrollTop=0});
      }
      if(w===980){
        await native.screenshot({path:'outputs/host_app/native-caption-980.png'});
      }
    }
    await native.setViewportSize({width:1320,height:860});
    await native.evaluate(()=>document.documentElement.style.setProperty('--bm-caption-width','150px'));
    await native.selectOption('#themeSel','day');
    await native.waitForSelector('#toast[hidden]',{state:'attached'});
    await native.screenshot({path:'outputs/host_app/native-caption-day.png'});
    await native.selectOption('#themeSel','night');
    assert.equal(await native.locator('html').getAttribute('data-theme'),'night');
    await captionSafety(native);
    await native.waitForSelector('#toast[hidden]',{state:'attached'});
    await native.screenshot({path:'outputs/host_app/native-caption-night.png'});
    await native.selectOption('#themeSel','day');
    // Keyboard remains functional; focus is never captured by the drag regions.
    await native.locator('#bell').focus();
    await native.keyboard.press('Enter');
    await native.waitForFunction(()=>location.hash.startsWith('#/alerts'));
    if(await native.locator('#deskOpen').isVisible()){
      await native.locator('#deskOpen').focus();
      await native.keyboard.press('Enter');
      await native.locator('#deskPanel[open]').waitFor();
      await captionSafety(native);
      await native.locator('#deskClose').click();
    }
    await native.click('[data-route="/nursery"]');
    await native.waitForSelector('#avatar:not([hidden])');
    await native.setViewportSize({width:980,height:660});
    await native.click('#expandView');
    await native.waitForSelector('.live-card.expanded');
    assert.ok(await native.locator('.native-caption-drag').isVisible());
    assert.equal(await region(native,'.native-caption-drag'),'drag');
    const expanded=await native.locator('.live-card.expanded').boundingBox();
    assert.ok(expanded.y>=32,'expanded watch covers native caption');
    await captionSafety(native);
    // Fullscreen watch can still be exited by its existing keyboard control.
    await native.keyboard.press('Escape');
    await native.waitForSelector('.live-card:not(.expanded)');
    await captionSafety(native);
    assert.deepEqual(forbidden,[],'no live preview or audio calls permitted');

    // The ordinary Chromium/browser fallback must not use the native styles.
    const fallback=await browser.newPage({viewport:{width:390,height:820}});
    await fallback.goto(url+'#/system');
    assert.ok(!await fallback.locator('html').evaluate(el=>el.classList.contains('bm-native-window')));
    assert.notEqual(await region(fallback,'.topbar'),'drag');
    assert.ok(await fallback.locator('.native-caption-drag').isHidden());
    assert.ok(await fallback.evaluate(()=>document.body.scrollWidth<=innerWidth));
    await fallback.screenshot({path:'outputs/host_app/browser-fallback-390.png'});
    assert.deepEqual(errors,[]);
    console.log('PASS native caption reservation, scrolling, expanded-watch clearance, drag/no-drag roles, keyboard controls, day/night, 480/600/740/980/1100/1320 native and 390 browser fallback.');
  }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
