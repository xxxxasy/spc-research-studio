// Standalone, dependency-free classical charts. All limits use frozen Phase I parameters.
export const Classic = (() => {
  const version = '1.0.0';
  const sources = {
    tests: 'https://support.minitab.com/en-us/minitab/help-and-how-to/minitab-environment/settings-and-defaults/control-charts-and-quality-tools/tests/',
    ewma: 'https://support.minitab.com/en-us/minitab/help-and-how-to/quality-and-process-improvement/control-charts/how-to/time-weighted-charts/ewma-chart/methods-and-formulas/ewma-chart/',
    cusum: 'https://support.minitab.com/en-us/minitab/help-and-how-to/quality-and-process-improvement/control-charts/how-to/time-weighted-charts/cusum-chart/methods-and-formulas/methods-and-formulas/',
    sigma: 'https://support.minitab.com/en-us/minitab/help-and-how-to/quality-and-process-improvement/control-charts/supporting-topics/estimating-variation/data-in-subgroups/'
  };
  const presets = [
    ['imr','I–MR','连续数据 · 每次一个观测','单值与相邻移动极差，适合逐次采样。','mr'],
    ['xbar-r','X̄–R','连续数据 · 小子组','每行一个合理子组，支持每组 2–10 个观测。','rbar'],
    ['xbar-s','X̄–S','连续数据 · 大子组','每行一个子组，以子组标准差监测离散程度。','sbar'],
    ['p','P','计数数据 · 不合格品比例','每行输入不合格品数与检查数量，可变样本量。','auto'],
    ['np','NP','计数数据 · 不合格品数','检查数量必须恒定，不合格品数不得超过检查数量。','auto'],
    ['c','C','计数数据 · 缺陷数','每行一个缺陷数，检验机会或暴露量必须相同。','auto'],
    ['u','U','计数数据 · 单位缺陷数','每行输入缺陷数与暴露量，可变暴露量。','auto'],
    ['ewma','EWMA','连续数据 · 小幅持续偏移','λ=0.2，L=3；默认采用随时间变化的控制限。','mr'],
    ['cusum','CUSUM','连续数据 · 小幅持续偏移','表格式双侧累积和，k=0.5、h=4，默认零起点。','mr']
  ].map(([id,name,category,description,estimator])=>({id,name,category,description,config:{chart:id,estimator,L:3,lambda:.2,k:.5,h:4,fir:0,direction:'both',ewmaLimits:'time',baselineMode:'phase1',baselineCount:20,mean:0,sigma:1,mrSpan:2,rules:id==='cusum'?[]:[1],ruleK:[3,9,6,14,2,4,15,8],role:'基准方法',engineVersion:version}}));
  const d2=[0,0,1.128,1.693,2.059,2.326,2.534,2.704,2.847,2.970,3.078];
  const d3=[0,0,.8525,.8884,.8798,.8641,.8480,.8332,.8198,.8078,.7971];
  const mean=a=>a.reduce((s,v)=>s+v,0)/a.length;
  const sd=a=>{const m=mean(a);return Math.sqrt(a.reduce((s,v)=>s+(v-m)**2,0)/(a.length-1));};
  const range=a=>Math.max(...a)-Math.min(...a);
  function logGamma(z){const p=[676.5203681218851,-1259.1392167224028,771.32342877765313,-176.61502916214059,12.507343278686905,-.13857109526572012,9.9843695780195716e-6,1.5056327351493116e-7];z--;let x=.99999999999980993;for(let i=0;i<p.length;i++)x+=p[i]/(z+i+1);const t=z+7.5;return .5*Math.log(2*Math.PI)+(z+.5)*Math.log(t)-t+Math.log(x);}
  const c4=n=>Math.sqrt(2/(n-1))*Math.exp(logGamma(n/2)-logGamma((n-1)/2));
  function config(input={}){
    const p=presets.find(p=>p.id===input.chart);if(!p)throw Error('请选择有效的经典控制图');
    const c={...structuredClone(p.config),...input};
    for(const key of ['L','lambda','k','h','fir','baselineCount','mean','sigma','mrSpan']){if(c[key]===''||c[key]===null||!Number.isFinite(Number(c[key])))throw Error('参数 '+key+' 必须为有限数字');c[key]=Number(c[key]);}
    if(!(c.L>0&&c.L<=6&&c.lambda>0&&c.lambda<=1&&c.k>0&&c.h>0&&c.fir>=0&&c.fir<c.h))throw Error('请检查 L (0,6]、λ (0,1]、正数 k/h 和起点 [0,h)');
    if(!['phase1','historical'].includes(c.baselineMode)||!['both','upper','lower'].includes(c.direction)||!['time','steady'].includes(c.ewmaLimits))throw Error('参数选项无效');
    if(!Number.isInteger(c.baselineCount)||c.baselineCount<2||!Number.isInteger(c.mrSpan)||c.mrSpan<2||c.mrSpan>10)throw Error('Phase I 至少 2 行；移动极差跨度为 2–10 的整数');
    if(!['auto','mr','rbar','sbar','pooled'].includes(c.estimator))throw Error('标准差估计方法无效');
    if(!Array.isArray(c.rules)||c.rules.some(r=>!Number.isInteger(r)||r<1||r>8))throw Error('判异规则无效');
    if(!Array.isArray(c.ruleK)||c.ruleK.length!==8)throw Error('判异规则敏感度无效');
    c.ruleK=c.ruleK.map(Number);const bounds=[[0,6],[7,11],[5,8],[12,14],[2,4],[3,6],[12,15],[6,10]];
    c.ruleK.forEach((v,i)=>{if(!Number.isFinite(v)||v<bounds[i][0]||v>bounds[i][1]||(i>0&&!Number.isInteger(v)))throw Error('判异规则敏感度超出支持范围');});c.ruleK[0]=c.L;
    const maxRule=c.chart==='cusum'?0:c.chart==='ewma'?1:['p','np','c','u'].includes(c.chart)?4:8;
    if(c.rules.some(r=>r>maxRule))throw Error('当前图型不支持所选判异规则');
    if(c.baselineMode==='historical'&&!['p','np','c','u'].includes(c.chart)&&c.sigma<=0)throw Error('历史标准差必须大于 0');
    if(c.baselineMode==='historical'&&['p','np','c','u'].includes(c.chart)&&(c.mean<0||(['p','np'].includes(c.chart)&&c.mean>1)))throw Error('历史比例须在 [0,1]；历史缺陷均值/率须非负');
    return c;
  }
  function parse(text,chart){
    const lines=text.trim().split(/\r?\n/).filter(s=>s.trim());if(!lines.length||lines.length>10000)throw Error('请输入 1–10000 行数值数据，不含表头');
    return lines.map((line,i)=>{const tokens=line.trim().split(/[,，;；\t ]+/);if(/(^|[,，;；])\s*([,，;；]|$)/.test(line)||tokens.some(t=>!t))throw Error('第 '+(i+1)+' 行有缺失值');const row=tokens.map(Number);if(row.some(v=>!Number.isFinite(v)))throw Error('第 '+(i+1)+' 行含非数值，请移除表头并处理缺失值');return row;});
  }
  function testPoints(points,c,maxRule=8){
    const zs=points.map(p=>p.spread>0?(p.value-p.center)/p.spread:p.value===p.center?0:Math.sign(p.value-p.center)*Infinity);
    return points.map((p,i)=>{
      const hits=[];const side=arr=>c.direction==='upper'?arr.every(x=>x>0):c.direction==='lower'?arr.every(x=>x<0):arr.every(x=>x>0)||arr.every(x=>x<0);
      for(const r of c.rules.filter(r=>r<=maxRule)){
        const k=c.ruleK[r-1],n=r===5||r===6?k+1:r===1?1:k;
        if(i+1<n)continue;const z=zs.slice(i-n+1,i+1),v=points.slice(i-n+1,i+1).map(p=>p.value);let hit=false;
        if(r===1)hit=(c.direction!=='lower'&&p.value>p.upper)||(c.direction!=='upper'&&p.value<p.lower);
        if(r===2)hit=side(z);
        if(r===3)hit=v.every((x,j)=>j===0||x>v[j-1])||v.every((x,j)=>j===0||x<v[j-1]);
        if(r===4)hit=v.slice(1).every((x,j)=>x!==v[j]&&(j===0||(x-v[j])*(v[j]-v[j-1])<0));
        if(r===5||r===6){const limit=r===5?2:1;hit=(c.direction!=='lower'&&z.filter(x=>x>limit).length>=k)||(c.direction!=='upper'&&z.filter(x=>x< -limit).length>=k);}
        if(r===7)hit=z.every(x=>Math.abs(x)<1);
        if(r===8)hit=z.every(x=>Math.abs(x)>1)&&z.some(x=>x>0)&&z.some(x=>x<0);
        if(hit)hits.push(r);
      }return {...p,rules:hits,alarm:hits.length>0};
    });
  }
  function run(input,raw){
    const c=config(input),rows=typeof raw==='string'?parse(raw,c.chart):structuredClone(raw);
    if(!Array.isArray(rows)||!rows.length||rows.length>10000||rows.some(r=>!Array.isArray(r)||!r.length||r.length>1000||r.some(v=>typeof v!=='number'||!Number.isFinite(v))))throw Error('数据须为非空的有限数字二维数组，每组最多 1000 个观测');
    const attr=['p','np','c','u'].includes(c.chart),group=['xbar-r','xbar-s'].includes(c.chart),countPair=['p','np','u'].includes(c.chart);
    rows.forEach((r,i)=>{if((countPair&&r.length!==2)||(!countPair&&!group&&r.length!==1)||(group&&r.length<2))throw Error('第 '+(i+1)+' 行的数据列数不符合图型');if(c.chart==='xbar-r'&&r.length>10)throw Error('X̄–R 支持子组大小 2–10；较大子组请选 X̄–S');if(attr&&(!Number.isInteger(r[0])||r[0]<0))throw Error('计数必须为非负整数');if(countPair&&(!(r[1]>0)||(['p','np'].includes(c.chart)&&(!Number.isInteger(r[1])||r[0]>r[1]))))throw Error('检查数量须为正整数且不少于不合格品数；U 图暴露量须为正数');});
    if(c.chart==='np'&&rows.some(r=>r[1]!==rows[0][1]))throw Error('NP 图要求检查数量恒定，请改用 P 图');
    const offset=c.baselineMode==='phase1'?c.baselineCount:0;if(offset>=rows.length)throw Error('Phase I 行数必须小于总行数，请保留监测数据');const base=rows.slice(0,offset),monitor=rows.slice(offset);
    let mu=c.mean,sigma=c.sigma,estimator='历史参数';
    if(offset){
      if(attr){mu=countPair?base.reduce((s,r)=>s+r[0],0)/base.reduce((s,r)=>s+r[1],0):mean(base.map(r=>r[0]));estimator='Phase I 汇总比率 / 平均计数';}
      else {mu=mean(base.flat());estimator=c.estimator;if(estimator==='auto')estimator=group?(c.chart==='xbar-r'?'rbar':'sbar'):'mr';
        if(group){if(estimator==='rbar'){if(base.some(r=>r.length>10))throw Error('R̄ 估计仅支持 2–10 个观测的子组');sigma=mean(base.map(r=>range(r)/d2[r.length]));}else if(estimator==='sbar')sigma=mean(base.map(r=>sd(r)/c4(r.length)));else if(estimator==='pooled'){const df=base.reduce((s,r)=>s+r.length-1,0);sigma=Math.sqrt(base.reduce((s,r)=>s+(r.length-1)*sd(r)**2,0)/df)/c4(df+1);}else throw Error('子组图请选择 R̄、S̄ 或合并标准差');}
        else {if(estimator!=='mr')throw Error('单值数据请选择平均移动极差估计');if(base.length<c.mrSpan)throw Error('Phase I 长度小于移动极差跨度');sigma=mean(base.slice(c.mrSpan-1).map((_,i)=>range(base.slice(i,i+c.mrSpan).flat())))/d2[c.mrSpan];}
      }
    }
    if(attr){if(mu<0||(['p','np'].includes(c.chart)&&mu>1))throw Error('历史比例须在 [0,1]，历史缺陷均值/率须非负');sigma=null;}else if(!(sigma>0)||!Number.isFinite(sigma))throw Error('估计标准差为零或无效，请检查 Phase I 数据或输入历史参数');
    const point=(index,value,center,spread,clip=false,max=Infinity)=>({index,value,center,spread,lower:clip?Math.max(0,center-c.L*spread):center-c.L*spread,upper:Math.min(max,center+c.L*spread)});
    const charts=[];const add=(name,pts,max=8)=>charts.push({name,points:testPoints(pts,c,max)});
    if(attr){add(c.chart.toUpperCase(),monitor.map((r,i)=>{let value=r[0],center=mu,spread=Math.sqrt(mu),cap=Infinity;if(c.chart==='p'){value=r[0]/r[1];spread=Math.sqrt(mu*(1-mu)/r[1]);cap=1;}if(c.chart==='np'){center=mu*r[1];spread=Math.sqrt(r[1]*mu*(1-mu));cap=r[1];}if(c.chart==='u'){value=r[0]/r[1];spread=Math.sqrt(mu/r[1]);}return point(offset+i+1,value,center,spread,true,cap);}),4);}
    else if(c.chart==='cusum'){let plus=c.fir,minus=c.fir;const up=[],down=[];monitor.forEach((r,i)=>{const z=(r[0]-mu)/sigma;plus=Math.max(0,plus+z-c.k);minus=Math.max(0,minus-z-c.k);up.push({...point(offset+i+1,plus,0,1),lower:0,upper:c.h,alarm:plus>c.h,rules:plus>c.h?['H']:[]});down.push({...point(offset+i+1,-minus,0,1),lower:-c.h,upper:0,alarm:minus>c.h,rules:minus>c.h?['H']:[]});});if(c.direction!=='lower')charts.push({name:'CUSUM C⁺（标准差单位）',points:up});if(c.direction!=='upper')charts.push({name:'CUSUM C⁻（标准差单位）',points:down});}
    else if(c.chart==='ewma'){let z=mu;add('EWMA',monitor.map((r,i)=>{z=c.lambda*r[0]+(1-c.lambda)*z;const spread=sigma*Math.sqrt(c.lambda/(2-c.lambda)*(c.ewmaLimits==='time'?1-(1-c.lambda)**(2*(i+1)):1));return point(offset+i+1,z,mu,spread);}),1);}
    else if(group){add('X̄',monitor.map((r,i)=>point(offset+i+1,mean(r),mu,sigma/Math.sqrt(r.length))));if(c.chart==='xbar-r')add('R',monitor.map((r,i)=>point(offset+i+1,range(r),d2[r.length]*sigma,d3[r.length]*sigma,true)),4);else add('S',monitor.map((r,i)=>point(offset+i+1,sd(r),c4(r.length)*sigma,Math.sqrt(1-c4(r.length)**2)*sigma,true)),4);}
    else {add('I',monitor.map((r,i)=>point(offset+i+1,r[0],mu,sigma)));const pts=[];for(let i=Math.max(offset,c.mrSpan-1);i<rows.length;i++)pts.push(point(i+1,range(rows.slice(i-c.mrSpan+1,i+1).flat()),d2[c.mrSpan]*sigma,d3[c.mrSpan]*sigma,true));add('MR',pts,4);}
    if(!Number.isFinite(mu)||charts.some(ch=>ch.points.some(p=>['value','center','spread','lower','upper'].some(k=>!Number.isFinite(p[k])))))throw Error('数值超出计算范围，请调整数据单位');
    return {engineVersion:version,config:c,estimated:{mean:mu,sigma,estimator,phase1Rows:offset},charts,warnings:[...(offset&&offset<20?['Phase I 少于 20 个子组 / 观测，参数估计可能不稳定。']:[]),...(attr&&(mu===0||(['p','np'].includes(c.chart)&&mu===1))?['基准率处于边界，控制限退化；需更多基准数据或适用的历史率。']:[]),'默认假设过程观测独立；自相关、过度离散会影响判异。','此实现参考 Minitab 设置，未与 Minitab 软件逐项数值认证。']};
  }
  return {version,sources,presets,config,parse,run,c4};
})();
