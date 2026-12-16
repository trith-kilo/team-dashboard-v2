#!/usr/bin/env python3
"""三路免費模型測速自動重跑：AMD 🦸 / NVIDIA 👹 / Kilo 🦍。

用法：
  python3 bench.py           # 全量：AMD 全部、NVIDIA 全部、Kilo free 全部
  python3 bench.py --quick   # 每組只測目前前三名，合併更新（不洗掉其他資料）

同題 Fibonacci、max_tokens 256、temperature 0.2、失敗不重試。
API timeout 60s、Kilo timeout 90s。只用免費模型，key 走連接器 surrogate，不寫入檔案。
輸出：benchmark.json、amd-results.json、nvidia-results.json、index.html（資料內嵌）、
history.jsonl（append 一行），並印出排名是否變化。
"""
import argparse, html, json, os, re, subprocess, sys, time, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPT = "用 Python 寫 iterative Fibonacci 函數，只給 code，不要解釋"
TZ = timezone(timedelta(hours=8))
GROUPS = {
    "amd":    {"provider": "AMD",      "icon": "🦸", "name": "AMD 組 — 紅色超人",        "color": "#e53935"},
    "nvidia": {"provider": "NVIDIA",   "icon": "👹", "name": "NVIDIA 組 — 綠色怪獸",     "color": "#43a047"},
    "kilo":   {"provider": "Kilo CLI", "icon": "🦍", "name": "Kilo CLI 組 — 紫色金剛",   "color": "#8e24aa"},
}
METHOD = ("同題「用 Python 寫 iterative Fibonacci 函數，只給 code，不要解釋」，"
          "max_tokens 256，temperature 0.2，tok/s = completion_tokens / 總秒數。"
          "失敗不重試。Kilo 無 token 數，tok/s 為估算（見 kilo.method）。")

sys.path.insert(0, str(Path.home() / "workspace/custom-connectors/custom.amd/bin"))
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from amd_api import call as amd_call  # noqa: E402
from dynamic_credentials import add_surrogate_to_request, read_json_response  # noqa: E402


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        raise RuntimeError("redirect refused")


def nvidia_call(path, payload=None):
    req = urllib.request.Request(
        "https://integrate.api.nvidia.com/v1" + path,
        data=json.dumps(payload).encode() if payload else None,
        headers={"Content-Type": "application/json"})
    add_surrogate_to_request(req, "custom.nvidia",
                             allowed_hosts=["integrate.api.nvidia.com"])
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as r:
        return read_json_response(r)


def err_text(e):
    body = ""
    if hasattr(e, "read"):
        try:
            body = e.read().decode(errors="replace")[:300]
        except Exception:
            pass
    return f"{type(e).__name__}: {e}" + (f" | {body}" if body else "")


def bench_api(call, path, model):
    t = time.time()
    try:
        d = call(path, {"model": model,
                        "messages": [{"role": "user", "content": PROMPT}],
                        "max_tokens": 256, "temperature": 0.2})
        dt = time.time() - t
        tok = d.get("usage", {}).get("completion_tokens", 0)
        return {"model": model, "seconds": round(dt, 3), "completion_tokens": tok,
                "tok_per_sec": round(tok / dt, 2) if dt else 0, "status": "ok"}
    except Exception as e:
        return {"model": model, "status": "error", "error": err_text(e)[:400],
                "seconds": round(time.time() - t, 3)}


def kilo_models():
    env = dict(os.environ, PATH=f"{Path.home()}/workspace/.npm-global/bin:" + os.environ["PATH"])
    out = subprocess.run(["kilo", "models"], capture_output=True, text=True,
                         timeout=60, env=env).stdout
    return [l.strip() for l in out.splitlines() if "free" in l.strip()]


def bench_kilo(model):
    env = dict(os.environ, PATH=f"{Path.home()}/workspace/.npm-global/bin:" + os.environ["PATH"])
    t = time.time()
    try:
        p = subprocess.run(["kilo", "run", "--auto", "--dir", str(HERE),
                            "-m", model, PROMPT],
                           capture_output=True, text=True, timeout=90, env=env)
        dt = time.time() - t
        clean = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout)
        if p.returncode != 0 or "fib" not in clean.lower():
            tail = (clean.strip().splitlines() or ["no output"])[-1][:200]
            return {"model": model, "status": "error",
                    "error": f"exit {p.returncode}: {tail}", "seconds": round(dt, 3)}
        chars = len(clean.strip())
        est = round((chars / 4) / max(dt - 10, 0.1), 2)
        return {"model": model, "seconds": round(dt, 3), "output_chars": chars,
                "tok_per_sec_est": est, "status": "ok"}
    except subprocess.TimeoutExpired:
        return {"model": model, "status": "error", "error": "90s timeout", "seconds": 90}


def sort_results(key, results):
    ok = [r for r in results if r["status"] == "ok"]
    err = [r for r in results if r["status"] != "ok"]
    if key == "kilo":
        ok.sort(key=lambda r: r["seconds"])
    else:
        ok.sort(key=lambda r: -r.get("tok_per_sec", 0))
    return ok + err


