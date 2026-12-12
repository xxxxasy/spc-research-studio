import {test} from 'node:test';import assert from 'node:assert/strict';import {random,runs,simulate,validate} from '../src/simulation.js';
const c={model:'独立正态过程',distribution:'标准正态分布',phi:.3,lambda:.2,k:.5,horizon:2000,reps:100,seed:42,target:100,shifts:[.3,1],methods:['Shewhart','EWMA'],fault:'均值阶跃',dim:1};
test('随机流与运行长度可复现',()=>{assert.deepEqual(runs(c,'EWMA',2.5,.3,100,12),runs(c,'EWMA',2.5,.3,100,12));assert.notEqual(random(1)(),random(2)());});
test('已知正态 Shewhart 三西格玛 ARL 合理',()=>{let r=runs({...c,horizon:10000},'Shewhart',3,0,5000,123);assert.ok(r.mean>340&&r.mean<400);assert.equal(r.censored,0);});
test('截断未报警正确计入漏报率',()=>{let r=runs({...c,horizon:20},'Shewhart',100,0,100,12);assert.equal(r.mean,20);assert.equal(r.censored,1);assert.equal(r.early,0);});
test('校准与独立评价，以及偏移灵敏度',()=>{const r=simulate(c);assert.equal(r.length,4);for(let m of c.methods){const rows=r.filter(x=>x.method===m);assert.ok(Math.abs(rows[0].arl0-100)<45);assert.ok(rows[0].arl1>rows[1].arl1);assert.ok(rows[0].h>0);assert.equal(rows[0].source,'真实模拟');}});
test('拒绝不支持的模型与维数',()=>{assert.throws(()=>validate({...c,model:'VAR(2) 过程'}));assert.throws(()=>validate({...c,dim:3}));assert.throws(()=>validate({...c,fault:'传播型异常'}));});
