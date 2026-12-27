// Executed inside the network-isolated test instance, using its own socket.io-client.
const { io } = require("socket.io-client");
const { DatabaseSync } = require("node:sqlite");
const assert = require("node:assert/strict");
const input = JSON.parse(require("node:fs").readFileSync(0));
const db = new DatabaseSync("/app/data/kuma.db", {readOnly: true});
const socket = io("http://127.0.0.1:3001", {transports:["websocket"],reconnection:false});
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const timeout = setTimeout(() => process.exit(1),45000);

async function main() {
    assert.equal(input.telegramToken,"123456:unused-local-only");
    assert.equal(db.prepare("SELECT count(*) n FROM monitor").get().n,13);
    await new Promise(resolve => socket.once("loginRequired", resolve));
    const login = await socket.timeout(8000).emitWithAck("login", {username:"owner",password:input.password});
    assert(login.ok);
    const token = require("node:crypto").randomBytes(16).toString("hex");
    const result = await socket.timeout(8000).emitWithAck("add", {
        name:"Isolated pulse test", type:"push", active:true, pushToken:token,
        interval:5, retryInterval:5, maxretries:0, conditions:[],
        accepted_statuscodes:["200"], notificationIDList:{}
    });
    assert(result.ok);
    const latest = db.prepare("SELECT status FROM heartbeat WHERE monitor_id=? ORDER BY id DESC LIMIT 1");
    const url = "http://ingress:8080";
    const path = "/api/push/" + token;
    for (const route of ["/", "/dashboard", "/api/status-page", "/socket.io/", path]) {
        assert.equal((await fetch(url+route)).status,404);
    }
    const beat = async () => {
        const response = await fetch(url+path+"?status=down&msg=ignore",{method:"POST"});
        assert((await response.json()).ok);
        assert.equal(latest.get(result.monitorID)?.status,1);
    };
    await beat();
    for(let i=0;i<24 && latest.get(result.monitorID)?.status!==0;i++) await wait(750);
    assert.equal(latest.get(result.monitorID)?.status,0);
    await beat();
    console.log("OK: 13 checks persisted, ingress blocked UI and GET, heartbeat UP -> DOWN -> UP");
}

main().catch(e=>{ console.error("Smoke failed:",e.name,e.code);process.exitCode=1; })
    .finally(()=>{socket.close();db.close();clearTimeout(timeout);});
