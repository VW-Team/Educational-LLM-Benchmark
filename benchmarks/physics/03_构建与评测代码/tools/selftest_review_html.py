#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""对「认知难度核对表.html」做一次真实浏览器自测（Edge headless）。

检查四件事（对应「保证可打开、可回传」）：
  1. 页面能打开，渲染出全部题目卡片，没有「页面初始化失败」；
  2. 模拟填写两题（一题改判、一题保留）后，能导出 JSON 与 CSV；
  3. 导出的 JSON 结构正确（349 条、human/changed/reason 字段齐全）；
  4. 导出文件能被 import_cognitive_review.py 读回（两份模拟复核 → 算 Cohen's κ）。

用法：python selftest_review_html.py [--html ..\认知难度核对表.html]
自测用的临时 HTML 会生成在原 HTML 同目录（保证 assets/ 相对路径可解析），跑完删除。
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(BASE, "tools")
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

# 注入到页面末尾：填两道题 → 拦截下载函数抓 JSON/CSV → 把结果写进 <pre>
INJECT = """
<script>
(function(){
  try {
    var ids = DATA.slice(0, 2).map(function(d){ return d.id; });
    var alt = DATA[0].machine === "基础记忆" ? "应用推理" : "基础记忆";
    state.meta.reviewer = "自动测试";
    state.meta.date = "2026-10-13";
    state.ans[ids[0]] = {human: alt, reason: "自测改判"};
    state.ans[ids[1]] = {human: DATA[1].machine, reason: ""};
    save();
    var cap = {};
    var orig = dl;
    window.dl = function(name, text){ cap[name] = text; };
    document.getElementById("reviewer").value = "自动测试";
    document.getElementById("date").value = "2026-10-13";
    document.getElementById("btnJson").click();
    document.getElementById("btnCsv").click();
    window.dl = orig;
    var broken = 0;
    document.querySelectorAll("figure figcaption").forEach(function(x){
      if (x.textContent.indexOf("图片未加载") >= 0) broken++;
    });
    var pre = document.createElement("pre");
    pre.id = "__capture__";
    pre.textContent = JSON.stringify(cap);
    document.body.appendChild(pre);
    var meta = document.createElement("pre");
    meta.id = "__meta__";
    meta.textContent = JSON.stringify({
      cards: document.querySelectorAll(".card").length,
      imgs: document.querySelectorAll("figure img").length,
      broken: broken,
      first_img_w: (document.querySelector("figure img") || {}).naturalWidth || 0,
      cnt: document.getElementById("cnt").textContent
    });
    document.body.appendChild(meta);
  } catch (e) {
    var pre = document.createElement("pre");
    pre.id = "__error__";
    pre.textContent = String(e && e.stack || e);
    document.body.appendChild(pre);
  }
})();
</script>
"""

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  {detail}" if detail else ""))


