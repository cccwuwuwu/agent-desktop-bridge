import net from "node:net"; import fs from "node:fs"; import crypto from "node:crypto";
const [tool, argsFile, sourceId] = process.argv.slice(2);
const args = JSON.parse(fs.readFileSync(argsFile, "utf8"));
const p = fs.readdirSync("\\\\.\\pipe\\").find(n=>n.startsWith("codex-app-tools-"));
if (!p) { console.error("no pipe"); process.exit(1); }
const callId = "muse-" + crypto.randomUUID();
const payload = Buffer.from(JSON.stringify({id:1,jsonrpc:"2.0",method:"tools/call",params:{
  arguments: args, callerSource:"codex", callId, namespace:"codex_app",
  threadId: sourceId, tool, turnId: callId}}));
const header = Buffer.alloc(4); header.writeUInt32LE(payload.length);
const sock = net.connect("\\\\.\\pipe\\"+p); let buf=Buffer.alloc(0);
const to = setTimeout(()=>{console.error("timeout");process.exit(2)},30000);
sock.on("connect",()=>sock.write(Buffer.concat([header,payload])));
sock.on("data",d=>{buf=Buffer.concat([buf,d]); if(buf.length>=4){const s=buf.readUInt32LE(0);
 if(buf.length>=4+s){clearTimeout(to);console.log(buf.subarray(4,4+s).toString().slice(0,2000));sock.destroy();}}});
sock.on("error",e=>{console.error(e.message);process.exit(1)});