def fastest_of(key, results):
    ok = [r for r in results if r["status"] == "ok"]
    if not ok:
        return None
    if key == "kilo":
        return min(ok, key=lambda r: r["seconds"])
    return max(ok, key=lambda r: r.get("tok_per_sec", 0))


def render_html(data):
    # 只顯示成功模型；失敗直接省略（畫面與內嵌資料都不含失敗清單）
    display = {"title": data.get("title", "團隊儀表板 v2")}
    cards = ""
    sections = ""
    for key, g in GROUPS.items():
        grp = data[key]
        ok_rows = [r for r in grp["results"] if r["status"] == "ok"]
        display[key] = {"provider": grp["provider"], "tested_at": grp["tested_at"],
                        "results": ok_rows}
        f = fastest_of(key, grp["results"])
        if f:
            tps = f.get("tok_per_sec", f.get("tok_per_sec_est", 0))
            cards += (f'<div class="card" style="--c:{g["color"]}"><div class="badge">{g["icon"]}</div>'
                      f'<div class="rank">{g["name"]} ENGINE</div>'
                      f'<h3>{html.escape(f["model"])}</h3>'
                      f'<div class="big">{tps:.1f} tok/s</div>'
                      f'<p>{f["seconds"]:.2f} 秒</p></div>')
        rows = ""
        for i, r in enumerate(ok_rows, 1):
            tok = r.get("completion_tokens", f'~{r.get("output_chars",0)//4} 估')
            tps = r.get("tok_per_sec", r.get("tok_per_sec_est", 0))
            rows += (f"<tr><td>{i}</td><td class='model'>{html.escape(r['model'])}</td>"
                     f"<td>{r['seconds']:.2f}s</td><td>{tok}</td>"
                     f"<td class='sp'>{tps:.1f}</td></tr>")
        tested = grp["tested_at"][:16].replace("T", " ")
        sections += (f'<section style="--c:{g["color"]}"><div class="badge">{g["icon"]}</div>'
                     f'<h2>{g["name"]}</h2><p class="note">{len(ok_rows)} 個成功模型；測於 {tested}</p>'
                     f'<div class="tblwrap"><table><tr><th>#</th><th>模型</th><th>時間</th>'
                     f"<th>Tokens</th><th>tok/s</th></tr>{rows}</table></div></section>\n")
    return f"""<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>團隊儀表板 v2</title>
<style>*{{box-sizing:border-box}}html,body{{overflow-x:hidden}}body{{margin:0;font-family:system-ui,sans-serif;background:radial-gradient(1000px 600px at 50% -10%,#263238,#0b0f14);color:#eceff1;padding:16px;font-size:15px}}h1{{text-align:center;font-size:clamp(24px,6vw,34px);text-shadow:0 4px 18px #000;margin:8px 0}}.sub{{text-align:center;color:#b0bec5;max-width:900px;margin:auto;font-size:14px;line-height:1.6}}.cards{{display:flex;gap:16px;justify-content:center;flex-wrap:wrap;margin:24px auto;max-width:980px}}.card{{flex:1 1 240px;max-width:320px;min-width:0;background:linear-gradient(145deg,#1c262e,#10161c);border:2px solid var(--c);border-radius:20px;padding:20px 14px;text-align:center;box-shadow:0 18px 35px rgba(0,0,0,.6),inset 0 1px 0 rgba(255,255,255,.15)}}.card h3{{font-size:16px;word-break:break-all;margin:8px 0}}.badge{{width:84px;height:84px;margin:auto;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:48px;background:radial-gradient(circle at 35% 30%,#fff8,var(--c) 55%,#000a);box-shadow:0 14px 24px rgba(0,0,0,.65),inset 0 -8px 14px rgba(0,0,0,.45);animation:float 2.4s ease-in-out infinite alternate}}@keyframes float{{from{{transform:translateY(0) rotate(-3deg)}}to{{transform:translateY(-8px) rotate(3deg)}}}}.rank{{color:var(--c);font-weight:800;letter-spacing:1px;margin-top:12px;font-size:14px}}.big{{font-size:clamp(24px,6vw,34px);font-weight:900}}section{{max-width:980px;margin:22px auto;background:#121a21;border:1px solid var(--c);border-radius:20px;padding:20px 14px;box-shadow:0 16px 32px rgba(0,0,0,.55)}}h2{{text-align:center;font-size:20px;margin:10px 0 4px}}.note{{color:#b0bec5;text-align:center;font-size:13px;margin:4px 0 12px}}.tblwrap{{overflow-x:auto;-webkit-overflow-scrolling:touch}}table{{width:100%;border-collapse:collapse;font-size:14px}}th,td{{padding:8px 6px;border-bottom:1px solid #263238;text-align:left;white-space:nowrap}}td.model{{white-space:normal;word-break:break-all;min-width:130px}}th{{color:var(--c)}}.sp{{font-weight:800}}</style></head><body>
<h1>團隊儀表板 v2</h1><p class="sub">三路測速：AMD 🦸 紅色超人組、NVIDIA 👹 綠色怪獸組、Kilo 🦍 紫色金剛組。同題 Fibonacci、max_tokens 256、temperature 0.2。只顯示成功模型。Kilo 時間含約 10s overhead，tok/s 為估算。</p>
<div class="cards">{cards}</div>
{sections}<script>const BENCHMARK={json.dumps(display, ensure_ascii=False)};</script></body></html>
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="每組只測目前前三名，合併更新")
    args = ap.parse_args()
    now = datetime.now(TZ).isoformat()
    old = json.loads((HERE / "benchmark.json").read_text()) if (HERE / "benchmark.json").exists() else {}

    if args.quick:
        targets = {k: [r["model"] for r in old.get(k, {}).get("results", [])
                       if r["status"] == "ok"][:3] for k in GROUPS}
        print("QUICK MODE: 每組只測目前前三名，合併更新其他資料保留")
    else:
        targets = {
            "amd": [m["id"] for m in amd_call("/models").get("data", [])],
            "nvidia": [m["id"] for m in nvidia_call("/models").get("data", [])],
            "kilo": kilo_models(),
        }

    runners = {
        "amd": lambda m: bench_api(amd_call, "/chat/completions", m),
        "nvidia": lambda m: bench_api(nvidia_call, "/chat/completions", m),
        "kilo": bench_kilo,
    }
    data = {"title": "團隊儀表板 v2 — 三路模型測速", "method": METHOD}
    for key, g in GROUPS.items():
        fresh = []
        for m in targets[key]:
            r = runners[key](m)
            fresh.append(r)
            print(f'{g["icon"]} {m}: {r["status"]} {r["seconds"]}s', flush=True)
        if args.quick and key in old:
            by_model = {r["model"]: r for r in old[key]["results"]}
            by_model.update({r["model"]: r for r in fresh})
            results = sort_results(key, list(by_model.values()))
        else:
            results = sort_results(key, fresh)
        method = ("同題 Fibonacci，kilo run 逐個測，timeout 90s。時間含約 10s 啟動 overhead，"
                  "無 token 數；tok/s 為估算：輸出字元/4≈tokens，再除以(總時間-10s overhead)。"
                  if key == "kilo" else
                  "同題 Fibonacci，max_tokens=256，temperature=0.2，逐個模型單次呼叫 "
                  "/chat/completions，timeout 60 秒，失敗不重試；tok/s = usage.completion_tokens / 總時間秒")
        data[key] = {"provider": g["provider"], "tested_at": now,
                     "method": method, "results": results}

    pool = []
    for key, g in GROUPS.items():
        for r in data[key]["results"]:
            if r["status"] == "ok":
                pool.append({"provider": g["provider"], "icon": g["icon"],
                             "model": r["model"], "seconds": r["seconds"],
                             "tok_per_sec": r.get("tok_per_sec", r.get("tok_per_sec_est", 0))})
    pool.sort(key=lambda x: -x["tok_per_sec"])
    data["fastest_engines"] = [{"rank": i + 1, **p} for i, p in enumerate(pool[:3])]

    (HERE / "benchmark.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    (HERE / "amd-results.json").write_text(json.dumps(data["amd"], ensure_ascii=False, indent=2))
    (HERE / "nvidia-results.json").write_text(json.dumps(data["nvidia"], ensure_ascii=False, indent=2))
    (HERE / "index.html").write_text(render_html(data))

    summary = {"at": now, "quick": args.quick}
    for key in GROUPS:
        f = fastest_of(key, data[key]["results"])
        summary[key] = {"fastest": f["model"] if f else None,
                        "tok_per_sec": (f.get("tok_per_sec", f.get("tok_per_sec_est"))
                                        if f else None),
                        "seconds": f["seconds"] if f else None,
                        "ok": sum(1 for r in data[key]["results"] if r["status"] == "ok"),
                        "total": len(data[key]["results"])}
    hist = HERE / "history.jsonl"
    prev = None
    if hist.exists() and hist.read_text().strip():
        prev = json.loads(hist.read_text().strip().splitlines()[-1])
    with hist.open("a") as fh:
        fh.write(json.dumps(summary, ensure_ascii=False) + "\n")

    changed = False
    if prev:
        for key in GROUPS:
            old_f, new_f = prev.get(key, {}).get("fastest"), summary[key]["fastest"]
            if old_f != new_f:
                print(f"RANKING CHANGED: {key} {old_f} -> {new_f}")
                changed = True
    if not changed:
        print("RANKING UNCHANGED")
    for key, g in GROUPS.items():
        s = summary[key]
        print(f'{g["icon"]} {g["provider"]} 最快：{s["fastest"]} '
              f'{s["tok_per_sec"]} tok/s（{s["seconds"]}s），成功 {s["ok"]}/{s["total"]}')
    if args.quick:
        print("（quick 模式結果，僅前三名重測）")


if __name__ == "__main__":
    main()