def run_edge(edge, uri, workdir):
    cmd = [edge, "--headless=new", "--disable-gpu", "--no-first-run",
           "--no-default-browser-check", "--allow-file-access-from-files",
           f"--user-data-dir={workdir}", "--virtual-time-budget=8000", "--dump-dom", uri]
    p = subprocess.run(cmd, capture_output=True, timeout=180)
    return p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def grab_pre(dom, pre_id):
    m = re.search(r'<pre id="' + pre_id + r'">(.*?)</pre>', dom, re.S)
    if not m:
        return None
    txt = m.group(1)
    return (txt.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", default=os.path.join(BASE, "认知难度核对表.html"))
    a = ap.parse_args()
    html = os.path.abspath(a.html)
    edge = next((p for p in EDGE_CANDIDATES if os.path.exists(p)), None)
    check("找到 Edge 浏览器", edge is not None, edge or "")
    if not edge:
        return 1

    # 1) 原样打开（生产文件，不改动）
    print("\n== 1. 打开与渲染 ==")
    tmp1 = tempfile.mkdtemp(prefix="edge_plain_")
    try:
        uri = "file:///" + html.replace("\\", "/").replace(" ", "%20")
        dom, err = run_edge(edge, uri, tmp1)
    finally:
        shutil.rmtree(tmp1, ignore_errors=True)
    check("页面产生 DOM", len(dom) > 10000, f"{len(dom)} 字符")
    # 注意：dump-dom 会把 <script> 源码一起打出来，不能直接全串查关键词；
    # 只检查真正渲染出的 #list 区域（渲染失败时那里会出现 color:#b42318 的错误块）。
    mlist = re.search(r'<main id="list">(.*?)</main>', dom, re.S)
    main_html = mlist.group(1) if mlist else ""
    check("无渲染错误块", "b42318" not in main_html and len(main_html) > 5000,
          f"#list {len(main_html)} 字符")
    cards = len(re.findall(r'<div class="card', dom))
    check("题目卡片已渲染", cards >= 349, f"{cards} 个卡div")
    check("进度计数器存在", re.search(r'id="cnt">\d+ / \d+<', dom) is not None)

    # 2) 注入自测脚本后跑导出
    print("\n== 2. 填写 + 导出 ==")
    src = open(html, encoding="utf-8").read()
    test_html = os.path.join(os.path.dirname(html), "_selftest_临时_" + os.path.basename(html))
    injected = src.replace("</body>", INJECT + "</body>")
    open(test_html, "w", encoding="utf-8").write(injected)
    tmp2 = tempfile.mkdtemp(prefix="edge_test_")
    outdir = tempfile.mkdtemp(prefix="review_selftest_")
    try:
        uri2 = "file:///" + test_html.replace("\\", "/").replace(" ", "%20")
        dom2, err2 = run_edge(edge, uri2, tmp2)
        err_txt = grab_pre(dom2, "__error__")
        check("注入脚本无报错", err_txt is None, (err_txt or "")[:200])
        meta = json.loads(grab_pre(dom2, "__meta__") or "{}")
        check("卡片数 = 349", meta.get("cards") == 349, str(meta.get("cards")))
        check("图片标签存在且首图已加载", meta.get("imgs", 0) > 0 and meta.get("first_img_w", 0) > 0,
              f"img={meta.get('imgs')} 首图宽={meta.get('first_img_w')} 未加载={meta.get('broken')}")
        cap = json.loads(grab_pre(dom2, "__capture__") or "{}")
        check("导出了 2 个文件（JSON+CSV）", len(cap) == 2, ", ".join(cap.keys())[:120])

        # 3) 校验 JSON 结构
        jname = next((n for n in cap if n.endswith(".json")), None)
        cname = next((n for n in cap if n.endswith(".csv")), None)
        payload = json.loads(cap[jname]) if jname else {}
        items = payload.get("items", [])
        filled = [it for it in items if it.get("human")]
        changed = [it for it in items if it.get("changed")]
        check("JSON 条数 = 349", len(items) == 349, str(len(items)))
        check("已填 2 条、改判 1 条", len(filled) == 2 and len(changed) == 1,
              f"filled={len(filled)} changed={len(changed)}")
        check("meta 带复核人", payload.get("meta", {}).get("reviewer") == "自动测试",
              str(payload.get("meta", {}).get("reviewer")))
        csv_text = cap.get(cname, "") if cname else ""
        csv_lines = [l for l in csv_text.splitlines() if l.strip()]
        check("CSV 行数 = 350（含表头）", len(csv_lines) == 350, str(len(csv_lines)))
        check("CSV 表头正确", csv_lines and csv_lines[0].lstrip("\ufeff").startswith("item_id,机器判定,人工判定"),
              csv_lines[0][:60] if csv_lines else "")

        # 4) 回传导入：两份模拟复核 → 算 κ（不写回数据）
        print("\n== 3. 回传导入 ==")
        p1 = os.path.join(outdir, "复核_甲.json")
        open(p1, "w", encoding="utf-8").write(cap[jname])
        p2 = os.path.join(outdir, "复核_乙.json")
        b = json.loads(cap[jname])
        for it in b["items"]:
            if it.get("human"):
                it["human"] = "综合探究" if it["human"] != "综合探究" else "基础记忆"
        b["meta"]["reviewer"] = "乙"
        open(p2, "w", encoding="utf-8").write(json.dumps(b, ensure_ascii=False))
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "import_cognitive_review.py"),
                            "--review", p1, "--review", p2, "--kappa-only"],
                           capture_output=True, cwd=TOOLS)
        out = r.stdout.decode("utf-8", "replace")
        print("    import 输出:", " | ".join(out.strip().splitlines()[-4:]))
        check("import 读回两份复核", "读入" in out and "349" in out)
        check("算出 Cohen's κ", "Cohen" in out or "κ" in out)
        check("未写回数据集（kappa-only）", "写回" not in out)
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)
        shutil.rmtree(outdir, ignore_errors=True)
        if os.path.exists(test_html):
            os.remove(test_html)

    bad = [n for n, ok, _ in RESULTS if not ok]
    print("\n===== 自测结果 =====")
    print(f"  {len(RESULTS) - len(bad)}/{len(RESULTS)} 项通过" + ("" if not bad else f"；未过：{bad}"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
