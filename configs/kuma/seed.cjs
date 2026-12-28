// Version-specific bootstrap for Uptime Kuma 2.5.13. Only use on the dedicated instance.
// Feed the root-only configuration on stdin. Never print tokens or received payloads.
const { io } = require("socket.io-client");
const fs = require("node:fs");
const check = require("node:assert/strict");
const opts = { transports: ["websocket"], reconnection: true, reconnectionAttempts: 10, reconnectionDelayMax: 2000 };
const socket = io("http://127.0.0.1:3001", opts);
let inventory, notifications;
socket.on("monitorList", list => { inventory = Object.values(list); });
socket.on("notificationList", list => { notifications = Object.values(list); });
let stage = "connect";
const timeout = setTimeout(() => { console.error("Timeout at", stage); process.exit(1); }, 60000);

async function call(event, ...args) {
    stage = event;
    const result = await socket.timeout(15000).emitWithAck(event, ...args);
    if (event === "needSetup") return result;
    if (!result || !result.ok) throw Error(event);
    return result;
}

const web = "https://kynnet.space";
const publicChecks = [
    ["Сайт", { type: "keyword", url: web + "/web/", keyword: "KYN VPN" }],
    ["Каталог тарифов", { type: "keyword", url: web + "/web/api/config", keyword: '"plans"' }],
    ...[443, 8443].map(port => ["Подписки " + port, {
        type: "keyword", url: "https://sub.kynnet.space:" + port + "/healthz", keyword: '"ok"'
    }]),
    ["Мост TCP 2087", { type: "port", hostname: "kynnet.space", port: 2087 }]
];
const push = {
    origin: "HEL1 · сигнал сервера",
    api: "HEL1 · API / PostgreSQL / NATS",
    worker: "HEL1 · обработчик очереди",
    xray: "HEL1 · Xray / XUI",
    backup: "HEL1 · свежесть дампа",
    reporter: "HEL1 · цикл мониторинга",
    reports: "HEL1 · доставка отчётов",
    bridge: "MOW2 · HAProxy"
};

async function run() {
    const ru1 = process.argv.includes("--ru1");
    const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
    const smoke = process.argv.includes("--smoke");
    stage = "validate";
    check(cfg.password.length >= 24);
    if (ru1) {
        for (const id of ["host", "vpn"]) {
            check(/^[0-9a-f]{32}$/.test(cfg.ru1[id]));
            check(!Object.values(cfg.tokens).includes(cfg.ru1[id]));
        }
        check(cfg.ru1.host !== cfg.ru1.vpn);
    }
    check.equal(new Set(Object.values(cfg.tokens)).size, Object.keys(push).length);
    for (const id of Object.keys(push)) check(/^[0-9a-f]{32}$/.test(cfg.tokens[id]));
    if (!smoke) {
        check(/^\d+:[A-Za-z0-9_-]+$/.test(cfg.telegramToken));
        check(/^[1-9]\d+$/.test(cfg.chatId));
    }
    // Kuma awaits sendInfo after connect, before binding needSetup and login.
    // loginRequired is emitted only after all request handlers are registered.
    stage = "wait for loginRequired";
    await new Promise(resolve => socket.once("loginRequired", resolve));
    socket.io.reconnection(false);
    if (await call("needSetup")) {
        check(!ru1);
        await call("setup", "owner", cfg.password);
    }
    await call("login", { username: "owner", password: cfg.password });
    await call("getMonitorList");
    stage = "inventory";
    check(inventory && notifications);
    const name = "VPNHub Telegram";
    const matches = notifications.filter(n => n.name === name);
    check(matches.length <= 1);
    let channel = matches[0]?.id;
    if (ru1) check(channel);
    if (!channel) {
        const telegram = { type: "telegram", name, isDefault: false, applyExisting: false,
            telegramChatID: String(cfg.chatId), telegramBotToken: cfg.telegramToken,
            telegramProtectContent: true };
        channel = (await call("addNotification", telegram, null)).id;
    }
    check(channel);
    const definitions = ru1 ? [
        ["RU1 · Москва · сигнал сервера", {type:"push", interval:180, maxretries:0, pushToken:cfg.ru1.host}],
        ["RU1 · Москва · VPN до HEL1", {type:"push", interval:660, maxretries:0, pushToken:cfg.ru1.vpn}]
    ] : publicChecks.concat(Object.entries(push).map(([id, title]) =>
        [title, { type: "push", interval: 240, maxretries: 0, pushToken: cfg.tokens[id] }]));
    let created = 0;
    for (const [label, fields] of definitions) {
        const monitorName = "VPNHub · " + label;
        const old = inventory.filter(m => m.name === monitorName);
        stage = "check " + label;
        check(old.length <= 1);
        if (old.length) {
            // Do not overwrite operator changes or silently rotate push URLs.
            const m = old[0];
            check.equal(m.type, fields.type);
            if (ru1) check(m.interval === fields.interval && m.maxretries === 0 && m.active);
            if (fields.pushToken) check.equal(m.pushToken, fields.pushToken);
            if (fields.url) check.equal(m.url, fields.url);
            check(m.notificationIDList[channel]);
            continue;
        }
        await call("add", { name: monitorName, interval: 60, retryInterval: 30,
            maxretries: 2, resendInterval: 0, timeout: 12, method: "GET",
            accepted_statuscodes: ["200"], maxredirects: 0, ignoreTls: false,
            expiryNotification: Boolean(fields.url), conditions: [],
            notificationIDList: { [channel]: true }, active: true, ...fields });
        created++;
    }
    await call("getMonitorList");
    for (const [label, fields] of definitions) {
        const match = inventory.filter(m => m.name === "VPNHub · " + label);
        stage = "confirm " + label;
        check.equal(match.length, 1);
        check(match[0].active && match[0].notificationIDList[channel]);
        check.equal(match[0].type, fields.type);
        if (fields.pushToken) check.equal(match[0].pushToken, fields.pushToken);
    }
    console.log("Verified monitors:", definitions.length, "created:", created);
}

run().catch(() => { console.error("Bootstrap failed at", stage); process.exitCode = 1; })
    .finally(() => { clearTimeout(timeout); socket.close(); });
