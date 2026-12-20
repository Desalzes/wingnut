// Run from the repository root: node scripts/test_wingnut_gemini_sync.js
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const script = fs.readFileSync(path.join(__dirname,'wingnut_gemini_sync.gs'),'utf8');
const main = 'a'.repeat(40), queue = 'b'.repeat(40);
const file = (path, text, sha='c'.repeat(40)) => ({
  path, text, sha, type:'blob', mode:'100644', size:Buffer.byteLength(text)
});
const mainFiles = [file('README.md','hello'),file('results/db.sqlite','binary')];
const queueFiles = [...mainFiles,file('research/new.md','research','d'.repeat(40)),file('README.md','unmerged change','e'.repeat(40))];
const response = (text,status=200) => ({
  getResponseCode:()=>status,getContent:()=>Buffer.from(text),
  getContentText:()=>text
});
let value='', fail=false, missing=false, truncated=false, writes=0, triggers=[];
let title='Wingnut — Gemini live source mirror';
const ctx = vm.createContext({
  UrlFetchApp:{
    fetch(url) {
      if(url.includes('/commits/main')) return response(JSON.stringify({sha:main}));
      if(url.includes('/commits/')) return missing ? response('',404) : response(JSON.stringify({sha:queue}));
      if(url.includes('/git/trees/')) return response(JSON.stringify({
        truncated, tree:url.includes(main)? mainFiles : queueFiles
      }));
      throw Error('Unexpected URL: '+url);
    },
    fetchAll(requests) {
      return requests.map(({url})=>{
        const sha=url.includes(main)?main:queue;
        const p=url.split('/'+sha+'/')[1];
        const f=(sha===main?mainFiles:queueFiles).find(x=>x.path===p);
        return fail?response('bad',500):response(f.text);
      });
    }
  },
  DocumentApp:{getActiveDocument:()=>({
    getName:()=>title,getBody:()=>({getText:()=>value,setText:t=>{writes++;value=t;}}),saveAndClose(){}
  })},
  LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock(){}})},
  ScriptApp:{
    getProjectTriggers:()=>triggers.slice(),
    newTrigger:handler=>({timeBased:()=>({everyHours:n=>({create:()=>{
      assert.equal(n,6);const t={getHandlerFunction:()=>handler,getUniqueId:()=>String(triggers.length)};
      triggers.push(t);return t;
    }})})}),
    deleteTrigger:t=>{triggers=triggers.filter(x=>x!==t);}
  }
});
vm.runInContext(script,ctx);
const call = code=>vm.runInContext(code,ctx);
assert.match(call('installWingnutSync()'),/scheduled every 6 hours/);
assert.ok(value.includes('MAIN COMMIT: '+main));
assert.ok(value.includes('=== FILE: research/new.md'));
assert.ok(value.includes('OMITTED: results/db.sqlite'));
assert.ok(!value.includes('unmerged change'));
assert.equal(triggers.length,1);
assert.equal(call('syncWingnut()'),'Unchanged');
assert.equal(writes,1);
call('installWingnutSync()');assert.equal(triggers.length,1);
const saved=value;fail=true;
assert.throws(()=>call('syncWingnut()'),/Incomplete file/);assert.equal(value,saved);
fail=false;truncated=true;
assert.throws(()=>call('syncWingnut()'),/Truncated/);assert.equal(value,saved);
truncated=false;missing=true;
assert.match(call('syncWingnut()'),/Updated/);assert.ok(!value.includes('=== FILE: research/new.md'));
value='manual notes';assert.throws(()=>call('syncWingnut()'),/non-managed/);assert.equal(value,'manual notes');
title='Wrong title';assert.throws(()=>call('syncWingnut()'),/dedicated doc/);
call('uninstallWingnutSync()');assert.equal(triggers.length,0);
console.log('PASS: snapshot, pending research, omissions, idempotence, 6h trigger, failure and overwrite guards');
