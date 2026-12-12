export default {async fetch(req,env){
const url=new URL(req.url);
const json=(v,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json','Cache-Control':'no-store'}});
if(url.pathname==='/api/sync/status'){if(!req.headers.get('oai-authenticated-user-id'))return json({error:'请先登录'},401);return json({mode:'hosted',status:{error:'本地自动同步需要运行桌面同步助手；跨端档案暂通过备份交换。'}});}
if(url.pathname==='/api/workspace'){
 const user=req.headers.get('oai-authenticated-user-id');
 if(!user)return json({error:'请先登录后保存研究记录'},401);
 if(!env.BUCKET)return json({error:'云端存储暂不可用，请导出备份后重试'},503);
 const key='workspaces/'+encodeURIComponent(user)+'.json';
 if(req.method==='GET'){const o=await env.BUCKET.get(key);return json(o?{data:await o.json(),etag:o.etag}:{data:null,etag:null});}
 if(req.method==='PUT'){
 if(req.headers.get('origin')!==url.origin)return json({error:'来源校验失败'},403);
 const body=await req.text();if(body.length>5e6)return json({error:'项目超过 5MB，请拆分备份'},413);
 let payload;try{payload=JSON.parse(body)}catch{return json({error:'数据格式错误'},400)}
 if(!payload.data || payload.data.schema!==1 || !Array.isArray(payload.data.experiments))return json({error:'项目格式无效'},400);
 const result=await env.BUCKET.put(key,JSON.stringify(payload.data),{onlyIf:payload.etag?{etagMatches:payload.etag}:{etagDoesNotMatch:'*'},httpMetadata:{contentType:'application/json'}});
 if(!result)return json({error:'其他窗口已有更新，请导出当前备份后刷新以免覆盖'},409);
 return json({etag:result.etag});
 }
 return json({error:'不支持的请求'},405);
}
const asset=assets[url.pathname];if(asset)return new Response(asset.body,{headers:{'Content-Type':asset.type,'X-Content-Type-Options':'nosniff','Cache-Control':'no-cache'}});
return new Response('页面不存在',{status:404});
}};
