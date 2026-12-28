# Sourced by the deployment and the isolated test. Compose binds individual
# files by inode. After tar replaces a file the live mount can still be stale.
# Pass the reviewed source from disk and keep credentials on stdin only.
seed_kuma() {
    local source
    source=$(cat configs/kuma/seed.cjs) || return 1
    [[ -n "$source" ]] || return 1
    dc exec -T -w /app kuma node -e "$source" -- "$@"
}

verify_ru1() {
    dc exec -T -w /app kuma node -e '
      const db = new (require("node:sqlite").DatabaseSync)("/app/data/kuma.db", {readOnly: true});
      const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
      const lookup = db.prepare(`SELECT m.id FROM monitor m
        JOIN monitor_notification mn ON mn.monitor_id=m.id
        JOIN notification n ON n.id=mn.notification_id
        WHERE m.active=1 AND m.type=? AND m.push_token=? AND m.interval=?
        AND m.maxretries=0 AND n.active=1 AND n.name=?`);
      const tokens = [cfg.host, cfg.vpn];
      if (new Set(tokens).size !== 2 || !tokens.every(t => /^[0-9a-f]{32}$/.test(t))) process.exit(1);
      for (const [token, interval] of [[cfg.host,180], [cfg.vpn,660]]) {
          if (lookup.all("push", token, interval, "VPNHub Telegram").length !== 1) process.exit(1);
      }
      console.log("RU1: both push monitors and notification links verified");' < "$1/ru1.json"
}

enroll_ru1() {
    local dir=$1
    shift
    if [[ ! -e "$dir/ru1-verified" ]]; then
        # The previous ru1-configured flag could be set by an old script that
        # only checked the original 13 monitors. Recover without deleting data.
        if [[ ! -e "$dir/ru1-configured" ]] || ! verify_ru1 "$dir"; then
            python3 -IB configs/kuma/merge_ru1.py "$dir" | seed_kuma --ru1 "$@" || return 1
        fi
    fi
    verify_ru1 "$dir" || return 1
    touch "$dir/ru1-verified"
}
