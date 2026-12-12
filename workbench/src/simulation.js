export function random(seed){let a=seed>>>0;return()=>{a+=0x6D2B79F5;let t=a;t=Math.imul(t^t>>>15,t|1);t^=t+Math.imul(t^t>>>7,t|61);return ((t^t>>>14)>>>0)/4294967296;}}
export function sampler(seed,distribution){const rand=random(seed);const normal=()=>Math.sqrt(-2*Math.log(Math.max(rand(),1e-12)))*Math.cos(2*Math.PI*rand());return()=>{if(distribution==='t 分布（自由度 5）'){let v=0;for(let j=0;j<5;j++){let z=normal();v+=z*z;}return normal()/Math.sqrt(v/5)*Math.sqrt(3/5);}return normal();};}
export function runs(config,method,h,delta,reps,seed){const draw=sampler(seed,config.distribution),phi=config.model==='AR(1) 过程'?Number(config.phi):0,noise=Math.sqrt(1-phi*phi),lambda=Number(config.lambda),k=Number(config.k),horizon=Number(config.horizon);let values=[],censored=0,early=0;for(let r=0;r<reps;r++){let latent=0,z=0,plus=Number(config.cusumHeadstart||0),minus=Number(config.cusumHeadstart||0);for(let b=0;b<150;b++)latent=phi*latent+noise*draw();let rl=horizon,alarm=false;for(let t=1;t<=horizon;t++){latent=phi*latent+noise*draw();let x=latent;if(config.fault==='方差膨胀')x*=1+delta;else if(config.fault==='渐进漂移')x+=delta*t/50;else x+=delta;let stat;if(method==='EWMA'){z=lambda*x+(1-lambda)*z;stat=Math.abs(z)/Math.sqrt(lambda/(2-lambda)*(config.ewmaLimits==='time'?1-(1-lambda)**(2*t):1));}else if(method==='CUSUM'){plus=Math.max(0,plus+x-k);minus=Math.max(0,minus-x-k);stat=Math.max(plus,minus);}else stat=Math.abs(x);if(stat>h){rl=t;alarm=true;break;}}values.push(rl);if(!alarm)censored++;if(alarm&&rl<=Math.min(100,horizon))early++;}const mean=values.reduce((a,b)=>a+b,0)/reps,sd=Math.sqrt(values.reduce((a,b)=>a+(b-mean)**2,0)/(reps-1)),se=sd/Math.sqrt(reps);return {mean,sd,se,low:Math.max(1,mean-1.96*se),high:mean+1.96*se,censored:censored/reps,early:early/reps};}
export function validate(c){
const mode=c.limitMode||'calibrated';if(!['fixed','calibrated'].includes(mode))throw Error('控制限方案无效');
if(c.ewmaLimits&&!['time','steady'].includes(c.ewmaLimits))throw Error('EWMA 控制限方案无效');
if(!['phi','lambda','k','horizon','reps','target','seed'].every(k=>Number.isFinite(Number(c[k]))))throw Error('参数必须为有限数值');
const head=Number(c.cusumHeadstart||0);if(!Number.isFinite(head)||head<0||head>=100)throw Error('CUSUM 起点须在 [0,100)');
if(mode==='fixed'){for(const m of c.methods){const h=Number(c.fixedLimits?.[m]??c['fixed'+m]);if(!(h>0)||!Number.isFinite(h))throw Error('固定控制限必须为正数');if(m==='CUSUM'&&head>=h)throw Error('CUSUM 起点必须小于固定决策界限');}}
if(+c.dim!==1)throw Error('内置引擎仅支持单变量；多变量请外部计算并导入结果');if(!['均值阶跃','方差膨胀','渐进漂移'].includes(c.fault))throw Error('该故障类型请使用外部计算并导入结果');if(!['独立正态过程','AR(1) 过程'].includes(c.model))throw Error('该模型请使用外部计算并导入结果');if(!['标准正态分布','t 分布（自由度 5）'].includes(c.distribution))throw Error('该分布暂不支持内置计算');if(!c.methods.length||c.methods.some(m=>!['Shewhart','EWMA','CUSUM'].includes(m)))throw Error('内置计算支持 Shewhart、EWMA、CUSUM；其他方法请外部计算');if(!Number.isInteger(+c.reps)||c.reps<100||c.reps>2000)throw Error('内置计算重复次数需为 100—2000');if(c.target<50||c.target>1000)throw Error('内置计算目标 ARL₀ 需为 50—1000');if(!Number.isInteger(+c.horizon)||c.horizon<c.target*10||c.horizon>20000)throw Error('截断长度需至少为目标 ARL₀ 的 10 倍，且不超过 20000');if(Math.abs(c.phi)>=.95||!(c.lambda>0&&c.lambda<=1)||!(c.k>0))throw Error('请检查 AR 系数、λ 和 k');if(!Number.isSafeInteger(+c.seed)||c.seed<0||c.seed>4294967295)throw Error('种子须为 0—4294967295 的整数');if(c.shifts.length>12||!c.shifts.length||c.shifts.some(x=>!Number.isFinite(x)||x<=0||x>10))throw Error('偏移需为 0—10 内的正数，最多 12 个');}
export function simulate(config,progress=()=>{}){
  validate(config);const results=[],n=+config.reps,seed=+config.seed,steps=config.methods.length,limitMode=config.limitMode||'calibrated';
  for(let mi=0;mi<steps;mi++){
    const method=config.methods[mi],start=performance.now();let h;
    if(limitMode==='fixed'){
      h=Number(config.fixedLimits?.[method]??config['fixed'+method]);
      progress({percent:Math.round(mi/steps*100),message:`按固定参数评价 ${method}（h=${h}）`});
    }else{
      let lo=method==='CUSUM'?Math.max(.01,Number(config.cusumHeadstart||0)+.0001):.01,hi=method==='CUSUM'?100:20;
      const calN=Math.min(n,500);
      if(runs(config,method,hi,0,calN,seed+1000+mi).mean<config.target||runs(config,method,lo,0,calN,seed+1000+mi).mean>config.target)throw Error('当前初始化与参数下目标 ARL₀ 不在搜索区间，请调整参数');
      for(let j=0;j<17;j++){h=(lo+hi)/2;const r=runs(config,method,h,0,calN,seed+1000+mi);if(r.mean<config.target)lo=h;else hi=h;progress({percent:Math.round((mi+(j+1)/24)/steps*100),message:`正在校准 ${method} 控制限（${j+1}/17）`});}
      h=(lo+hi)/2;
    }
    const ic=runs(config,method,h,0,n,seed+100000+mi);
    for(let d=0;d<config.shifts.length;d++){
      const delta=config.shifts[d],ooc=runs(config,method,h,delta,n,seed+200000+mi*1000+d*37);
      results.push({method,delta,h,limitMode,arl0:ic.mean,arl1:ooc.mean,sdrl:ooc.sd,se:ooc.se,low:ooc.low,high:ooc.high,arl0Low:ic.low,arl0High:ic.high,falseRate:ic.early,missRate:ooc.censored,icCensored:ic.censored,delay:ooc.mean,time:(performance.now()-start)/1000,source:'真实模拟',n,horizon:+config.horizon,fault:config.fault,target:+config.target,validated:limitMode==='calibrated'&&Math.abs(ic.mean-config.target)/config.target<=.1});
    }
    progress({percent:Math.round((mi+1)/steps*100),message:`${method} 评价完成`});
  }return results;
}
if(typeof self!=='undefined'&&typeof document==='undefined')self.onmessage=e=>{try{self.postMessage({type:'done',results:simulate(e.data,p=>self.postMessage({type:'progress',...p}))});}catch(error){self.postMessage({type:'error',message:error.message});}};
